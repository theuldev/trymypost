"""Minimal Google Drive v3 client for the post organizer.

Design constraints (see docs/features/post-organizer-roadmap.md):

* The client lives only in the sidecar. All HTTP goes through one injectable
  ``httpx.AsyncClient`` so tests and the e2e suite can swap in a fake Drive.
* The OAuth scope is the broad ``drive`` scope (needed to move pre-existing
  files), so the *client* is what limits the blast radius. It is structurally
  read-mostly: the writes are ``move_file`` (a ``PATCH`` of
  ``addParents``/``removeParents``) and ``find_or_create_folder`` (the dated
  folder a posted video is filed into: an empty folder, nothing else). There is
  deliberately no method to delete, trash, upload files, rename, copy or export
  content, and nothing can create anything but a folder. ``_ROUTES`` is the
  complete allowlist of ``(HTTP method, path template)`` pairs the client can
  emit, enforced in ``_call`` and asserted by tests.
* Exactly ONE read-only media route exists: ``GET /files/{id}?alt=media``,
  reachable only through ``stream_video_to_file``. The AI caption feature needs
  the bytes of a short video to hand them to the model, and Drive offers no
  other way to get them. It cannot be reached through ``_call``, which keeps
  refusing ``alt`` and ``uploadType``: like ``fetch_thumbnail`` it bypasses
  ``_call`` on purpose, with a fixed set of query parameters, ONE file id at a
  time, a mandatory size cap (declared size, ``Content-Length`` and bytes
  actually streamed), manual redirects re-validated against Google hosts, and an
  atomic write to a local file that is removed on any failure. New
  ``DriveError.reason`` values of that route: ``media_too_large`` (over the cap),
  ``media_forbidden`` (HTTP 403 that is not a rate or quota limit, for example
  ``cannotDownloadFile`` or ``downloadRestricted``: final, retrying cannot help),
  ``media_unexpected_type`` (the body is JSON/HTML/text, not a video),
  ``media_url_not_allowed`` and ``media_redirects`` (redirect guard). Rate and
  quota limits, 5xx and network errors keep their usual retryable
  ``DriveTransientError`` shape; 404 stays ``DriveNotFoundError`` and 401
  ``DriveAuthError``.
* Folders another account shared with the connected one are reached through plain
  ``GET /files`` (``sharedWithMe = true``) and ``GET /files/{id}``: no new route and no
  sharing/permission call exists. Shared Drives (Workspace) are out of scope.
* Transient failures (429, 5xx, Drive's 403 rate-limit reasons, network
  errors) are retried inside the client with bounded exponential backoff and
  jitter. A ``Retry-After`` longer than the backoff cap is surfaced on the
  raised ``DriveTransientError`` instead of blocking the caller.
"""

from __future__ import annotations

import asyncio
import logging
import math
import os
import random
import re
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx


DRIVE_SCOPE = "https://www.googleapis.com/auth/drive"
DEFAULT_BASE_URL = "https://www.googleapis.com/drive/v3"
BASE_URL_ENV = "TRYMYPOST_DRIVE_API_BASE"
FOLDER_MIME_TYPE = "application/vnd.google-apps.folder"

TokenProvider = Callable[[], Awaitable[str]]


class _HideDriveRequestLogs(logging.Filter):
    """httpx logs every request URL at INFO. Drive's carry file ids and page tokens and its
    thumbnail links are signed, so those records must never reach a log."""

    # ``usercontent.google.com`` is where a media download may be redirected to (signed URLs).
    _MARKERS = ("googleusercontent.com", "usercontent.google.com", "googleapis.com/drive", "/thumb/")

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:
            return True
        return not any(marker in message for marker in self._MARKERS)


logging.getLogger("httpx").addFilter(_HideDriveRequestLogs())

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost"})
_PAGE_SIZE = 200
_REQUEST_TIMEOUT = httpx.Timeout(20.0, connect=10.0)
_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,200}$")
# Folder names this client will create or look up: plain text, so the name can be put inside a Drive
# query without escaping and can never smuggle in query syntax.
_FOLDER_NAME = re.compile(r"^[0-9A-Za-z][0-9A-Za-z _-]{0,99}$")
_MAX_THUMBNAIL_REDIRECTS = 3
_RATE_LIMIT_REASONS = frozenset({"rateLimitExceeded", "userRateLimitExceeded", "backendError"})
_FORBIDDEN_PARAMS = frozenset({"alt", "uploadType"})

