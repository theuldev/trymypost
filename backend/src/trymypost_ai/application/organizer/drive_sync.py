"""Drive -> organizer synchronisation: initial import, incremental changes, reconciliation.

Read-only against Drive (list, metadata, changes, thumbnails). All writes go to the local
database. The guiding rules, from docs/features/post-organizer-roadmap.md:

* imports are idempotent upserts keyed by ``drive_file_id``; a re-run never duplicates;
* a post's format is decided once, by the folder pair it was found in, and never changes;
* the app only *reacts* to a file when the parent Drive reports differs from the parent we
  stored. That single comparison is also what makes the echo of the app's own move (which
  already updated the stored parent) a no-op;
* files modified in the last 30 s are treated as still uploading and picked up next run;
* a deleted, trashed or moved-away file never deletes the post or its copy;
* user-written fields (copy, notes, schedule) are never overwritten, only Drive-owned
  metadata (name, size, duration, dimensions) is refreshed.
"""
from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Mapping, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from trymypost_ai.application.organizer import drive_state, rules, service
from trymypost_ai.application.organizer.drive_folders import (
    POSTED_DEPTH,
    FolderMap,
    Placement,
    folder_map,
    posted_root_above,
)
from trymypost_ai.application.organizer.thumbnails import ThumbnailJob
from trymypost_ai.infrastructure.db.models.organizer import ContentPost, ContentPostChannel
from trymypost_ai.integrations.drive import (
    DriveChange,
    DriveChangesTokenExpired,
    DriveClient,
    DriveFile,
    DriveNotAFolderError,
    DriveNotFoundError,
)

logger = logging.getLogger(__name__)

# Files modified more recently than this may still be uploading.
FRESH_WINDOW = timedelta(seconds=30)
# A modification time this far in the future is clock skew, not an upload in progress.
FUTURE_SKEW = timedelta(minutes=5)
_LOOKUP_CHUNK = 400
_FILE_NAME_MAX = 255
_MIME_MAX = 100

# States whose file we still expect to find in the mapped folders. A full import verifies
# the ones it did not see listed.
_VERIFY_STATES = ("ok", "moving", "move_failed")


class NotConfigured(Exception):
    """The four folders are not all mapped to four different Drive folders."""


@dataclass
class SyncReport:
    mode: str = "incremental"  # "full" | "incremental"
    full_reason: str | None = None  # "no_cursor" | "token_expired" when mode is "full"
    created: int = 0
    updated: int = 0
    marked_posted: int = 0
    marked_unposted: int = 0
    missing: int = 0
    detached: int = 0
    restored: int = 0
    deferred: int = 0
    cursor_advanced: bool = False
    thumbnails: list[ThumbnailJob] = field(default_factory=list)


@dataclass
class _Context:
    db: AsyncSession
    folders: FolderMap
    import_posted: bool
    default_channels: Mapping[str, Sequence[str]]
    now: datetime
    report: SyncReport
    client: DriveClient | None = None
    sequence: int = 0
    # Folder id -> the "posted" folder it sits under (None: not under one), because a posted video is
    # filed into date, time and video folders under the "posted" folder.
    posted_parents: dict[str, str | None] = field(default_factory=dict)
    # Folders asked of Drive during this run (None: not visible, or not a folder): each at most once.
    folder_cache: dict[str, DriveFile | None] = field(default_factory=dict)


# --------------------------------------------------------------------------- entry point


async def run_sync(db: AsyncSession, client: DriveClient, *, now: datetime) -> SyncReport:
    """One synchronisation pass. Commits its own progress; raises Drive errors to the caller.

    Uses the stored changes cursor when there is one, otherwise (or when Drive says the
    cursor expired) does a full import.
    """
    settings = await service.get_settings(db)
    folders = folder_map(settings["folders"])
    if folders is None:
        raise NotConfigured()
    state = await drive_state.get_sync_state(db)
    report = SyncReport()
    ctx = _Context(
        db=db,
        folders=folders,
        import_posted=settings["import_already_posted"],
        default_channels=settings["default_channels"],
        now=now,
        report=report,
        client=client,
    )

    if state.changes_page_token:
        try:
            await _incremental(ctx, client, state)
        except DriveChangesTokenExpired:
            # Drive answers 410 (and sometimes 400 "Invalid Value") for a token it forgot.
            logger.info("Drive changes cursor expired; running a full import")
            await _full_import(ctx, client, state, "token_expired")
    else:
        await _full_import(ctx, client, state, "no_cursor")

    state.last_sync_at = now
    state.last_error = None
    state.updated_at = now
    if report.created:
        state.last_import_count = report.created
        state.last_import_at = now
    await db.commit()
    return report


