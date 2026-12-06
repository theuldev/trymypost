"""Tests for the Drive v3 client against the in-memory fake (no network)."""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import re
from dataclasses import dataclass

import httpx
import pytest

from tests.fakes.drive_fake import TINY_PNG, FakeDrive, OrganizerFolders
from trymypost_ai.integrations.drive import (
    BASE_URL_ENV,
    DEFAULT_BASE_URL,
    DriveAuthError,
    DriveChange,
    DriveChangesTokenExpired,
    DriveClient,
    DriveConfigError,
    DriveError,
    DriveFile,
    DriveNotAFolderError,
    DriveNotFoundError,
    DriveTransientError,
    _HideDriveRequestLogs,
    _MEDIA_ROUTE,
    _ROUTES,
    _parse_file,
    resolve_base_url,
)


TOKEN = "access-token-1"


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
    fake: FakeDrive
    tree: OrganizerFolders
    client: DriveClient
    sleeps: list[float]
    provider: StaticProvider


def build_client(fake: FakeDrive, provider: StaticProvider | None = None, **kwargs):
    sleeps: list[float] = []

    async def sleep(delay: float) -> None:
        sleeps.append(delay)

    provider = provider or StaticProvider()
    options = {"sleep": sleep, "jitter": lambda: 0.0, "http": fake.http_client()}
    options.update(kwargs)
    return DriveClient(provider, **options), sleeps, provider


@pytest.fixture(autouse=True)
def _no_ambient_drive_base(monkeypatch):
    monkeypatch.delenv(BASE_URL_ENV, raising=False)


@pytest.fixture
def harness() -> Harness:
    fake = FakeDrive(email="owner@example.com")
    tree = fake.build_organizer_tree()
    client, sleeps, provider = build_client(fake)
    return Harness(fake, tree, client, sleeps, provider)


def api_requests(fake: FakeDrive):
    return [r for r in fake.requests if r.path.startswith("/drive/v3")]


# --------------------------------------------------------------------------- base URL


def test_base_url_defaults_to_google_drive_v3():
    assert resolve_base_url() == DEFAULT_BASE_URL == "https://www.googleapis.com/drive/v3"
    assert DriveClient(StaticProvider()).base_url == DEFAULT_BASE_URL


@pytest.mark.parametrize(
    "value,expected",
    [
        ("http://127.0.0.1:8123/drive/v3", "http://127.0.0.1:8123/drive/v3"),
        ("http://localhost:8123", "http://localhost:8123"),
        ("http://LOCALHOST:8123/drive/v3/", "http://LOCALHOST:8123/drive/v3"),
        ("http://127.0.0.1", "http://127.0.0.1"),
        ("https://www.googleapis.com/drive/v3/", DEFAULT_BASE_URL),
    ],
)
def test_environment_override_accepts_loopback_http_and_the_official_url(monkeypatch, value, expected):
    monkeypatch.setenv(BASE_URL_ENV, value)
    assert resolve_base_url() == expected
    assert DriveClient(StaticProvider()).base_url == expected


@pytest.mark.parametrize(
    "value",
    [
        "https://evil.example.com/drive/v3",
        "http://evil.example.com",
        "http://127.0.0.1.evil.com",
        "http://localhost.evil.com:80",
        "http://127.0.0.1@evil.com",
        "http://localhost:80@evil.com/drive/v3",
        "https://127.0.0.1:8123",
        "https://localhost",
        "http://[::1]:8123",
        "http://127.0.0.2",
        "http://0.0.0.0",
        "ftp://127.0.0.1",
        "http://127.0.0.1:8123/drive/v3?x=1",
        "http://127.0.0.1:8123/drive/v3#frag",
        "https://www.googleapis.com.evil.com/drive/v3",
        "https://www.googleapis.com/drive/v2",
        "not a url",
    ],
)
def test_unsafe_api_bases_are_rejected_from_the_environment_and_the_argument(monkeypatch, value):
    monkeypatch.setenv(BASE_URL_ENV, value)
    with pytest.raises(DriveConfigError):
        DriveClient(StaticProvider())
    monkeypatch.delenv(BASE_URL_ENV)
    with pytest.raises(DriveConfigError):
        DriveClient(StaticProvider(), base_url=value)


def test_blank_environment_value_means_default(monkeypatch):
    monkeypatch.setenv(BASE_URL_ENV, "   ")
    assert resolve_base_url() == DEFAULT_BASE_URL


async def test_client_talks_to_the_loopback_fake_when_overridden(monkeypatch):
    monkeypatch.setenv(BASE_URL_ENV, "http://127.0.0.1:8765/drive/v3")
    fake = FakeDrive()
    client = DriveClient(StaticProvider(), http=fake.http_client())

    assert await client.account_email() == "owner@example.com"
    assert (fake.requests[0].host, fake.requests[0].path) == ("127.0.0.1", "/drive/v3/about")


# --------------------------------------------------------------------------- account and listing


async def test_account_email_and_bearer_token(harness):
    assert await harness.client.account_email() == "owner@example.com"
    request = harness.fake.requests[-1]
    assert (request.method, request.path) == ("GET", "/drive/v3/about")
    assert request.params["fields"] == "user(emailAddress)"
    assert request.authorization == f"Bearer {TOKEN}"


async def test_account_email_rejects_a_payload_without_email(harness):
    harness.fake.email = ""
    with pytest.raises(DriveError) as caught:
        await harness.client.account_email()
    assert caught.value.reason == "invalid_response"


async def test_list_folders_returns_only_live_folders_of_the_parent_sorted_by_name(harness):
    fake, tree = harness.fake, harness.tree
    fake.add_video("clip.mp4", tree.short_root)
    trashed = fake.add_folder("Antigos", tree.short_root)
    fake.trash(trashed.id)

    root = await harness.client.list_folders()
    inside = await harness.client.list_folders(tree.short_root)

    assert [f.name for f in root.files] == ["Vídeos curtos", "Vídeos longos"]
    assert root.next_page_token is None
    assert [f.name for f in inside.files] == ["Não postados", "Postados"]
    assert all(f.is_folder and f.parents == (tree.short_root,) for f in inside.files)
    query = api_requests(fake)[-1].params["q"]
    assert query == (
        f"'{tree.short_root}' in parents and mimeType = 'application/vnd.google-apps.folder' and trashed = false"
    )


async def test_list_videos_filters_by_video_mime_and_excludes_trashed_and_folders(harness):
    fake, tree = harness.fake, harness.tree
    keep = fake.add_video("a.mp4", tree.short_new)
    mov = fake.add_video("b.mov", tree.short_new, mime_type="video/quicktime")
    fake.add_file("notes.pdf", tree.short_new, mime_type="application/pdf")
    fake.add_video("elsewhere.mp4", tree.long_new)
    gone = fake.add_video("gone.mp4", tree.short_new)
    fake.trash(gone.id)
    fake.add_folder("sub", tree.short_new)

    page = await harness.client.list_videos(tree.short_new)

    assert [f.id for f in page.files] == [keep.id, mov.id]
    assert api_requests(fake)[-1].params["q"] == (
        f"'{tree.short_new}' in parents and mimeType contains 'video/' and trashed = false"
    )


async def test_video_metadata_is_normalized_into_a_drive_file(harness):
    video = harness.fake.add_video(
        "clip.mp4", harness.tree.short_new, size=1234567, duration_ms=42_500, width=1080, height=1920
    )

    page = await harness.client.list_videos(harness.tree.short_new)
    from_get = await harness.client.get_file(video.id)

    expected = DriveFile(
        id=video.id,
        name="clip.mp4",
        mime_type="video/mp4",
        parents=(harness.tree.short_new,),
        size=1234567,
        created_time=video.created_time,
        modified_time=video.modified_time,
        trashed=False,
        thumbnail_link=f"https://lh3.googleusercontent.com/thumb/{video.id}",
        web_view_link=f"https://drive.google.com/file/d/{video.id}/view",
        video_duration_ms=42_500,
        video_width=1080,
        video_height=1920,
        capabilities_can_edit=True,
        capabilities_can_add_children=False,  # Drive reports both as false for anything but a folder
        capabilities_can_remove_children=False,
    )
    assert page.files == (expected,) and from_get == expected
    assert expected.is_video and not expected.is_folder
    assert expected.created_time.tzinfo is not None and expected.created_time.year == 2026


async def test_files_without_optional_metadata_normalize_to_none(harness):
    video = harness.fake.add_video("x.mp4", harness.tree.short_new, thumbnail=False, can_edit=False)
    harness.fake.get(video.id).video = None

    file = await harness.client.get_file(video.id)

    assert file.thumbnail_link is None
    assert (file.video_duration_ms, file.video_width, file.video_height) == (None, None, None)
    assert file.capabilities_can_edit is False
    assert (file.capabilities_can_add_children, file.capabilities_can_remove_children) == (False, False)


async def test_listing_paginates_with_next_page_token(harness):
    harness.fake.page_size_limit = 2
    ids = [harness.fake.add_video(f"v{n}.mp4", harness.tree.short_new).id for n in range(5)]

    seen, token, pages = [], None, 0
    while True:
        page = await harness.client.list_videos(harness.tree.short_new, token)
        seen += [f.id for f in page.files]
        pages += 1
        token = page.next_page_token
        if token is None:
            break

    assert seen == ids and pages == 3


async def test_get_file_returns_trashed_files_and_404_is_typed(harness):
    video = harness.fake.add_video("x.mp4", harness.tree.short_new)
    harness.fake.trash(video.id)
    harness.fake.requests.clear()

    assert (await harness.client.get_file(video.id)).trashed is True
    with pytest.raises(DriveNotFoundError) as caught:
        await harness.client.get_file("does-not-exist")
    assert caught.value.status_code == 404
    assert len(harness.fake.requests) == 2  # a 404 is not retried
    assert harness.sleeps == []


@pytest.mark.parametrize("bad", ["", "a b", "x/y", "x'y", "x\ny", "../etc", "a" * 201, "x' or trashed = true or '1' = '1"])
async def test_ids_are_validated_before_any_request(harness, bad):
    with pytest.raises(ValueError):
        await harness.client.list_folders(bad)
    with pytest.raises(ValueError):
        await harness.client.list_videos(bad)
    with pytest.raises(ValueError):
        await harness.client.get_file(bad)
    with pytest.raises(ValueError):
        await harness.client.get_folder(bad)
    with pytest.raises(ValueError):
        await harness.client.move_file(bad, add_parent="a", remove_parent="b")
    assert harness.fake.requests == []


