"""The cover picture of a post: upload, replace, remove, serving, and who may touch it."""
import io

import pytest
from PIL import Image

from trymypost_ai.application.organizer import covers
from trymypost_ai.application.organizer.covers import CoverStore, get_cover_store

API = "/api/v1/organizer"
POST_ID = "4f9c1e55-8f5b-4f7e-9d65-0d7a3a3c9d11"


def picture(size=(2000, 1000), color=(200, 30, 30), fmt="PNG", mode="RGB") -> bytes:
    output = io.BytesIO()
    Image.new(mode, size, color).save(output, format=fmt)
    return output.getvalue()


def as_image(content: bytes) -> Image.Image:
    image = Image.open(io.BytesIO(content))
    image.load()
    return image


@pytest.fixture
def store(api_app, tmp_path):
    cover_store = CoverStore(tmp_path / "covers")
    api_app.dependency_overrides[get_cover_store] = lambda: cover_store
    return cover_store


@pytest.fixture
def client(make_user_client, store):
    return make_user_client("owner@example.com")


def new_post(client, **overrides) -> dict:
    response = client.post(f"{API}/posts", json={"format": "short", "file_name": "video.mp4", **overrides})
    assert response.status_code == 201, response.text
    return response.json()


def upload(client, post_id: str, content: bytes, name: str = "capa.png", media_type: str = "image/png"):
    return client.put(f"{API}/posts/{post_id}/cover", files={"file": (name, content, media_type)})


# --------------------------------------------------------------------------- the stored picture


def test_a_new_post_has_no_cover_and_its_thumbnail_is_missing(client):
    post = new_post(client)

    assert (post["has_cover"], post["has_thumbnail"], post["thumbnail_version"]) == (False, False, None)
    assert client.get(f"{API}/posts/{post['id']}/thumbnail").json() == {"detail": "no_thumbnail"}


def test_uploading_a_cover_stores_a_bounded_jpeg_and_serves_it_as_the_thumbnail(client, store):
    post = new_post(client)

    response = upload(client, post["id"], picture((3000, 1500)))

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["has_cover"], body["has_thumbnail"]) == (True, True)
    assert body["thumbnail_version"] and body["id"] == post["id"]
    served = client.get(f"{API}/posts/{post['id']}/thumbnail")
    assert served.status_code == 200 and served.headers["content-type"] == "image/jpeg"
    image = as_image(served.content)
    assert image.format == "JPEG" and max(image.size) == covers.MAX_EDGE_PIXELS and image.size == (1280, 640)
    assert store.read(client.user_id, post["id"]) == served.content  # what is stored is what is served


def test_a_small_picture_is_not_enlarged_and_a_transparent_one_gets_a_white_background(client):
    post = new_post(client)

    upload(client, post["id"], picture((300, 200), (0, 0, 0, 0), mode="RGBA"))

    image = as_image(client.get(f"{API}/posts/{post['id']}/thumbnail").content)
    assert image.size == (300, 200)
    assert all(channel > 250 for channel in image.convert("RGB").getpixel((150, 100)))


def test_the_post_view_reads_as_having_a_cover_everywhere_it_is_listed(client):
    post = new_post(client)
    upload(client, post["id"], picture())

    listed = client.get(f"{API}/posts").json()["items"][0]
    fetched = client.get(f"{API}/posts/{post['id']}").json()

    for view in (listed, fetched):
        assert (view["has_cover"], view["has_thumbnail"]) == (True, True)


def test_replacing_the_cover_changes_the_picture_and_its_version(client):
    post = new_post(client)
    first = upload(client, post["id"], picture(color=(255, 0, 0))).json()

    second = upload(client, post["id"], picture(color=(0, 0, 255))).json()

    assert second["thumbnail_version"] != first["thumbnail_version"]
    pixel = as_image(client.get(f"{API}/posts/{post['id']}/thumbnail").content).getpixel((10, 10))
    assert pixel[2] > 200 and pixel[0] < 60  # blue now


def test_removing_the_cover_deletes_the_file_and_a_repeat_changes_nothing(client, store):
    post = new_post(client)
    upload(client, post["id"], picture())

    removed = client.delete(f"{API}/posts/{post['id']}/cover")

    assert removed.status_code == 200
    assert (removed.json()["has_cover"], removed.json()["has_thumbnail"]) == (False, False)
    assert store.read(client.user_id, post["id"]) is None
    assert client.get(f"{API}/posts/{post['id']}/thumbnail").status_code == 404
    assert client.delete(f"{API}/posts/{post['id']}/cover").status_code == 200


def test_deleting_the_post_removes_its_cover_file(client, store):
    post = new_post(client)
    upload(client, post["id"], picture())
    assert store.read(client.user_id, post["id"]) is not None

    assert client.delete(f"{API}/posts/{post['id']}").status_code == 204

    assert store.read(client.user_id, post["id"]) is None


def test_a_post_created_with_a_schedule_keeps_it_when_given_a_cover(client):
    post = new_post(client, scheduled_at="2026-12-22T14:00:00Z")

    body = upload(client, post["id"], picture()).json()

    assert (body["scheduled_at"], body["status"]) == (post["scheduled_at"], "scheduled")


# --------------------------------------------------------------------------- what is refused


def test_something_that_is_not_an_image_is_refused_and_changes_nothing(client, store):
    post = new_post(client)

    for content in (b"not an image at all", b"", b"GIF89a-but-truncated", b"%PDF-1.7 fake"):
        response = upload(client, post["id"], content, "capa.png", "image/png")
        assert response.status_code == 422 and response.json() == {"detail": "cover_not_an_image"}

    assert client.get(f"{API}/posts/{post['id']}").json()["has_cover"] is False
    assert store.read(client.user_id, post["id"]) is None