# --------------------------------------------------------------------------- full import


async def _full_import(
    ctx: _Context, client: DriveClient, state, reason: str
) -> None:
    report = ctx.report
    report.mode = "full"
    report.full_reason = reason
    # The cursor is taken BEFORE listing so anything that changes while we list is still
    # delivered by the next changes call.
    cursor = await client.start_page_token()

    listed: list[tuple[DriveFile, Placement]] = []
    seen: set[str] = set()
    for placement in ctx.folders.listing_order:
        for file in await _list_all_videos(client, placement.folder_id):
            if file.id not in seen:
                seen.add(file.id)
                listed.append((file, placement))
        if placement.kind != "posted":
            continue
        # The folders a posted video is filed into (date, time, video), level by level.
        level, visited = [placement.folder_id], {placement.folder_id}
        for _ in range(POSTED_DEPTH):
            below: list[str] = []
            for parent in level:
                for folder in await _list_all_folders(client, parent):
                    if folder.id in visited:
                        continue
                    visited.add(folder.id)
                    below.append(folder.id)
                    ctx.posted_parents[folder.id] = placement.folder_id
                    inside = Placement(placement.format, "posted", folder.id, placement.folder_id)
                    for file in await _list_all_videos(client, folder.id):
                        if file.id not in seen:
                            seen.add(file.id)
                            listed.append((file, inside))
            level = below

    existing = {post.drive_file_id: post for post in await _linked_posts(ctx.db)}
    for file, placement in listed:
        post = existing.get(file.id)
        if post is not None:
            await _reconcile_known(ctx, post, file)
        else:
            created = _import_new(ctx, file, placement)
            if created is not None:
                existing[file.id] = created

    # A linked post whose file was not listed anywhere may have been deleted, trashed or
    # moved away while we were not watching (this is also the recovery path for an expired
    # cursor), so ask Drive about each of them.
    for file_id, post in list(existing.items()):
        if file_id in seen or post.sync_state not in _VERIFY_STATES:
            continue
        try:
            file = await client.get_file(file_id)
        except DriveNotFoundError:
            _set_state(ctx, post, "missing")
            continue
        await _reconcile_known(ctx, post, file)

    if report.deferred == 0:
        state.changes_page_token = cursor
        report.cursor_advanced = True
    # else: leave the cursor unset so the next run lists again and picks up the files that
    # were still uploading (they would never show up in the changes feed from `cursor`).
    state.updated_at = ctx.now
    await ctx.db.commit()


async def _list_all_folders(client: DriveClient, folder_id: str) -> list[DriveFile]:
    folders: list[DriveFile] = []
    token: str | None = None
    while True:
        page = await client.list_folders(folder_id, token)
        folders.extend(page.files)
        token = page.next_page_token
        if not token:
            return folders


async def _list_all_videos(client: DriveClient, folder_id: str) -> list[DriveFile]:
    files: list[DriveFile] = []
    token: str | None = None
    while True:
        page = await client.list_videos(folder_id, token)
        files.extend(page.files)
        token = page.next_page_token
        if not token:
            return files


# --------------------------------------------------------------------------- incremental


async def _incremental(ctx: _Context, client: DriveClient, state) -> None:
    ctx.report.mode = "incremental"
    token = state.changes_page_token
    while True:
        page = await client.list_changes(token)
        deferred_before = ctx.report.deferred
        await _apply_changes(ctx, page.changes)
        if ctx.report.deferred > deferred_before:
            # A new file is still uploading. Keep the cursor at the start of this page so the
            # next run reads it again; re-applying a page is idempotent.
            await ctx.db.commit()
            return
        following = page.next_page_token or page.new_start_page_token
        if following:
            state.changes_page_token = following
            state.updated_at = ctx.now
            ctx.report.cursor_advanced = True
        # The new cursor is persisted in the same commit as the changes it covers.
        await ctx.db.commit()
        if not page.next_page_token:
            return
        token = page.next_page_token