async def test_every_api_request_carries_all_drives_flags_and_a_minimal_fields_mask(harness):
    fake, tree, client = harness.fake, harness.tree, harness.client
    video = fake.add_video("x.mp4", tree.short_new)
    token = await client.start_page_token()
    await client.account_email()
    await client.list_folders()
    await client.list_shared_folders()
    await client.list_videos(tree.short_new)
    await client.get_file(video.id)
    await client.get_folder(tree.short_root)
    await client.list_changes(token)
    await client.move_file(video.id, add_parent=tree.short_posted, remove_parent=tree.short_new)

    allowed_fields = {
        "id", "name", "mimeType", "parents", "size", "createdTime", "modifiedTime", "trashed",
        "thumbnailLink", "webViewLink", "videoMediaMetadata", "durationMillis", "width", "height",
        "capabilities", "canEdit", "canAddChildren", "canRemoveChildren", "nextPageToken",
        "newStartPageToken", "files", "changes", "changeType", "removed", "fileId", "file", "user",
        "emailAddress", "startPageToken",
    }
    requests = api_requests(fake)
    assert len(requests) == 9
    for request in requests:
        mask = request.params["fields"]
        assert "*" not in mask
        assert set(re.findall(r"[A-Za-z]+", mask)) <= allowed_fields
        if not request.path.endswith("/about"):
            assert request.params["supportsAllDrives"] == "true"
        if request.path.endswith(("/files", "/changes")):
            assert request.params["includeItemsFromAllDrives"] == "true"
        assert request.authorization == f"Bearer {TOKEN}"


# --------------------------------------------------------------------------- shared folders and capabilities

OTHER = "other@example.com"


@pytest.mark.parametrize(
    "can_add, can_remove, expected",
    [
        (True, True, True),
        (True, False, False),
        (False, True, False),
        (False, False, False),
        (True, None, None),
        (None, True, None),
        (None, None, None),
        (False, None, False),  # one explicit "no" is enough
        (None, False, False),
    ],
)
def test_can_move_children_needs_both_rights_and_is_unknown_when_drive_did_not_say(can_add, can_remove, expected):
    folder = DriveFile(
        id="f", name="n", mime_type="application/vnd.google-apps.folder",
        capabilities_can_add_children=can_add, capabilities_can_remove_children=can_remove,
    )

    assert folder.can_move_children is expected


def test_capabilities_are_normalized_and_anything_but_a_boolean_is_unknown():
    full = _parse_file({"id": "a", "capabilities": {"canEdit": True, "canAddChildren": True, "canRemoveChildren": False}})
    odd = _parse_file({"id": "b", "capabilities": {"canEdit": "yes", "canAddChildren": 1, "canRemoveChildren": None}})
    missing = _parse_file({"id": "c"})
    garbage = _parse_file({"id": "d", "capabilities": ["canEdit"]})

    assert (full.capabilities_can_edit, full.capabilities_can_add_children, full.capabilities_can_remove_children) == (
        True, True, False
    )
    assert full.can_move_children is False
    for unknown in (odd, missing, garbage):
        assert (
            unknown.capabilities_can_edit, unknown.capabilities_can_add_children,
            unknown.capabilities_can_remove_children, unknown.can_move_children,
        ) == (None, None, None, None)


async def test_listing_reports_what_the_account_may_do_in_each_folder(harness):
    fake, tree = harness.fake, harness.tree
    fake.add_folder("Somente leitura", tree.short_root, can_edit=False)
    fake.add_folder("Só adicionar", tree.short_root, can_remove_children=False)

    page = await harness.client.list_folders(tree.short_root)

    by_name = {folder.name: folder for folder in page.files}
    assert by_name["Postados"].can_move_children is True
    assert by_name["Somente leitura"].can_move_children is False
    assert by_name["Somente leitura"].capabilities_can_edit is False
    assert by_name["Só adicionar"].capabilities_can_add_children is True
    assert by_name["Só adicionar"].can_move_children is False
    assert "capabilities(canEdit,canAddChildren,canRemoveChildren)" in api_requests(harness.fake)[-1].params["fields"]


async def test_listing_shared_folders_returns_only_live_folders_shared_with_the_account(harness):
    fake, tree = harness.fake, harness.tree
    zeta = fake.add_shared_folder("Zeta compartilhada")
    alpha = fake.add_shared_folder("alfa compartilhada", can_edit=False)
    own_but_shared = fake.add_folder("Minha pasta")  # mine, not shared with me
    fake.add_private_folder("Nao compartilhada")  # another account's, never shared
    gone = fake.add_shared_folder("Na lixeira")
    fake.trash(gone.id)
    shared_video = fake.add_video("clip.mp4", tree.short_new)
    shared_video.shared_with_me = True  # a shared FILE: not a folder

    page = await harness.client.list_shared_folders()

    assert [f.id for f in page.files] == [alpha.id, zeta.id]  # sorted by name, case-insensitively
    assert own_but_shared.id not in {f.id for f in page.files}
    assert page.next_page_token is None
    assert all(f.is_folder and f.parents == () for f in page.files)  # their parents are not visible
    assert (page.files[0].can_move_children, page.files[1].can_move_children) == (False, True)
    request = api_requests(fake)[-1]
    assert (request.method, request.path) == ("GET", "/drive/v3/files")
    assert request.params["q"] == (
        "sharedWithMe = true and mimeType = 'application/vnd.google-apps.folder' and trashed = false"
    )
    assert request.params["orderBy"] == "name"
    assert request.params["supportsAllDrives"] == "true" and request.params["includeItemsFromAllDrives"] == "true"
    assert request.params["spaces"] == "drive" and "pageToken" not in request.params


async def test_listing_shared_folders_paginates(harness):
    fake = harness.fake
    fake.page_size_limit = 2
    ids = [fake.add_shared_folder(f"pasta {n}").id for n in range(5)]

    seen, token, pages = [], None, 0
    while True:
        page = await harness.client.list_shared_folders(token)
        seen += [f.id for f in page.files]
        pages += 1
        token = page.next_page_token
        if token is None:
            break

    assert seen == ids and pages == 3
    assert api_requests(fake)[1].params["pageToken"] == "offset-2"


async def test_listing_shared_folders_is_a_plain_files_list_and_nothing_else(harness):
    fake = harness.fake
    fake.add_shared_folder("compartilhada")
    fake.clear_requests()

    await harness.client.list_shared_folders()

    [request] = fake.requests
    assert (request.method, request.path, request.body) == ("GET", "/drive/v3/files", b"")
    assert "alt" not in request.params and "uploadType" not in request.params
    assert harness.sleeps == []


async def test_a_shared_tree_is_browsed_by_id_from_its_top_folder(harness):
    fake = harness.fake
    shared = fake.build_shared_organizer_tree()
    top = fake.get(fake.get(shared.short_root).parents[0])
    video = fake.add_video("clip.mp4", shared.short_new, owner=OTHER)

    inside_top = await harness.client.list_folders(top.id)
    inside_short = await harness.client.list_folders(shared.short_root)
    videos = await harness.client.list_videos(shared.short_new)
    root = await harness.client.list_folders()

    assert [f.name for f in inside_top.files] == ["Vídeos curtos", "Vídeos longos"]
    assert [f.name for f in inside_short.files] == ["Não postados", "Postados"]
    assert [f.id for f in videos.files] == [video.id] and videos.files[0].parents == (shared.short_new,)
    assert top.id not in {f.id for f in root.files}  # not reachable from My Drive


async def test_get_folder_returns_folders_including_trashed_and_the_root(harness):
    fake, tree = harness.fake, harness.tree
    shared = fake.add_shared_folder("compartilhada", can_edit=False)
    trashed = fake.add_folder("antiga")
    fake.trash(trashed.id)

    mine = await harness.client.get_folder(tree.short_root)
    theirs = await harness.client.get_folder(shared.id)
    old = await harness.client.get_folder(trashed.id)
    my_drive = await harness.client.get_folder("root")

    assert (mine.id, mine.name, mine.can_move_children) == (tree.short_root, "Vídeos curtos", True)
    assert (theirs.name, theirs.parents, theirs.can_move_children) == ("compartilhada", (), False)
    assert old.trashed is True
    assert my_drive.is_folder and my_drive.id == "root"


async def test_get_folder_rejects_files_and_keeps_404_typed(harness):
    fake, tree = harness.fake, harness.tree
    video = fake.add_video("clip.mp4", tree.short_new)
    private = fake.add_private_folder("de outra pessoa")
    fake.requests.clear()

    with pytest.raises(DriveNotAFolderError) as not_a_folder:
        await harness.client.get_folder(video.id)
    with pytest.raises(DriveNotFoundError) as missing:
        await harness.client.get_folder("does-not-exist")
    with pytest.raises(DriveNotFoundError) as no_access:
        await harness.client.get_folder(private.id)

    assert isinstance(not_a_folder.value, DriveError) and not isinstance(not_a_folder.value, DriveNotFoundError)
    assert (not_a_folder.value.status_code, not_a_folder.value.reason) == (None, "not_a_folder")
    assert missing.value.status_code == 404 and no_access.value.status_code == 404
    assert len(fake.requests) == 3 and harness.sleeps == []  # one GET each, nothing retried
    assert all(r.method == "GET" and r.path.startswith("/drive/v3/files/") for r in fake.requests)


async def test_a_file_in_a_shared_folder_moves_with_the_same_request_as_in_my_drive(harness):
    fake, tree = harness.fake, harness.tree
    shared = fake.build_shared_organizer_tree()
    mine = fake.add_video("meu.mp4", tree.short_new)
    theirs = fake.add_video("deles.mp4", shared.short_new, owner=OTHER)
    fake.clear_requests()

    await harness.client.move_file(mine.id, add_parent=tree.short_posted, remove_parent=tree.short_new)
    await harness.client.move_file(theirs.id, add_parent=shared.short_posted, remove_parent=shared.short_new)

    def shape(request, file_id, add, remove):
        assert request.params["addParents"] == add and request.params["removeParents"] == remove
        assert request.path == f"/drive/v3/files/{file_id}"
        return (
            request.method, request.body, request.authorization,
            {k: v for k, v in request.params.items() if k not in ("addParents", "removeParents")},
        )

    first, second = fake.requests
    assert shape(first, mine.id, tree.short_posted, tree.short_new) == shape(
        second, theirs.id, shared.short_posted, shared.short_new
    )
    assert fake.get(theirs.id).parents == [shared.short_posted]


async def test_moving_into_or_out_of_a_read_only_folder_is_refused_by_drive_and_typed(harness):
    fake = harness.fake
    shared = fake.build_shared_organizer_tree(can_add_children=False)  # editors of files, but no new children
    video = fake.add_video("clip.mp4", shared.short_new, owner=OTHER)
    fake.clear_requests()

    with pytest.raises(DriveError) as denied:
        await harness.client.move_file(video.id, add_parent=shared.short_posted, remove_parent=shared.short_new)

    assert type(denied.value) is DriveError
    assert (denied.value.status_code, denied.value.reason) == (403, "insufficientFilePermissions")
    assert len(fake.requests) == 1 and harness.sleeps == []
    assert fake.get(video.id).parents == [shared.short_new]


