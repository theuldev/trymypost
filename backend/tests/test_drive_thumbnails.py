"""Thumbnail cache: path safety, re-encoding, bounded concurrency, failure handling."""
from __future__ import annotations

import asyncio
import io
import uuid

import pytest
from PIL import Image

from tests.fakes.drive_fake import TINY_PNG
from trymypost_ai.application.organizer import thumbnails
from trymypost_ai.application.organizer.thumbnails import ThumbnailJob
from trymypost_ai.integrations.drive import (
    DriveAuthError,
    DriveError,
    DriveThumbnail,
    DriveTransientError,
)


def png(size=(4, 4), mode="RGB", color=(200, 10, 10)) -> bytes:
    buffer = io.BytesIO()
    Image.new(mode, size, color).save(buffer, format="PNG")
    return buffer.getvalue()


# --------------------------------------------------------------------------- paths


def test_the_path_is_the_post_uuid_under_organizer_thumbs(tmp_path):
    post_id = str(uuid.uuid4())

    path = thumbnails.thumbnail_path(tmp_path, post_id)

    assert path == tmp_path / "organizer" / "thumbs" / f"{post_id}.jpg"
    assert path.parent == thumbnails.thumbs_dir(tmp_path)


@pytest.mark.parametrize(
    "hostile",
    [
        "../secret",
        "..\\secret",
        "/etc/passwd",
        "C:\\Windows\\win.ini",
        "a/b",
        "",
        " ",
        "not-a-uuid",
        "..",
        "00000000-0000-0000-0000-000000000000/../x",
        "%2e%2e%2fsecret",
        str(uuid.uuid4()) + ".jpg",
        "{" + str(uuid.uuid4()) + "}",
        "urn:uuid:" + str(uuid.uuid4()),
        str(uuid.uuid4()).replace("-", ""),
        str(uuid.uuid4()).upper(),
    ],
)
def test_only_canonical_lowercase_uuids_make_a_path(tmp_path, hostile):
    with pytest.raises(ValueError):
        thumbnails.thumbnail_path(tmp_path, hostile)
    assert thumbnails.read_cached(tmp_path, hostile) is None
    assert thumbnails.is_cached(tmp_path, hostile) is False
    thumbnails.remove_cached(tmp_path, hostile)  # a no-op, never an error


def test_non_string_ids_are_refused(tmp_path):
    for bad in (None, 123, b"abc", ["x"]):
        with pytest.raises(ValueError):
            thumbnails.thumbnail_path(tmp_path, bad)  # type: ignore[arg-type]


def test_read_and_remove_only_touch_the_cached_file(tmp_path):
    post_id = str(uuid.uuid4())
    path = thumbnails.thumbnail_path(tmp_path, post_id)
    neighbour = path.parent / "keep.txt"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"jpeg")
    neighbour.write_text("keep")

    assert thumbnails.read_cached(tmp_path, post_id) == b"jpeg"
    assert thumbnails.is_cached(tmp_path, post_id)
    thumbnails.remove_cached(tmp_path, post_id)

    assert not path.exists() and neighbour.exists()
    assert thumbnails.read_cached(tmp_path, post_id) is None


# --------------------------------------------------------------------------- re-encoding


def test_any_raster_image_is_re_encoded_as_a_bounded_jpeg():
    for source in (TINY_PNG, png((2000, 1000))):
        out = thumbnails.encode_jpeg(source)
        with Image.open(io.BytesIO(out)) as image:
            assert image.format == "JPEG" and image.mode == "RGB"
            assert max(image.size) <= thumbnails.MAX_EDGE_PIXELS


def test_transparent_images_are_flattened_onto_white():
    out = thumbnails.encode_jpeg(png((4, 4), "RGBA", (0, 0, 0, 0)))
    with Image.open(io.BytesIO(out)) as image:
        assert all(channel > 240 for channel in image.getpixel((1, 1)))


