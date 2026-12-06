"""In-memory fake of the Google Drive v3 REST API for tests (and a future e2e).

``FakeDrive.handle(request) -> httpx.Response`` is a drop-in handler for
``httpx.MockTransport``::

    drive = FakeDrive()
    tree = drive.build_organizer_tree()
    video = drive.add_video("clip.mp4", tree.short_new)
    http = drive.http_client()                      # AsyncClient on MockTransport
    client = DriveClient(token_provider, http=http)

What it models (only what ``integrations/drive.py`` uses; unsupported queries,
routes or metadata updates answer 400/404/405 so drift fails loudly):

* a folder/file tree with ``parents`` (the root folder has id ``"root"``);
* an ownership/sharing model for items that live in ANOTHER account's Drive (no Shared
  Drives): ``owner`` (``None`` = the connected account), ``shared_with_me`` on the folders
  that account shared directly (their ``parents`` are hidden, as Google does when the parent
  is not visible to the caller), ``visible=False`` for items the connected account cannot
  open (``files.get`` answers 404, lists and the changes feed leave them out), and
  per-folder ``capabilities(canEdit,canAddChildren,canRemoveChildren)`` including read-only
  folders (``can_edit=False``) and explicit overrides;
* ``about.get``, ``files.list`` (``'<id>' in parents``, ``sharedWithMe = true|false``,
  ``mimeType = / contains``, ``trashed = true|false`` joined with ``and``; ``orderBy``
  name/createdTime; ``pageSize``/``pageToken`` pagination), ``files.get``, and
  ``files.update`` limited to ``addParents``/``removeParents`` (a non-empty metadata body is
  rejected, DELETE/POST/PUT are 405, and a move needs ``canEdit`` on the file,
  ``canAddChildren`` on the destination and ``canRemoveChildren`` on the source);
* ``changes.getStartPageToken`` and ``changes.list`` driven by an append-only
  change log (every helper below records a change), with multi-page results
  and HTTP 410 for expired page tokens;
* ``fields`` masks: responses contain only the fields requested, so code that
  relies on an unrequested field breaks here instead of in production;
* a thumbnail host (``/thumb/<file id>``) that requires a bearer token;
* file content for the ONE media route the client has, ``GET /files/{id}?alt=media``
  (``set_content``; ``Content-Length`` unless ``media_send_content_length`` is turned off; an
  optional 302 to a Google download host with ``media_redirect_origin``; 403 for a file whose
  download is blocked, ``block_download``; folders answer 403 ``fileNotDownloadable``; a file
  without content answers 400 so a test that forgot ``set_content`` fails loudly). Any other
  use of ``alt=media`` is still refused with 400;
* failure injection: auth (401), rate limits (403/429 + ``Retry-After``),
  5xx, network errors, a single accepted token, thumbnail failures, and failures that hit only
  the media request (``fail_media``) or the download host after a redirect
  (``target="mediahost"``);
* a request log (``requests``) for assertions such as "never called X".

``supportsAllDrives=true`` (and ``includeItemsFromAllDrives=true`` on lists)
is required by default, mirroring the production rule that the client always
sends them.

Also here: ``InMemoryCredentialStore``, a ``CredentialStore`` for tests that
must not touch the Windows Credential Manager.
"""

from __future__ import annotations

import json
import re
import struct
import zlib
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote, unquote

import httpx

from trymypost_ai.infrastructure.credentials import CredentialReference


FOLDER_MIME = "application/vnd.google-apps.folder"