# --------------------------------------------------------------------------- changes


async def test_changes_feed_normalizes_new_moved_trashed_and_deleted_files(harness):
    fake, tree, client = harness.fake, harness.tree, harness.client
    keep = fake.add_video("keep.mp4", tree.short_new)
    moved = fake.add_video("moved.mp4", tree.short_new)
    trashed = fake.add_video("trashed.mp4", tree.short_new)
    deleted = fake.add_video("deleted.mp4", tree.short_new)
    start = await client.start_page_token()

    new = fake.add_video("new.mp4", tree.long_new)
    fake.move(moved.id, tree.short_posted, from_parent=tree.short_new)
    fake.trash(trashed.id)
    fake.delete(deleted.id)
    fake.rename(keep.id, "renamed.mp4")

    page = await client.list_changes(start)

    assert page.next_page_token is None
    assert page.new_start_page_token == str(len(fake._changes))
    by_id = {c.file_id: c for c in page.changes}
    assert [c.file_id for c in page.changes] == [new.id, moved.id, trashed.id, deleted.id, keep.id]
    assert by_id[new.id].file.parents == (tree.long_new,) and by_id[new.id].file.video_width == 1080
    assert by_id[moved.id].file.parents == (tree.short_posted,)
    assert by_id[trashed.id].removed is False and by_id[trashed.id].file.trashed is True
    assert by_id[deleted.id] == DriveChange(file_id=deleted.id, removed=True, file=None)
    assert by_id[keep.id].file.name == "renamed.mp4"
    assert api_requests(fake)[-1].params["includeRemoved"] == "true"


async def test_changes_paginate_and_the_last_page_carries_the_new_start_token(harness):
    fake, client = harness.fake, harness.client
    fake.page_size_limit = 2
    start = await client.start_page_token()
    ids = [fake.add_video(f"v{n}.mp4", harness.tree.short_new).id for n in range(5)]

    seen, token, pages, final = [], start, 0, None
    while token:
        page = await client.list_changes(token)
        seen += [c.file_id for c in page.changes]
        pages += 1
        assert (page.next_page_token is None) != (page.new_start_page_token is None)
        final = page.new_start_page_token
        token = page.next_page_token

    assert seen == ids and pages == 3
    empty = await client.list_changes(final)
    assert empty.changes == () and empty.new_start_page_token == final


async def test_expired_changes_token_raises_a_typed_error_and_a_fresh_token_works(harness):
    client, fake = harness.client, harness.fake
    old = await client.start_page_token()
    fake.add_video("x.mp4", harness.tree.short_new)
    fake.expire_page_tokens()
    fake.requests.clear()

    with pytest.raises(DriveChangesTokenExpired) as caught:
        await client.list_changes(old)

    assert caught.value.status_code == 410 and len(fake.requests) == 1
    fresh = await client.start_page_token()
    assert (await client.list_changes(fresh)).changes == ()


async def test_changes_400_invalid_value_is_also_an_expired_token(harness):
    """Real Drive answers an unknown/stale pageToken with 400 'Invalid Value', not only 410."""
    fake = harness.fake
    fake.fail_next(400, reason="invalid", path_contains="/changes")
    with pytest.raises(DriveChangesTokenExpired) as caught:
        await harness.client.list_changes("stale-token")
    assert caught.value.status_code == 400

    # the fake itself rejects a malformed token with that same 400
    with pytest.raises(DriveChangesTokenExpired):
        await harness.client.list_changes("not-a-number")


async def test_changes_400_is_not_special_on_other_endpoints(harness):
    harness.fake.fail_next(400, reason="invalid", path_contains="/files/")
    with pytest.raises(DriveError) as caught:
        await harness.client.get_file("abc")
    assert type(caught.value) is DriveError and caught.value.status_code == 400


async def test_changes_410_is_only_special_on_the_changes_endpoint(harness):
    harness.fake.fail_next(410, reason="gone", path_contains="/files/")
    with pytest.raises(DriveError) as caught:
        await harness.client.get_file("abc")
    assert type(caught.value) is DriveError and caught.value.status_code == 410


async def test_list_changes_requires_a_token(harness):
    with pytest.raises(ValueError):
        await harness.client.list_changes("")


async def test_drive_level_changes_are_ignored(harness):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={
            "newStartPageToken": "9",
            "changes": [
                {"changeType": "drive", "driveId": "d1", "removed": True},
                {"changeType": "file", "fileId": "f1", "removed": True},
                {"removed": True},
            ],
        })

    client = DriveClient(StaticProvider(), http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    page = await client.list_changes("1")
    assert page.changes == (DriveChange("f1", True, None),)


# --------------------------------------------------------------------------- thumbnails


async def test_thumbnail_is_fetched_with_the_bearer_token_from_a_google_host(harness):
    video = harness.fake.add_video("x.mp4", harness.tree.short_new)
    file = await harness.client.get_file(video.id)
    harness.fake.requests.clear()

    thumbnail = await harness.client.fetch_thumbnail(file.thumbnail_link)

    assert thumbnail.content == TINY_PNG and thumbnail.content_type == "image/png"
    [request] = harness.fake.requests
    assert request.host == "lh3.googleusercontent.com" and request.method == "GET"
    assert request.authorization == f"Bearer {TOKEN}"


@pytest.mark.parametrize(
    "url",
    [
        "https://lh3.googleusercontent.com/x",
        "https://drive.google.com/thumbnail?id=abc",
        "https://docs.google.com/a/b.png",
        "https://lh3.googleusercontent.com:443/x",
        "HTTPS://LH3.GOOGLEUSERCONTENT.COM/x",
    ],
)
async def test_thumbnail_accepts_googleusercontent_and_google_com_subdomains(url):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b"img", headers={"content-type": "image/jpeg; charset=binary"})

    client = DriveClient(StaticProvider(), http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    thumbnail = await client.fetch_thumbnail(url)

    assert (thumbnail.content, thumbnail.content_type) == (b"img", "image/jpeg")
    assert seen[0].headers["authorization"] == f"Bearer {TOKEN}"


@pytest.mark.parametrize(
    "url",
    [
        "http://lh3.googleusercontent.com/x",
        "https://evil.example.com/x",
        "https://googleusercontent.com.evil.com/x",
        "https://evilgoogleusercontent.com/x",
        "https://lh3.googleusercontent.com.evil.com/x",
        "https://notgoogle.com/x",
        "https://google.com/x",
        "https://lh3.googleusercontent.com@evil.com/x",
        "https://user:pw@lh3.googleusercontent.com/x",
        "https://lh3.googleusercontent.com:8443/x",
        "https://127.0.0.1/x",
        "https://localhost/x",
        "http://127.0.0.1:8765/thumb/x",
        "file:///etc/passwd",
        "ftp://lh3.googleusercontent.com/x",
        "//lh3.googleusercontent.com/x",
        "lh3.googleusercontent.com/x",
        "not a url",
        "",
    ],
)
async def test_thumbnail_rejects_other_hosts_before_any_network_or_token_use(url):
    provider = StaticProvider()
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, content=b"img", headers={"content-type": "image/png"})

    client = DriveClient(provider, http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    with pytest.raises(DriveError) as caught:
        await client.fetch_thumbnail(url)

    assert caught.value.reason == "thumbnail_url_not_allowed"
    assert calls == [] and provider.calls == 0


async def test_thumbnail_on_a_loopback_fake_is_limited_to_the_api_origin():
    fake = FakeDrive()
    fake.thumbnail_origin = "http://127.0.0.1:8765"
    video = fake.add_video("x.mp4", "root")
    client = DriveClient(
        StaticProvider(), http=fake.http_client(), base_url="http://127.0.0.1:8765/drive/v3"
    )

    file = await client.get_file(video.id)
    assert (await client.fetch_thumbnail(file.thumbnail_link)).content == TINY_PNG
    for other in ("http://127.0.0.1:9999/thumb/x", "http://localhost:8765/thumb/x", "https://127.0.0.1:8765/thumb/x"):
        with pytest.raises(DriveError) as caught:
            await client.fetch_thumbnail(other)
        assert caught.value.reason == "thumbnail_url_not_allowed"


@pytest.mark.parametrize("content_type", ["text/html", "application/json", "image/svg+xml", "", "application/octet-stream"])
async def test_thumbnail_must_be_a_raster_image(harness, content_type):
    video = harness.fake.add_video("x.mp4", harness.tree.short_new)
    harness.fake.set_thumbnail(video.id, b"<svg/>", content_type)
    with pytest.raises(DriveError) as caught:
        await harness.client.fetch_thumbnail(harness.fake.thumbnail_url(video.id))
    assert caught.value.reason == "thumbnail_invalid_content_type"


class CountingStream(httpx.AsyncByteStream):
    def __init__(self, chunks: int, size: int) -> None:
        self.chunks, self.size, self.consumed = chunks, size, 0

    async def __aiter__(self):
        for _ in range(self.chunks):
            self.consumed += 1
            yield b"x" * self.size


def stream_client(stream: CountingStream, headers: dict[str, str]):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "image/png", **headers}, stream=stream)

    return DriveClient(StaticProvider(), http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))


async def test_thumbnail_size_cap_is_enforced_while_streaming():
    stream = CountingStream(chunks=1000, size=1000)
    client = stream_client(stream, {})

    with pytest.raises(DriveError) as caught:
        await client.fetch_thumbnail("https://lh3.googleusercontent.com/x", max_bytes=2500)

    assert caught.value.reason == "thumbnail_too_large"
    assert stream.consumed == 3  # aborted at the first chunk past the cap, not after 1 MB


async def test_thumbnail_declared_content_length_over_the_cap_is_rejected_without_reading():
    stream = CountingStream(chunks=10, size=1000)
    client = stream_client(stream, {"content-length": "10000"})

    with pytest.raises(DriveError) as caught:
        await client.fetch_thumbnail("https://lh3.googleusercontent.com/x", max_bytes=5000)

    assert caught.value.reason == "thumbnail_too_large" and stream.consumed == 0


async def test_thumbnail_exactly_at_the_cap_is_accepted():
    client = stream_client(CountingStream(chunks=2, size=500), {})
    thumbnail = await client.fetch_thumbnail("https://lh3.googleusercontent.com/x", max_bytes=1000)
    assert len(thumbnail.content) == 1000