async def _apply_changes(ctx: _Context, changes: Sequence[DriveChange]) -> None:
    known = await _posts_by_file_id(ctx.db, [change.file_id for change in changes])
    for change in changes:
        post = known.get(change.file_id)
        if change.removed:
            if post is not None:
                _set_state(ctx, post, "missing")
            continue
        file = change.file
        if file is None or file.is_folder:
            continue
        if post is not None:
            await _reconcile_known(ctx, post, file)
            continue
        if not file.is_video or file.trashed:
            continue
        placement = await _locate(ctx, file.parents)
        if placement is None:
            continue
        created = _import_new(ctx, file, placement)
        if created is not None:
            known[file.id] = created


async def _posted_root_of(ctx: _Context, folder_id: str) -> str | None:
    """The mapped "posted" folder that ``folder_id`` sits under (one to ``POSTED_DEPTH`` levels), else ``None``."""
    if folder_id in ctx.posted_parents:
        return ctx.posted_parents[folder_id]

    async def lookup(candidate: str) -> DriveFile | None:
        if candidate not in ctx.folder_cache:
            try:
                ctx.folder_cache[candidate] = await ctx.client.get_folder(candidate)
            except (DriveNotFoundError, DriveNotAFolderError):
                ctx.folder_cache[candidate] = None  # not visible, or not a folder: it is not one of ours
        return ctx.folder_cache[candidate]

    root = await posted_root_above(folder_id, ctx.folders.posted_roots(), lookup)
    ctx.posted_parents[folder_id] = root
    return root


async def _locate(ctx: _Context, parents: Sequence[str]) -> Placement | None:
    """Where a file sits: in a mapped folder, or in a folder under a "posted" folder."""
    placement = ctx.folders.locate(parents)
    if placement is not None:
        return placement
    for parent in parents:
        root = await _posted_root_of(ctx, parent)
        if root is not None:
            return ctx.folders.in_posted_folder(root, parent)
    return None


async def _posts_by_file_id(db: AsyncSession, file_ids: Sequence[str]) -> dict[str, ContentPost]:
    unique = list(dict.fromkeys(file_ids))
    found: dict[str, ContentPost] = {}
    for start in range(0, len(unique), _LOOKUP_CHUNK):
        chunk = unique[start : start + _LOOKUP_CHUNK]
        rows = await db.scalars(select(ContentPost).where(ContentPost.drive_file_id.in_(chunk)))
        found.update({post.drive_file_id: post for post in rows.all()})
    return found


async def _linked_posts(db: AsyncSession) -> list[ContentPost]:
    rows = await db.scalars(select(ContentPost).where(ContentPost.drive_file_id.is_not(None)))
    return list(rows.all())


# --------------------------------------------------------------------------- reconciliation


def _set_state(ctx: _Context, post: ContentPost, state: str) -> None:
    if post.sync_state == state:
        return
    post.sync_state = state
    post.updated_at = ctx.now
    if state == "missing":
        ctx.report.missing += 1
    elif state == "detached":
        ctx.report.detached += 1


async def _reconcile_known(ctx: _Context, post: ContentPost, file: DriveFile) -> None:
    """Fold what Drive says about a linked file into its post."""
    content_changed = _refresh_metadata(ctx, post, file)

    if file.trashed:
        _set_state(ctx, post, "missing")
        return
    placement = await _locate(ctx, file.parents)
    if placement is None or placement.format != post.format:
        # Outside the two folders of the post's own format: leave the file alone and say so.
        _set_state(ctx, post, "detached")
        return

    if post.sync_state in ("missing", "detached"):
        post.sync_state = "ok"
        post.updated_at = ctx.now
        ctx.report.restored += 1

    if placement.folder_id != post.drive_parent_id:
        # Only a parent that differs from the one we stored counts as an external move.
        post.drive_parent_id = placement.folder_id
        post.drive_root_id = placement.root_id
        post.updated_at = ctx.now
        if placement.kind == "posted" and post.status != "posted":
            _mark_posted(ctx, post)
        elif placement.kind == "unposted" and post.status == "posted":
            _mark_unposted(ctx, post)

    if file.thumbnail_link and (post.thumb_cached_at is None or content_changed):
        ctx.report.thumbnails.append(ThumbnailJob(post.id, file.thumbnail_link))