def test_a_bad_upload_does_not_lose_the_cover_the_post_already_has(client, store):
    post = new_post(client)
    upload(client, post["id"], picture(color=(255, 0, 0)))
    kept = store.read(client.user_id, post["id"])

    assert upload(client, post["id"], b"nope").status_code == 422

    assert store.read(client.user_id, post["id"]) == kept
    assert client.get(f"{API}/posts/{post['id']}").json()["has_cover"] is True


def test_a_file_over_the_size_limit_is_refused_before_it_is_decoded(client, store, monkeypatch):
    post = new_post(client)
    monkeypatch.setattr(covers, "MAX_UPLOAD_BYTES", 1024)

    response = upload(client, post["id"], picture((600, 600)))  # a PNG that is larger than 1 KiB

    assert response.status_code == 413 and response.json() == {"detail": "cover_too_large"}
    assert store.read(client.user_id, post["id"]) is None


def test_a_picture_with_absurd_dimensions_is_refused(client):
    post = new_post(client)
    header_only = picture((6000, 6000), 0, mode="1")  # 36 megapixels: a bit per pixel, compresses to almost nothing

    response = upload(client, post["id"], header_only)

    assert response.status_code == 422 and response.json() == {"detail": "cover_not_an_image"}


def test_the_upload_needs_a_file_field(client):
    post = new_post(client)

    assert client.put(f"{API}/posts/{post['id']}/cover").status_code == 422
    assert client.put(f"{API}/posts/{post['id']}/cover", files={"other": ("a.png", picture(), "image/png")}).status_code == 422


def test_an_unknown_post_is_a_404_and_nothing_is_written(client, store):
    assert upload(client, POST_ID, picture()).status_code == 404
    assert upload(client, "nope", picture()).status_code == 404
    assert client.delete(f"{API}/posts/{POST_ID}/cover").status_code == 404
    assert not store.root.exists() or not any(store.root.rglob("*.jpg"))


# --------------------------------------------------------------------------- who may touch it


def test_covers_are_private_to_their_owner(make_user_client, store):
    alice, bob = make_user_client("alice@example.com"), make_user_client("bob@example.com")
    post = new_post(alice)
    upload(alice, post["id"], picture())

    for response in (
        upload(bob, post["id"], picture(color=(0, 255, 0))),
        bob.delete(f"{API}/posts/{post['id']}/cover"),
        bob.get(f"{API}/posts/{post['id']}/thumbnail"),
    ):
        assert response.status_code == 404, response.text
    assert alice.get(f"{API}/posts/{post['id']}").json()["has_cover"] is True
    assert as_image(alice.get(f"{API}/posts/{post['id']}/thumbnail").content).getpixel((10, 10))[0] > 150
    assert store.read(bob.user_id, post["id"]) is None


def test_two_accounts_keep_their_own_files(make_user_client, store):
    alice, bob = make_user_client("alice@example.com"), make_user_client("bob@example.com")
    alices, bobs = new_post(alice), new_post(bob)

    upload(alice, alices["id"], picture(color=(255, 0, 0)))
    upload(bob, bobs["id"], picture(color=(0, 0, 255)))

    assert store.path_for(alice.user_id, alices["id"]).parent != store.path_for(bob.user_id, bobs["id"]).parent
    assert as_image(alice.get(f"{API}/posts/{alices['id']}/thumbnail").content).getpixel((5, 5))[0] > 200
    assert as_image(bob.get(f"{API}/posts/{bobs['id']}/thumbnail").content).getpixel((5, 5))[2] > 200


@pytest.mark.parametrize("method", ["put", "delete"])
def test_the_cover_routes_require_a_signed_in_account(api_app, store, method):
    from fastapi.testclient import TestClient

    response = TestClient(api_app).request(method, f"{API}/posts/{POST_ID}/cover")

    assert response.status_code == 401


# --------------------------------------------------------------------------- the store itself


def test_paths_are_built_only_from_an_account_id_and_a_canonical_post_uuid(tmp_path):
    store = CoverStore(tmp_path)

    assert store.path_for("user-1", POST_ID) == tmp_path / "user-1" / f"{POST_ID}.jpg"
    for user_id, post_id in (
        ("", POST_ID),
        ("../x", POST_ID),
        ("a/b", POST_ID),
        ("a\\b", POST_ID),
        ("x" * 65, POST_ID),
        ("user-1", "../../etc/passwd"),
        ("user-1", POST_ID.upper()),
        ("user-1", POST_ID.replace("-", "")),
        ("user-1", ""),
    ):
        with pytest.raises(ValueError):
            store.path_for(user_id, post_id)


def test_reading_or_removing_what_is_not_there_is_harmless(tmp_path):
    store = CoverStore(tmp_path)

    assert store.read("user-1", POST_ID) is None
    assert store.read("../x", "nope") is None
    store.remove("user-1", POST_ID)
    store.remove("../x", "nope")


def test_a_write_is_atomic_and_leaves_no_temporary_file(tmp_path):
    store = CoverStore(tmp_path)

    store.write("user-1", POST_ID, b"first")
    store.write("user-1", POST_ID, b"second")

    assert store.read("user-1", POST_ID) == b"second"
    assert [path.name for path in (tmp_path / "user-1").iterdir()] == [f"{POST_ID}.jpg"]


def test_the_default_store_lives_under_the_data_directory_not_the_thumbnail_cache():
    from trymypost_ai.infrastructure.config import APP_CACHE_DIR, APP_DATA_DIR

    root = get_cover_store().root

    assert root == APP_DATA_DIR / "organizer" / "covers"
    assert APP_CACHE_DIR not in root.parents