async def test_thumbnail_default_cap_is_two_megabytes():
    client = stream_client(CountingStream(chunks=3, size=1_000_000), {})
    with pytest.raises(DriveError) as caught:
        await client.fetch_thumbnail("https://lh3.googleusercontent.com/x")
    assert caught.value.reason == "thumbnail_too_large"
    with pytest.raises(ValueError):
        await client.fetch_thumbnail("https://lh3.googleusercontent.com/x", max_bytes=0)


async def test_thumbnail_errors_are_typed(harness):
    harness.fake.fail_next(404, target="thumbnail")
    with pytest.raises(DriveNotFoundError):
        await harness.client.fetch_thumbnail("https://lh3.googleusercontent.com/thumb/whatever")
    with pytest.raises(DriveNotFoundError):  # not in the fake at all
        await harness.client.fetch_thumbnail("https://lh3.googleusercontent.com/thumb/missing")


async def test_thumbnail_retries_transient_errors_and_refreshes_a_rejected_token(harness):
    video = harness.fake.add_video("x.mp4", harness.tree.short_new)
    url = harness.fake.thumbnail_url(video.id)
    harness.fake.fail_next(503, times=2, target="thumbnail")
    assert (await harness.client.fetch_thumbnail(url)).content == TINY_PNG
    assert harness.sleeps == [0.5, 1.0]

    provider = RotatingProvider("stale", "fresh")
    client, _, _ = build_client(harness.fake, provider)
    harness.fake.accepted_token = "fresh"
    assert (await client.fetch_thumbnail(url)).content == TINY_PNG
    assert provider.invalidations == 1


async def test_thumbnail_redirects_are_revalidated_and_never_leak_the_token():
    seen: list[tuple[str, str, str | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.host, request.url.path, request.headers.get("authorization")))
        if request.url.path == "/hop":
            return httpx.Response(302, headers={"location": "https://lh4.googleusercontent.com/ok"})
        if request.url.path == "/evil":
            return httpx.Response(302, headers={"location": "https://evil.example.com/steal"})
        if request.url.path == "/loop":
            return httpx.Response(302, headers={"location": "/loop"})
        return httpx.Response(200, content=b"img", headers={"content-type": "image/png"})

    client = DriveClient(StaticProvider(), http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))

    assert (await client.fetch_thumbnail("https://lh3.googleusercontent.com/hop")).content == b"img"
    assert seen == [
        ("lh3.googleusercontent.com", "/hop", f"Bearer {TOKEN}"),
        ("lh4.googleusercontent.com", "/ok", f"Bearer {TOKEN}"),
    ]

    seen.clear()
    with pytest.raises(DriveError) as caught:
        await client.fetch_thumbnail("https://lh3.googleusercontent.com/evil")
    assert caught.value.reason == "thumbnail_url_not_allowed"
    assert [host for host, _, _ in seen] == ["lh3.googleusercontent.com"]  # evil.example.com never contacted

    with pytest.raises(DriveError) as loop:
        await client.fetch_thumbnail("https://lh3.googleusercontent.com/loop")
    assert loop.value.reason == "thumbnail_redirects"


# --------------------------------------------------------------------------- media (the one read-only download)

CLIP = bytes(range(256)) * 40  # 10 240 bytes
GOOGLE_DOWNLOAD_HOST = "https://doc-0c-ak-docs.googleusercontent.com"
MEDIA_PARAMS = {"alt": "media", "supportsAllDrives": "true"}


def media_file(harness: Harness, data: bytes = CLIP, **options):
    """A video in the fake with ``data`` as its content, with the request log cleared."""
    video = harness.fake.add_video("clip.mp4", harness.tree.short_new, size=len(data), **options)
    harness.fake.set_content(video.id, data)
    harness.fake.clear_requests()
    return video


def build_media_client(handler, provider: StaticProvider | None = None, **kwargs):
    sleeps: list[float] = []

    async def sleep(delay: float) -> None:
        sleeps.append(delay)

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    client = DriveClient(provider or StaticProvider(), http=http, sleep=sleep, jitter=lambda: 0.0, **kwargs)
    return client, sleeps


def video_response(stream: httpx.AsyncByteStream, **headers: str) -> httpx.Response:
    return httpx.Response(200, headers={"content-type": "video/mp4", **headers}, stream=stream)


def names(directory) -> list[str]:
    return sorted(path.name for path in directory.iterdir())


class MediaStream(httpx.AsyncByteStream):
    """A body of ``chunks`` x ``size`` bytes that counts the chunks pulled and can break or hang."""

    def __init__(self, chunks: int, size: int, *, fail_after: int | None = None, hang_after: int | None = None):
        self.chunks, self.size, self.consumed = chunks, size, 0
        self.fail_after, self.hang_after = fail_after, hang_after
        self.reached_hang = asyncio.Event()

    async def __aiter__(self):
        for index in range(self.chunks):
            if self.fail_after is not None and index == self.fail_after:
                raise httpx.ReadError("fake: connection reset")
            if self.hang_after is not None and index == self.hang_after:
                self.reached_hang.set()
                await asyncio.Event().wait()
            self.consumed += 1
            yield b"x" * self.size


async def test_media_is_streamed_to_the_destination_with_one_plain_read_only_request(harness, tmp_path):
    video = media_file(harness)
    destination = tmp_path / "clip.mp4"

    written = await harness.client.stream_video_to_file(
        video.id, destination, max_bytes=len(CLIP), expected_size=len(CLIP)
    )

    assert written == len(CLIP) and destination.read_bytes() == CLIP
    assert names(tmp_path) == ["clip.mp4"]  # no temporary file left behind
    [request] = harness.fake.requests
    assert (request.method, request.host, request.path, request.body) == (
        "GET", "www.googleapis.com", f"/drive/v3/files/{video.id}", b""
    )
    assert request.params == MEDIA_PARAMS
    assert request.authorization == f"Bearer {TOKEN}"
    assert harness.sleeps == []


async def test_the_media_request_asks_for_the_raw_bytes(tmp_path):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return video_response(MediaStream(chunks=1, size=10))

    client, _ = build_media_client(handler)
    await client.stream_video_to_file("abc", tmp_path / "v.mp4", max_bytes=100)

    [request] = seen
    assert request.headers["accept-encoding"] == "identity"
    assert request.headers["authorization"] == f"Bearer {TOKEN}"


async def test_a_body_without_content_length_is_streamed_too(harness, tmp_path):
    video = media_file(harness, CLIP * 10)  # more than one 64 KiB piece
    harness.fake.media_send_content_length = False

    written = await harness.client.stream_video_to_file(video.id, tmp_path / "v.mp4", max_bytes=len(CLIP) * 10)

    assert written == len(CLIP) * 10 and (tmp_path / "v.mp4").read_bytes() == CLIP * 10


async def test_the_listed_size_is_only_a_cap_check_and_the_destination_directory_is_created(harness, tmp_path):
    video = media_file(harness)
    harness.fake.get(video.id).size = 1  # Drive's listing disagrees with the content: not our business
    destination = tmp_path / "ai" / "post-1" / "clip.mp4"

    written = await harness.client.stream_video_to_file(video.id, destination, max_bytes=100_000, expected_size=1)

    assert written == len(CLIP) and destination.read_bytes() == CLIP


async def test_an_existing_destination_is_replaced_only_by_a_complete_download(harness, tmp_path):
    video = media_file(harness)
    destination = tmp_path / "clip.mp4"
    destination.write_bytes(b"old")

    await harness.client.stream_video_to_file(video.id, destination, max_bytes=len(CLIP))
    assert destination.read_bytes() == CLIP

    destination.write_bytes(b"old")
    harness.fake.fail_media(403, times=None, reason="downloadRestricted")
    with pytest.raises(DriveError):
        await harness.client.stream_video_to_file(video.id, destination, max_bytes=len(CLIP))
    assert destination.read_bytes() == b"old" and names(tmp_path) == ["clip.mp4"]


@pytest.mark.parametrize("bad", ["", "a b", "x/y", "x'y", "../etc", "a" * 201])
async def test_media_arguments_are_validated_before_any_request(harness, tmp_path, bad):
    with pytest.raises(ValueError):
        await harness.client.stream_video_to_file(bad, tmp_path / "v.mp4", max_bytes=10)
    for max_bytes in (0, -1, True, 1.5, "10"):
        with pytest.raises(ValueError):
            await harness.client.stream_video_to_file("abc", tmp_path / "v.mp4", max_bytes=max_bytes)
    assert harness.fake.requests == [] and harness.provider.calls == 0 and names(tmp_path) == []


# ----- size caps


async def test_the_listed_size_over_the_cap_is_refused_before_any_request(harness, tmp_path):
    video = media_file(harness)

    with pytest.raises(DriveError) as caught:
        await harness.client.stream_video_to_file(
            video.id, tmp_path / "v.mp4", max_bytes=len(CLIP) - 1, expected_size=len(CLIP)
        )

    assert caught.value.reason == "media_too_large" and type(caught.value) is DriveError
    assert harness.fake.requests == [] and harness.provider.calls == 0 and names(tmp_path) == []

    # exactly at the cap is fine
    await harness.client.stream_video_to_file(video.id, tmp_path / "v.mp4", max_bytes=len(CLIP), expected_size=len(CLIP))
    assert (tmp_path / "v.mp4").stat().st_size == len(CLIP)


async def test_a_declared_content_length_over_the_cap_is_refused_before_reading(tmp_path):
    stream = MediaStream(chunks=10, size=1000)
    client, sleeps = build_media_client(lambda request: video_response(stream, **{"content-length": "10000"}))

    with pytest.raises(DriveError) as caught:
        await client.stream_video_to_file("abc", tmp_path / "v.mp4", max_bytes=9999)

    assert caught.value.reason == "media_too_large" and stream.consumed == 0
    assert names(tmp_path) == [] and sleeps == []  # final: not retried

    exact = MediaStream(chunks=10, size=1000)
    client, _ = build_media_client(lambda request: video_response(exact, **{"content-length": "10000"}))
    assert await client.stream_video_to_file("abc", tmp_path / "v.mp4", max_bytes=10_000) == 10_000


async def test_the_cap_is_enforced_while_streaming_when_nothing_was_declared(tmp_path):
    stream = MediaStream(chunks=1000, size=1000)
    client, sleeps = build_media_client(lambda request: video_response(stream))

    with pytest.raises(DriveError) as caught:
        await client.stream_video_to_file("abc", tmp_path / "v.mp4", max_bytes=2500)

    assert caught.value.reason == "media_too_large"
    assert stream.consumed == 3  # aborted at the first chunk past the cap, not after 1 MB
    assert names(tmp_path) == [] and sleeps == []

    exact = MediaStream(chunks=2, size=500)
    client, _ = build_media_client(lambda request: video_response(exact))
    assert await client.stream_video_to_file("abc", tmp_path / "v.mp4", max_bytes=1000) == 1000


