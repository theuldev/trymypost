"""In-memory fake of the YouTube Data API v3 resumable upload for tests.

``FakeYouTube.handle(request) -> httpx.Response`` is a drop-in handler for
``httpx.MockTransport`` (see ``FakeDrive`` for the same idea)::

    fake = FakeYouTube()
    client = YoutubeClient(token_provider, http=fake.http_client(), sleep=no_sleep)
    uri = await client.start_upload({"snippet": {...}, "status": {...}}, size=len(data))
    progress = await client.upload_chunk(uri, data, start=0, total=len(data))

What it models (only what ``integrations/youtube.py`` uses; anything else answers 400/404/405 so
drift fails loudly):

* ``POST /upload/youtube/v3/videos?uploadType=resumable&part=...`` with the metadata as JSON and
  the ``X-Upload-Content-*`` headers: ``200`` and the session URI in ``Location``. The ``part``
  value must name exactly the keys of the body. The URI is on ``session_host`` (a Google host by
  default); ``session_location`` replaces the whole header so a test can serve a hostile one.
* ``PUT <session URI>``: a chunk (``Content-Range: bytes first-last/total``; contiguous, a
  multiple of 256 KiB unless it is the last) answers ``308`` with ``Range: bytes=0-N`` (no
  ``Range`` while nothing was received) or, once the last byte arrived, ``final_status`` (``200``,
  or ``201``) with the ``videos`` resource (``video_id``; the ``privacyStatus`` is the requested
  one unless ``reported_privacy`` forces another, like an account that makes uploads private).
  The status query (``Content-Length: 0`` and ``Content-Range: bytes */total``) answers ``308``
  or, for a finished upload, the resource again. An unknown, expired (``expire_sessions``) or
  mismatching session answers ``404``.
* failure injection (``fail_next`` and the helpers below): 401, 403 ``quotaExceeded`` /
  ``forbidden``, 400 ``invalidTitle`` / ``uploadLimitExceeded``, 5xx, network errors, and a
  connection dropped AFTER the last chunk was stored (``lose_response_after_last_chunk``), each
  aimed at the ``start``, ``chunk`` or ``query`` request, optionally after some good ones
  (``skip``).
* a request log (``requests``) and a single accepted token (``accepted_token``).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx


UPLOAD_PATH = "/upload/youtube/v3/videos"
GRANULARITY = 256 * 1024

_CONTENT_RANGE = re.compile(r"^bytes (\d+)-(\d+)/(\d+)$")
_QUERY_RANGE = re.compile(r"^bytes \*/(\d+)$")


@dataclass(frozen=True)
class RecordedRequest:
    method: str
    host: str
    path: str
    params: dict[str, str]
    raw_query: str
    authorization: str | None
    headers: dict[str, str]
    body: bytes = b""

    @property
    def kind(self) -> str:
        if self.method == "POST":
            return "start"
        if self.headers.get("content-range", "").startswith("bytes */"):
            return "query"
        return "chunk"

    @property
    def url(self) -> str:
        return f"https://{self.host}{self.path}?{self.raw_query}"


@dataclass
class FakeSession:
    upload_id: str
    metadata: dict[str, Any]
    parts: str
    size: int
    mime_type: str
    notify_subscribers: bool
    received: bytearray = field(default_factory=bytearray)
    video_id: str | None = None
    chunk_requests: int = 0

    @property
    def complete(self) -> bool:
        return len(self.received) == self.size


@dataclass
class _Failure:
    status: int
    reason: str | None
    remaining: int | None
    retry_after: str | None
    target: str  # "start" | "chunk" | "query" | "session" (chunk or query) | "any"
    skip: int = 0
    network_error: bool = False

    def applies(self, kind: str) -> bool:
        return self.target == "any" or self.target == kind or (
            self.target == "session" and kind in ("chunk", "query")
        )


class FakeYouTube:
    def __init__(
        self,
        *,
        video_id: str = "fakeVideo001",
        session_host: str = "www.googleapis.com",
        final_status: int = 200,
    ) -> None:
        self.video_id = video_id
        self.session_host = session_host
        self.final_status = final_status
        self.session_location: str | None = None  # replaces the whole ``Location`` header
        self.omit_location = False
        self.reported_privacy: str | None = None
        self.accepted_token: str | None = None  # None: any non-empty bearer token
        self.requests: list[RecordedRequest] = []
        self.sessions: dict[str, FakeSession] = {}
        self._failures: list[_Failure] = []
        self._lose_final_response = 0
        self._counter = 0

    # ------------------------------------------------------------------ failure injection

    def fail_next(
        self,
        status: int,
        *,
        reason: str | None = None,
        times: int | None = 1,
        target: str = "any",
        skip: int = 0,
        retry_after: float | str | None = None,
    ) -> None:
        if times is not None and times <= 0:
            return
        self._failures.append(
            _Failure(status, reason, times, None if retry_after is None else str(retry_after), target, skip)
        )

    def fail_auth(self, times: int | None = 1, *, target: str = "any", skip: int = 0) -> None:
        self.fail_next(401, reason="authError", times=times, target=target, skip=skip)

    def fail_quota(self, times: int | None = 1, *, target: str = "start", reason: str = "quotaExceeded") -> None:
        self.fail_next(403, reason=reason, times=times, target=target)

    def fail_forbidden(self, times: int | None = 1, *, target: str = "start", reason: str = "forbidden") -> None:
        self.fail_next(403, reason=reason, times=times, target=target)

    def fail_invalid_title(self, times: int | None = 1, *, target: str = "start") -> None:
        self.fail_next(400, reason="invalidTitle", times=times, target=target)

    def fail_upload_limit(self, times: int | None = 1, *, target: str = "start") -> None:
        self.fail_next(400, reason="uploadLimitExceeded", times=times, target=target)

    def fail_server(
        self, times: int | None = 1, *, status: int = 503, target: str = "any", skip: int = 0,
        retry_after: float | str | None = None,
    ) -> None:
        self.fail_next(status, reason="backendError", times=times, target=target, skip=skip, retry_after=retry_after)

    def fail_network(self, times: int | None = 1, *, target: str = "any", skip: int = 0) -> None:
        """Raise ``httpx.ConnectError`` instead of answering (the request never arrived)."""
        if times is not None and times <= 0:
            return
        self._failures.append(_Failure(0, None, times, None, target, skip, network_error=True))

    def lose_response_after_last_chunk(self, times: int = 1) -> None:
        """Store the last chunk (the video exists) but drop the connection before answering."""
        self._lose_final_response += times

    def expire_sessions(self) -> None:
        """Google forgot every session: the next PUT answers 404."""
        self.sessions.clear()

    def clear_failures(self) -> None:
        self._failures.clear()
        self._lose_final_response = 0
        self.accepted_token = None

    # ------------------------------------------------------------------ introspection

    def clear_requests(self) -> None:
        self.requests.clear()

    def of_kind(self, kind: str) -> list[RecordedRequest]:
        return [request for request in self.requests if request.kind == kind]

    def only_session(self) -> FakeSession:
        assert len(self.sessions) == 1, f"expected one session, found {len(self.sessions)}"
        return next(iter(self.sessions.values()))

    def uploaded(self) -> bytes:
        return bytes(self.only_session().received)

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def http_client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=self.transport())

    # ------------------------------------------------------------------ the handler

    def handle(self, request: httpx.Request) -> httpx.Response:
        params = {key: value for key, value in request.url.params.multi_items()}
        recorded = RecordedRequest(
            method=request.method,
            host=request.url.host,
            path=request.url.path,
            params=params,
            raw_query=request.url.query.decode("ascii"),
            authorization=request.headers.get("authorization"),
            headers={key.lower(): value for key, value in request.headers.items()},
            body=request.content,
        )
        self.requests.append(recorded)
        if request.url.path != UPLOAD_PATH:
            return self._error(404, "notFound", "fake: unknown route")
        if request.method not in ("POST", "PUT"):
            return self._error(405, "methodNotAllowed", "fake: only POST and PUT are implemented")

        kind = recorded.kind
        injected = self._next_failure(kind, request)
        if injected is not None:
            return injected
        if not self._authorized(request):
            return self._error(401, "authError", "Invalid Credentials")
        if request.method == "POST":
            return self._start(request, params)
        session = self.sessions.get(params.get("upload_id", ""))
        if session is None:
            return self._error(404, "notFound", "fake: unknown or expired session")
        if kind == "query":
            return self._query(session, request)
        return self._chunk(session, request)

    # ------------------------------------------------------------------ route implementations

    def _start(self, request: httpx.Request, params: dict[str, str]) -> httpx.Response:
        if params.get("uploadType") != "resumable" or "upload_id" in params:
            return self._error(400, "invalid", "fake: only uploadType=resumable is implemented")
        try:
            metadata = json.loads(request.content)
            size = int(request.headers["x-upload-content-length"])
            mime_type = request.headers["x-upload-content-type"]
        except (ValueError, KeyError):
            return self._error(400, "invalid", "fake: missing metadata or X-Upload-Content-* headers")
        parts = params.get("part", "")
        if not isinstance(metadata, dict) or set(parts.split(",")) != set(metadata):
            return self._error(400, "invalid", "fake: part must name exactly the keys of the body")
        if size <= 0:
            return self._error(400, "invalid", "fake: empty upload")
        if request.headers.get("content-type", "").split(";")[0] != "application/json":
            return self._error(400, "invalid", "fake: metadata must be JSON")
        self._counter += 1
        upload_id = f"upload-{self._counter}-AAA"
        self.sessions[upload_id] = FakeSession(
            upload_id=upload_id,
            metadata=metadata,
            parts=parts,
            size=size,
            mime_type=mime_type,
            notify_subscribers=params.get("notifySubscribers", "true") != "false",
        )
        headers: dict[str, str] = {}
        if not self.omit_location:
            headers["Location"] = self.session_location or (
                f"https://{self.session_host}{UPLOAD_PATH}?uploadType=resumable&upload_id={upload_id}"
            )
        return httpx.Response(200, headers=headers)

    def _query(self, session: FakeSession, request: httpx.Request) -> httpx.Response:
        match = _QUERY_RANGE.match(request.headers.get("content-range", ""))
        if not match or int(match.group(1)) != session.size or request.content:
            return self._error(400, "invalid", "fake: malformed status query")
        return self._state(session)

    def _chunk(self, session: FakeSession, request: httpx.Request) -> httpx.Response:
        match = _CONTENT_RANGE.match(request.headers.get("content-range", ""))
        if not match:
            return self._error(400, "invalid", "fake: malformed Content-Range")
        first, last, total = (int(group) for group in match.groups())
        data = request.content
        if total != session.size or last < first or len(data) != last - first + 1:
            return self._error(400, "invalid", "fake: Content-Range does not match the body or the session")
        if session.complete:
            return self._state(session)  # a late retransmission of a finished upload
        if first != len(session.received):
            return self._error(400, "badContentRange", "fake: chunk is not contiguous")
        if last + 1 < total and len(data) % GRANULARITY:
            return self._error(400, "invalid", "fake: chunk is not a multiple of 256 KiB")
        session.received.extend(data)
        session.chunk_requests += 1
        if session.complete:
            session.video_id = self.video_id
            if self._lose_final_response > 0:
                self._lose_final_response -= 1
                raise httpx.ReadError("fake: connection dropped after the last chunk", request=request)
        return self._state(session)

    def _state(self, session: FakeSession) -> httpx.Response:
        if session.complete:
            return httpx.Response(
                self.final_status,
                json=self._resource(session),
                headers={"Content-Type": "application/json; charset=UTF-8"},
            )
        headers = {"Range": f"bytes=0-{len(session.received) - 1}"} if session.received else {}
        return httpx.Response(308, headers=headers)

    def _resource(self, session: FakeSession) -> dict[str, Any]:
        snippet = session.metadata.get("snippet") or {}
        status = dict(session.metadata.get("status") or {})
        status["privacyStatus"] = self.reported_privacy or status.get("privacyStatus") or "public"
        status["uploadStatus"] = "uploaded"
        return {
            "kind": "youtube#video",
            "id": session.video_id,
            "snippet": {key: snippet[key] for key in ("title", "description", "categoryId") if key in snippet},
            "status": status,
        }

    # ------------------------------------------------------------------ helpers

    def _authorized(self, request: httpx.Request) -> bool:
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        if scheme != "Bearer" or not token:
            return False
        return self.accepted_token is None or token == self.accepted_token

    def _next_failure(self, kind: str, request: httpx.Request) -> httpx.Response | None:
        for failure in self._failures:
            if not failure.applies(kind):
                continue
            if failure.skip > 0:
                failure.skip -= 1
                continue
            if failure.remaining is not None:
                failure.remaining -= 1
                if failure.remaining <= 0:
                    self._failures.remove(failure)
            if failure.network_error:
                raise httpx.ConnectError("fake: network down", request=request)
            response = self._error(failure.status, failure.reason, "fake: injected failure")
            if failure.retry_after is not None:
                response.headers["Retry-After"] = failure.retry_after
            return response
        return None

    @staticmethod
    def _error(status: int, reason: str | None, message: str) -> httpx.Response:
        error: dict[str, Any] = {"code": status, "message": message}
        if reason:
            error["errors"] = [{"domain": "youtube.video", "reason": reason, "message": message}]
        return httpx.Response(status, json={"error": error})


def session_id_of(uri: str) -> str:
    """The ``upload_id`` of a session URI (what the fake keys its sessions by)."""
    return parse_qs(urlsplit(uri).query)["upload_id"][0]