@pytest.mark.parametrize(
    "content",
    [b"", b"not an image", b"<svg xmlns='http://www.w3.org/2000/svg'><script>1</script></svg>", b"\x89PNG\r\n\x1a\ntruncated"],
)
def test_non_images_are_rejected(content):
    with pytest.raises(ValueError):
        thumbnails.encode_jpeg(content)


def test_absurd_dimensions_are_rejected_before_decoding(monkeypatch):
    monkeypatch.setattr(thumbnails, "MAX_SOURCE_PIXELS", 10)
    with pytest.raises(ValueError):
        thumbnails.encode_jpeg(png((4, 4)))


# --------------------------------------------------------------------------- downloading


class FakeClient:
    def __init__(self, payload=None, failures=None, delay=True):
        self.payload = payload if payload is not None else TINY_PNG
        self.failures = failures or {}
        self.urls: list[str] = []
        self.in_flight = 0
        self.max_in_flight = 0
        self.delay = delay

    async def fetch_thumbnail(self, url: str, max_bytes: int = 2_000_000) -> DriveThumbnail:
        self.urls.append(url)
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        try:
            if self.delay:
                await asyncio.sleep(0)
                await asyncio.sleep(0)
            failure = self.failures.get(url)
            if failure is not None:
                raise failure
            return DriveThumbnail(content=self.payload, content_type="image/png")
        finally:
            self.in_flight -= 1


def jobs(count: int) -> list[ThumbnailJob]:
    return [ThumbnailJob(str(uuid.uuid4()), f"https://lh3.googleusercontent.com/t/{i}") for i in range(count)]


async def test_download_writes_a_jpeg_atomically(tmp_path):
    [job] = jobs(1)

    assert await thumbnails.download_thumbnail(FakeClient(), tmp_path, job) is True

    path = thumbnails.thumbnail_path(tmp_path, job.post_id)
    assert path.read_bytes()[:3] == b"\xff\xd8\xff"
    assert [item.name for item in path.parent.iterdir()] == [path.name]  # no temp file left


async def test_download_many_is_bounded_to_three_at_a_time(tmp_path):
    batch = jobs(10)
    client = FakeClient()

    result = await thumbnails.download_many(client, tmp_path, batch)

    assert result.cached == {job.post_id for job in batch} and not result.auth_failed
    assert client.max_in_flight == 3 == thumbnails.THUMBNAIL_CONCURRENCY


async def test_failures_are_not_fatal_and_only_report_what_was_cached(tmp_path):
    batch = jobs(4)
    client = FakeClient(
        failures={
            batch[0].link: DriveError("nope", status_code=404, reason="thumbnail_invalid_content_type"),
            batch[1].link: DriveTransientError("busy", status_code=503),
        }
    )

    result = await thumbnails.download_many(client, tmp_path, batch)

    assert result.cached == {batch[2].post_id, batch[3].post_id}
    assert not thumbnails.is_cached(tmp_path, batch[0].post_id)


async def test_a_non_image_response_is_not_cached(tmp_path):
    [job] = jobs(1)

    assert await thumbnails.download_thumbnail(FakeClient(payload=b"<html>"), tmp_path, job) is False
    assert not thumbnails.is_cached(tmp_path, job.post_id)


async def test_an_auth_failure_stops_the_batch_and_is_reported(tmp_path):
    batch = jobs(8)
    client = FakeClient(failures={batch[0].link: DriveAuthError("dead", status_code=401)}, delay=False)

    result = await thumbnails.download_many(client, tmp_path, batch, concurrency=1)

    assert result.auth_failed is True
    assert len(client.urls) == 1  # the rest were not attempted with a dead login


async def test_download_thumbnail_propagates_auth_errors(tmp_path):
    [job] = jobs(1)
    client = FakeClient(failures={job.link: DriveAuthError("dead", status_code=401)})

    with pytest.raises(DriveAuthError):
        await thumbnails.download_thumbnail(client, tmp_path, job)


def test_job_repr_hides_the_signed_link():
    job = ThumbnailJob("post", "https://lh3.googleusercontent.com/secret-signed-token")
    assert "secret-signed-token" not in repr(job)