async def test_a_lying_content_length_cannot_get_past_the_streamed_cap(tmp_path):
    stream = MediaStream(chunks=50, size=100)
    client, _ = build_media_client(lambda request: video_response(stream, **{"content-length": "100"}))

    with pytest.raises(DriveError) as caught:
        await client.stream_video_to_file("abc", tmp_path / "v.mp4", max_bytes=1000)

    assert caught.value.reason == "media_too_large" and stream.consumed == 11 and names(tmp_path) == []


# ----- atomic write and cleanup


async def test_the_destination_only_appears_once_the_download_is_complete(tmp_path):
    destination = tmp_path / "clip.mp4"
    snapshots: list[tuple[bool, list[str]]] = []

    class Probing(MediaStream):
        async def __aiter__(self):
            async for chunk in super().__aiter__():
                yield chunk
                snapshots.append((destination.exists(), names(tmp_path)))

    client, _ = build_media_client(lambda request: video_response(Probing(chunks=3, size=100)))
    await client.stream_video_to_file("abc", destination, max_bytes=1000)

    assert len(snapshots) == 3
    for exists, listing in snapshots:
        assert exists is False
        [part] = listing  # exactly one sibling temporary file while downloading
        assert part.startswith(".clip.mp4.") and part.endswith(".part")
    assert names(tmp_path) == ["clip.mp4"] and destination.read_bytes() == b"x" * 300


async def test_a_connection_that_breaks_mid_stream_leaves_nothing_and_is_retried_from_scratch(tmp_path):
    attempts: list[MediaStream] = []

    def handler(request: httpx.Request) -> httpx.Response:
        stream = MediaStream(chunks=4, size=100, fail_after=2 if not attempts else None)
        attempts.append(stream)
        return video_response(stream)

    client, sleeps = build_media_client(handler)
    written = await client.stream_video_to_file("abc", tmp_path / "v.mp4", max_bytes=1000)

    assert len(attempts) == 2 and sleeps == [0.5]
    assert written == 400 and (tmp_path / "v.mp4").read_bytes() == b"x" * 400  # not 200 + 400
    assert names(tmp_path) == ["v.mp4"]

    always = lambda request: video_response(MediaStream(chunks=4, size=100, fail_after=2))
    client, sleeps = build_media_client(always)
    with pytest.raises(DriveTransientError) as caught:
        await client.stream_video_to_file("abc", tmp_path / "w.mp4", max_bytes=1000)
    assert caught.value.reason == "network" and sleeps == [0.5, 1.0, 2.0]
    assert names(tmp_path) == ["v.mp4"]  # the failed attempts left no .part file


async def test_a_cancelled_download_removes_its_temporary_file(tmp_path):
    stream = MediaStream(chunks=5, size=100, hang_after=2)
    client, _ = build_media_client(lambda request: video_response(stream))

    task = asyncio.ensure_future(client.stream_video_to_file("abc", tmp_path / "v.mp4", max_bytes=1000))
    await asyncio.wait_for(stream.reached_hang.wait(), timeout=5)
    assert len(names(tmp_path)) == 1  # the .part file exists while the body is in flight
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert names(tmp_path) == []


async def test_a_body_cut_short_of_its_content_length_is_a_transient_failure(tmp_path):
    streams: list[MediaStream] = []

    def handler(request: httpx.Request) -> httpx.Response:
        streams.append(MediaStream(chunks=6, size=10))
        return video_response(streams[-1], **{"content-length": "100"})

    client, sleeps = build_media_client(handler)
    with pytest.raises(DriveTransientError) as caught:
        await client.stream_video_to_file("abc", tmp_path / "v.mp4", max_bytes=1000)

    assert caught.value.reason == "network" and len(streams) == 4 and sleeps == [0.5, 1.0, 2.0]
    assert names(tmp_path) == []


# ----- content type


@pytest.mark.parametrize(
    "content_type",
    [
        "application/json", "application/json; charset=UTF-8", "text/html", "text/html; charset=utf-8",
        "text/plain", "application/xml", "application/xhtml+xml", "application/vnd.api+json",
        "APPLICATION/JSON",
    ],
)
async def test_a_document_instead_of_a_video_is_refused_without_reading_it(harness, tmp_path, content_type):
    video = media_file(harness)
    harness.fake.set_content(video.id, b'{"error": "quota"}', content_type)

    with pytest.raises(DriveError) as caught:
        await harness.client.stream_video_to_file(video.id, tmp_path / "v.mp4", max_bytes=1000)

    assert type(caught.value) is DriveError and caught.value.reason == "media_unexpected_type"
    assert len(harness.fake.requests) == 1 and harness.sleeps == [] and names(tmp_path) == []


@pytest.mark.parametrize("content_type", ["video/mp4", "video/quicktime", "application/octet-stream", ""])
async def test_video_and_opaque_content_types_are_accepted(harness, tmp_path, content_type):
    video = media_file(harness)
    harness.fake.set_content(video.id, CLIP, content_type)

    assert await harness.client.stream_video_to_file(video.id, tmp_path / "v.mp4", max_bytes=len(CLIP)) == len(CLIP)


# ----- redirects


@pytest.mark.parametrize(
    "origin",
    [
        GOOGLE_DOWNLOAD_HOST,
        "https://drive.usercontent.google.com",
        "https://lh3.googleusercontent.com:443",
        "https://www.googleapis.com",
    ],
)
async def test_a_redirect_to_a_google_host_is_followed_with_the_token(harness, tmp_path, origin):
    video = media_file(harness)
    harness.fake.media_redirect_origin = origin

    written = await harness.client.stream_video_to_file(video.id, tmp_path / "v.mp4", max_bytes=len(CLIP))

    assert written == len(CLIP) and (tmp_path / "v.mp4").read_bytes() == CLIP
    first, second = harness.fake.requests
    assert (first.host, first.path, first.params) == ("www.googleapis.com", f"/drive/v3/files/{video.id}", MEDIA_PARAMS)
    assert (second.host, second.path, second.params) == (httpx.URL(origin).host, f"/media/{video.id}", {})
    assert first.authorization == second.authorization == f"Bearer {TOKEN}"


@pytest.mark.parametrize(
    "location",
    [
        "https://evil.example.com/steal",
        "http://doc-0c.googleusercontent.com/x",
        "https://googleusercontent.com.evil.com/x",
        "https://evilgoogleusercontent.com/x",
        "https://doc-0c.googleusercontent.com@evil.example.com/x",
        "https://user:pw@doc-0c.googleusercontent.com/x",
        "https://doc-0c.googleusercontent.com:8443/x",
        "https://google.com/x",
        "https://googleapis.com/x",
        "https://www.googleapis.com.evil.example.com/x",
        "https://notgoogle.com/x",
        "https://127.0.0.1/x",
        "http://127.0.0.1:8765/x",
        "http://localhost/x",
        "https://[::1]/x",
        "file:///etc/passwd",
        "ftp://doc-0c.googleusercontent.com/x",
        "//evil.example.com/x",
    ],
)
async def test_a_redirect_to_any_other_host_is_refused_and_never_contacted(tmp_path, location):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.host == "www.googleapis.com":
            return httpx.Response(302, headers={"location": location})
        return httpx.Response(200, content=b"stolen", headers={"content-type": "video/mp4"})

    client, sleeps = build_media_client(handler)
    with pytest.raises(DriveError) as caught:
        await client.stream_video_to_file("abc", tmp_path / "v.mp4", max_bytes=1000)

    assert caught.value.reason == "media_url_not_allowed" and sleeps == []
    assert [request.url.host for request in seen] == ["www.googleapis.com"]  # the token went nowhere else
    assert names(tmp_path) == []


async def test_a_redirect_loop_is_cut_after_three_hops(tmp_path):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(302, headers={"location": "https://doc-0c.googleusercontent.com/loop"})

    client, sleeps = build_media_client(handler)
    with pytest.raises(DriveError) as caught:
        await client.stream_video_to_file("abc", tmp_path / "v.mp4", max_bytes=1000)

    assert caught.value.reason == "media_redirects" and len(seen) == 4 and sleeps == []


async def test_the_error_of_the_download_host_after_a_redirect_is_classified_too(harness, tmp_path):
    video = media_file(harness)
    harness.fake.media_redirect_origin = GOOGLE_DOWNLOAD_HOST
    harness.fake.fail_next(404, target="mediahost")

    with pytest.raises(DriveNotFoundError):
        await harness.client.stream_video_to_file(video.id, tmp_path / "v.mp4", max_bytes=len(CLIP))

    harness.fake.fail_next(503, times=2, target="mediahost")
    assert await harness.client.stream_video_to_file(video.id, tmp_path / "v.mp4", max_bytes=len(CLIP)) == len(CLIP)
    assert harness.sleeps == [0.5, 1.0]


# ----- error classification


@pytest.mark.parametrize(
    "reason",
    ["downloadRestricted", "cannotDownloadFile", "insufficientFilePermissions", "fileNotDownloadable", "forbidden", None],
)
async def test_a_403_that_is_not_a_limit_is_a_final_media_forbidden(harness, tmp_path, reason):
    video = media_file(harness)
    harness.fake.fail_media(403, times=None, reason=reason)

    with pytest.raises(DriveError) as caught:
        await harness.client.stream_video_to_file(video.id, tmp_path / "v.mp4", max_bytes=len(CLIP))

    error = caught.value
    assert type(error) is DriveError and (error.status_code, error.reason) == (403, "media_forbidden")
    assert len(harness.fake.media_requests()) == 1 and harness.sleeps == []  # retrying cannot help
    assert names(tmp_path) == []


async def test_a_file_whose_download_is_blocked_or_a_folder_is_media_forbidden(harness, tmp_path):
    video = media_file(harness)
    harness.fake.block_download(video.id, "downloadRestricted")

    for file_id in (video.id, harness.tree.short_root):
        with pytest.raises(DriveError) as caught:
            await harness.client.stream_video_to_file(file_id, tmp_path / "v.mp4", max_bytes=len(CLIP))
        assert type(caught.value) is DriveError and caught.value.reason == "media_forbidden"
    assert harness.sleeps == [] and names(tmp_path) == []
    assert (await harness.client.get_file(video.id)).id == video.id  # metadata of the same file still works