# The one media request (see the module docstring). The query is fixed: nothing the caller
# passes can change it, and ``_call`` still refuses ``alt``.
_MEDIA_ROUTE = ("GET", "/files/{id}")
_MEDIA_PARAMS = {"alt": "media", "supportsAllDrives": "true"}
_MAX_MEDIA_REDIRECTS = 3
# Besides ``_RATE_LIMIT_REASONS``: 403s that mean "try later", not "you may not download this".
_MEDIA_QUOTA_REASONS = frozenset({
    "dailyLimitExceeded", "quotaExceeded", "sharingRateLimitExceeded", "downloadQuotaExceeded",
})
_MEDIA_ERROR_BODY_LIMIT = 65_536
_GOOGLE_HOST_SUFFIXES = (".googleusercontent.com", ".google.com")
_MEDIA_HOST_SUFFIXES = (*_GOOGLE_HOST_SUFFIXES, ".googleapis.com")
# A real file never comes back as one of these; Drive answers a failure it could not express
# as a status code (a quota page, a login wall) with a document.
_NON_MEDIA_TYPES = frozenset({
    "application/json", "application/xml", "application/xhtml+xml", "application/javascript",
})

# The complete set of API requests this client can make. Anything else raises
# before touching the network. ``{id}`` is a validated Drive id.
_ROUTES = frozenset({
    ("GET", "/about"),
    ("GET", "/files"),
    ("GET", "/files/{id}"),
    ("PATCH", "/files/{id}"),
    ("POST", "/files"),  # only ever reached by find_or_create_folder (fixed folder MIME type)
    ("GET", "/changes/startPageToken"),
    ("GET", "/changes"),
})

_FILE_FIELDS = (
    "id,name,mimeType,parents,size,createdTime,modifiedTime,trashed,thumbnailLink,webViewLink,"
    "videoMediaMetadata(durationMillis,width,height),"
    "capabilities(canEdit,canAddChildren,canRemoveChildren)"
)


# --------------------------------------------------------------------------- errors


