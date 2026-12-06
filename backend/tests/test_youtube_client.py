"""Tests for the YouTube resumable-upload client against the in-memory fake (no network)."""

from __future__ import annotations

import inspect
import logging
import re
from dataclasses import FrozenInstanceError, dataclass

import httpx
import pytest

from tests.fakes.fake_youtube import GRANULARITY, UPLOAD_PATH, FakeYouTube, session_id_of
from trymypost_ai.integrations.youtube import (
    BASE_URL_ENV,
    CHUNK_GRANULARITY,
    CHUNK_SIZE,
    DEFAULT_BASE_URL,
    MAX_UPLOAD_BYTES,
    UploadProgress,
    YoutubeAuthError,
    YoutubeClient,
    YoutubeConfigError,
    YoutubeError,
    YoutubeQuotaError,
    YoutubeRejectedError,
    YoutubeSessionExpired,
    YoutubeTransientError,
    _HideYoutubeRequestLogs,
    _ROUTES,
    resolve_base_url,
)


TOKEN = "access-token-1"
METADATA = {
    "snippet": {"title": "Olá, mundo", "description": "Texto\n\n#Shorts", "tags": ["Shorts"], "categoryId": "28"},
    "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": False},
}
CHUNK = 256 * 1024


def payload(size: int) -> bytes:
    """Deterministic, non-repeating-looking bytes (a wrong offset shows up in the comparison)."""
    return bytes((index * 7 + index // 251) % 256 for index in range(size))


class StaticProvider:
    """Token provider without ``invalidate`` (like a plain async function)."""

    def __init__(self, token: str = TOKEN) -> None:
        self.token = token
        self.calls = 0

    async def __call__(self) -> str:
        self.calls += 1
        return self.token


class RotatingProvider(StaticProvider):
    """Hands out ``tokens`` in order; ``invalidate()`` advances to the next one."""

    def __init__(self, *tokens: str) -> None:
        super().__init__(tokens[0])
        self._tokens = list(tokens)
        self.invalidations = 0

    def invalidate(self) -> None:
        self.invalidations += 1
        if len(self._tokens) > 1:
            self._tokens.pop(0)
        self.token = self._tokens[0]


@dataclass
class Harness:
    fake: FakeYouTube
    client: YoutubeClient
    sleeps: list[float]
    provider: StaticProvider


def build_client(fake: FakeYouTube, provider: StaticProvider | None = None, **kwargs):
    sleeps: list[float] = []

    async def sleep(delay: float) -> None:
        sleeps.append(delay)

    provider = provider or StaticProvider()
    options = {"sleep": sleep, "jitter": lambda: 0.0, "http": fake.http_client()}
    options.update(kwargs)
    return YoutubeClient(provider, **options), sleeps, provider


@pytest.fixture(autouse=True)
def _no_ambient_youtube_base(monkeypatch):
    monkeypatch.delenv(BASE_URL_ENV, raising=False)


@pytest.fixture
def harness() -> Harness:
    fake = FakeYouTube()
    client, sleeps, provider = build_client(fake)
    return Harness(fake, client, sleeps, provider)


async def open_session(h: Harness, size: int) -> str:
    return await h.client.start_upload(METADATA, size=size, mime_type="video/mp4")


# --------------------------------------------------------------------------- base URL


def test_base_url_defaults_to_the_upload_endpoint_of_youtube_v3():
    assert resolve_base_url() == DEFAULT_BASE_URL == "https://www.googleapis.com/upload/youtube/v3"
    assert YoutubeClient(StaticProvider()).base_url == DEFAULT_BASE_URL


@pytest.mark.parametrize(
    "value,expected",
    [
        ("http://127.0.0.1:8123/upload/youtube/v3", "http://127.0.0.1:8123/upload/youtube/v3"),
        ("http://localhost:8123", "http://localhost:8123"),
        ("http://LOCALHOST:8123/upload/youtube/v3/", "http://LOCALHOST:8123/upload/youtube/v3"),
        ("https://www.googleapis.com/upload/youtube/v3/", DEFAULT_BASE_URL),
    ],
)
def test_environment_override_accepts_loopback_http_and_the_official_url(monkeypatch, value, expected):
    monkeypatch.setenv(BASE_URL_ENV, value)
    assert resolve_base_url() == expected
    assert YoutubeClient(StaticProvider()).base_url == expected


@pytest.mark.parametrize(
    "value",
    [
        "https://evil.example.com/upload/youtube/v3",
        "http://evil.example.com",
        "http://127.0.0.1.evil.com",
        "http://localhost.evil.com:80",
        "http://127.0.0.1@evil.com",
        "https://127.0.0.1:8123",
        "https://localhost",
        "http://[::1]:8123",
        "http://127.0.0.2",
        "http://0.0.0.0",
        "ftp://127.0.0.1",
        "http://127.0.0.1:8123/upload/youtube/v3?x=1",
        "http://127.0.0.1:8123/upload/youtube/v3#frag",
        "https://www.googleapis.com.evil.com/upload/youtube/v3",
        "https://www.googleapis.com/upload/youtube/v2",
        "https://www.googleapis.com/drive/v3",
        "not a url",
    ],
)
def test_unsafe_api_bases_are_rejected_from_the_environment_and_the_argument(monkeypatch, value):
    monkeypatch.setenv(BASE_URL_ENV, value)
    with pytest.raises(YoutubeConfigError):
        YoutubeClient(StaticProvider())
    monkeypatch.delenv(BASE_URL_ENV)
    with pytest.raises(YoutubeConfigError):
        YoutubeClient(StaticProvider(), base_url=value)


def test_blank_environment_value_means_default(monkeypatch):
    monkeypatch.setenv(BASE_URL_ENV, "   ")
    assert resolve_base_url() == DEFAULT_BASE_URL


async def test_client_talks_to_the_loopback_fake_when_overridden(monkeypatch):
    monkeypatch.setenv(BASE_URL_ENV, "http://127.0.0.1:8765/upload/youtube/v3")
    fake = FakeYouTube()
    fake.session_location = f"http://127.0.0.1:8765{UPLOAD_PATH}?uploadType=resumable&upload_id=upload-1-AAA"
    client = YoutubeClient(StaticProvider(), http=fake.http_client())

    uri = await client.start_upload(METADATA, size=1000)
    progress = await client.upload_chunk(uri, payload(1000), start=0, total=1000)

    assert progress.done and progress.video["id"] == "fakeVideo001"
    assert [(r.host, r.path) for r in fake.requests] == [("127.0.0.1", UPLOAD_PATH)] * 2


# --------------------------------------------------------------------------- safety: the public surface

ALLOWED_PUBLIC_API = {"start_upload", "upload_chunk", "query_upload", "aclose", "base_url"}
FORBIDDEN_WORDS = (
    "delete", "remove", "trash", "create", "rename", "update", "copy", "download", "export", "list",
    "permission", "share", "watch", "thumbnail", "playlist", "caption", "comment", "rate", "get", "fetch",
)


def test_client_exposes_only_the_upload_methods():
    public = {name for name in dir(YoutubeClient) if not name.startswith("_")}

    assert public == ALLOWED_PUBLIC_API
    for name in public:
        assert not any(word in name.lower() for word in FORBIDDEN_WORDS), name


def test_the_route_allowlist_is_exactly_the_session_start_and_the_session_put():
    assert _ROUTES == {("POST", "/videos"), ("PUT", "{session}")}


def test_methods_take_no_method_url_or_query_from_the_caller():
    assert list(inspect.signature(YoutubeClient.start_upload).parameters) == [
        "self", "metadata", "size", "mime_type", "notify_subscribers",
    ]
    assert list(inspect.signature(YoutubeClient.upload_chunk).parameters) == [
        "self", "session_uri", "data", "start", "total",
    ]
    assert list(inspect.signature(YoutubeClient.query_upload).parameters) == ["self", "session_uri", "total"]
    assert CHUNK_SIZE == 8 * 1024 * 1024 and CHUNK_SIZE % CHUNK_GRANULARITY == 0 and CHUNK_GRANULARITY == CHUNK


async def test_the_internal_guard_refuses_unlisted_routes(harness):
    for route in (("DELETE", "/videos"), ("GET", "/videos"), ("POST", "/captions"), ("PUT", "/videos")):
        with pytest.raises(YoutubeError) as caught:
            await harness.client._send(route, "https://www.googleapis.com/x", {}, b"")
        assert caught.value.reason == "route_not_allowed"
    assert harness.fake.requests == []


async def test_every_request_across_all_methods_stays_inside_the_allowlist(harness):
    data = payload(CHUNK * 2 + 1000)
    uri = await harness.client.start_upload(METADATA, size=len(data), mime_type="video/mp4")
    await harness.client.upload_chunk(uri, data[: CHUNK * 2], start=0, total=len(data))
    await harness.client.query_upload(uri, total=len(data))
    await harness.client.upload_chunk(uri, data[CHUNK * 2 :], start=CHUNK * 2, total=len(data))
    quiet = await harness.client.start_upload(METADATA, size=10, notify_subscribers=False)
    await harness.client.query_upload(quiet, total=10)

    assert len(harness.fake.requests) == 6
    for request in harness.fake.requests:
        assert request.host == "www.googleapis.com"
        assert request.path == UPLOAD_PATH
        assert request.method in ("POST", "PUT")
        assert request.authorization == f"Bearer {TOKEN}"
        assert request.url.startswith("https://")
        if request.method == "POST":
            assert set(request.params) <= {"uploadType", "part", "notifySubscribers"}
            assert request.params["uploadType"] == "resumable"
        else:
            assert set(request.params) == {"uploadType", "upload_id"}
    assert [r.kind for r in harness.fake.requests] == ["start", "chunk", "query", "chunk", "start", "query"]


# --------------------------------------------------------------------------- starting a session


async def test_start_upload_sends_the_documented_request_and_returns_the_session_uri(harness):
    uri = await harness.client.start_upload(METADATA, size=1_234_567, mime_type="video/mp4")

    [request] = harness.fake.requests
    assert request.method == "POST" and request.path == UPLOAD_PATH
    assert request.params == {"uploadType": "resumable", "part": "snippet,status"}
    assert request.raw_query == "uploadType=resumable&part=snippet,status"
    assert request.headers["x-upload-content-length"] == "1234567"
    assert request.headers["x-upload-content-type"] == "video/mp4"
    assert request.headers["content-type"] == "application/json; charset=UTF-8"
    assert request.authorization == f"Bearer {TOKEN}"
    # the body is the resource itself, UTF-8, not ASCII-escaped
    assert request.body == (
        '{"snippet":{"title":"Olá, mundo","description":"Texto\\n\\n#Shorts","tags":["Shorts"],"categoryId":"28"},'
        '"status":{"privacyStatus":"private","selfDeclaredMadeForKids":false}}'
    ).encode("utf-8")
    assert uri == f"https://www.googleapis.com{UPLOAD_PATH}?uploadType=resumable&upload_id={session_id_of(uri)}"
    assert harness.fake.only_session().size == 1_234_567


async def test_the_part_value_is_derived_from_the_keys_of_the_metadata(harness):
    await harness.client.start_upload({"status": {"privacyStatus": "private"}}, size=10)
    await harness.client.start_upload({"snippet": {"title": "t"}}, size=10)
    await harness.client.start_upload({"status": {"privacyStatus": "private"}, "snippet": {"title": "t"}}, size=10)

    assert [r.params["part"] for r in harness.fake.requests] == ["status", "snippet", "snippet,status"]


@pytest.mark.parametrize(
    "metadata",
    [{}, None, [], {"snippet": {}, "recordingDetails": {}}, {"fileDetails": {}}, {"snippet,status,id": {}}],
)
async def test_unsupported_metadata_is_refused_before_any_request(harness, metadata):
    with pytest.raises(ValueError):
        await harness.client.start_upload(metadata, size=10)
    assert harness.fake.requests == [] and harness.provider.calls == 0


async def test_non_json_metadata_is_refused_before_any_request(harness):
    with pytest.raises(ValueError):
        await harness.client.start_upload({"snippet": {"title": object()}}, size=10)
    assert harness.fake.requests == []


@pytest.mark.parametrize("size", [0, -1, True, 1.5, "10", MAX_UPLOAD_BYTES + 1])
async def test_a_bad_size_is_refused_before_any_request(harness, size):
    with pytest.raises(ValueError):
        await harness.client.start_upload(METADATA, size=size)
    assert harness.fake.requests == []


@pytest.mark.parametrize("mime", ["", "video", "video/\r\nX-Evil: 1", "video/mp4\n", "/mp4", "a b/c", None, 3])
async def test_a_bad_media_type_is_refused_before_any_request(harness, mime):
    with pytest.raises(ValueError):
        await harness.client.start_upload(METADATA, size=10, mime_type=mime)
    assert harness.fake.requests == []


async def test_notify_subscribers_is_only_sent_when_it_is_turned_off(harness):
    await harness.client.start_upload(METADATA, size=10, notify_subscribers=True)
    await harness.client.start_upload(METADATA, size=10, notify_subscribers=False)

    first, second = harness.fake.requests
    assert "notifySubscribers" not in first.params
    assert second.params["notifySubscribers"] == "false"
    assert second.raw_query == "uploadType=resumable&part=snippet,status&notifySubscribers=false"
    assert [s.notify_subscribers for s in harness.fake.sessions.values()] == [True, False]


async def test_a_start_response_without_a_location_is_rejected(harness):
    harness.fake.omit_location = True

    with pytest.raises(YoutubeRejectedError) as caught:
        await harness.client.start_upload(METADATA, size=10)

    assert caught.value.reason == "invalid_response" and len(harness.fake.requests) == 1


# --------------------------------------------------------------------------- session URI validation

HOSTILE_URIS = [
    "http://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&upload_id=x",
    "https://evil.example.com/upload/youtube/v3/videos?uploadType=resumable&upload_id=x",
    "https://www.googleapis.com.evil.com/upload/youtube/v3/videos?upload_id=x",
    "https://evilgoogleapis.com/upload/youtube/v3/videos?upload_id=x",
    "https://googleapis.com/upload/youtube/v3/videos?upload_id=x",
    "https://www.googleapis.com./upload/youtube/v3/videos?upload_id=x",
    "https://user:pw@www.googleapis.com/upload/youtube/v3/videos?upload_id=x",
    "https://www.googleapis.com@evil.example.com/upload/youtube/v3/videos?upload_id=x",
    "https://evil.example.com\\@www.googleapis.com/upload/youtube/v3/videos?upload_id=x",
    "https://evil.example.com/?@www.googleapis.com/",
    "https://www.googleapis.com:8443/upload/youtube/v3/videos?upload_id=x",
    "https://lh3.googleusercontent.com/upload/youtube/v3/videos?upload_id=x",
    "https://www.googleapis.com/upload/youtube/v3/videos?upload_id=x#frag",
    "ftp://www.googleapis.com/upload/youtube/v3/videos?upload_id=x",
    "http://127.0.0.1:8765/upload/youtube/v3/videos?upload_id=x",  # loopback only with a loopback base
    "//www.googleapis.com/upload/youtube/v3/videos?upload_id=x",
    "/upload/youtube/v3/videos?upload_id=x",
    "not a url",
    "",
    "https://www.googleapis.com/upload/youtube/v3/videos?upload_id=" + "a" * 2000,
]


@pytest.mark.parametrize("uri", HOSTILE_URIS)
async def test_a_hostile_session_uri_is_refused_before_a_byte_or_the_token_is_sent(harness, uri):
    calls_before = harness.provider.calls

    with pytest.raises(YoutubeRejectedError) as chunk:
        await harness.client.upload_chunk(uri, b"x" * 100, start=0, total=100)
    with pytest.raises(YoutubeRejectedError) as query:
        await harness.client.query_upload(uri, total=100)

    assert chunk.value.reason == query.value.reason == "session_uri_not_allowed"
    assert harness.fake.requests == []
    assert harness.provider.calls == calls_before  # not even asked for a token
    assert not uri or (uri not in str(chunk.value) and uri not in repr(query.value))


@pytest.mark.parametrize("uri", [u for u in HOSTILE_URIS if u.startswith(("http", "ftp")) and "127.0.0.1" not in u])
async def test_a_hostile_location_header_is_refused_and_nothing_is_sent_to_it(harness, uri):
    harness.fake.session_location = uri

    with pytest.raises(YoutubeRejectedError) as caught:
        await harness.client.start_upload(METADATA, size=100)

    assert caught.value.reason == "session_uri_not_allowed"
    assert [r.kind for r in harness.fake.requests] == ["start"]  # the PUT never happened
    assert uri not in str(caught.value)


async def test_a_relative_location_is_resolved_against_the_api_host_and_still_validated(harness):
    harness.fake.session_location = f"{UPLOAD_PATH}?uploadType=resumable&upload_id=upload-1-AAA"

    uri = await harness.client.start_upload(METADATA, size=100)

    assert uri == f"https://www.googleapis.com{UPLOAD_PATH}?uploadType=resumable&upload_id=upload-1-AAA"


@pytest.mark.parametrize(
    "uri",
    [
        f"https://www.googleapis.com{UPLOAD_PATH}?uploadType=resumable&upload_id=x",
        f"https://WWW.GOOGLEAPIS.COM:443{UPLOAD_PATH}?uploadType=resumable&upload_id=x",
        f"https://upload.google.com{UPLOAD_PATH}?upload_id=x",
        f"https://youtube.googleapis.com{UPLOAD_PATH}?upload_id=x",
    ],
)
async def test_google_hosts_on_the_default_port_are_accepted(uri):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(308)

    client = YoutubeClient(StaticProvider(), http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))

    progress = await client.query_upload(uri, total=100)

    assert progress == UploadProgress(False, 0, None) and len(seen) == 1
    assert seen[0].url.host in ("www.googleapis.com", "upload.google.com", "youtube.googleapis.com")


async def test_loopback_http_is_accepted_only_for_the_same_origin_as_a_loopback_base(monkeypatch):
    monkeypatch.setenv(BASE_URL_ENV, "http://127.0.0.1:8765/upload/youtube/v3")
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(308)

    client = YoutubeClient(StaticProvider(), http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))

    await client.query_upload("http://127.0.0.1:8765/upload/youtube/v3/videos?upload_id=x", total=10)
    for other in (
        "http://127.0.0.1:9999/upload/youtube/v3/videos?upload_id=x",
        "http://localhost:8765/upload/youtube/v3/videos?upload_id=x",
        "https://127.0.0.1:8765/upload/youtube/v3/videos?upload_id=x",
        "http://127.0.0.1/upload/youtube/v3/videos?upload_id=x",
    ):
        with pytest.raises(YoutubeRejectedError):
            await client.query_upload(other, total=10)
    assert len(seen) == 1