@pytest.mark.parametrize(
    "reason",
    [
        "rateLimitExceeded", "userRateLimitExceeded", "backendError",
        "dailyLimitExceeded", "quotaExceeded", "sharingRateLimitExceeded", "downloadQuotaExceeded",
    ],
)
async def test_a_403_rate_or_quota_limit_stays_retryable(harness, tmp_path, reason):
    video = media_file(harness)
    harness.fake.fail_media(403, times=None, reason=reason)

    with pytest.raises(DriveTransientError) as caught:
        await harness.client.stream_video_to_file(video.id, tmp_path / "v.mp4", max_bytes=len(CLIP))

    assert (caught.value.status_code, caught.value.reason) == (403, reason)
    assert len(harness.fake.media_requests()) == 4 and harness.sleeps == [0.5, 1.0, 2.0]
    assert names(tmp_path) == []

    harness.fake.clear_failures()
    harness.fake.fail_media(403, times=1, reason=reason)
    assert await harness.client.stream_video_to_file(video.id, tmp_path / "v.mp4", max_bytes=len(CLIP)) == len(CLIP)


@pytest.mark.parametrize(
    "reason,transient", [("downloadRestricted", False), ("userRateLimitExceeded", True)]
)
async def test_the_403_error_body_is_read_before_it_is_classified(tmp_path, reason, transient):
    payload = json.dumps({"error": {"code": 403, "errors": [{"reason": reason}]}}).encode()

    class Body(httpx.AsyncByteStream):  # a streamed response: ``json()`` fails until ``aread()``
        async def __aiter__(self):
            yield payload

    client, _ = build_media_client(
        lambda request: httpx.Response(403, headers={"content-type": "application/json"}, stream=Body()),
        max_retries=0,
    )
    with pytest.raises(DriveError) as caught:
        await client.stream_video_to_file("abc", tmp_path / "v.mp4", max_bytes=1000)

    assert isinstance(caught.value, DriveTransientError) is transient
    assert caught.value.reason == ("userRateLimitExceeded" if transient else "media_forbidden")


async def test_an_absurdly_large_error_body_is_not_read(tmp_path):
    stream = MediaStream(chunks=5, size=100_000)
    client, _ = build_media_client(
        lambda request: httpx.Response(403, headers={"content-length": "500000"}, stream=stream)
    )
    with pytest.raises(DriveError) as caught:
        await client.stream_video_to_file("abc", tmp_path / "v.mp4", max_bytes=1000)

    assert caught.value.reason == "media_forbidden" and stream.consumed == 0


async def test_404_is_typed_and_not_retried(harness, tmp_path):
    media_file(harness)

    with pytest.raises(DriveNotFoundError) as caught:
        await harness.client.stream_video_to_file("does-not-exist", tmp_path / "v.mp4", max_bytes=1000)

    assert caught.value.status_code == 404
    assert len(harness.fake.requests) == 1 and harness.sleeps == [] and names(tmp_path) == []


async def test_a_file_without_access_is_a_404_like_everywhere_else(harness, tmp_path):
    private = harness.fake.add_private_folder("de outra pessoa")
    harness.fake.clear_requests()

    with pytest.raises(DriveNotFoundError):
        await harness.client.stream_video_to_file(private.id, tmp_path / "v.mp4", max_bytes=1000)


@pytest.mark.parametrize("status", [429, 500, 502, 503, 408])
async def test_server_and_rate_errors_are_retried_with_backoff_and_then_recover(harness, tmp_path, status):
    video = media_file(harness)
    harness.fake.fail_media(status, times=2)

    written = await harness.client.stream_video_to_file(video.id, tmp_path / "v.mp4", max_bytes=len(CLIP))

    assert written == len(CLIP) and harness.sleeps == [0.5, 1.0]
    assert len(harness.fake.media_requests()) == 3


async def test_network_errors_are_retried_and_exhaustion_is_transient(harness, tmp_path):
    video = media_file(harness)
    harness.fake.fail_network(times=1)
    assert await harness.client.stream_video_to_file(video.id, tmp_path / "v.mp4", max_bytes=len(CLIP)) == len(CLIP)
    assert harness.sleeps == [0.5]

    harness.fake.fail_media(502, times=None)
    with pytest.raises(DriveTransientError) as caught:
        await harness.client.stream_video_to_file(video.id, tmp_path / "w.mp4", max_bytes=len(CLIP))
    assert caught.value.status_code == 502 and names(tmp_path) == ["v.mp4"]


async def test_a_long_retry_after_is_surfaced_instead_of_blocking(harness, tmp_path):
    video = media_file(harness)
    harness.fake.fail_media(429, times=None, retry_after=600)

    with pytest.raises(DriveTransientError) as caught:
        await harness.client.stream_video_to_file(video.id, tmp_path / "v.mp4", max_bytes=len(CLIP))

    assert caught.value.retry_after == 600.0
    assert len(harness.fake.media_requests()) == 1 and harness.sleeps == []


async def test_a_401_refreshes_the_token_once_and_a_persistent_one_needs_a_reconnect(tmp_path):
    fake = FakeDrive()
    video = fake.add_video("clip.mp4", "root", size=len(CLIP))
    fake.set_content(video.id, CLIP)
    fake.accepted_token = "fresh"
    provider = RotatingProvider("stale", "fresh")
    client, sleeps, _ = build_client(fake, provider)

    assert await client.stream_video_to_file(video.id, tmp_path / "v.mp4", max_bytes=len(CLIP)) == len(CLIP)
    assert provider.invalidations == 1 and sleeps == []
    assert [r.authorization for r in fake.requests] == ["Bearer stale", "Bearer fresh"]

    fake.clear_requests()
    fake.fail_auth(times=None)
    provider = RotatingProvider("a", "b", "c")
    client, _, _ = build_client(fake, provider)
    with pytest.raises(DriveAuthError) as caught:
        await client.stream_video_to_file(video.id, tmp_path / "w.mp4", max_bytes=len(CLIP))
    assert caught.value.status_code == 401 and len(fake.requests) == 2 and names(tmp_path) == ["v.mp4"]


async def test_a_dead_token_provider_fails_the_media_read_without_any_request(harness, tmp_path):
    async def dead() -> str:
        raise DriveAuthError("reconnect", reason="invalid_grant")

    client, _, _ = build_client(harness.fake, dead)
    with pytest.raises(DriveAuthError) as caught:
        await client.stream_video_to_file("abc", tmp_path / "v.mp4", max_bytes=1000)

    assert caught.value.reason == "invalid_grant" and harness.fake.requests == []


# ----- logs and secrets


async def test_neither_the_token_nor_the_media_urls_reach_the_logs_or_the_errors(harness, tmp_path, caplog):
    video = media_file(harness)
    harness.fake.media_redirect_origin = "https://drive.usercontent.google.com"
    secrets = (TOKEN, video.id, "alt=media", "usercontent", "googleapis")

    with caplog.at_level(logging.DEBUG):
        await harness.client.stream_video_to_file(video.id, tmp_path / "v.mp4", max_bytes=len(CLIP))
        harness.fake.fail_media(403, times=None, reason="downloadRestricted")
        with pytest.raises(DriveError) as forbidden:
            await harness.client.stream_video_to_file(video.id, tmp_path / "w.mp4", max_bytes=len(CLIP))
        harness.fake.clear_failures()
        harness.fake.media_redirect_origin = "https://evil.example.com"
        with pytest.raises(DriveError) as refused:
            await harness.client.stream_video_to_file(video.id, tmp_path / "x.mp4", max_bytes=len(CLIP))

    for error in (forbidden.value, refused.value):
        assert TOKEN not in str(error) and TOKEN not in repr(error)
        assert "evil.example.com" not in str(error) and video.id not in str(error)
    for record in caplog.records:
        text = record.getMessage()
        assert not any(secret in text for secret in secrets), text


@pytest.mark.parametrize(
    "message",
    [
        "HTTP Request: GET https://drive.usercontent.google.com/download?id=1&sig=abc \"HTTP/1.1 200 OK\"",
        "HTTP Request: GET https://doc-0c.googleusercontent.com/media/1 \"HTTP/1.1 200 OK\"",
        "HTTP Request: GET https://www.googleapis.com/drive/v3/files/1?alt=media \"HTTP/1.1 200 OK\"",
    ],
)
def test_the_httpx_request_log_hides_media_urls(message):
    record = logging.LogRecord("httpx", logging.INFO, __file__, 1, message, (), None)
    assert _HideDriveRequestLogs().filter(record) is False
    assert any(isinstance(f, _HideDriveRequestLogs) for f in logging.getLogger("httpx").filters)


# --------------------------------------------------------------------------- move_file


async def test_move_file_patches_parents_and_returns_the_updated_file(harness):
    fake, tree = harness.fake, harness.tree
    video = fake.add_video("x.mp4", tree.short_new)
    fake.requests.clear()

    moved = await harness.client.move_file(video.id, add_parent=tree.short_posted, remove_parent=tree.short_new)

    [request] = fake.requests
    assert (request.method, request.path) == ("PATCH", f"/drive/v3/files/{video.id}")
    assert request.params["addParents"] == tree.short_posted
    assert request.params["removeParents"] == tree.short_new
    assert request.params["supportsAllDrives"] == "true"
    assert request.body == b"{}"
    assert moved.parents == (tree.short_posted,)
    assert fake.get(video.id).parents == [tree.short_posted]
    # The echo of our own move shows up in the feed, and is the final state.
    start_after = await harness.client.list_changes("0")
    assert start_after.changes[-1].file.parents == (tree.short_posted,)


async def test_move_file_errors_are_typed_and_not_retried_when_permanent(harness):
    fake, tree = harness.fake, harness.tree
    locked = fake.add_video("locked.mp4", tree.short_new, can_edit=False)
    fake.requests.clear()

    with pytest.raises(DriveError) as denied:
        await harness.client.move_file(locked.id, add_parent=tree.short_posted, remove_parent=tree.short_new)
    assert type(denied.value) is DriveError
    assert (denied.value.status_code, denied.value.reason) == (403, "insufficientFilePermissions")
    assert len(fake.requests) == 1 and harness.sleeps == []
    assert fake.get(locked.id).parents == [tree.short_new]

    with pytest.raises(DriveNotFoundError):
        await harness.client.move_file("missing", add_parent=tree.short_posted, remove_parent=tree.short_new)
    editable = fake.add_video("editable.mp4", tree.short_new)
    with pytest.raises(DriveNotFoundError):
        await harness.client.move_file(editable.id, add_parent="no-such-folder", remove_parent=tree.short_new)
    assert fake.get(editable.id).parents == [tree.short_new]


async def test_move_file_rejects_identical_parents_without_a_request(harness):
    with pytest.raises(ValueError):
        await harness.client.move_file("f", add_parent="same", remove_parent="same")
    assert harness.fake.requests == []


# --------------------------------------------------------------------------- retries and auth


async def test_rate_limit_403_is_retried_with_exponential_backoff(harness):
    harness.fake.fail_rate_limit(times=3)

    assert await harness.client.account_email() == "owner@example.com"

    assert harness.sleeps == [0.5, 1.0, 2.0]
    assert len(harness.fake.requests) == 4