class DriveError(Exception):
    """Base class. ``status_code`` and ``reason`` come from Drive when known."""

    def __init__(
        self, message: str, *, status_code: int | None = None, reason: str | None = None
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.reason = reason


class DriveConfigError(DriveError):
    """The client was configured unsafely (for example a non-loopback API base)."""


class DriveAuthError(DriveError):
    """401, or the refresh token is dead (invalid_grant): the user must reconnect."""


class DriveNotFoundError(DriveError):
    """404: the file or folder does not exist or is not visible to the account."""


class DriveNotAFolderError(DriveError):
    """The id exists but is a file, not a folder (``get_folder``)."""

    def __init__(self, message: str = "The Drive item is not a folder") -> None:
        super().__init__(message, reason="not_a_folder")


class DriveChangesTokenExpired(DriveError):
    """The changes page token is no longer usable; a full re-import is needed.

    Google answers an expired token with 410, and an unknown or malformed one with 400
    ("Invalid Value"); both mean the same thing for the caller.
    """


class DriveTransientError(DriveError):
    """Retryable failure that outlived the in-client retries.

    ``retry_after`` (seconds) is set when Google asked the caller to wait.
    """

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        reason: str | None = None,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(message, status_code=status_code, reason=reason)
        self.retry_after = retry_after


# --------------------------------------------------------------------------- models


@dataclass(frozen=True)
class DriveFile:
    id: str
    name: str
    mime_type: str
    parents: tuple[str, ...] = ()
    size: int | None = None
    created_time: datetime | None = None
    modified_time: datetime | None = None
    trashed: bool = False
    thumbnail_link: str | None = None
    web_view_link: str | None = None
    video_duration_ms: int | None = None
    video_width: int | None = None
    video_height: int | None = None
    capabilities_can_edit: bool | None = None
    capabilities_can_add_children: bool | None = None
    capabilities_can_remove_children: bool | None = None

    @property
    def is_folder(self) -> bool:
        return self.mime_type == FOLDER_MIME_TYPE

    @property
    def can_move_children(self) -> bool | None:
        """Whether files can be moved into and out of this folder by the connected account.

        ``True`` only when Drive said both ``canAddChildren`` and ``canRemoveChildren`` are
        true; ``False`` as soon as either is explicitly false; ``None`` when Drive did not say
        (unknown is not "no").
        """
        flags = (self.capabilities_can_add_children, self.capabilities_can_remove_children)
        if False in flags:
            return False
        if all(flag is True for flag in flags):
            return True
        return None

    @property
    def is_video(self) -> bool:
        return self.mime_type.startswith("video/")


@dataclass(frozen=True)
class DriveChange:
    """One entry of the changes feed.

    ``removed`` is True when the file was deleted or lost access (``file`` is
    then ``None``). A trashed file is *not* ``removed``: look at
    ``file.trashed``.
    """

    file_id: str
    removed: bool
    file: DriveFile | None = None


@dataclass(frozen=True)
class DriveFilePage:
    files: tuple[DriveFile, ...]
    next_page_token: str | None = None


@dataclass(frozen=True)
class DriveChangesPage:
    """Exactly one of the tokens is set: ``next_page_token`` while more pages
    remain, ``new_start_page_token`` (the cursor to store) on the last page."""

    changes: tuple[DriveChange, ...]
    next_page_token: str | None = None
    new_start_page_token: str | None = None


@dataclass(frozen=True)
class DriveThumbnail:
    content: bytes
    content_type: str


# --------------------------------------------------------------------------- helpers


def resolve_base_url(base_url: str | None = None) -> str:
    """Pick and validate the Drive API base URL.

    Only the official URL or a plain-http loopback URL (``127.0.0.1`` or
    ``localhost``, for a local fake Drive) is accepted, whether it comes from
    the argument or from ``TRYMYPOST_DRIVE_API_BASE``. Anything else would let
    a misconfiguration send the user's bearer token to another host.
    """
    candidate = base_url if base_url is not None else os.environ.get(BASE_URL_ENV, "").strip()
    if not candidate:
        return DEFAULT_BASE_URL
    try:
        parsed = httpx.URL(candidate)
    except httpx.InvalidURL:
        raise DriveConfigError("Invalid Drive API base URL") from None
    normalized = candidate.rstrip("/")
    if parsed.userinfo or parsed.query or parsed.fragment:
        raise DriveConfigError("Drive API base URL must not carry credentials, query or fragment")
    if normalized == DEFAULT_BASE_URL:
        return DEFAULT_BASE_URL
    if parsed.scheme == "http" and parsed.raw_host.decode("ascii").lower() in _LOOPBACK_HOSTS:
        return normalized
    raise DriveConfigError("Drive API base URL must be the official URL or http://127.0.0.1 / http://localhost")


def _require_id(value: str, what: str) -> str:
    if not isinstance(value, str) or not _ID_PATTERN.match(value):
        raise ValueError(f"Invalid Drive {what}")
    return value


def _to_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value)
    return None