async def test_the_session_uri_is_validated_again_on_every_put(harness):
    data = payload(CHUNK * 2)
    uri = await open_session(harness, len(data))
    await harness.client.upload_chunk(uri, data[:CHUNK], start=0, total=len(data))
    harness.fake.clear_requests()

    with pytest.raises(YoutubeRejectedError):
        await harness.client.upload_chunk(
            uri.replace("www.googleapis.com", "evil.example.com"), data[CHUNK:], start=CHUNK, total=len(data)
        )

    assert harness.fake.requests == []


# --------------------------------------------------------------------------- chunk bookkeeping


async def test_chunks_carry_exact_content_range_and_the_upload_completes(harness):
    data = payload(CHUNK * 3 + 12_345)
    total = len(data)
    uri = await open_session(harness, total)
    harness.fake.clear_requests()

    progress = []
    for start in range(0, total, CHUNK):
        piece = data[start : start + CHUNK]
        progress.append(await harness.client.upload_chunk(uri, piece, start=start, total=total))

    assert [p.done for p in progress] == [False, False, False, True]
    assert [p.next_offset for p in progress] == [CHUNK, CHUNK * 2, CHUNK * 3, total]
    assert progress[-1].video["id"] == "fakeVideo001"
    assert progress[-1].video["status"]["privacyStatus"] == "private"
    ranges = [r.headers["content-range"] for r in harness.fake.requests]
    assert ranges == [
        f"bytes 0-{CHUNK - 1}/{total}",
        f"bytes {CHUNK}-{CHUNK * 2 - 1}/{total}",
        f"bytes {CHUNK * 2}-{CHUNK * 3 - 1}/{total}",
        f"bytes {CHUNK * 3}-{total - 1}/{total}",
    ]
    assert [r.headers["content-length"] for r in harness.fake.requests] == [str(CHUNK)] * 3 + ["12345"]
    assert [len(r.body) for r in harness.fake.requests] == [CHUNK] * 3 + [12_345]
    assert harness.fake.uploaded() == data