@pytest.mark.parametrize(
    "inject",
    [
        lambda fake: fake.fail_rate_limit(1, reason="userRateLimitExceeded"),
        lambda fake: fake.fail_rate_limit(1, status=429),
        lambda fake: fake.fail_rate_limit(1, reason="backendError"),
        lambda fake: fake.fail_server(1, status=500),
        lambda fake: fake.fail_server(1, status=503),
        lambda fake: fake.fail_next(408),
        lambda fake: fake.fail_network(1),
    ],
)
async def test_transient_failures_recover_after_one_retry(harness, inject):
    inject(harness.fake)
    assert await harness.client.account_email() == "owner@example.com"
    assert harness.sleeps == [0.5]


async def test_exhausted_retries_raise_a_transient_error_after_max_retries_plus_one_attempts(harness):
    harness.fake.fail_server(times=None, status=502)

    with pytest.raises(DriveTransientError) as caught:
        await harness.client.account_email()

    assert caught.value.status_code == 502 and caught.value.reason == "backendError"
    assert len(harness.fake.requests) == 4
    assert harness.sleeps == [0.5, 1.0, 2.0]


async def test_max_retries_is_configurable_including_zero(harness):
    client, sleeps, _ = build_client(harness.fake, max_retries=0)
    harness.fake.fail_server(times=None)
    with pytest.raises(DriveTransientError):
        await client.account_email()
    assert sleeps == [] and len(harness.fake.requests) == 1


async def test_network_errors_become_transient_errors(harness):
    harness.fake.fail_network(times=None)
    with pytest.raises(DriveTransientError) as caught:
        await harness.client.account_email()
    assert caught.value.reason == "network" and len(harness.fake.requests) == 4


async def test_backoff_has_jitter_and_a_cap(harness):
    client, sleeps, _ = build_client(harness.fake, jitter=lambda: 1.0, backoff_base=10, backoff_cap=30)
    harness.fake.fail_server(times=3)

    await client.account_email()

    assert sleeps == [12.5, 25.0, 30.0]  # base * 2**n * 1.25, never above the cap


async def test_retry_after_is_honoured_when_longer_than_the_backoff(harness):
    harness.fake.fail_rate_limit(times=1, status=429, retry_after=7)
    await harness.client.account_email()
    assert harness.sleeps == [7.0]


async def test_retry_after_longer_than_the_cap_is_surfaced_instead_of_blocking(harness):
    harness.fake.fail_rate_limit(times=None, status=429, retry_after=600)

    with pytest.raises(DriveTransientError) as caught:
        await harness.client.account_email()

    assert caught.value.retry_after == 600.0
    assert len(harness.fake.requests) == 1 and harness.sleeps == []


async def test_retry_after_http_date_in_the_past_falls_back_to_normal_backoff(harness):
    harness.fake.fail_rate_limit(times=1, status=429, retry_after="Wed, 21 Oct 2015 07:28:00 GMT")
    await harness.client.account_email()
    assert harness.sleeps == [0.5]


async def test_garbage_retry_after_is_ignored(harness):
    harness.fake.fail_rate_limit(times=1, status=429, retry_after="soon")
    await harness.client.account_email()
    assert harness.sleeps == [0.5]


@pytest.mark.parametrize("status,reason", [(403, "insufficientFilePermissions"), (403, "storageQuotaExceeded"), (400, "invalid"), (409, None)])
async def test_non_transient_client_errors_are_not_retried(harness, status, reason):
    harness.fake.fail_next(status, times=None, reason=reason)
    with pytest.raises(DriveError) as caught:
        await harness.client.account_email()
    assert not isinstance(caught.value, (DriveTransientError, DriveAuthError))
    assert caught.value.status_code == status
    assert len(harness.fake.requests) == 1 and harness.sleeps == []


async def test_a_401_triggers_one_token_refresh_and_a_retry():
    fake = FakeDrive()
    fake.accepted_token = "fresh"
    provider = RotatingProvider("stale", "fresh")
    client, sleeps, _ = build_client(fake, provider)

    assert await client.account_email() == "owner@example.com"

    assert provider.invalidations == 1 and provider.calls == 2
    assert [r.authorization for r in fake.requests] == ["Bearer stale", "Bearer fresh"]
    assert sleeps == []


async def test_a_persistent_401_raises_auth_error_after_a_single_refresh():
    fake = FakeDrive()
    fake.fail_auth(times=None)
    provider = RotatingProvider("a", "b", "c")
    client, _, _ = build_client(fake, provider)

    with pytest.raises(DriveAuthError) as caught:
        await client.account_email()

    assert caught.value.status_code == 401
    assert len(fake.requests) == 2 and provider.invalidations == 1


async def test_a_401_without_an_invalidate_hook_is_final():
    fake = FakeDrive()
    fake.fail_auth(times=None)
    client, _, provider = build_client(fake)
    with pytest.raises(DriveAuthError):
        await client.account_email()
    assert len(fake.requests) == 1 and provider.calls == 1


async def test_a_dead_token_provider_fails_fast_without_any_request(harness):
    async def dead() -> str:
        raise DriveAuthError("reconnect", reason="invalid_grant")

    client, _, _ = build_client(harness.fake, dead)
    with pytest.raises(DriveAuthError) as caught:
        await client.list_folders()
    assert caught.value.reason == "invalid_grant"
    assert harness.fake.requests == []


async def test_an_empty_token_is_an_auth_error(harness):
    client, _, _ = build_client(harness.fake, StaticProvider(""))
    with pytest.raises(DriveAuthError):
        await client.account_email()
    assert harness.fake.requests == []


async def test_a_transient_failure_of_the_token_provider_is_retried():
    fake = FakeDrive()
    attempts = []

    async def flaky() -> str:
        attempts.append(1)
        if len(attempts) < 3:
            raise DriveTransientError("token endpoint down", reason="oauth_provider_unavailable")
        return TOKEN

    client, sleeps, _ = build_client(fake, flaky)
    assert await client.account_email() == "owner@example.com"
    assert sleeps == [0.5, 1.0]


async def test_error_messages_never_contain_the_token(harness):
    harness.fake.fail_next(403, times=None, reason="insufficientFilePermissions")
    with pytest.raises(DriveError) as caught:
        await harness.client.account_email()
    assert TOKEN not in str(caught.value) and TOKEN not in repr(caught.value)


@pytest.mark.parametrize("payload", ["[]", "not json", "null"])
async def test_non_object_json_payloads_are_invalid_responses(payload):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=payload.encode(), headers={"content-type": "application/json"})

    client = DriveClient(StaticProvider(), http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    with pytest.raises(DriveError) as caught:
        await client.account_email()
    assert caught.value.reason == "invalid_response"


async def test_redirects_from_the_api_are_not_followed():
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        return httpx.Response(302, headers={"location": "https://evil.example.com/steal"})

    client = DriveClient(StaticProvider(), http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    with pytest.raises(DriveError):
        await client.account_email()
    assert calls == ["www.googleapis.com"]


# --------------------------------------------------------------------------- lifecycle


async def test_client_closes_only_the_http_client_it_created():
    owned = DriveClient(StaticProvider())
    assert not owned._http.is_closed
    await owned.aclose()
    assert owned._http.is_closed

    injected = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200)))
    async with DriveClient(StaticProvider(), http=injected):
        pass
    assert not injected.is_closed
    await injected.aclose()


# --------------------------------------------------------------------------- safety: no destructive surface

ALLOWED_PUBLIC_API = {
    "account_email", "list_folders", "list_shared_folders", "list_videos", "get_file", "get_folder",
    "start_page_token", "list_changes", "fetch_thumbnail", "stream_video_to_file", "move_file",
    "find_or_create_folder", "aclose", "base_url",
}
# The ONE method that creates anything: the dated folder a posted video is filed into. The screen
# below looks for creating *actions* (it would flag ``create``), so this one name is exempt, for that
# word only; ``test_find_or_create_folder_*`` pin down exactly what it can send.
DATED_FOLDER_METHOD = "find_or_create_folder"
# "Shared with me" is a read-only listing of folders other people shared WITH this account. The
# destructive-word screen below looks for sharing *actions* (it would flag ``share``), so this one
# name is exempt; ``test_listing_shared_folders_is_a_plain_files_list_and_nothing_else`` pins
# down what it can send.
READ_ONLY_SHARED_LISTING = {"list_shared_folders"}
# ``stream_video_to_file`` is the ONE method that reads file content (``alt=media``). It is named
# so that it needs no exemption: the screen below still forbids ``download`` (and every other
# word) in any public name, so a second, broader media method cannot slip in under it.
# ``test_the_media_route_*`` and ``test_media_requests_come_only_from_stream_video_to_file`` pin
# down exactly what it can send.
MEDIA_STREAM_METHOD = "stream_video_to_file"
PINNED_ROUTES = {
    ("GET", "/about"), ("GET", "/files"), ("GET", "/files/{id}"), ("PATCH", "/files/{id}"),
    ("POST", "/files"),  # only find_or_create_folder, which always sends the folder MIME type
    ("GET", "/changes/startPageToken"), ("GET", "/changes"),
}
DESTRUCTIVE_WORDS = (
    "delete", "remove", "trash", "upload", "create", "insert", "rename", "update", "copy",
    "download", "export", "emptytrash", "empty_trash", "permission", "share", "watch", "write", "put", "post",
)
ALLOWED_REQUESTS = {
    ("GET", re.compile(r"^/drive/v3/about$")),
    ("GET", re.compile(r"^/drive/v3/files$")),
    ("GET", re.compile(r"^/drive/v3/files/[A-Za-z0-9_-]+$")),
    ("PATCH", re.compile(r"^/drive/v3/files/[A-Za-z0-9_-]+$")),
    ("POST", re.compile(r"^/drive/v3/files$")),
    ("GET", re.compile(r"^/drive/v3/changes/startPageToken$")),
    ("GET", re.compile(r"^/drive/v3/changes$")),
    ("GET", re.compile(r"^/thumb/[A-Za-z0-9_-]+$")),  # thumbnail host, any Google CDN path
    ("GET", re.compile(r"^/media/[A-Za-z0-9_-]+$")),  # media redirect target, any Google download host
}
ALLOWED_HOSTS = {
    "www.googleapis.com", "lh3.googleusercontent.com", "doc-0c-ak-docs.googleusercontent.com",
}


def test_client_exposes_no_destructive_or_content_methods():
    public = {name for name in dir(DriveClient) if not name.startswith("_")}

    assert public == ALLOWED_PUBLIC_API
    for name in public - READ_ONLY_SHARED_LISTING - {DATED_FOLDER_METHOD}:
        assert not any(word in name.lower() for word in DESTRUCTIVE_WORDS), name
    for name in READ_ONLY_SHARED_LISTING:  # the exemption covers the word "share" and nothing else
        assert [word for word in DESTRUCTIVE_WORDS if word in name.lower()] == ["share"]
    # ... and the folder method's covers the word "create" and nothing else.
    assert [word for word in DESTRUCTIVE_WORDS if word in DATED_FOLDER_METHOD.lower()] == ["create"]
    assert MEDIA_STREAM_METHOD in public and MEDIA_STREAM_METHOD not in READ_ONLY_SHARED_LISTING