def _to_datetime(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _parse_file(raw: Any) -> DriveFile:
    if not isinstance(raw, dict) or not isinstance(raw.get("id"), str) or not raw["id"]:
        raise DriveError("Drive returned an invalid file resource", reason="invalid_response")
    video = raw.get("videoMediaMetadata")
    video = video if isinstance(video, dict) else {}
    capabilities = raw.get("capabilities")
    capabilities = capabilities if isinstance(capabilities, dict) else {}
    can_edit, can_add, can_remove = (
        capabilities.get(key) for key in ("canEdit", "canAddChildren", "canRemoveChildren")
    )
    parents = raw.get("parents")
    return DriveFile(
        id=raw["id"],
        name=str(raw.get("name") or ""),
        mime_type=str(raw.get("mimeType") or ""),
        parents=tuple(p for p in parents if isinstance(p, str)) if isinstance(parents, list) else (),
        size=_to_int(raw.get("size")),
        created_time=_to_datetime(raw.get("createdTime")),
        modified_time=_to_datetime(raw.get("modifiedTime")),
        trashed=raw.get("trashed") is True,
        thumbnail_link=raw["thumbnailLink"] if isinstance(raw.get("thumbnailLink"), str) else None,
        web_view_link=raw["webViewLink"] if isinstance(raw.get("webViewLink"), str) else None,
        video_duration_ms=_to_int(video.get("durationMillis")),
        video_width=_to_int(video.get("width")),
        video_height=_to_int(video.get("height")),
        capabilities_can_edit=can_edit if isinstance(can_edit, bool) else None,
        capabilities_can_add_children=can_add if isinstance(can_add, bool) else None,
        capabilities_can_remove_children=can_remove if isinstance(can_remove, bool) else None,
    )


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


def _error_details(response: httpx.Response) -> tuple[str | None, str | None]:
    try:
        body = response.json()
    except ValueError:
        return None, None
    error = body.get("error") if isinstance(body, dict) else None
    if isinstance(error, str):
        return error, None
    if not isinstance(error, dict):
        return None, None
    reason: str | None = None
    errors = error.get("errors")
    if isinstance(errors, list) and errors and isinstance(errors[0], dict):
        reason = errors[0].get("reason") if isinstance(errors[0].get("reason"), str) else None
    if reason is None and isinstance(error.get("status"), str):
        reason = error["status"]
    message = error.get("message") if isinstance(error.get("message"), str) else None
    return reason, message


def _error_for_status(
    status: int,
    headers: httpx.Headers,
    reason: str | None,
    *,
    changes: bool = False,
) -> DriveError | None:
    """Map an HTTP status to a typed error, or ``None`` for success."""
    if 200 <= status < 300:
        return None
    description = f"Drive request failed with HTTP {status}" + (f" ({reason})" if reason else "")
    if status == 401:
        return DriveAuthError(description, status_code=status, reason=reason)
    if status == 404:
        return DriveNotFoundError(description, status_code=status, reason=reason)
    if status in (400, 410) and changes:
        return DriveChangesTokenExpired(description, status_code=status, reason=reason)
    if status in (408, 429) or status >= 500 or (status == 403 and reason in _RATE_LIMIT_REASONS):
        return DriveTransientError(
            description,
            status_code=status,
            reason=reason,
            retry_after=_parse_retry_after(headers.get("Retry-After")),
        )
    return DriveError(description, status_code=status, reason=reason)


async def _media_error_reason(response: httpx.Response) -> str | None:
    """Drive's error ``reason`` of a failed media response (its body is a small JSON document).

    A 403 cannot be told apart without it: a rate or quota limit is worth retrying, a file that
    may not be downloaded is not. A streamed response must be read (``aread``) before it can be
    parsed; a body that announces more than a JSON error ever weighs is not read at all.
    """
    if response.status_code < 400:
        return None
    declared = response.headers.get("content-length", "").strip()
    if declared.isascii() and declared.isdigit() and int(declared) > _MEDIA_ERROR_BODY_LIMIT:
        return None
    try:
        await response.aread()
    except httpx.TransportError:
        return None
    reason, _ = _error_details(response)
    return reason


def _media_error(status: int, headers: httpx.Headers, reason: str | None) -> DriveError:
    """``_error_for_status`` for the media route. A 403 is final (``media_forbidden``) unless
    Drive says it is a rate or quota limit, which keeps the retryable shape."""
    if status == 403 and reason in _MEDIA_QUOTA_REASONS:
        return DriveTransientError(
            f"Drive request failed with HTTP 403 ({reason})",
            status_code=status,
            reason=reason,
            retry_after=_parse_retry_after(headers.get("Retry-After")),
        )
    error = _error_for_status(status, headers, reason)
    if error is None:  # only called for a failed response
        return DriveError(f"Drive request failed with HTTP {status}", status_code=status)
    if status == 403 and type(error) is DriveError:
        return DriveError(str(error), status_code=status, reason="media_forbidden")
    return error


def _open_new_file(path: Path):
    """Create ``path`` (never clobbering an existing file) for binary writing."""
    path.parent.mkdir(parents=True, exist_ok=True)
    return open(path, "xb")


def _discard(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


# --------------------------------------------------------------------------- client


class DriveClient:
    """Async, read-mostly Drive v3 client.

    ``token_provider`` is an async callable returning a valid access token. If
    it also has an ``invalidate()`` method (see ``drive_credentials``), a 401 is
    answered once with a forced refresh before ``DriveAuthError`` is raised.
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

    async def __aenter__(self) -> DriveClient:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.aclose()

    # ------------------------------------------------------------------ account

    async def account_email(self) -> str:
        body = await self._call("GET", "/about", params={"fields": "user(emailAddress)"})
        user = body.get("user")
        email = user.get("emailAddress") if isinstance(user, dict) else None
        if not isinstance(email, str) or "@" not in email:
            raise DriveError("Drive did not return the account email", reason="invalid_response")
        return email

    # ------------------------------------------------------------------ listing

    async def list_folders(
        self, parent_id: str = "root", page_token: str | None = None
    ) -> DriveFilePage:
        parent = _require_id(parent_id, "folder id")
        return await self._list_files(
            f"'{parent}' in parents and mimeType = '{FOLDER_MIME_TYPE}' and trashed = false",
            page_token,
            order_by="name",
        )

    async def list_shared_folders(self, page_token: str | None = None) -> DriveFilePage:
        """Folders other accounts shared with the connected one ("Shared with me").

        Only the folders shared directly are listed (their sub-folders are reached by browsing
        into them). Read-only: the same ``GET /files`` as every other listing.
        """
        return await self._list_files(
            f"sharedWithMe = true and mimeType = '{FOLDER_MIME_TYPE}' and trashed = false",
            page_token,
            order_by="name",
        )

    async def list_videos(self, folder_id: str, page_token: str | None = None) -> DriveFilePage:
        folder = _require_id(folder_id, "folder id")
        return await self._list_files(
            f"'{folder}' in parents and mimeType contains 'video/' and trashed = false",
            page_token,
            order_by="createdTime",
        )

    async def get_file(self, file_id: str) -> DriveFile:
        body = await self._call(
            "GET",
            "/files/{id}",
            file_id=file_id,
            params={"fields": _FILE_FIELDS, "supportsAllDrives": "true"},
        )
        return _parse_file(body)

    async def get_folder(self, folder_id: str) -> DriveFile:
        """``get_file`` for something that must be a folder.

        Raises ``DriveNotFoundError`` (404: missing, or not visible to this account) and
        ``DriveNotAFolderError`` (it is a file). A trashed folder is returned as such.
        """
        file = await self.get_file(folder_id)
        if not file.is_folder:
            raise DriveNotAFolderError()
        return file

    # ------------------------------------------------------------------ changes

    async def start_page_token(self) -> str:
        body = await self._call(
            "GET",
            "/changes/startPageToken",
            params={"supportsAllDrives": "true", "fields": "startPageToken"},
        )
        token = body.get("startPageToken")
        if not isinstance(token, str) or not token:
            raise DriveError("Drive did not return a start page token", reason="invalid_response")
        return token

    async def list_changes(self, page_token: str) -> DriveChangesPage:
        if not isinstance(page_token, str) or not page_token:
            raise ValueError("A changes page token is required")
        body = await self._call(
            "GET",
            "/changes",
            changes=True,
            params={
                "pageToken": page_token,
                "pageSize": str(_PAGE_SIZE),
                "spaces": "drive",
                "includeRemoved": "true",
                "supportsAllDrives": "true",
                "includeItemsFromAllDrives": "true",
                "fields": (
                    "nextPageToken,newStartPageToken,"
                    f"changes(changeType,removed,fileId,file({_FILE_FIELDS}))"
                ),
            },
        )
        changes: list[DriveChange] = []
        for raw in body.get("changes") or []:
            if not isinstance(raw, dict) or raw.get("changeType", "file") != "file":
                continue
            file_id = raw.get("fileId")
            if not isinstance(file_id, str) or not file_id:
                continue
            removed = raw.get("removed") is True
            file = None if removed or not isinstance(raw.get("file"), dict) else _parse_file(raw["file"])
            changes.append(DriveChange(file_id=file_id, removed=removed, file=file))
        return DriveChangesPage(
            changes=tuple(changes),
            next_page_token=body.get("nextPageToken") or None,
            new_start_page_token=body.get("newStartPageToken") or None,
        )

    # ------------------------------------------------------------------ thumbnails

    async def fetch_thumbnail(self, url: str, max_bytes: int = 2_000_000) -> DriveThumbnail:
        """Download a ``thumbnailLink`` image with the bearer token.

        Only ``https://*.googleusercontent.com`` and ``https://*.google.com``
        are fetched (plus, when the API base is a loopback fake, that same
        origin). Redirects are followed manually and re-validated at each hop.
        The body is read as a stream and aborted past ``max_bytes``.
        """
        if max_bytes <= 0:
            raise ValueError("max_bytes must be positive")
        target = self._validate_thumbnail_url(url)

        async def attempt() -> DriveThumbnail:
            nonlocal target
            for _ in range(_MAX_THUMBNAIL_REDIRECTS + 1):
                headers = await self._auth_headers()
                try:
                    async with self._http.stream(
                        "GET", target, headers=headers, follow_redirects=False
                    ) as response:
                        if response.is_redirect and response.headers.get("location"):
                            target = self._validate_thumbnail_url(
                                str(httpx.URL(target).join(response.headers["location"]))
                            )
                            continue
                        error = _error_for_status(response.status_code, response.headers, None)
                        if error is not None:
                            raise error
                        return await self._read_thumbnail(response, max_bytes)
                except httpx.TransportError:
                    raise DriveTransientError("Drive thumbnail request failed", reason="network") from None
            raise DriveError("Too many thumbnail redirects", reason="thumbnail_redirects")

        return await self._with_retries(attempt)

    async def _read_thumbnail(self, response: httpx.Response, max_bytes: int) -> DriveThumbnail:
        content_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
        # SVG can carry script; the sidecar re-serves these bytes to the webview.
        if not content_type.startswith("image/") or content_type == "image/svg+xml":
            raise DriveError("Thumbnail is not a raster image", reason="thumbnail_invalid_content_type")
        declared = response.headers.get("content-length", "")
        if declared.isdigit() and int(declared) > max_bytes:
            raise DriveError("Thumbnail is too large", reason="thumbnail_too_large")
        content = bytearray()
        async for chunk in response.aiter_bytes():
            content.extend(chunk)
            if len(content) > max_bytes:
                raise DriveError("Thumbnail is too large", reason="thumbnail_too_large")
        return DriveThumbnail(content=bytes(content), content_type=content_type)

    def _validate_thumbnail_url(self, url: str) -> str:
        return self._validate_google_url(
            url, _GOOGLE_HOST_SUFFIXES, "thumbnail_url_not_allowed", "Thumbnail URL is not allowed"
        )

    def _validate_media_url(self, url: str) -> str:
        return self._validate_google_url(
            url, _MEDIA_HOST_SUFFIXES, "media_url_not_allowed", "Media URL is not allowed"
        )

    def _validate_google_url(
        self, url: str, suffixes: tuple[str, ...], reason: str, message: str
    ) -> str:
        """Accept only ``https`` on a Google host (default port, no credentials) or, when the API
        base is a loopback fake, that same plain-http origin. The bearer token is only ever sent
        to a URL that passed this check, on the first request and after every redirect."""
        try:
            parsed = httpx.URL(url)
            host = parsed.raw_host.decode("ascii").lower()
        except (httpx.InvalidURL, UnicodeDecodeError, TypeError):
            raise DriveError(message, reason=reason) from None
        allowed = False
        if not parsed.userinfo:
            if parsed.scheme == "https" and parsed.port in (None, 443):
                allowed = host.endswith(suffixes)
            elif parsed.scheme == "http" and self._is_loopback_origin(parsed):
                allowed = True
        if not allowed:
            raise DriveError(message, reason=reason)
        return str(parsed)

    def _is_loopback_origin(self, url: httpx.URL) -> bool:
        base = httpx.URL(self._base_url)
        return (
            base.scheme == "http"
            and base.raw_host.decode("ascii").lower() in _LOOPBACK_HOSTS
            and (url.scheme, url.raw_host, url.port) == (base.scheme, base.raw_host, base.port)
        )

    # ------------------------------------------------------------------ the one media read

    async def stream_video_to_file(
        self,
        file_id: str,
        destination: Path,
        *,
        max_bytes: int,
        expected_size: int | None = None,
    ) -> int:
        """Read-only fetch of ONE file's bytes (``GET /files/{id}?alt=media&supportsAllDrives=true``).

        The body is streamed to a sibling temporary file and renamed onto ``destination`` only
        when it is complete; the temporary file is removed on any failure, so a half-written
        file never exists under the final name. An existing ``destination`` is replaced.
        Returns the number of bytes written.

        ``max_bytes`` is mandatory and enforced three times: ``expected_size`` (the size Drive
        listed) before any request, the ``Content-Length`` before reading, and the bytes actually
        received (never more than ``max_bytes`` reach the disk). Each raises ``DriveError`` with
        reason ``media_too_large``. A JSON/HTML/text body raises ``media_unexpected_type``; a 403
        that is not a rate or quota limit raises ``media_forbidden`` (final). Transient failures
        are retried like every other call and restart the download from scratch.
        """
        if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes <= 0:
            raise ValueError("max_bytes must be a positive integer")
        safe_id = _require_id(file_id, "file id")
        destination = Path(destination)
        if expected_size is not None and expected_size > max_bytes:
            raise DriveError("The Drive file is larger than the allowed size", reason="media_too_large")
        path = _MEDIA_ROUTE[1].replace("{id}", quote(safe_id, safe=""))
        url = str(httpx.URL(f"{self._base_url}{path}", params=_MEDIA_PARAMS))

        async def attempt() -> int:
            temporary = destination.with_name(f".{destination.name}.{uuid.uuid4().hex}.part")
            try:
                written = await self._stream_media(url, temporary, max_bytes)
                await asyncio.to_thread(os.replace, temporary, destination)
                return written
            except BaseException:
                _discard(temporary)
                raise

        return await self._with_retries(attempt)

    async def _stream_media(self, url: str, temporary: Path, max_bytes: int) -> int:
        target = self._validate_media_url(url)
        for _ in range(_MAX_MEDIA_REDIRECTS + 1):
            # ``identity``: a video is already compressed, and an undecoded body keeps
            # ``Content-Length`` comparable with the bytes counted against the cap.
            headers = {**await self._auth_headers(), "Accept-Encoding": "identity"}
            try:
                async with self._http.stream(
                    "GET", target, headers=headers, follow_redirects=False
                ) as response:
                    if response.is_redirect and response.headers.get("location"):
                        target = self._media_redirect_target(target, response.headers["location"])
                        continue
                    if not response.is_success:
                        reason = await _media_error_reason(response)
                        raise _media_error(response.status_code, response.headers, reason)
                    return await self._write_media(response, temporary, max_bytes)
            except httpx.TransportError:
                raise DriveTransientError("Drive media request failed", reason="network") from None
        raise DriveError("Too many media redirects", reason="media_redirects")

    def _media_redirect_target(self, current: str, location: str) -> str:
        try:
            joined = str(httpx.URL(current).join(location))
        except httpx.InvalidURL:
            raise DriveError("Media URL is not allowed", reason="media_url_not_allowed") from None
        return self._validate_media_url(joined)

    async def _write_media(self, response: httpx.Response, temporary: Path, max_bytes: int) -> int:
        content_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
        if content_type.startswith("text/") or content_type in _NON_MEDIA_TYPES or content_type.endswith(
            ("+json", "+xml")
        ):
            raise DriveError("Drive did not return file content", reason="media_unexpected_type")
        declared = response.headers.get("content-length", "").strip()
        declared_size = int(declared) if declared.isascii() and declared.isdigit() else None
        if declared_size is not None and declared_size > max_bytes:
            raise DriveError("The Drive file is larger than the allowed size", reason="media_too_large")
        handle = await asyncio.to_thread(_open_new_file, temporary)
        written = 0
        try:
            async for chunk in response.aiter_bytes():
                written += len(chunk)
                if written > max_bytes:
                    raise DriveError("The Drive file is larger than the allowed size", reason="media_too_large")
                await asyncio.to_thread(handle.write, chunk)
        finally:
            handle.close()
        # httpx already refuses a cut-off body on a real connection; this also covers a transport
        # that does not (a compressed body is skipped: its length is that of the encoded bytes).
        if declared_size is not None and written != declared_size and not response.headers.get("content-encoding"):
            raise DriveTransientError("Drive media stream ended early", reason="network")
        return written

    # ------------------------------------------------------------------ the only write

    async def move_file(self, file_id: str, *, add_parent: str, remove_parent: str) -> DriveFile:
        """Move a file between folders (``PATCH`` with ``addParents``/``removeParents``).

        Implemented and tested but unused until the "Postado moves in Drive"
        phase. It sends an empty metadata body: nothing but the parents change.
        """
        add = _require_id(add_parent, "folder id")
        remove = _require_id(remove_parent, "folder id")
        if add == remove:
            raise ValueError("add_parent and remove_parent must differ")
        body = await self._call(
            "PATCH",
            "/files/{id}",
            file_id=file_id,
            json={},
            params={
                "addParents": add,
                "removeParents": remove,
                "supportsAllDrives": "true",
                "fields": _FILE_FIELDS,
            },
        )
        return _parse_file(body)

    async def find_or_create_folder(self, name: str, parent_id: str) -> DriveFile:
        """The folder called ``name`` directly under ``parent_id``, created when it does not exist.

        The only thing this client can create, and only an empty folder: the MIME type is fixed, there is
        exactly one parent, and ``name`` is restricted to letters, digits, spaces, dashes and underscores.
        It looks first, so a retry after a lost response (or two videos posted in the same minute) reuses
        the folder instead of duplicating it.
        """
        parent = _require_id(parent_id, "folder id")
        if not isinstance(name, str) or not _FOLDER_NAME.match(name) or name != name.strip():
            raise ValueError("Invalid Drive folder name")
        existing = await self._list_files(
            f"name = '{name}' and '{parent}' in parents and mimeType = '{FOLDER_MIME_TYPE}' and trashed = false",
            None,
            order_by="createdTime",
        )
        if existing.files:
            return existing.files[0]
        body = await self._call(
            "POST",
            "/files",
            json={"name": name, "mimeType": FOLDER_MIME_TYPE, "parents": [parent]},
            params={"supportsAllDrives": "true", "fields": _FILE_FIELDS},
        )
        return _parse_file(body)

    # ------------------------------------------------------------------ internals

    async def _list_files(self, query: str, page_token: str | None, *, order_by: str) -> DriveFilePage:
        params = {
            "q": query,
            "orderBy": order_by,
            "pageSize": str(_PAGE_SIZE),
            "spaces": "drive",
            "supportsAllDrives": "true",
            "includeItemsFromAllDrives": "true",
            "fields": f"nextPageToken,files({_FILE_FIELDS})",
        }
        if page_token:
            params["pageToken"] = page_token
        body = await self._call("GET", "/files", params=params)
        files = tuple(_parse_file(raw) for raw in body.get("files") or [])
        return DriveFilePage(files=files, next_page_token=body.get("nextPageToken") or None)

    async def _auth_headers(self) -> dict[str, str]:
        token = await self._token_provider()
        if not isinstance(token, str) or not token:
            raise DriveAuthError("No Drive access token available", reason="token_missing")
        return {"Authorization": f"Bearer {token}"}

    async def _call(
        self,
        method: str,
        template: str,
        *,
        params: dict[str, str],
        file_id: str | None = None,
        json: dict[str, Any] | None = None,
        changes: bool = False,
    ) -> dict[str, Any]:
        if (method, template) not in _ROUTES:
            raise DriveError(f"Request not allowed: {method} {template}", reason="route_not_allowed")
        if _FORBIDDEN_PARAMS & params.keys():
            raise DriveError("Request parameter not allowed", reason="param_not_allowed")
        path = template
        if "{id}" in template:
            path = template.replace("{id}", quote(_require_id(file_id or "", "file id"), safe=""))
        url = f"{self._base_url}{path}"

        async def attempt() -> dict[str, Any]:
            headers = await self._auth_headers()
            try:
                response = await self._http.request(
                    method, url, params=params, json=json, headers=headers, follow_redirects=False
                )
            except httpx.TransportError:
                raise DriveTransientError("Drive request failed", reason="network") from None
            reason, _ = _error_details(response) if not response.is_success else (None, None)
            error = _error_for_status(response.status_code, response.headers, reason, changes=changes)
            if error is not None:
                raise error
            try:
                parsed = response.json()
            except ValueError:
                raise DriveError("Drive returned invalid JSON", reason="invalid_response") from None
            if not isinstance(parsed, dict):
                raise DriveError("Drive returned an unexpected payload", reason="invalid_response")
            return parsed

        return await self._with_retries(attempt)

    async def _with_retries(self, attempt: Callable[[], Awaitable[Any]]) -> Any:
        failures = 0
        refreshed = False
        while True:
            try:
                return await attempt()
            except DriveAuthError as exc:
                # Only an HTTP 401 can be cured by a fresh token; a provider
                # failure (invalid_grant) has no status code and is final.
                invalidate = getattr(self._token_provider, "invalidate", None)
                if exc.status_code != 401 or refreshed or not callable(invalidate):
                    raise
                refreshed = True
                invalidate()
            except DriveTransientError as exc:
                delay = self._backoff_delay(failures, exc.retry_after)
                if failures >= self._max_retries or delay is None:
                    raise
                failures += 1
                await self._sleep(delay)

    def _backoff_delay(self, failures: int, retry_after: float | None) -> float | None:
        """Seconds to wait before retry ``failures + 1``; ``None`` if Google
        asked for a wait longer than we are willing to block for."""
        if retry_after is not None and retry_after > self._backoff_cap:
            return None
        delay = self._backoff_base * (2 ** failures) * (1 + 0.25 * self._jitter())
        delay = min(self._backoff_cap, delay)
        return max(delay, retry_after) if retry_after is not None else delay