async def test_a_file_smaller_than_one_chunk_goes_in_a_single_request(harness):
    data = payload(1000)
    uri = await open_session(harness, len(data))

    progress = await harness.client.upload_chunk(uri, data, start=0, total=len(data))

    assert progress.done and progress.next_offset == 1000 and progress.video["id"] == "fakeVideo001"
    assert harness.fake.requests[-1].headers["content-range"] == "bytes 0-999/1000"


async def test_a_201_answer_also_means_done(harness):
    harness.fake.final_status = 201
    data = payload(500)
    uri = await open_session(harness, 500)

    progress = await harness.client.upload_chunk(uri, data, start=0, total=500)

    assert progress.done and progress.video["id"] == "fakeVideo001"


async def test_progress_is_immutable_and_a_success_without_a_body_has_no_video():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"not json")

    client = YoutubeClient(StaticProvider(), http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    progress = await client.query_upload(f"https://www.googleapis.com{UPLOAD_PATH}?upload_id=x", total=50)

    assert progress == UploadProgress(True, 50, None)
    with pytest.raises(FrozenInstanceError):
        progress.done = False  # type: ignore[misc]


async def test_next_offset_comes_from_googles_range_header_not_from_what_was_sent():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(308, headers={"Range": f"bytes=0-{CHUNK - 1}"})  # kept only the first chunk

    client = YoutubeClient(StaticProvider(), http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    uri = f"https://www.googleapis.com{UPLOAD_PATH}?upload_id=x"

    progress = await client.upload_chunk(uri, payload(CHUNK * 2), start=0, total=CHUNK * 4)

    assert progress == UploadProgress(False, CHUNK, None)


@pytest.mark.parametrize("range_header", ["bytes=0-", "bytes=5-9", "items=0-9", "bytes=0--1", "bytes=0-99999999", "x"])
async def test_a_malformed_or_impossible_range_is_a_transient_protocol_error(range_header):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(308, headers={"Range": range_header})

    client = YoutubeClient(StaticProvider(), http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))

    with pytest.raises(YoutubeTransientError) as caught:
        await client.upload_chunk(f"https://www.googleapis.com{UPLOAD_PATH}?upload_id=x", payload(10), start=0, total=10)

    assert caught.value.reason == "invalid_response"


@pytest.mark.parametrize(
    "data,start,total",
    [
        (b"", 0, 10),
        (b"abc", -1, 10),
        (b"abc", 0, 0),
        (b"abc", 0, -5),
        (b"abc", 8, 10),  # runs past the end
        (b"x" * 1000, 0, 5000),  # not the last chunk and not a multiple of 256 KiB
        (b"abc", True, 10),
        (b"abc", 0, 3.0),
        ("abc", 0, 3),
        (None, 0, 3),
    ],
)
async def test_an_invalid_chunk_is_refused_before_any_request(harness, data, start, total):
    uri = f"https://www.googleapis.com{UPLOAD_PATH}?upload_id=x"
    with pytest.raises(ValueError):
        await harness.client.upload_chunk(uri, data, start=start, total=total)
    assert harness.fake.requests == [] and harness.provider.calls == 0


@pytest.mark.parametrize("total", [0, -1, True, 2.5])
async def test_query_upload_needs_a_positive_integer_total(harness, total):
    with pytest.raises(ValueError):
        await harness.client.query_upload(f"https://www.googleapis.com{UPLOAD_PATH}?upload_id=x", total=total)
    assert harness.fake.requests == []


# --------------------------------------------------------------------------- resuming


async def test_query_upload_sends_the_status_request_and_reports_where_to_resume(harness):
    data = payload(CHUNK * 3)
    uri = await open_session(harness, len(data))
    fresh = await harness.client.query_upload(uri, total=len(data))
    await harness.client.upload_chunk(uri, data[: CHUNK * 2], start=0, total=len(data))
    harness.fake.clear_requests()

    partial = await harness.client.query_upload(uri, total=len(data))

    assert fresh == UploadProgress(False, 0, None)
    assert partial == UploadProgress(False, CHUNK * 2, None)
    [request] = harness.fake.requests
    assert request.method == "PUT" and request.body == b""
    assert request.headers["content-range"] == f"bytes */{len(data)}"
    assert request.headers["content-length"] == "0"
    assert request.authorization == f"Bearer {TOKEN}"


async def test_a_failed_chunk_is_never_retried_and_the_upload_resumes_through_the_query(harness):
    data = payload(CHUNK * 3)
    total = len(data)
    uri = await open_session(harness, total)
    await harness.client.upload_chunk(uri, data[:CHUNK], start=0, total=total)
    harness.fake.fail_network(1, target="chunk")
    harness.fake.clear_requests()

    with pytest.raises(YoutubeTransientError) as caught:
        await harness.client.upload_chunk(uri, data[CHUNK : CHUNK * 2], start=CHUNK, total=total)

    assert caught.value.reason == "network"
    assert [r.kind for r in harness.fake.requests] == ["chunk"]  # exactly one try
    assert harness.sleeps == []

    resumed = await harness.client.query_upload(uri, total=total)
    assert resumed == UploadProgress(False, CHUNK, None)  # Google only has the first chunk
    middle = await harness.client.upload_chunk(uri, data[resumed.next_offset : CHUNK * 2], start=resumed.next_offset, total=total)
    last = await harness.client.upload_chunk(uri, data[middle.next_offset :], start=middle.next_offset, total=total)
    assert last.done and last.video["id"] == "fakeVideo001"
    assert harness.fake.uploaded() == data


@pytest.mark.parametrize("status", [500, 502, 503, 504, 408, 429])
async def test_a_server_error_on_a_chunk_is_surfaced_after_one_try(harness, status):
    data = payload(CHUNK * 2)
    uri = await open_session(harness, len(data))
    harness.fake.fail_next(status, times=None, target="chunk")
    harness.fake.clear_requests()

    with pytest.raises(YoutubeTransientError):
        await harness.client.upload_chunk(uri, data[:CHUNK], start=0, total=len(data))

    assert len(harness.fake.requests) == 1 and harness.sleeps == []


async def test_the_bytes_of_a_lost_final_answer_are_found_by_the_query(harness):
    """The connection drops after the last byte reached Google: the caller cannot tell from the
    exception whether the video exists, and ``query_upload`` is what answers it."""
    data = payload(CHUNK + 500)
    total = len(data)
    uri = await open_session(harness, total)
    await harness.client.upload_chunk(uri, data[:CHUNK], start=0, total=total)
    harness.fake.lose_response_after_last_chunk()

    with pytest.raises(YoutubeTransientError) as caught:
        await harness.client.upload_chunk(uri, data[CHUNK:], start=CHUNK, total=total)

    assert caught.value.reason == "network"
    progress = await harness.client.query_upload(uri, total=total)
    assert progress.done and progress.video["id"] == "fakeVideo001" and progress.next_offset == total
    assert harness.fake.uploaded() == data


async def test_a_late_final_chunk_after_a_finished_upload_just_returns_the_video(harness):
    data = payload(300)
    uri = await open_session(harness, 300)
    await harness.client.upload_chunk(uri, data, start=0, total=300)

    again = await harness.client.upload_chunk(uri, data, start=0, total=300)

    assert again.done and again.video["id"] == "fakeVideo001" and len(harness.fake.only_session().received) == 300


@pytest.mark.parametrize("status", [404, 410])
async def test_an_unknown_session_means_start_over(harness, status):
    data = payload(CHUNK)
    uri = await open_session(harness, CHUNK * 2)
    harness.fake.expire_sessions()
    if status == 410:
        harness.fake.fail_next(410, reason="gone", target="session", times=None)

    with pytest.raises(YoutubeSessionExpired) as chunk:
        await harness.client.upload_chunk(uri, data, start=0, total=CHUNK * 2)
    with pytest.raises(YoutubeSessionExpired) as query:
        await harness.client.query_upload(uri, total=CHUNK * 2)

    assert chunk.value.status == query.value.status == status
    assert not isinstance(chunk.value, (YoutubeRejectedError, YoutubeTransientError))
    assert harness.sleeps == []  # not retried


async def test_a_404_on_the_start_request_is_a_refusal_not_an_expired_session(harness):
    harness.fake.fail_next(404, reason="notFound", target="start")

    with pytest.raises(YoutubeRejectedError) as caught:
        await harness.client.start_upload(METADATA, size=10)

    assert not isinstance(caught.value, YoutubeSessionExpired) and caught.value.reason == "not_found"


# --------------------------------------------------------------------------- retries (start and query only)


async def test_start_upload_retries_transient_failures_with_backoff(harness):
    harness.fake.fail_server(2, target="start")

    uri = await open_session(harness, 100)

    assert uri and harness.sleeps == [0.5, 1.0]
    assert [r.kind for r in harness.fake.requests] == ["start"] * 3


async def test_start_upload_gives_up_after_three_retries(harness):
    harness.fake.fail_server(None, target="start")

    with pytest.raises(YoutubeTransientError) as caught:
        await open_session(harness, 100)

    assert caught.value.status == 503 and harness.sleeps == [0.5, 1.0, 2.0]
    assert len(harness.fake.requests) == 4


async def test_query_upload_retries_transient_failures_too(harness):
    uri = await open_session(harness, 100)
    harness.fake.fail_network(2, target="query")

    progress = await harness.client.query_upload(uri, total=100)

    assert progress == UploadProgress(False, 0, None) and harness.sleeps == [0.5, 1.0]


async def test_a_retry_after_longer_than_the_cap_is_surfaced_instead_of_waited_for(harness):
    harness.fake.fail_next(429, reason="rateLimitExceeded", target="start", retry_after=3600)

    with pytest.raises(YoutubeTransientError) as caught:
        await open_session(harness, 100)

    assert caught.value.retry_after == 3600 and harness.sleeps == [] and len(harness.fake.requests) == 1


async def test_a_short_retry_after_is_honoured(harness):
    harness.fake.fail_next(503, target="start", retry_after=7)

    await open_session(harness, 100)

    assert harness.sleeps == [7.0]


async def test_the_backoff_is_capped(harness):
    client, sleeps, _ = build_client(harness.fake, max_retries=8, backoff_cap=3.0)
    harness.fake.fail_server(6, target="start")

    await client.start_upload(METADATA, size=10)

    assert sleeps == [0.5, 1.0, 2.0, 3.0, 3.0, 3.0]


# --------------------------------------------------------------------------- error classification

START = "start"
SESSION = "session"


@pytest.mark.parametrize("target", [START, SESSION])
@pytest.mark.parametrize(
    "status,reason,expected,code",
    [
        (403, "quotaExceeded", YoutubeQuotaError, "quota_exceeded"),
        (403, "dailyLimitExceeded", YoutubeQuotaError, "quota_exceeded"),
        (400, "uploadLimitExceeded", YoutubeQuotaError, "upload_limit"),
        (403, "uploadLimitExceeded", YoutubeQuotaError, "upload_limit"),
        (403, "forbidden", YoutubeRejectedError, "forbidden"),
        (403, "youtubeSignupRequired", YoutubeRejectedError, "youtube_signup_required"),
        (403, "accessNotConfigured", YoutubeRejectedError, "access_not_configured"),
        (400, "invalidTitle", YoutubeRejectedError, "invalid_title"),
        (400, "invalidDescription", YoutubeRejectedError, "invalid_description"),
        (400, "mediaBodyRequired", YoutubeRejectedError, "media_body_required"),
        (400, None, YoutubeRejectedError, "http_400"),
        (413, None, YoutubeRejectedError, "http_413"),
        (403, None, YoutubeRejectedError, "http_403"),
        (403, "insufficientPermissions", YoutubeAuthError, "insufficient_permissions"),
        (403, "rateLimitExceeded", YoutubeTransientError, "rate_limit_exceeded"),
        (403, "userRateLimitExceeded", YoutubeTransientError, "user_rate_limit_exceeded"),
        (429, "rateLimitExceeded", YoutubeTransientError, "rate_limit_exceeded"),
        (429, None, YoutubeTransientError, "http_429"),
        (408, None, YoutubeTransientError, "http_408"),
        (500, "backendError", YoutubeTransientError, "backend_error"),
        (502, None, YoutubeTransientError, "http_502"),
        (503, None, YoutubeTransientError, "http_503"),
        (504, None, YoutubeTransientError, "http_504"),
    ],
)
async def test_error_classification_table(harness, target, status, reason, expected, code):
    data = payload(CHUNK)
    uri = await open_session(harness, CHUNK * 2)
    harness.fake.fail_next(status, reason=reason, times=None, target=target)

    with pytest.raises(YoutubeError) as caught:
        if target == START:
            await harness.client.start_upload(METADATA, size=10)
        else:
            await harness.client.upload_chunk(uri, data, start=0, total=CHUNK * 2)

    assert type(caught.value) is expected
    assert caught.value.reason == code and caught.value.status == status
    for text in (str(caught.value), repr(caught.value)):
        assert "fake: injected failure" not in text  # the provider's own message is never exposed


async def test_quota_and_forbidden_are_told_apart_by_the_reason_not_by_the_status(harness):
    results = []
    for reason in ("quotaExceeded", "forbidden"):
        harness.fake.fail_next(403, reason=reason, target="start")
        with pytest.raises(YoutubeError) as caught:
            await open_session(harness, 10)
        results.append(type(caught.value))

    assert results == [YoutubeQuotaError, YoutubeRejectedError]


async def test_a_403_that_carries_a_reason_only_in_details_is_still_classified(harness):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"error": {"code": 403, "details": [{"reason": "RATE_LIMIT_EXCEEDED"}]}})

    client, sleeps, _ = build_client(harness.fake, http=httpx.AsyncClient(transport=httpx.MockTransport(handler)), max_retries=0)

    with pytest.raises(YoutubeTransientError) as caught:
        await client.start_upload(METADATA, size=10)

    assert caught.value.reason == "rate_limit_exceeded"