def _mark_posted(ctx: _Context, post: ContentPost) -> None:
    """The file was moved to "Postados" outside the app."""
    channels = service.ordered_channels(post)
    if not channels:
        for platform in _channels_for_posted(ctx, post.format):
            channel = ContentPostChannel(
                platform=platform,
                title=None,
                description="",
                hashtags=[],
                status="pending",
                ai_fields=[],
            )
            post.channels.append(channel)
            channels.append(channel)
    for channel in channels:
        channel.status = "posted"
        if channel.posted_at is None:
            channel.posted_at = ctx.now
    service.recompute_post(post, touched=True)
    ctx.report.marked_posted += 1


def _mark_unposted(ctx: _Context, post: ContentPost) -> None:
    """The file was moved back to "Não postados" outside the app."""
    for channel in service.ordered_channels(post):
        service.reset_channel(channel)
    service.recompute_post(post, touched=True)
    ctx.report.marked_unposted += 1


def _channels_for_posted(ctx: _Context, post_format: str) -> list[str]:
    configured = list(ctx.default_channels.get(post_format) or [])
    # A post can only derive to "posted" with at least one channel.
    return configured or list(rules.DEFAULT_CHANNELS[post_format])


def _refresh_metadata(ctx: _Context, post: ContentPost, file: DriveFile) -> bool:
    """Update Drive-owned fields only. Returns True when the video content looks replaced."""
    changed = False
    content_changed = False
    name = _clean_name(file.name)
    if name and name != post.file_name:
        post.file_name = name
        changed = True
    for attribute, value in (
        ("mime_type", file.mime_type[:_MIME_MAX] if file.mime_type else None),
        ("size_bytes", file.size),
        ("duration_ms", file.video_duration_ms),
        ("width", file.video_width),
        ("height", file.video_height),
    ):
        # Drive fills duration/size in after processing; never blank a value it stops sending.
        if value is not None and getattr(post, attribute) != value:
            if attribute in ("size_bytes", "duration_ms") and getattr(post, attribute) is not None:
                content_changed = True
            setattr(post, attribute, value)
            changed = True
    if changed:
        post.updated_at = ctx.now
        ctx.report.updated += 1
    return content_changed


# --------------------------------------------------------------------------- importing


def _clean_name(name: str | None) -> str:
    return (name or "").strip()[:_FILE_NAME_MAX]


def _is_fresh(file: DriveFile, now: datetime) -> bool:
    if file.modified_time is None:
        return False
    age = now - file.modified_time
    return -FUTURE_SKEW < age < FRESH_WINDOW


def _import_new(ctx: _Context, file: DriveFile, placement: Placement) -> ContentPost | None:
    """Create a post for a video we have not seen, or ``None`` when it is skipped."""
    posted = placement.kind == "posted"
    if posted and not ctx.import_posted:
        return None
    if _is_fresh(file, ctx.now):
        ctx.report.deferred += 1
        return None

    ctx.sequence += 1
    created_at = ctx.now + timedelta(microseconds=ctx.sequence)  # keeps Drive's listing order
    platforms = list(ctx.default_channels.get(placement.format) or [])
    if posted and not platforms:
        platforms = _channels_for_posted(ctx, placement.format)
    post = ContentPost(
        id=str(uuid.uuid4()),
        format=placement.format,
        status="new",
        drive_file_id=file.id,
        drive_parent_id=placement.folder_id,
        drive_root_id=placement.root_id,
        file_name=_clean_name(file.name) or "video",
        mime_type=file.mime_type[:_MIME_MAX] if file.mime_type else None,
        size_bytes=file.size,
        duration_ms=file.video_duration_ms,
        width=file.video_width,
        height=file.video_height,
        sync_state="ok",
        notes="",
        ai_attempts=0,
        created_at=created_at,
        updated_at=created_at,
        channels=[
            ContentPostChannel(
                platform=platform,
                title=None,
                description="",
                hashtags=[],
                status="posted" if posted else "pending",
                ai_fields=[],
            )
            for platform in platforms
        ],
    )
    service.recompute_post(post)
    ctx.db.add(post)
    ctx.report.created += 1
    if file.thumbnail_link:
        ctx.report.thumbnails.append(ThumbnailJob(post.id, file.thumbnail_link))
    return post