def _make_png(width: int = 2, height: int = 2) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    rows = b"".join(bytes([0]) + bytes([255, 102, 0]) * width for _ in range(height))
    return (
        bytes([137]) + b"PNG" + bytes([13, 10, 26, 10])
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


# A small valid PNG, used as the default thumbnail payload.
TINY_PNG = _make_png()


# --------------------------------------------------------------------------- helpers


class InMemoryCredentialStore:
    """``CredentialStore`` backed by a dict (no keyring)."""

    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    def set(self, reference: CredentialReference, secret: str) -> None:
        if not secret:
            raise ValueError("Credential values must not be empty")
        self.values[str(reference)] = secret

    def get(self, reference: CredentialReference) -> str | None:
        return self.values.get(str(reference))

    def replace(self, reference: CredentialReference, secret: str) -> None:
        self.set(reference, secret)

    def delete(self, reference: CredentialReference) -> None:
        self.values.pop(str(reference), None)


def _parse_fields(mask: str) -> dict[str, Any]:
    """``"a,b(c,d),e/f"`` -> ``{"a": None, "b": {"c": None, "d": None}, "e": {"f": None}}``."""
    position = 0

    def merge(tree: dict[str, Any], name: str, node: dict[str, Any] | None) -> None:
        head, _, rest = name.partition("/")
        if rest:
            child = tree.get(head) or {}
            merge(child, rest, node)
            tree[head] = child
        elif node is None:
            tree.setdefault(head, None)
        else:
            tree[head] = {**(tree.get(head) or {}), **node}

    def parse_list() -> dict[str, Any]:
        nonlocal position
        tree: dict[str, Any] = {}
        while position < len(mask):
            start = position
            while position < len(mask) and mask[position] not in ",()":
                position += 1
            name = mask[start:position].strip()
            node = None
            if position < len(mask) and mask[position] == "(":
                position += 1
                node = parse_list()
                position += 1  # the closing ")"
            if name:
                merge(tree, name, node)
            if position < len(mask) and mask[position] == ",":
                position += 1
                continue
            break
        return tree

    return parse_list()


def _prune(value: Any, tree: dict[str, Any] | None) -> Any:
    if tree is None or "*" in tree:
        return value
    if isinstance(value, list):
        return [_prune(item, tree) for item in value]
    if isinstance(value, dict):
        return {key: _prune(value[key], sub) for key, sub in tree.items() if key in value}
    return value


def _iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%S.000Z")


# --------------------------------------------------------------------------- model


@dataclass
class FakeDriveFile:
    id: str
    name: str
    mime_type: str
    parents: list[str]
    created_time: datetime
    modified_time: datetime
    size: int | None = None
    trashed: bool = False
    can_edit: bool = True
    has_thumbnail: bool = False
    video: tuple[int, int, int] | None = None  # (duration_ms, width, height)
    owner: str | None = None  # None: the connected account owns it
    shared_with_me: bool = False  # another account shared this folder with the connected one
    visible: bool = True  # False: the connected account has no access (Drive answers 404)
    can_add_children: bool | None = None  # None: follows can_edit (folders only)
    can_remove_children: bool | None = None
    content: bytes | None = None  # what ``alt=media`` returns; None: not set (answers 400)
    content_type: str = "video/mp4"
    download_block: str | None = None  # Drive 403 reason that blocks ``alt=media`` (downloadRestricted...)

    @property
    def is_folder(self) -> bool:
        return self.mime_type == FOLDER_MIME


@dataclass(frozen=True)
class OrganizerFolders:
    """Ids of the four mapped folders and their two parents."""

    short_root: str
    long_root: str
    short_new: str
    short_posted: str
    long_new: str
    long_posted: str


@dataclass(frozen=True)
class RecordedRequest:
    method: str
    host: str
    path: str
    params: dict[str, str]
    authorization: str | None
    body: bytes = b""

    @property
    def is_alt_media(self) -> bool:
        return self.params.get("alt") == "media"


@dataclass
class _Failure:
    status: int
    reason: str | None
    remaining: int | None
    retry_after: str | None
    target: str  # "api" | "thumbnail" | "mediahost" | "any"
    path_contains: str | None
    network_error: bool = False
    media_only: bool = False  # only requests carrying ``alt=media``

    def applies(self, scope: str, path: str, is_media: bool = False) -> bool:
        if self.target not in (scope, "any"):
            return False
        if self.media_only and not is_media:
            return False
        return self.path_contains is None or self.path_contains in path


class _AsyncChunks(httpx.AsyncByteStream):
    """A body without a ``Content-Length`` (chunked transfer), served in 64 KiB pieces."""

    def __init__(self, data: bytes, size: int = 65_536) -> None:
        self._data, self._size = data, size

    async def __aiter__(self):
        for start in range(0, len(self._data), self._size):
            yield self._data[start:start + self._size]


_QUERY_TERMS = (
    ("parent", re.compile(r"^'(?P<value>[^']+)' in parents$")),
    ("shared_with_me", re.compile(r"^sharedWithMe = (?P<value>true|false)$")),
    ("mime_eq", re.compile(r"^mimeType = '(?P<value>[^']+)'$")),
    ("mime_contains", re.compile(r"^mimeType contains '(?P<value>[^']+)'$")),
    ("trashed", re.compile(r"^trashed = (?P<value>true|false)$")),
    ("name_eq", re.compile(r"^name = '(?P<value>[^']+)'$")),
)


# --------------------------------------------------------------------------- fake


class FakeDrive:
    """See the module docstring. All timestamps are deterministic (1 s apart)."""

    def __init__(self, *, email: str = "owner@example.com") -> None:
        self.email = email
        self.thumbnail_origin = "https://lh3.googleusercontent.com"
        self.require_all_drives_flags = True
        self.page_size_limit: int | None = None  # cap pageSize to force multiple pages
        self.accepted_token: str | None = None  # None: any non-empty bearer token
        self.omit_capabilities = False  # answer without ``capabilities`` (permissions unknown)
        self.media_redirect_origin: str | None = None  # set: ``alt=media`` answers 302 to this origin
        self.media_send_content_length = True  # False: chunked body, no ``Content-Length``
        self.requests: list[RecordedRequest] = []
        self.files: dict[str, FakeDriveFile] = {}
        self.thumbnails: dict[str, tuple[bytes, str]] = {}
        self._changes: list[dict[str, Any] | None] = []  # None is a token-expiry barrier
        self._min_valid_token = 0
        self._failures: list[_Failure] = []
        self._clock = datetime(2026, 1, 1, tzinfo=timezone.utc)
        self._counter = 0
        self._new_file("My Drive", FOLDER_MIME, [], file_id="root")

    # ------------------------------------------------------------------ tree helpers

    def add_folder(
        self,
        name: str,
        parent: str = "root",
        *,
        id: str | None = None,
        can_edit: bool = True,
        owner: str | None = None,
        can_add_children: bool | None = None,
        can_remove_children: bool | None = None,
    ) -> FakeDriveFile:
        folder = self._new_file(
            name, FOLDER_MIME, [parent], file_id=id, can_edit=can_edit, owner=owner,
            can_add_children=can_add_children, can_remove_children=can_remove_children,
        )
        self._record_change(folder.id)
        return folder

    def add_shared_folder(
        self,
        name: str,
        *,
        owner: str = "other@example.com",
        id: str | None = None,
        can_edit: bool = True,
        can_add_children: bool | None = None,
        can_remove_children: bool | None = None,
    ) -> FakeDriveFile:
        """A top-level folder of ANOTHER account's Drive that it shared with the connected one.

        It is only reachable through "Shared with me" (``sharedWithMe = true``) or by id: it is
        not a child of ``root`` and, as in Google's API, its ``parents`` are not returned.
        ``can_edit=False`` makes the whole share read-only (viewer/commenter).
        """
        folder = self._new_file(
            name, FOLDER_MIME, [], file_id=id, can_edit=can_edit, owner=owner, shared_with_me=True,
            can_add_children=can_add_children, can_remove_children=can_remove_children,
        )
        self._record_change(folder.id)
        return folder

    def add_private_folder(
        self, name: str, *, owner: str = "other@example.com", id: str | None = None
    ) -> FakeDriveFile:
        """A folder in another account's Drive that was NOT shared with the connected account."""
        folder = self._new_file(name, FOLDER_MIME, [], file_id=id, owner=owner, visible=False)
        self._record_change(folder.id)
        return folder

    def add_file(
        self,
        name: str,
        parent: str,
        *,
        mime_type: str = "application/octet-stream",
        size: int | None = 1024,
        id: str | None = None,
        can_edit: bool = True,
        owner: str | None = None,
    ) -> FakeDriveFile:
        file = self._new_file(
            name, mime_type, [parent], file_id=id, size=size, can_edit=can_edit, owner=owner
        )
        self._record_change(file.id)
        return file

    def add_video(
        self,
        name: str,
        parent: str,
        *,
        id: str | None = None,
        mime_type: str = "video/mp4",
        size: int = 5_000_000,
        duration_ms: int = 30_000,
        width: int = 1080,
        height: int = 1920,
        thumbnail: bool = True,
        can_edit: bool = True,
        owner: str | None = None,
    ) -> FakeDriveFile:
        video = self._new_file(
            name, mime_type, [parent], file_id=id, size=size, can_edit=can_edit,
            video=(duration_ms, width, height), owner=owner,
        )
        if thumbnail:
            self.set_thumbnail(video.id, TINY_PNG)
        self._record_change(video.id)
        return video

    def build_organizer_tree(self) -> OrganizerFolders:
        """Create ``Vídeos curtos|longos / Não postados|Postados`` under the root."""
        short_root = self.add_folder("Vídeos curtos")
        long_root = self.add_folder("Vídeos longos")
        return OrganizerFolders(
            short_root=short_root.id,
            long_root=long_root.id,
            short_new=self.add_folder("Não postados", short_root.id).id,
            short_posted=self.add_folder("Postados", short_root.id).id,
            long_new=self.add_folder("Não postados", long_root.id).id,
            long_posted=self.add_folder("Postados", long_root.id).id,
        )

    def build_shared_organizer_tree(
        self,
        *,
        owner: str = "other@example.com",
        can_edit: bool = True,
        can_add_children: bool | None = None,
        can_remove_children: bool | None = None,
        name: str = "Conteúdo da marca",
    ) -> OrganizerFolders:
        """The organizer tree inside ONE folder another account shared with the connected one.

        The top folder (the only entry of "Shared with me") holds ``Vídeos curtos`` and
        ``Vídeos longos``; every folder, and every file added to them with ``owner=...``, belongs
        to ``owner``. ``can_edit=False`` makes the whole share read-only.
        """
        options = dict(
            owner=owner, can_edit=can_edit,
            can_add_children=can_add_children, can_remove_children=can_remove_children,
        )
        top = self.add_shared_folder(name, **options)
        short_root = self.add_folder("Vídeos curtos", top.id, **options)
        long_root = self.add_folder("Vídeos longos", top.id, **options)
        return OrganizerFolders(
            short_root=short_root.id,
            long_root=long_root.id,
            short_new=self.add_folder("Não postados", short_root.id, **options).id,
            short_posted=self.add_folder("Postados", short_root.id, **options).id,
            long_new=self.add_folder("Não postados", long_root.id, **options).id,
            long_posted=self.add_folder("Postados", long_root.id, **options).id,
        )

    def get(self, file_id: str) -> FakeDriveFile:
        return self.files[file_id]

    def children(self, parent_id: str) -> list[FakeDriveFile]:
        return [f for f in self.files.values() if parent_id in f.parents]

    def set_thumbnail(
        self, file_id: str, content: bytes = TINY_PNG, content_type: str = "image/png"
    ) -> None:
        self.thumbnails[file_id] = (content, content_type)
        self.files[file_id].has_thumbnail = True

    def thumbnail_url(self, file_id: str) -> str:
        return f"{self.thumbnail_origin}/thumb/{file_id}"

    def set_content(
        self, file_id: str, data: bytes, content_type: str = "video/mp4", *, sync_size: bool = False
    ) -> None:
        """Give a file the bytes ``alt=media`` returns. The listed ``size`` is left alone unless
        ``sync_size`` (tests often want a size that disagrees with the content)."""
        file = self.files[file_id]
        file.content, file.content_type = data, content_type
        if sync_size:
            file.size = len(data)

    def block_download(self, file_id: str, reason: str = "downloadRestricted") -> None:
        """The owner turned downloading off (or this account may not download the file):
        ``alt=media`` answers 403 ``reason`` (``downloadRestricted``, ``cannotDownloadFile``,
        ``insufficientFilePermissions``...). Metadata reads keep working."""
        self.files[file_id].download_block = reason

    def media_requests(self) -> list[RecordedRequest]:
        return [r for r in self.requests if r.is_alt_media]

    # ------------------------------------------------------------------ mutations (record changes)

    def move(self, file_id: str, to_parent: str, *, from_parent: str | None = None) -> None:
        """Move like the Drive UI does: leave ``from_parent`` (default: all parents)."""
        file = self.files[file_id]
        file.parents = [p for p in file.parents if from_parent is not None and p != from_parent]
        file.parents.append(to_parent)
        self._touch(file)
        self._record_change(file_id)

    def rename(self, file_id: str, name: str) -> None:
        file = self.files[file_id]
        file.name = name
        self._touch(file)
        self._record_change(file_id)

    def trash(self, file_id: str) -> None:
        file = self.files[file_id]
        file.trashed = True
        self._touch(file)
        self._record_change(file_id)

    def untrash(self, file_id: str) -> None:
        file = self.files[file_id]
        file.trashed = False
        self._touch(file)
        self._record_change(file_id)

    def delete(self, file_id: str) -> None:
        """Permanently delete: the change feed reports ``removed: true``."""
        del self.files[file_id]
        self.thumbnails.pop(file_id, None)
        self._record_change(file_id, removed=True)

    def revoke_access(self, file_id: str) -> None:
        """The owner stopped sharing: the item stays in its owner's Drive, but for the connected
        account it is gone (404 by id, absent from lists) and the feed reports ``removed``."""
        self.files[file_id].visible = False
        self._record_change(file_id, removed=True)

    def expire_page_tokens(self) -> None:
        """Make every page token issued so far answer 410 (a new start token still works)."""
        self._changes.append(None)
        self._min_valid_token = len(self._changes)

    # ------------------------------------------------------------------ failure injection

    def fail_auth(self, times: int | None = None, *, target: str = "api") -> None:
        """Answer 401 ``authError`` ``times`` times (``None``: until ``clear_failures``)."""
        self.fail_next(401, times=times, reason="authError", target=target)

    def fail_rate_limit(
        self,
        times: int | None = 1,
        *,
        status: int = 403,
        reason: str = "rateLimitExceeded",
        retry_after: float | str | None = None,
    ) -> None:
        """403 ``rateLimitExceeded`` (or ``status=429``) with an optional ``Retry-After``."""
        self.fail_next(status, times=times, reason=reason, retry_after=retry_after)

    def fail_server(self, times: int | None = 1, *, status: int = 503) -> None:
        self.fail_next(status, times=times, reason="backendError")

    def fail_network(self, times: int | None = 1, *, target: str = "any") -> None:
        """Raise ``httpx.ConnectError`` instead of answering."""
        if times is not None and times <= 0:
            return
        self._failures.append(_Failure(0, None, times, None, target, None, network_error=True))

    def fail_next(
        self,
        status: int,
        *,
        times: int | None = 1,
        reason: str | None = None,
        retry_after: float | str | None = None,
        target: str = "api",
        path_contains: str | None = None,
        media_only: bool = False,
    ) -> None:
        if times is not None and times <= 0:
            return
        self._failures.append(
            _Failure(status, reason, times, None if retry_after is None else str(retry_after),
                     target, path_contains, media_only=media_only)
        )

    def fail_media(
        self,
        status: int = 503,
        *,
        times: int | None = 1,
        reason: str | None = None,
        retry_after: float | str | None = None,
    ) -> None:
        """Fail only the ``alt=media`` request(s); metadata calls on the same file keep working."""
        self.fail_next(status, times=times, reason=reason, retry_after=retry_after, media_only=True)

    def clear_failures(self) -> None:
        self._failures.clear()
        self.accepted_token = None

    # ------------------------------------------------------------------ introspection

    def clear_requests(self) -> None:
        self.requests.clear()

    def requests_to(self, method: str, path_suffix: str) -> list[RecordedRequest]:
        return [r for r in self.requests if r.method == method and r.path.endswith(path_suffix)]

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def http_client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=self.transport())

    # ------------------------------------------------------------------ the handler

    def handle(self, request: httpx.Request) -> httpx.Response:
        params = {key: value for key, value in request.url.params.multi_items()}
        self.requests.append(RecordedRequest(
            method=request.method,
            host=request.url.host,
            path=request.url.path,
            params=params,
            authorization=request.headers.get("authorization"),
            body=request.content,
        ))
        path = request.url.path
        scope = (
            "thumbnail" if path.startswith("/thumb/")
            else "mediahost" if path.startswith("/media/")
            else "api"
        )

        injected = self._next_failure(scope, path, request)
        if injected is not None:
            return injected
        if not self._authorized(request):
            return self._error(401, "authError", "Invalid Credentials")

        if scope == "thumbnail":
            return self._thumbnail(path)
        if scope == "mediahost":
            return self._media_host(path)
        _, marker, rest = path.partition("/drive/v3")
        if not marker:
            return self._error(404, "notFound", "fake: unknown route")
        if request.method not in ("GET", "PATCH", "POST"):
            return self._error(405, "methodNotAllowed", "fake: only GET, PATCH and POST are implemented")
        is_media = params.get("alt") == "media"
        if is_media and not (request.method == "GET" and re.fullmatch(r"/files/[^/]+", rest)):
            return self._error(400, "invalid", "fake: alt=media is only supported on GET /files/{id}")
        if (
            request.method != "POST"
            and rest != "/about"
            and self.require_all_drives_flags
            and not self._has_drive_flags(rest, params)
        ):
            return self._error(400, "invalid", "fake: supportsAllDrives/includeItemsFromAllDrives required")

        if request.method == "POST":
            if rest == "/files" and params.get("supportsAllDrives") == "true":
                return self._file_create(params, request.content)
            return self._error(404, "notFound", "fake: unknown route")
        if request.method == "GET":
            if rest == "/about":
                return self._about(params)
            if rest == "/files":
                return self._files_list(params)
            if rest == "/changes/startPageToken":
                return self._json({"kind": "drive#startPageToken", "startPageToken": str(len(self._changes))}, params)
            if rest == "/changes":
                return self._changes_list(params)
            match = re.fullmatch(r"/files/([^/]+)", rest)
            if match:
                if is_media:
                    return self._file_media(unquote(match.group(1)))
                return self._file_get(unquote(match.group(1)), params)
        else:
            match = re.fullmatch(r"/files/([^/]+)", rest)
            if match:
                return self._file_update(unquote(match.group(1)), params, request.content)
        return self._error(404, "notFound", "fake: unknown route")

    # ------------------------------------------------------------------ route implementations

    def _about(self, params: dict[str, str]) -> httpx.Response:
        return self._json(
            {"kind": "drive#about", "user": {"kind": "drive#user", "displayName": "Owner", "emailAddress": self.email}},
            params,
        )

    def _file_get(self, file_id: str, params: dict[str, str]) -> httpx.Response:
        file = self.files.get(file_id)
        if file is None or not file.visible:
            return self._error(404, "notFound", f"File not found: {file_id}.")
        return self._json(self._resource(file), params, default_fields="kind,id,name,mimeType")

    def _file_media(self, file_id: str) -> httpx.Response:
        file = self.files.get(file_id)
        if file is None or not file.visible:
            return self._error(404, "notFound", f"File not found: {file_id}.")
        if file.is_folder:
            return self._error(403, "fileNotDownloadable", "Only files with binary content can be downloaded.")
        if file.download_block:
            return self._error(403, file.download_block, "fake: the file cannot be downloaded")
        if file.content is None:
            return self._error(400, "invalid", "fake: this file has no content (call set_content)")
        if self.media_redirect_origin:
            return httpx.Response(
                302, headers={"location": f"{self.media_redirect_origin}/media/{quote(file_id, safe='')}"}
            )
        return self._media_response(file)

    def _media_host(self, path: str) -> httpx.Response:
        file = self.files.get(unquote(path.removeprefix("/media/")))
        if file is None or not file.visible or file.content is None:
            return self._error(404, "notFound", "fake: unknown download")
        return self._media_response(file)

    def _media_response(self, file: FakeDriveFile) -> httpx.Response:
        assert file.content is not None
        headers = {"content-type": file.content_type}
        if self.media_send_content_length:
            return httpx.Response(200, content=file.content, headers=headers)
        return httpx.Response(200, headers=headers, stream=_AsyncChunks(file.content))

    def _file_create(self, params: dict[str, str], body: bytes) -> httpx.Response:
        """``POST /files``: only an empty folder with exactly one parent (what the client may create)."""
        try:
            payload = json.loads(body or b"{}")
        except ValueError:
            return self._error(400, "invalid", "fake: body is not JSON")
        parents = payload.get("parents") or []
        name = payload.get("name")
        if (
            payload.get("mimeType") != FOLDER_MIME
            or set(payload) - {"name", "mimeType", "parents"}
            or not isinstance(name, str)
            or not name
            or len(parents) != 1
        ):
            return self._error(400, "invalid", "fake: only an empty folder with one parent can be created")
        parent = self.files.get(parents[0])
        if parent is None or not parent.is_folder or not parent.visible:
            return self._error(404, "notFound", f"File not found: {parents[0]}.")
        if not self._capabilities(parent)["canAddChildren"]:
            return self._error(403, "insufficientFilePermissions", "The user does not have sufficient permissions for this file.")
        folder = self._new_file(name, FOLDER_MIME, [parents[0]])
        self._record_change(folder.id)
        return self._json(self._resource(folder), params, default_fields="kind,id,name,mimeType")

    def _file_update(self, file_id: str, params: dict[str, str], body: bytes) -> httpx.Response:
        file = self.files.get(file_id)
        if file is None or not file.visible:
            return self._error(404, "notFound", f"File not found: {file_id}.")
        if body.strip() not in (b"", b"{}"):
            return self._error(400, "invalid", "fake: only addParents/removeParents updates are implemented")
        denied = (403, "insufficientFilePermissions", "The user does not have sufficient permissions for this file.")
        if not file.can_edit:
            return self._error(*denied)
        add = [p for p in params.get("addParents", "").split(",") if p]
        remove = [p for p in params.get("removeParents", "").split(",") if p]
        for parent in add:
            target = self.files.get(parent)
            if target is None or not target.is_folder or not target.visible:
                return self._error(404, "notFound", f"File not found: {parent}.")
        if any(not self._capabilities(self.files[parent])["canAddChildren"] for parent in add):
            return self._error(*denied)
        if any(
            parent in self.files and not self._capabilities(self.files[parent])["canRemoveChildren"]
            for parent in remove
        ):
            return self._error(*denied)
        file.parents = [p for p in file.parents if p not in remove] + [p for p in add if p not in file.parents]
        self._touch(file)
        self._record_change(file_id)
        return self._json(self._resource(file), params, default_fields="kind,id,name,mimeType")

    def _files_list(self, params: dict[str, str]) -> httpx.Response:
        try:
            matches = [f for f in self.files.values() if self._matches(f, params.get("q", ""))]
        except ValueError as exc:
            return self._error(400, "invalid", f"fake: unsupported query ({exc})")
        order = params.get("orderBy", "name")
        if order in ("name", "name desc"):
            matches.sort(key=lambda f: (f.name.lower(), f.id), reverse=order.endswith("desc"))
        elif order in ("createdTime", "createdTime desc"):
            matches.sort(key=lambda f: (f.created_time, f.id), reverse=order.endswith("desc"))
        else:
            return self._error(400, "invalid", f"fake: unsupported orderBy {order!r}")
        start = self._offset(params.get("pageToken"))
        if start is None:
            return self._error(400, "invalid", "Invalid Value")
        size = self._page_size(params)
        page = matches[start:start + size]
        body: dict[str, Any] = {"kind": "drive#fileList", "incompleteSearch": False,
                                "files": [self._resource(f) for f in page]}
        if start + size < len(matches):
            body["nextPageToken"] = f"offset-{start + size}"
        return self._json(body, params, default_fields="kind,nextPageToken,files(kind,id,name,mimeType)")

    def _changes_list(self, params: dict[str, str]) -> httpx.Response:
        token = params.get("pageToken", "")
        if not token.isdigit():
            return self._error(400, "invalid", "Invalid Value")
        position = int(token)
        if position < self._min_valid_token or position > len(self._changes):
            return self._error(410, "gone", "The page token is no longer valid.")
        size = self._page_size(params)
        window = self._changes[position:position + size]
        changes = [
            self._change_resource(record)
            for record in window
            if record is not None and (record["removed"] or self._seen_by_account(record["fileId"]))
        ]
        body: dict[str, Any] = {"kind": "drive#changeList", "changes": changes}
        if position + size < len(self._changes):
            body["nextPageToken"] = str(position + size)
        else:
            body["newStartPageToken"] = str(len(self._changes))
        return self._json(body, params, default_fields="kind,nextPageToken,newStartPageToken,changes")

    def _thumbnail(self, path: str) -> httpx.Response:
        file_id = unquote(path.removeprefix("/thumb/"))
        entry = self.thumbnails.get(file_id)
        if entry is None:
            return httpx.Response(404, content=b"not found", headers={"content-type": "text/plain"})
        content, content_type = entry
        return httpx.Response(200, content=content, headers={"content-type": content_type})

    # ------------------------------------------------------------------ internals

    def _new_file(
        self,
        name: str,
        mime_type: str,
        parents: list[str],
        *,
        file_id: str | None = None,
        size: int | None = None,
        can_edit: bool = True,
        video: tuple[int, int, int] | None = None,
        owner: str | None = None,
        shared_with_me: bool = False,
        visible: bool = True,
        can_add_children: bool | None = None,
        can_remove_children: bool | None = None,
    ) -> FakeDriveFile:
        self._counter += 1
        file_id = file_id or f"fake{self._counter:06d}"
        for parent in parents:
            if parent not in self.files or not self.files[parent].is_folder:
                raise KeyError(f"parent folder {parent!r} does not exist")
        moment = self._tick()
        file = FakeDriveFile(
            id=file_id, name=name, mime_type=mime_type, parents=list(parents),
            created_time=moment, modified_time=moment,
            size=None if mime_type == FOLDER_MIME else size, can_edit=can_edit, video=video,
            owner=owner, shared_with_me=shared_with_me, visible=visible,
            can_add_children=can_add_children, can_remove_children=can_remove_children,
        )
        self.files[file_id] = file
        return file

    def _tick(self) -> datetime:
        self._clock += timedelta(seconds=1)
        return self._clock

    def _touch(self, file: FakeDriveFile) -> None:
        file.modified_time = self._tick()

    def _record_change(self, file_id: str, *, removed: bool = False) -> None:
        self._changes.append({"changeType": "file", "fileId": file_id, "removed": removed})

    def _change_resource(self, record: dict[str, Any]) -> dict[str, Any]:
        file = self.files.get(record["fileId"])
        removed = record["removed"] or file is None
        change: dict[str, Any] = {
            "kind": "drive#change", "changeType": "file", "fileId": record["fileId"],
            "removed": removed, "time": _iso(self._clock),
        }
        if not removed and file is not None:
            change["file"] = self._resource(file)
        return change

    def _resource(self, file: FakeDriveFile) -> dict[str, Any]:
        resource: dict[str, Any] = {
            "kind": "drive#file",
            "id": file.id,
            "name": file.name,
            "mimeType": file.mime_type,
            "parents": list(file.parents),
            "trashed": file.trashed,
            "createdTime": _iso(file.created_time),
            "modifiedTime": _iso(file.modified_time),
            "webViewLink": (
                f"https://drive.google.com/drive/folders/{file.id}" if file.is_folder
                else f"https://drive.google.com/file/d/{file.id}/view"
            ),
            "capabilities": self._capabilities(file),
        }
        if not file.parents:
            del resource["parents"]  # Google omits parents it cannot show to the caller
        if self.omit_capabilities:
            del resource["capabilities"]
        if file.size is not None:
            resource["size"] = str(file.size)
        if file.has_thumbnail:
            resource["thumbnailLink"] = self.thumbnail_url(file.id)
        if file.video is not None:
            duration, width, height = file.video
            resource["videoMediaMetadata"] = {"durationMillis": str(duration), "width": width, "height": height}
        return resource

    @staticmethod
    def _capabilities(file: FakeDriveFile) -> dict[str, bool]:
        """What Drive reports for the connected account. ``canAddChildren`` and
        ``canRemoveChildren`` are always false for plain files (as in Google's API) and, for
        folders, follow ``canEdit`` unless overridden."""

        def child_right(override: bool | None) -> bool:
            if not file.is_folder:
                return False
            return file.can_edit if override is None else override

        return {
            "canEdit": file.can_edit,
            "canAddChildren": child_right(file.can_add_children),
            "canRemoveChildren": child_right(file.can_remove_children),
        }

    def _seen_by_account(self, file_id: str) -> bool:
        file = self.files.get(file_id)
        return file is None or file.visible

    def _matches(self, file: FakeDriveFile, query: str) -> bool:
        if file.id == "root" or not file.visible:
            return False
        for term in filter(None, (t.strip() for t in query.split(" and "))):
            for kind, pattern in _QUERY_TERMS:
                match = pattern.match(term)
                if match:
                    value = match.group("value")
                    break
            else:
                raise ValueError(term)
            if kind == "parent" and value not in file.parents:
                return False
            if kind == "shared_with_me" and file.shared_with_me != (value == "true"):
                return False
            if kind == "name_eq" and file.name != value:
                return False
            if kind == "mime_eq" and file.mime_type != value:
                return False
            if kind == "mime_contains" and value not in file.mime_type:
                return False
            if kind == "trashed" and file.trashed != (value == "true"):
                return False
        return True

    def _page_size(self, params: dict[str, str]) -> int:
        size = int(params["pageSize"]) if params.get("pageSize", "").isdigit() else 100
        return max(1, min(size, self.page_size_limit or 1000))

    @staticmethod
    def _offset(token: str | None) -> int | None:
        if not token:
            return 0
        match = re.fullmatch(r"offset-(\d+)", token)
        return int(match.group(1)) if match else None

    def _has_drive_flags(self, rest: str, params: dict[str, str]) -> bool:
        if params.get("supportsAllDrives") != "true":
            return False
        if rest in ("/files", "/changes"):
            return params.get("includeItemsFromAllDrives") == "true"
        return True

    def _authorized(self, request: httpx.Request) -> bool:
        header = request.headers.get("authorization", "")
        scheme, _, token = header.partition(" ")
        if scheme != "Bearer" or not token:
            return False
        return self.accepted_token is None or token == self.accepted_token

    def _next_failure(self, scope: str, path: str, request: httpx.Request) -> httpx.Response | None:
        for failure in self._failures:
            if not failure.applies(scope, path, request.url.params.get("alt") == "media"):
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
            error["errors"] = [{"domain": "global", "reason": reason, "message": message}]
        return httpx.Response(status, json={"error": error})

    @staticmethod
    def _json(
        body: dict[str, Any], params: dict[str, str], *, default_fields: str | None = None
    ) -> httpx.Response:
        mask = params.get("fields") or default_fields
        tree = _parse_fields(mask) if mask else None
        return httpx.Response(200, content=json.dumps(_prune(body, tree)).encode(),
                              headers={"content-type": "application/json; charset=UTF-8"})