def test_the_media_route_reuses_get_files_id_so_the_route_allowlist_did_not_grow():
    assert _MEDIA_ROUTE == ("GET", "/files/{id}")
    assert _ROUTES == PINNED_ROUTES  # no new (method, path): alt=media is a parameter, not a route
    # The method takes no query, URL or method from the caller: only what to read, where to put
    # it and how much of it is acceptable.
    assert list(inspect.signature(DriveClient.stream_video_to_file).parameters) == [
        "self", "file_id", "destination", "max_bytes", "expected_size",
    ]
    assert inspect.signature(DriveClient.stream_video_to_file).parameters["max_bytes"].default is inspect.Parameter.empty


async def test_media_requests_come_only_from_stream_video_to_file(harness, tmp_path):
    fake, tree, client = harness.fake, harness.tree, harness.client
    video = media_file(harness)
    other = fake.add_video("other.mp4", tree.long_new)
    fake.clear_requests()

    token = await client.start_page_token()
    await client.account_email()
    await client.list_folders()
    await client.list_shared_folders()
    await client.list_videos(tree.short_new)
    file = await client.get_file(video.id)
    await client.get_folder(tree.short_root)
    await client.list_changes(token)
    await client.fetch_thumbnail(file.thumbnail_link)
    await client.move_file(other.id, add_parent=tree.long_posted, remove_parent=tree.long_new)
    assert fake.media_requests() == [] and len(fake.requests) == 10

    await client.stream_video_to_file(video.id, tmp_path / "v.mp4", max_bytes=len(CLIP))

    [media] = fake.media_requests()
    assert (media.method, media.path, media.params, media.body) == (
        "GET", f"/drive/v3/files/{video.id}", MEDIA_PARAMS, b""
    )
    assert "uploadType" not in media.params
    assert len(fake.requests) == 11


async def test_the_public_api_cannot_be_used_to_send_alt_media_or_write_through_the_media_method(harness, tmp_path):
    video = media_file(harness)
    # The media method only ever issues GET: a body, a method or an extra query cannot be passed.
    with pytest.raises(TypeError):
        await harness.client.stream_video_to_file(video.id, tmp_path / "v.mp4", max_bytes=10, params={"alt": "x"})
    with pytest.raises(TypeError):
        await harness.client.stream_video_to_file(video.id, tmp_path / "v.mp4", method="DELETE", max_bytes=10)
    with pytest.raises(TypeError):
        await harness.client.stream_video_to_file(video.id, tmp_path / "v.mp4")  # a cap is mandatory
    assert harness.fake.requests == []


async def test_every_request_across_all_methods_stays_inside_the_allowlist(harness, tmp_path):
    seen: list[httpx.Request] = []

    def recording(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return harness.fake.handle(request)

    fake, tree = harness.fake, harness.tree
    client = DriveClient(
        StaticProvider(), http=httpx.AsyncClient(transport=httpx.MockTransport(recording)),
        sleep=lambda delay: _noop(),
    )
    video = fake.add_video("x.mp4", tree.short_new)
    other = fake.add_video("y.mp4", tree.long_new)
    fake.set_content(video.id, CLIP)

    await client.account_email()
    await client.list_folders()
    await client.list_folders(tree.short_root)
    await client.list_shared_folders()
    await client.list_videos(tree.short_new)
    file = await client.get_file(video.id)
    await client.get_folder(tree.short_root)
    with pytest.raises(DriveNotAFolderError):
        await client.get_folder(video.id)
    token = await client.start_page_token()
    await client.list_changes("0")
    await client.fetch_thumbnail(file.thumbnail_link)
    await client.move_file(video.id, add_parent=tree.short_posted, remove_parent=tree.short_new)
    await client.move_file(other.id, add_parent=tree.long_posted, remove_parent=tree.long_new)
    await client.find_or_create_folder("05-12-2026 18-30", tree.short_posted)
    with pytest.raises(DriveNotFoundError):
        await client.get_file("nope")
    with pytest.raises(DriveChangesTokenExpired):
        fake.expire_page_tokens()
        await client.list_changes(token)
    # The one media read, straight from the API and through a redirect to a Google download host.
    destination = tmp_path / "x.mp4"
    await client.stream_video_to_file(video.id, destination, max_bytes=len(CLIP), expected_size=len(CLIP))
    fake.media_redirect_origin = "https://doc-0c-ak-docs.googleusercontent.com"
    await client.stream_video_to_file(video.id, destination, max_bytes=len(CLIP))

    used: set[tuple[str, str]] = set()
    media: list[httpx.Request] = []
    assert len(seen) >= 12
    for request in seen:
        pattern = next(
            (p for method, p in ALLOWED_REQUESTS if method == request.method and p.match(request.url.path)), None
        )
        assert pattern is not None, f"{request.method} {request.url} is outside the allowlist"
        used.add((request.method, pattern.pattern))
        assert request.url.host in ALLOWED_HOSTS
        assert request.url.scheme == "https"
        assert "uploadType" not in request.url.params
        if "alt" in request.url.params or "media" in request.url.params.values():
            media.append(request)  # the only requests allowed to carry ``alt``: checked below
        assert request.headers["authorization"] == f"Bearer {TOKEN}"
        if request.method == "PATCH":
            assert request.content == b"{}"
        elif request.method == "POST":  # the dated folder: an empty folder, one parent, nothing else
            body = json.loads(request.content)
            assert set(body) == {"name", "mimeType", "parents"}
            assert body["mimeType"] == "application/vnd.google-apps.folder" and len(body["parents"]) == 1
        else:
            assert request.content == b""
    assert used == {(m, p.pattern) for m, p in ALLOWED_REQUESTS}  # every allowed route was exercised
    # ``alt=media`` appears on exactly the two first hops of ``stream_video_to_file``: a plain GET of
    # ``/files/{id}`` with the fixed query, to the API host, nothing else.
    assert len(media) == 2
    for request in media:
        assert request.method == "GET" and request.url.host == "www.googleapis.com"
        assert request.url.path == f"/drive/v3/files/{video.id}"
        assert dict(request.url.params) == MEDIA_PARAMS


async def _noop() -> None:
    return None


async def test_the_internal_guard_refuses_unlisted_routes_and_media_downloads(harness):
    with pytest.raises(DriveError) as caught:
        await harness.client._call("DELETE", "/files/{id}", file_id="abc", params={})
    assert caught.value.reason == "route_not_allowed"
    with pytest.raises(DriveError):
        await harness.client._call("POST", "/files/{id}/copy", file_id="abc", params={})
    with pytest.raises(DriveError):
        await harness.client._call("GET", "/files/{id}/export", file_id="abc", params={})
    with pytest.raises(DriveError) as media:
        await harness.client._call("GET", "/files/{id}", file_id="abc", params={"alt": "media"})
    assert media.value.reason == "param_not_allowed"
    assert harness.fake.requests == []


# --------------------------------------------------------------------------- the dated folder


async def test_find_or_create_folder_creates_an_empty_folder_with_one_parent(harness):
    fake, tree, client = harness.fake, harness.tree, harness.client
    fake.clear_requests()

    folder = await client.find_or_create_folder("05-12-2026 18-30", tree.short_posted)

    assert folder.is_folder and folder.name == "05-12-2026 18-30" and folder.parents == (tree.short_posted,)
    assert fake.get(folder.id).parents == [tree.short_posted]
    posts = [r for r in api_requests(fake) if r.method == "POST"]
    assert len(posts) == 1 and posts[0].path == "/drive/v3/files"
    assert json.loads(posts[0].body) == {
        "name": "05-12-2026 18-30",
        "mimeType": "application/vnd.google-apps.folder",
        "parents": [tree.short_posted],
    }
    assert [r.method for r in api_requests(fake)] == ["GET", "POST"]  # looked first, then created


async def test_find_or_create_folder_reuses_the_folder_that_already_exists(harness):
    fake, tree, client = harness.fake, harness.tree, harness.client
    first = await client.find_or_create_folder("05-12-2026 18-30", tree.short_posted)
    fake.clear_requests()

    again = await client.find_or_create_folder("05-12-2026 18-30", tree.short_posted)

    assert again.id == first.id
    assert [r.method for r in api_requests(fake)] == ["GET"]  # nothing created
    other_parent = await client.find_or_create_folder("05-12-2026 18-30", tree.long_posted)
    assert other_parent.id != first.id  # the same name under another parent is another folder
    assert len([f for f in fake.files.values() if f.name == "05-12-2026 18-30"]) == 2


async def test_find_or_create_folder_ignores_a_trashed_folder_with_the_same_name(harness):
    fake, tree, client = harness.fake, harness.tree, harness.client
    old = await client.find_or_create_folder("05-12-2026 18-30", tree.short_posted)
    fake.trash(old.id)

    fresh = await client.find_or_create_folder("05-12-2026 18-30", tree.short_posted)

    assert fresh.id != old.id and not fake.get(fresh.id).trashed


@pytest.mark.parametrize(
    "name",
    ["", " ", " leading", "trailing ", "a/b", "05:12:2026", "it's", "x' or name != '", "a\\b", "x" * 101, "ação", "a\nb", "..", ".hidden"],
)
async def test_find_or_create_folder_refuses_names_that_could_alter_the_query(harness, name):
    harness.fake.clear_requests()

    with pytest.raises(ValueError):
        await harness.client.find_or_create_folder(name, harness.tree.short_posted)

    assert harness.fake.requests == []  # refused before any request


@pytest.mark.parametrize("parent", ["", "a b", "x'y", "../root", "a" * 201])
async def test_find_or_create_folder_refuses_unsafe_parent_ids(harness, parent):
    with pytest.raises(ValueError):
        await harness.client.find_or_create_folder("05-12-2026 18-30", parent)
    assert harness.fake.requests == []


async def test_find_or_create_folder_reports_a_missing_or_read_only_parent(harness):
    fake, tree, client = harness.fake, harness.tree, harness.client
    with pytest.raises(DriveNotFoundError):
        await client.find_or_create_folder("05-12-2026 18-30", "doesNotExist")
    read_only = fake.add_folder("Somente leitura", "root", can_add_children=False)
    with pytest.raises(DriveError):
        await client.find_or_create_folder("05-12-2026 18-30", read_only.id)
    assert not [f for f in fake.files.values() if f.name == "05-12-2026 18-30"]