@pytest.mark.parametrize(
    "body",
    [
        b"<html>403 Forbidden</html>",
        b"",
        b"[1, 2]",
        b'{"error": "a string with spaces and <b>tags</b>"}',
        b'{"error": {"errors": [{"reason": "<script>alert(1)</script>"}]}}',
        b'{"error": {"errors": [{"reason": ' + b'"' + b"a" * 500 + b'"}]}}',
        b'{"error": {"errors": [{"reason": 7}]}}',
        b'{"error": {"errors": "nope"}}',
    ],
)
async def test_an_unreadable_or_hostile_error_body_falls_back_to_the_status_code(harness, body):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, content=body)

    client, _, _ = build_client(harness.fake, http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))

    with pytest.raises(YoutubeRejectedError) as caught:
        await client.start_upload(METADATA, size=10)

    assert caught.value.reason == "http_403"
    assert "script" not in str(caught.value) and "<" not in repr(caught.value)


async def test_the_error_body_is_read_only_up_to_64_kib():
    def big(padding: int):
        def handler(request: httpx.Request) -> httpx.Response:
            filler = "x" * padding
            document = '{"error": {"message": "%s", "errors": [{"reason": "quotaExceeded"}]}}' % filler
            return httpx.Response(403, content=document.encode())

        return handler

    within = YoutubeClient(StaticProvider(), http=httpx.AsyncClient(transport=httpx.MockTransport(big(60_000))))
    beyond = YoutubeClient(StaticProvider(), http=httpx.AsyncClient(transport=httpx.MockTransport(big(70_000))))

    with pytest.raises(YoutubeQuotaError):
        await within.start_upload(METADATA, size=10)
    with pytest.raises(YoutubeRejectedError) as caught:  # truncated at 64 KiB: the reason is never seen
        await beyond.start_upload(METADATA, size=10)
    assert caught.value.reason == "http_403"


