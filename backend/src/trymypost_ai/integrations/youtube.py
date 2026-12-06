"""Minimal YouTube Data API v3 uploader for the post organizer (resumable ``videos.insert``).

Design constraints (see docs/features/post-organizer-roadmap.md):

* The client lives only in the sidecar. All HTTP goes through one injectable
  ``httpx.AsyncClient`` so tests can swap in ``FakeYouTube``.
* It is NOT a ``DriveClient``: that class refuses ``uploadType`` on purpose and its tests pin its
  route list. This one can emit exactly TWO kinds of request, and nothing else:

  1. ``POST {base}/videos?uploadType=resumable&part=<snippet,status>[&notifySubscribers=false]``
     with the video metadata as JSON, which answers ``200`` and the session URI in ``Location``;
  2. ``PUT <session URI>``: one chunk of the file (``Content-Range: bytes first-last/total``) or
     the status query of an interrupted upload (``Content-Length: 0`` and
     ``Content-Range: bytes */total``).

  ``_ROUTES`` is the complete allow-list and the public methods are pinned by tests. Nothing the
  caller passes can change the method, the host, the path or the query; the only URL taken from
  outside is the session URI, and it is validated first.
* The session URI is a capability URL (whoever holds it can append bytes to the upload), so it
  is treated like a secret: it must be ``https`` on a Google host (default port, no credentials)
  BEFORE the first byte or the bearer token is sent to it, on the first PUT and on every later
  one; it is never logged (``_HideYoutubeRequestLogs`` hides httpx's request lines) and never put
  in an exception message. Redirects are never followed.
* Errors are reduced to a short ``reason`` code. The API's error body (read, bounded, to tell a
  quota error from a refusal) is never exposed.
* A transient failure of a chunk is NOT retried here: re-sending bytes blindly could corrupt the
  upload, so the caller gets a ``YoutubeTransientError`` and resumes through ``query_upload``,
  which asks Google how many bytes it really has. ``start_upload`` and ``query_upload`` are
  idempotent and are retried with bounded exponential backoff (like ``DriveClient``). A 401 is
  answered once with a forced token refresh.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import random
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

import httpx


DEFAULT_BASE_URL = "https://www.googleapis.com/upload/youtube/v3"
BASE_URL_ENV = "TRYMYPOST_YOUTUBE_API_BASE"

# Google wants every chunk but the last to be a multiple of 256 KiB.
CHUNK_GRANULARITY = 256 * 1024
CHUNK_SIZE = 8 * 1024 * 1024
# The API accepts files up to 256 GB; the largest size this client will announce.
MAX_UPLOAD_BYTES = 256 * 1024**3

TokenProvider = Callable[[], Awaitable[str]]


class _HideYoutubeRequestLogs(logging.Filter):
    """httpx logs every request URL at INFO. The upload session URI is a capability URL (its
    ``upload_id`` lets anyone append bytes to the upload), so those records never reach a log."""

    _MARKERS = ("/upload/youtube", "upload_id=", "uploadType=resumable")

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:
            return True
        return not any(marker in message for marker in self._MARKERS)


logging.getLogger("httpx").addFilter(_HideYoutubeRequestLogs())

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost"})
_REQUEST_TIMEOUT = httpx.Timeout(60.0, connect=10.0, read=120.0)
_ERROR_BODY_LIMIT = 65_536
_MAX_SESSION_URI_LENGTH = 2000  # the ``youtube_upload_jobs.session_uri`` column
# Where an upload session may live. Deliberately narrower than Drive's media hosts: the bearer
# token and the whole video go there.
_SESSION_HOST_SUFFIXES = (".googleapis.com", ".google.com")
_MIME_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9!#$&^_.+-]*/[A-Za-z0-9*][A-Za-z0-9!#$&^_.+*-]*")
_REASON_PATTERN = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{0,63}")
_RANGE_PATTERN = re.compile(r"bytes=0-(\d{1,18})")
# ``part`` is derived from the keys of the metadata, but only from these (in this order).
_ALLOWED_PARTS = ("snippet", "status")

# The complete set of requests this client can make. ``{session}`` is the validated session URI.
_START_ROUTE = ("POST", "/videos")
_PUT_ROUTE = ("PUT", "{session}")
_ROUTES = frozenset({_START_ROUTE, _PUT_ROUTE})

_QUOTA_REASONS = frozenset({"quota_exceeded", "daily_limit_exceeded"})
_UPLOAD_LIMIT_REASONS = frozenset({"upload_limit_exceeded"})
# 403s that mean "try again shortly", not "you may not do this".
_RATE_LIMIT_REASONS = frozenset({
    "rate_limit_exceeded", "user_rate_limit_exceeded", "backend_error", "concurrent_limit_exceeded",
})
# The grant does not cover the upload (the person unticked it, or it was narrowed): reconnect.
_INSUFFICIENT_SCOPE_REASONS = frozenset({"insufficient_permissions", "access_token_scope_insufficient"})


# --------------------------------------------------------------------------- errors


class YoutubeError(Exception):
    """Base class. ``reason`` is a short machine code (never provider text); ``status`` the HTTP
    status when there was one."""

    def __init__(
        self, reason: str, *, status: int | None = None, retry_after: float | None = None
    ) -> None:
        super().__init__(reason if status is None else f"{reason} (HTTP {status})")
        self.reason = reason
        self.status = status
        self.retry_after = retry_after


class YoutubeConfigError(YoutubeError):
    """The client was configured unsafely (for example a non-loopback API base)."""


class YoutubeAuthError(YoutubeError):
    """401 (after one refresh), insufficient permissions, or the refresh token is dead
    (``invalid_grant``): the person must reconnect."""


class YoutubeTransientError(YoutubeError):
    """408/429/5xx, a network error or a timeout. ``retry_after`` (seconds) is set when Google
    asked the caller to wait."""


class YoutubeQuotaError(YoutubeError):
    """``reason`` is ``quota_exceeded`` or ``upload_limit``: nothing helps until the quota resets."""


class YoutubeRejectedError(YoutubeError):
    """Any other refusal (400/403/...). ``reason`` is the API's own code in snake case
    (``invalid_title``, ``forbidden``, ``youtube_signup_required``...), or ``http_<status>``."""


class YoutubeSessionExpired(YoutubeError):
    """404/410 on the session URI: Google forgot the session; start a new upload."""


# --------------------------------------------------------------------------- models


@dataclass(frozen=True)
class UploadProgress:
    """Where an upload stands. ``video`` is the parsed ``videos`` resource once ``done`` (it can
    be ``None`` if Google answered success without a readable body)."""

    done: bool
    next_offset: int
    video: dict[str, Any] | None = None


# --------------------------------------------------------------------------- helpers


def resolve_base_url(base_url: str | None = None) -> str:
    """Pick and validate the upload API base URL.

    Only the official URL or a plain-http loopback URL (``127.0.0.1`` or ``localhost``, for a
    local fake) is accepted, whether it comes from the argument or from
    ``TRYMYPOST_YOUTUBE_API_BASE``. Anything else would let a misconfiguration send the bearer
    token (and the video) to another host.
    """
    candidate = base_url if base_url is not None else os.environ.get(BASE_URL_ENV, "").strip()
    if not candidate:
        return DEFAULT_BASE_URL
    try:
        parsed = httpx.URL(candidate)
    except httpx.InvalidURL:
        raise YoutubeConfigError("invalid_base_url") from None
    normalized = candidate.rstrip("/")
    if parsed.userinfo or parsed.query or parsed.fragment:
        raise YoutubeConfigError("base_url_not_plain")
    if normalized == DEFAULT_BASE_URL:
        return DEFAULT_BASE_URL
    if parsed.scheme == "http" and parsed.raw_host.decode("ascii").lower() in _LOOPBACK_HOSTS:
        return normalized
    raise YoutubeConfigError("base_url_not_allowed")


def _parse_retry_after(value: str | None) -> float | None:
    if not value:
        return None
    try:
        seconds = float(value)
    except ValueError:
        try:
            moment = parsedate_to_datetime(value)
        except (TypeError, ValueError):
            return None
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        seconds = (moment - datetime.now(timezone.utc)).total_seconds()
    return max(seconds, 0.0) if math.isfinite(seconds) else None


def _snake(value: str) -> str:
    """``invalidTitle`` -> ``invalid_title``; ``RATE_LIMIT_EXCEEDED`` -> ``rate_limit_exceeded``."""
    if value.isupper():
        return value.lower()
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", value).lower()


def _json_object(body: bytes) -> dict[str, Any] | None:
    if not body:
        return None
    try:
        parsed = json.loads(body)
    except ValueError:
        return None
    return parsed if isinstance(parsed, dict) else None


def _api_reason(body: bytes) -> str | None:
    """The API's own error code (``errors[0].reason``), snake-cased, or ``None``.

    Only a value shaped like a code survives: whatever else the body says (messages, details)
    is never kept, so provider text cannot reach an exception, a log or the database.
    """
    document = _json_object(body)
    error = document.get("error") if document else None
    candidates: list[Any] = []
    if isinstance(error, dict):
        for key in ("errors", "details"):
            items = error.get(key)
            if isinstance(items, list):
                candidates.extend(item.get("reason") for item in items if isinstance(item, dict))
        candidates.append(error.get("status"))
    elif isinstance(error, str):
        candidates.append(error)
    for candidate in candidates:
        if isinstance(candidate, str) and _REASON_PATTERN.fullmatch(candidate):
            return _snake(candidate)
    return None


def _classify_failure(
    status: int, headers: httpx.Headers, reason: str | None, *, on_session: bool
) -> YoutubeError:
    """Map a failed response to a typed error. ``reason`` is already snake-cased."""
    code = reason or f"http_{status}"
    retry_after = _parse_retry_after(headers.get("Retry-After"))
    if status == 401:
        return YoutubeAuthError(code, status=status)
    if on_session and status in (404, 410):
        return YoutubeSessionExpired(code, status=status)
    if reason in _QUOTA_REASONS and status in (400, 403, 429):
        return YoutubeQuotaError("quota_exceeded", status=status)
    if reason in _UPLOAD_LIMIT_REASONS and status in (400, 403):
        return YoutubeQuotaError("upload_limit", status=status)
    if status in (408, 429) or status >= 500 or (status == 403 and reason in _RATE_LIMIT_REASONS):
        return YoutubeTransientError(code, status=status, retry_after=retry_after)
    if status == 403 and reason in _INSUFFICIENT_SCOPE_REASONS:
        return YoutubeAuthError(code, status=status)
    return YoutubeRejectedError(code, status=status)


async def _read_limited(response: httpx.Response) -> bytes:
    """The body, but never more than 64 KiB of it (a JSON error or a video resource is small)."""
    chunks: list[bytes] = []
    size = 0
    async for piece in response.aiter_bytes():
        room = _ERROR_BODY_LIMIT - size
        if len(piece) >= room:
            chunks.append(piece[:room])
            break
        chunks.append(piece)
        size += len(piece)
    return b"".join(chunks)


# --------------------------------------------------------------------------- client


class YoutubeClient:
    """Async resumable uploader for ``videos.insert``.

    ``token_provider`` is an async callable returning a valid access token. If it also has an
    ``invalidate()`` method (see ``youtube_credentials``), a 401 is answered once with a forced
    refresh before ``YoutubeAuthError`` is raised.
    """

    def __init__(
        self,
        token_provider: TokenProvider,
        *,
        http: httpx.AsyncClient | None = None,
        base_url: str | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        max_retries: int = 3,
        backoff_base: float = 0.5,
        backoff_cap: float = 30.0,
        jitter: Callable[[], float] = random.random,
    ) -> None:
        self._token_provider = token_provider
        self._base_url = resolve_base_url(base_url)
        self._owns_http = http is None
        self._http = http or httpx.AsyncClient(timeout=_REQUEST_TIMEOUT)
        self._sleep = sleep
        self._max_retries = max(0, max_retries)
        self._backoff_base = backoff_base
        self._backoff_cap = backoff_cap
        self._jitter = jitter

    @property
    def base_url(self) -> str:
        return self._base_url

    async def aclose(self) -> None:
        if self._owns_http:
            await self._http.aclose()

    async def __aenter__(self) -> YoutubeClient:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.aclose()

    # ------------------------------------------------------------------ the two requests

    async def start_upload(
        self,
        metadata: dict[str, Any],
        *,
        size: int,
        mime_type: str = "video/*",
        notify_subscribers: bool = True,
    ) -> str:
        """Open a resumable session for a file of ``size`` bytes and return its session URI.

        ``metadata`` is the ``videos`` resource (``snippet`` and/or ``status``); the ``part``
        query value is derived from its keys. The returned URI is a secret: store it only in the
        job row, never log it.
        """
        parts = self._parts_of(metadata)
        if isinstance(size, bool) or not isinstance(size, int) or not 0 < size <= MAX_UPLOAD_BYTES:
            raise ValueError("size must be a positive number of bytes")
        if not isinstance(mime_type, str) or not _MIME_PATTERN.fullmatch(mime_type):
            raise ValueError("Invalid media type")
        try:
            body = json.dumps(metadata, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        except (TypeError, ValueError):
            raise ValueError("The video metadata must be JSON") from None
        url = f"{self._base_url}/videos?uploadType=resumable&part={','.join(parts)}"
        if notify_subscribers is False:
            url += "&notifySubscribers=false"

        async def attempt() -> str:
            headers = {
                **await self._auth_headers(),
                "Content-Type": "application/json; charset=UTF-8",
                "X-Upload-Content-Length": str(size),
                "X-Upload-Content-Type": mime_type,
            }
            status, response_headers, payload = await self._send(_START_ROUTE, url, headers, body)
            if status != 200:
                raise self._failure(status, response_headers, payload, on_session=False)
            location = response_headers.get("location")
            if not location:
                raise YoutubeRejectedError("invalid_response", status=status)
            return self._validate_session_uri(self._join(url, location))

        return await self._run(attempt, retry_transient=True)

    async def upload_chunk(
        self, session_uri: str, data: bytes, *, start: int, total: int
    ) -> UploadProgress:
        """Send ``data`` as bytes ``start`` .. ``start + len(data) - 1`` of ``total``.

        ``308`` means more is expected (``next_offset`` comes from Google's ``Range`` header, so
        it can differ from ``start + len(data)``); ``200``/``201`` means the video exists. A
        failure is raised as is and NEVER retried here: the caller asks ``query_upload`` what
        Google has before sending anything again.
        """
        if not isinstance(data, (bytes, bytearray, memoryview)) or len(data) == 0:
            raise ValueError("A chunk needs at least one byte")
        for name, value in (("start", start), ("total", total)):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")
        end = start + len(data)
        if total <= 0 or end > total:
            raise ValueError("The chunk does not fit inside the file")
        if end < total and len(data) % CHUNK_GRANULARITY:
            raise ValueError("Every chunk but the last must be a multiple of 256 KiB")
        content_range = f"bytes {start}-{end - 1}/{total}"
        payload = bytes(data)
        return await self._put(session_uri, content_range, payload, total, retry_transient=False)

    async def query_upload(self, session_uri: str, *, total: int) -> UploadProgress:
        """Ask Google how much of the upload it holds. ``done`` (with the video) when the
        upload had in fact finished; otherwise ``next_offset`` is where to resume."""
        if isinstance(total, bool) or not isinstance(total, int) or total <= 0:
            raise ValueError("total must be a positive integer")
        return await self._put(session_uri, f"bytes */{total}", b"", total, retry_transient=True)

    # ------------------------------------------------------------------ internals

    @staticmethod
    def _parts_of(metadata: dict[str, Any]) -> tuple[str, ...]:
        if not isinstance(metadata, dict) or not metadata:
            raise ValueError("The video metadata must be a non-empty object")
        unknown = set(metadata) - set(_ALLOWED_PARTS)
        if unknown:
            raise ValueError("Unsupported video metadata part")
        return tuple(part for part in _ALLOWED_PARTS if part in metadata)

    async def _put(
        self,
        session_uri: str,
        content_range: str,
        body: bytes,
        total: int,
        *,
        retry_transient: bool,
    ) -> UploadProgress:
        async def attempt() -> UploadProgress:
            # Validated on EVERY request and before the token is even asked for.
            url = self._validate_session_uri(session_uri)
            headers = {
                **await self._auth_headers(),
                "Content-Range": content_range,
                "Content-Length": str(len(body)),
            }
            status, response_headers, payload = await self._send(_PUT_ROUTE, url, headers, body)
            if status == 308:
                return UploadProgress(False, self._next_offset(response_headers, total))
            if status in (200, 201):
                return UploadProgress(True, total, _json_object(payload))
            raise self._failure(status, response_headers, payload, on_session=True)

        return await self._run(attempt, retry_transient=retry_transient)

    @staticmethod
    def _next_offset(headers: httpx.Headers, total: int) -> int:
        received = headers.get("range")
        if not received:
            return 0  # Google has no byte of this upload yet
        match = _RANGE_PATTERN.fullmatch(received.strip())
        offset = int(match.group(1)) + 1 if match else -1
        if not 0 <= offset <= total:
            raise YoutubeTransientError("invalid_response", status=308)
        return offset

    @staticmethod
    def _failure(
        status: int, headers: httpx.Headers, payload: bytes, *, on_session: bool
    ) -> YoutubeError:
        if 300 <= status < 400:
            return YoutubeRejectedError("unexpected_redirect", status=status)
        if 200 <= status < 300:  # a success status this protocol never uses: ask Google again
            return YoutubeTransientError("invalid_response", status=status)
        reason = _api_reason(payload) if status >= 400 else None
        return _classify_failure(status, headers, reason, on_session=on_session)

    async def _send(
        self, route: tuple[str, str], url: str, headers: dict[str, str], body: bytes
    ) -> tuple[int, httpx.Headers, bytes]:
        if route not in _ROUTES:
            raise YoutubeError("route_not_allowed")
        method = route[0]
        try:
            async with self._http.stream(
                method, url, headers=headers, content=body, follow_redirects=False
            ) as response:
                payload = await _read_limited(response)
                return response.status_code, response.headers, payload
        except httpx.TransportError:
            raise YoutubeTransientError("network") from None

    async def _auth_headers(self) -> dict[str, str]:
        token = await self._token_provider()
        if not isinstance(token, str) or not token:
            raise YoutubeAuthError("token_missing")
        return {"Authorization": f"Bearer {token}"}

    @staticmethod
    def _join(current: str, location: str) -> str:
        try:
            return str(httpx.URL(current).join(location))
        except httpx.InvalidURL:
            raise YoutubeRejectedError("session_uri_not_allowed") from None

    def _validate_session_uri(self, url: str) -> str:
        """Accept only ``https`` on a Google host (default port, no credentials, no fragment) or,
        when the API base is a loopback fake, that same plain-http origin. The bearer token and
        the video bytes only ever go to a URL that passed this check."""
        refused = YoutubeRejectedError("session_uri_not_allowed")
        if not isinstance(url, str) or not url or len(url) > _MAX_SESSION_URI_LENGTH:
            raise refused
        try:
            parsed = httpx.URL(url)
            host = parsed.raw_host.decode("ascii").lower()
        except (httpx.InvalidURL, UnicodeDecodeError, TypeError):
            raise refused from None
        allowed = False
        if not parsed.userinfo and not parsed.fragment:
            if parsed.scheme == "https" and parsed.port in (None, 443):
                allowed = host.endswith(_SESSION_HOST_SUFFIXES)
            elif parsed.scheme == "http" and self._is_loopback_origin(parsed):
                allowed = True
        if not allowed:
            raise refused
        return str(parsed)

    def _is_loopback_origin(self, url: httpx.URL) -> bool:
        base = httpx.URL(self._base_url)
        return (
            base.scheme == "http"
            and base.raw_host.decode("ascii").lower() in _LOOPBACK_HOSTS
            and (url.scheme, url.raw_host, url.port) == (base.scheme, base.raw_host, base.port)
        )

    async def _run(self, attempt: Callable[[], Awaitable[Any]], *, retry_transient: bool) -> Any:
        failures = 0
        refreshed = False
        while True:
            try:
                return await attempt()
            except YoutubeAuthError as exc:
                # Only an HTTP 401 can be cured by a fresh token; a provider failure
                # (invalid_grant) or a 403 has a different status and is final.
                invalidate = getattr(self._token_provider, "invalidate", None)
                if exc.status != 401 or refreshed or not callable(invalidate):
                    raise
                refreshed = True
                invalidate()
            except YoutubeTransientError as exc:
                if not retry_transient:
                    raise
                delay = self._backoff_delay(failures, exc.retry_after)
                if failures >= self._max_retries or delay is None:
                    raise
                failures += 1
                await self._sleep(delay)

    def _backoff_delay(self, failures: int, retry_after: float | None) -> float | None:
        """Seconds to wait before retry ``failures + 1``; ``None`` if Google asked for a wait
        longer than we are willing to block for."""
        if retry_after is not None and retry_after > self._backoff_cap:
            return None
        delay = self._backoff_base * (2 ** failures) * (1 + 0.25 * self._jitter())
        delay = min(self._backoff_cap, delay)
        return max(delay, retry_after) if retry_after is not None else delay