async def test_redirects_are_never_followed(harness):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(302, headers={"Location": "https://evil.example.com/steal"})

    client, _, _ = build_client(harness.fake, http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    uri = f"https://www.googleapis.com{UPLOAD_PATH}?upload_id=x"

    with pytest.raises(YoutubeRejectedError) as start:
        await client.start_upload(METADATA, size=10)
    with pytest.raises(YoutubeRejectedError) as chunk:
        await client.upload_chunk(uri, b"abc", start=0, total=3)

    assert start.value.reason == chunk.value.reason == "unexpected_redirect"
    assert [r.url.host for r in seen] == ["www.googleapis.com", "www.googleapis.com"]


async def test_an_unexpected_success_status_is_a_transient_protocol_error(harness):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(204)

    client, _, _ = build_client(harness.fake, http=httpx.AsyncClient(transport=httpx.MockTransport(handler)), max_retries=0)

    with pytest.raises(YoutubeTransientError) as caught:
        await client.query_upload(f"https://www.googleapis.com{UPLOAD_PATH}?upload_id=x", total=10)

    assert caught.value.reason == "invalid_response"


def test_the_error_hierarchy():
    for kind in (YoutubeAuthError, YoutubeTransientError, YoutubeQuotaError, YoutubeRejectedError, YoutubeSessionExpired):
        assert issubclass(kind, YoutubeError)
    others = (YoutubeAuthError, YoutubeTransientError, YoutubeQuotaError, YoutubeRejectedError, YoutubeSessionExpired)
    for a in others:
        for b in others:
            assert a is b or not issubclass(a, b)
    error = YoutubeTransientError("network", status=503, retry_after=9.0)
    assert (error.reason, error.status, error.retry_after) == ("network", 503, 9.0)
    assert YoutubeError("x").status is None and YoutubeError("x").retry_after is None


# --------------------------------------------------------------------------- token refresh


async def test_a_401_refreshes_the_token_once_and_the_start_succeeds():
    fake = FakeYouTube()
    fake.accepted_token = "fresh"
    client, _, provider = build_client(fake, RotatingProvider("stale", "fresh"))

    await client.start_upload(METADATA, size=10)

    assert [r.authorization for r in fake.requests] == ["Bearer stale", "Bearer fresh"]
    assert provider.invalidations == 1


async def test_a_401_on_a_chunk_resends_the_same_bytes_with_the_fresh_token():
    fake = FakeYouTube()
    data = payload(CHUNK * 2)
    client, _, provider = build_client(fake, RotatingProvider("a", "b"))
    uri = await client.start_upload(METADATA, size=len(data))
    fake.accepted_token = "b"
    fake.clear_requests()

    progress = await client.upload_chunk(uri, data[:CHUNK], start=0, total=len(data))

    assert progress.next_offset == CHUNK and provider.invalidations == 1
    assert [r.authorization for r in fake.requests] == ["Bearer a", "Bearer b"]
    assert fake.requests[0].body == fake.requests[1].body == data[:CHUNK]
    assert fake.requests[0].headers["content-range"] == fake.requests[1].headers["content-range"]


async def test_a_second_401_is_an_auth_error_and_the_token_is_refreshed_only_once():
    fake = FakeYouTube()
    fake.fail_auth(None)
    client, _, provider = build_client(fake, RotatingProvider("a", "b", "c"))

    with pytest.raises(YoutubeAuthError) as caught:
        await client.start_upload(METADATA, size=10)

    assert caught.value.status == 401
    assert provider.invalidations == 1 and len(fake.requests) == 2


async def test_a_provider_without_invalidate_cannot_refresh():
    fake = FakeYouTube()
    fake.fail_auth(None)
    client, _, _ = build_client(fake, StaticProvider())

    with pytest.raises(YoutubeAuthError):
        await client.query_upload(f"https://www.googleapis.com{UPLOAD_PATH}?upload_id=x", total=10)

    assert len(fake.requests) == 1


async def test_a_403_for_missing_permissions_is_not_cured_by_a_refresh():
    fake = FakeYouTube()
    fake.fail_next(403, reason="insufficientPermissions", times=None)
    client, _, provider = build_client(fake, RotatingProvider("a", "b"))

    with pytest.raises(YoutubeAuthError) as caught:
        await client.start_upload(METADATA, size=10)

    assert caught.value.status == 403 and provider.invalidations == 0 and len(fake.requests) == 1


async def test_a_dead_refresh_token_surfaces_without_calling_youtube(harness):
    async def dead() -> str:
        raise YoutubeAuthError("invalid_grant")

    client, _, _ = build_client(harness.fake, dead)
    with pytest.raises(YoutubeAuthError) as caught:
        await client.start_upload(METADATA, size=10)

    assert caught.value.reason == "invalid_grant" and harness.fake.requests == []


async def test_an_empty_token_is_an_auth_error_before_any_request(harness):
    client, _, _ = build_client(harness.fake, StaticProvider(""))

    with pytest.raises(YoutubeAuthError) as caught:
        await client.start_upload(METADATA, size=10)

    assert caught.value.reason == "token_missing" and harness.fake.requests == []


async def test_token_endpoint_outages_are_retried_for_start_but_not_for_chunks(harness):
    state = {"failures": 2}

    async def flaky() -> str:
        if state["failures"] > 0:
            state["failures"] -= 1
            raise YoutubeTransientError("oauth_provider_unavailable", status=503)
        return TOKEN

    client, sleeps, _ = build_client(harness.fake, flaky)
    uri = await client.start_upload(METADATA, size=100)
    assert sleeps == [0.5, 1.0]

    state["failures"] = 1
    with pytest.raises(YoutubeTransientError):
        await client.upload_chunk(uri, b"x" * 100, start=0, total=100)
    assert sleeps == [0.5, 1.0]  # a chunk is not retried by the client


# --------------------------------------------------------------------------- logs and secrets


async def test_neither_the_token_nor_the_session_uri_reach_the_logs_or_the_errors(harness, caplog):
    data = payload(CHUNK * 2)
    secrets = [TOKEN, "upload_id", "upload-1-AAA", "uploadType", "/upload/youtube", "googleapis"]
    errors: list[BaseException] = []

    with caplog.at_level(logging.DEBUG):
        uri = await open_session(harness, len(data))
        secrets.append(uri)
        await harness.client.upload_chunk(uri, data[:CHUNK], start=0, total=len(data))
        await harness.client.query_upload(uri, total=len(data))
        for failure, call in (
            (lambda: harness.fake.fail_network(1, target="chunk"), "chunk"),
            (lambda: harness.fake.fail_server(1, target="chunk"), "chunk"),
            (lambda: harness.fake.fail_quota(1, target="start"), "start"),
            (lambda: harness.fake.fail_auth(1, target="query"), "query"),
        ):
            failure()
            with pytest.raises(YoutubeError) as caught:
                if call == "chunk":
                    await harness.client.upload_chunk(uri, data[CHUNK:], start=CHUNK, total=len(data))
                elif call == "start":
                    await harness.client.start_upload(METADATA, size=10)
                else:
                    await harness.client.query_upload(uri, total=len(data))
            errors.append(caught.value)
        with pytest.raises(YoutubeRejectedError) as hostile:
            await harness.client.query_upload("https://evil.example.com/steal?upload_id=zzz", total=10)
        errors.append(hostile.value)
        harness.fake.expire_sessions()
        with pytest.raises(YoutubeSessionExpired) as expired:
            await harness.client.query_upload(uri, total=len(data))
        errors.append(expired.value)

    assert any(r.name == "httpx" for r in caplog.records) is False  # every request line was filtered out
    for record in caplog.records:
        text = record.getMessage()
        assert not any(secret in text for secret in secrets), text
    for error in errors:
        for text in (str(error), repr(error), str(error.args)):
            assert not any(secret in text for secret in secrets), text
            assert "zzz" not in text and "evil.example.com" not in text


@pytest.mark.parametrize(
    "message",
    [
        'HTTP Request: PUT https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&upload_id=AB12 "HTTP/1.1 308 "',
        'HTTP Request: POST https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status "HTTP/1.1 200 OK"',
        'HTTP Request: PUT http://127.0.0.1:8765/upload/youtube/v3/videos?upload_id=AB12 "HTTP/1.1 308 "',
        'HTTP Request: PUT https://youtube.googleapis.com/x?upload_id=AB12 "HTTP/1.1 308 "',
    ],
)
def test_the_httpx_request_log_hides_upload_urls(message):
    record = logging.LogRecord("httpx", logging.INFO, __file__, 1, message, (), None)
    assert _HideYoutubeRequestLogs().filter(record) is False
    assert any(isinstance(f, _HideYoutubeRequestLogs) for f in logging.getLogger("httpx").filters)


def test_the_log_filter_leaves_unrelated_records_alone():
    record = logging.LogRecord("httpx", logging.INFO, __file__, 1, "HTTP Request: GET https://example.com/ ok", (), None)
    assert _HideYoutubeRequestLogs().filter(record) is True


# --------------------------------------------------------------------------- lifecycle


async def test_client_closes_only_the_http_client_it_created():
    owned = YoutubeClient(StaticProvider())
    assert not owned._http.is_closed
    await owned.aclose()
    assert owned._http.is_closed

    injected = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200)))
    async with YoutubeClient(StaticProvider(), http=injected):
        pass
    assert not injected.is_closed
    await injected.aclose()


async def test_the_default_http_client_has_timeouts_and_does_not_follow_redirects():
    client = YoutubeClient(StaticProvider())
    try:
        assert client._http.timeout.connect == 10.0 and client._http.timeout.read == 120.0
        assert client._http.follow_redirects is False
    finally:
        await client.aclose()


def test_chunk_constants_match_the_protocol():
    assert GRANULARITY == CHUNK_GRANULARITY == 262_144
    assert re.fullmatch(r"https://www\.googleapis\.com/upload/youtube/v3", DEFAULT_BASE_URL)
