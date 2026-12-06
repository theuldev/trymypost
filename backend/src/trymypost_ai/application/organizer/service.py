"""Database orchestration for the post organizer.

Routes pass plain values and receive JSON-ready dicts. Failures are raised as
`OrganizerError` subclasses so this module stays free of any web framework; the
transport layer maps them to HTTP status codes. Datetimes are stored in UTC and
returned as ISO-8601 strings ending in "Z".
"""
from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Sequence

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from trymypost_ai.infrastructure.db.tenancy import singleton_id
from trymypost_ai.application.organizer import (
    caption_errors,
    drive_queue,
    drive_state,
    rules,
    slots as slot_logic,
    youtube_errors,
    youtube_metadata,
)
from trymypost_ai.application.organizer.drive_folders import mapped_ids
from trymypost_ai.infrastructure.db.models.organizer import (
    ContentPost,
    ContentPostChannel,
    DriveMoveJob,
    YoutubeUploadJob,
    OrganizerSettings,
    PostingSlot,
)

UTC = timezone.utc
FOLDER_KEYS = ("short_unposted", "short_posted", "long_unposted", "long_posted")
DEFAULT_POLL_INTERVAL_SECONDS = 60
POLL_INTERVAL_RANGE = (30, 3600)
EDITABLE_STATUSES = ("new", "draft")


class OrganizerError(Exception):
    """Base class; `code` is the machine-readable `detail` returned to clients."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class NotFound(OrganizerError):
    pass


class Conflict(OrganizerError):
    pass


class Invalid(OrganizerError):
    pass


# --------------------------------------------------------------------------- time helpers


def now_utc() -> datetime:
    return datetime.now(UTC)


def utc(value: datetime | None) -> datetime | None:
    """Normalize to an aware UTC datetime. Naive values (SQLite) are already UTC."""
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def iso(value: datetime | None) -> str | None:
    value = utc(value)
    if value is None:
        return None
    precision = "milliseconds" if value.microsecond else "seconds"
    return value.isoformat(timespec=precision).replace("+00:00", "Z")


# --------------------------------------------------------------------------- settings


DEFAULT_YOUTUBE_CATEGORY = "28"  # Science & Technology


def default_settings() -> dict[str, Any]:
    return {
        "folders": {key: None for key in FOLDER_KEYS},
        "auto_move_on_posted": True,
        "import_already_posted": True,
        "default_channels": {
            post_format: list(platforms) for post_format, platforms in rules.DEFAULT_CHANNELS.items()
        },
        "poll_interval_seconds": DEFAULT_POLL_INTERVAL_SECONDS,
        "ai_auto_generate": False,
        "youtube_category_id": DEFAULT_YOUTUBE_CATEGORY,
        "youtube_add_shorts_tag": True,
        "youtube_notify_subscribers": True,
    }


def _clean_folders(stored: Any) -> dict[str, Any]:
    stored = stored if isinstance(stored, dict) else {}
    folders: dict[str, Any] = {}
    for key in FOLDER_KEYS:
        ref = stored.get(key)
        if isinstance(ref, dict) and ref.get("id"):
            folders[key] = {"id": str(ref["id"]), "name": str(ref.get("name") or "")}
        else:
            folders[key] = None
    return folders


def _clean_default_channels(stored: Any) -> dict[str, list[str]]:
    stored = stored if isinstance(stored, dict) else {}
    cleaned: dict[str, list[str]] = {}
    for post_format in rules.FORMATS:
        wanted = stored.get(post_format)
        if not isinstance(wanted, list):
            cleaned[post_format] = list(rules.DEFAULT_CHANNELS[post_format])
            continue
        valid = rules.platforms_for_format(post_format)
        cleaned[post_format] = [
            platform for platform in rules.PLATFORMS if platform in wanted and platform in valid
        ]
    return cleaned


def settings_to_dict(row: OrganizerSettings | None) -> dict[str, Any]:
    if row is None:
        return default_settings()
    return {
        "folders": _clean_folders(row.folders),
        "auto_move_on_posted": bool(row.auto_move_on_posted),
        "import_already_posted": bool(row.import_already_posted),
        "default_channels": _clean_default_channels(row.default_channels),
        "poll_interval_seconds": int(row.poll_interval_seconds),
        "ai_auto_generate": bool(row.ai_auto_generate),
        "youtube_category_id": str(row.youtube_category_id or DEFAULT_YOUTUBE_CATEGORY),
        "youtube_add_shorts_tag": bool(row.youtube_add_shorts_tag),
        "youtube_notify_subscribers": bool(row.youtube_notify_subscribers),
    }


async def get_settings(db: AsyncSession) -> dict[str, Any]:
    return settings_to_dict(await db.get(OrganizerSettings, singleton_id()))


async def save_settings(db: AsyncSession, data: dict[str, Any]) -> dict[str, Any]:
    low, high = POLL_INTERVAL_RANGE
    if not low <= int(data["poll_interval_seconds"]) <= high:
        raise Invalid("invalid_poll_interval")
    default_channels = data["default_channels"]
    for post_format in rules.FORMATS:
        channels = list(default_channels.get(post_format, []))
        valid = rules.platforms_for_format(post_format)
        if len(set(channels)) != len(channels) or any(platform not in valid for platform in channels):
            raise Invalid("invalid_platform_for_format")
    folders = _clean_folders(data["folders"])
    mapped = [ref["id"] for ref in folders.values() if ref]
    if len(set(mapped)) != len(mapped):
        # One Drive folder in two roles would make a file's format and move target ambiguous.
        raise Invalid("duplicate_folder")
    row = await db.get(OrganizerSettings, singleton_id())
    if row is None:
        row = OrganizerSettings(id=singleton_id())
        db.add(row)
        previous_ids: set[str] = set()
        previous_import_posted = False
    else:
        previous_ids = mapped_ids(row.folders)
        previous_import_posted = bool(row.import_already_posted)
    row.folders = folders
    row.auto_move_on_posted = bool(data["auto_move_on_posted"])
    row.import_already_posted = bool(data["import_already_posted"])
    row.default_channels = _clean_default_channels(default_channels)
    row.poll_interval_seconds = int(data["poll_interval_seconds"])
    # Callers that predate the switch (and omit it) keep what is stored; a new row is off.
    row.ai_auto_generate = bool(data.get("ai_auto_generate", bool(row.ai_auto_generate)))
    # Same rule for the YouTube defaults: callers that omit them keep what is stored.
    row.youtube_category_id = str(data.get("youtube_category_id") or row.youtube_category_id or DEFAULT_YOUTUBE_CATEGORY)
    row.youtube_add_shorts_tag = bool(data.get("youtube_add_shorts_tag", bool(row.youtube_add_shorts_tag)))
    row.youtube_notify_subscribers = bool(data.get("youtube_notify_subscribers", bool(row.youtube_notify_subscribers)))
    row.updated_at = now_utc()
    # A different folder mapping (or newly asking for already-posted videos) invalidates the
    # changes cursor: the next sync run does a full, idempotent import.
    if set(mapped) != previous_ids or (row.import_already_posted and not previous_import_posted):
        await drive_state.reset_cursor(db)
    await db.commit()
    return settings_to_dict(row)


# --------------------------------------------------------------------------- post views


def _channel_state(channel: ContentPostChannel) -> rules.ChannelState:
    return rules.ChannelState(
        platform=channel.platform,
        title=channel.title,
        description=channel.description or "",
        hashtags=tuple(channel.hashtags or ()),
        scheduled_at=utc(channel.scheduled_at),
        status=channel.status,
        posted_at=utc(channel.posted_at),
    )


def _ordered_channels(post: ContentPost) -> list[ContentPostChannel]:
    return sorted(post.channels, key=lambda channel: rules.platform_order(channel.platform))


def _states(post: ContentPost) -> list[rules.ChannelState]:
    return [_channel_state(channel) for channel in _ordered_channels(post)]


def serialize_channel(channel: ContentPostChannel) -> dict[str, Any]:
    return {
        "platform": channel.platform,
        "title": channel.title if rules.requires_title(channel.platform) else None,
        "description": channel.description or "",
        "hashtags": list(channel.hashtags or []),
        "scheduled_at": iso(channel.scheduled_at),
        "status": channel.status,
        "posted_at": iso(channel.posted_at),
        "post_url": channel.post_url,
        "ai_fields": caption_errors.clean_ai_fields(channel.ai_fields),
    }


def channel_writable_fields(channel: ContentPostChannel) -> list[str]:
    """The fields of the channel the AI may write: blank, or written by the AI and untouched."""
    return caption_errors.writable_fields(
        requires_title=rules.requires_title(channel.platform),
        title=channel.title,
        description=channel.description,
        hashtags=channel.hashtags,
        ai_fields=channel.ai_fields,
    )


def post_ineligible_reason(post: ContentPost) -> str | None:
    """Why AI captions cannot be generated for the post (``None`` when they can).

    Besides the video limits, a post needs at least one existing channel with a field the AI
    may write; once the person has typed every field themselves there is nothing to do.
    """
    return caption_errors.ineligible_reason(
        format=post.format,
        drive_file_id=post.drive_file_id,
        sync_state=post.sync_state,
        status=post.status,
        duration_ms=post.duration_ms,
        size_bytes=post.size_bytes,
        has_writable_field=any(channel_writable_fields(channel) for channel in post.channels),
    )


def serialize_ai(post: ContentPost, provider: str | None = None) -> dict[str, Any]:
    """The ``ai`` block of a post. ``provider`` is the configured AI provider (upper case,
    ``None`` when AI is not usable); this module never reads the settings, so the routes fill
    it in after the service call (``with_ai_provider``)."""
    reason = post_ineligible_reason(post)
    status = post.ai_status if post.ai_status in caption_errors.AI_STATUSES else None
    return {
        "status": status,
        "error": post.ai_error if status is not None else None,
        "generated_at": iso(post.ai_generated_at),
        "eligible": reason is None,
        "ineligible_reason": reason,
        "provider": provider,
    }


def with_ai_provider(payload: dict[str, Any], provider: str | None) -> dict[str, Any]:
    """Set ``ai.provider`` on a post payload, or on every post of an ``{"items": [...]}`` page.

    Mutates and returns ``payload`` (the dicts are built per request, never shared).
    """
    posts = payload["items"] if "items" in payload else [payload]
    for post in posts:
        post["ai"]["provider"] = provider
    return payload


def serialize_youtube(post: ContentPost) -> dict[str, Any]:
    """The ``youtube`` block of a post. Until YouTube publishing is connected: not connected, nothing queued."""
    platform = next((c.platform for c in _ordered_channels(post) if c.platform in ("youtube", "youtube_shorts")), None)
    return {
        "platform": platform,
        "connection": "not_connected",
        "status": None,
        "error": None,
        "bytes_sent": 0,
        "bytes_total": None,
        "video_id": None,
        "video_url": None,
        "privacy": None,
        "publish_at": None,
        "eligible": False,
        "ineligible_reason": None,
    }


def _thumbnail_version(post: ContentPost) -> str | None:
    """Changes whenever the picture shown for the post does, so a client can tell its copy is stale."""
    stamps = [utc(moment) for moment in (post.cover_set_at, post.thumb_cached_at) if moment is not None]
    return iso(max(stamps)) if stamps else None


def serialize_post(post: ContentPost) -> dict[str, Any]:
    readiness = rules.derive_readiness(_states(post))
    return {
        "id": post.id,
        "format": post.format,
        "status": post.status,
        "source": post.source,
        "file_name": post.file_name,
        "drive_file_id": post.drive_file_id,
        "mime_type": post.mime_type,
        "size_bytes": post.size_bytes,
        "duration_ms": post.duration_ms,
        "width": post.width,
        "height": post.height,
        "has_thumbnail": post.thumb_cached_at is not None or post.cover_set_at is not None,
        "has_cover": post.cover_set_at is not None,
        "thumbnail_version": _thumbnail_version(post),
        "scheduled_at": iso(post.scheduled_at),
        "posted_at": iso(post.posted_at),
        "sync_state": post.sync_state,
        "notes": post.notes or "",
        "channels": [serialize_channel(channel) for channel in _ordered_channels(post)],
        "readiness": {
            "ready": readiness.ready,
            "missing": [{"code": code, "platform": platform} for code, platform in readiness.missing],
        },
        "ai": serialize_ai(post),
        "youtube": serialize_youtube(post),
        "created_at": iso(post.created_at),
        "updated_at": iso(post.updated_at),
    }


def _recompute(post: ContentPost, *, touched: bool = False) -> None:
    """Re-derive status and posted_at after any change to the post or its channels."""
    states = _states(post)
    post.status = rules.derive_status(
        previous=post.status,
        post_scheduled_at=utc(post.scheduled_at),
        notes=post.notes or "",
        channels=states,
        touched=touched,
    )
    post.posted_at = rules.derive_posted_at(post.status, states)
    post.updated_at = now_utc()


def recompute_post(post: ContentPost, *, touched: bool = False) -> None:
    """Public entry to the status derivation for code outside this module (Drive sync)."""
    _recompute(post, touched=touched)


def ordered_channels(post: ContentPost) -> list[ContentPostChannel]:
    return _ordered_channels(post)


def reset_channel(channel: ContentPostChannel) -> None:
    _reset_channel(channel)


def _post_instants(post: ContentPost, *, history: bool) -> list[datetime]:
    return rules.schedule_instants(
        status=post.status,
        post_scheduled_at=utc(post.scheduled_at),
        channels=_states(post),
        include_posted_channels=history,
    )


def _clean_hashtags(values: Iterable[str]) -> list[str]:
    return [tag.strip() for tag in values if tag and tag.strip()]


def _clean_title(platform: str, title: str | None) -> str | None:
    if title is None:
        return None
    if not rules.requires_title(platform):
        raise Invalid("title_not_allowed")
    return title.strip()


def _check_platform(post_format: str, platform: str) -> None:
    if platform not in rules.platforms_for_format(post_format):
        raise Invalid("invalid_platform_for_format")


# --------------------------------------------------------------------------- posts


async def _load_post(db: AsyncSession, post_id: str) -> ContentPost:
    post = await db.get(ContentPost, post_id)
    if post is None:
        raise NotFound("post_not_found")
    return post


async def get_post(db: AsyncSession, post_id: str) -> dict[str, Any]:
    return serialize_post(await _load_post(db, post_id))


async def list_posts(
    db: AsyncSession,
    *,
    status: str | None = None,
    format: str | None = None,
    q: str | None = None,
    scheduled_from: datetime | None = None,
    scheduled_to: datetime | None = None,
    unscheduled: bool = False,
    limit: int = 500,
    offset: int = 0,
) -> dict[str, Any]:
    """Filter, order and paginate posts.

    Status and format narrow the query; the rest runs in Python because the effective
    schedule spans channels and `lower()` in SQLite only folds ASCII (accented
    Portuguese text must match case-insensitively).
    """
    statement = select(ContentPost)
    if status:
        statement = statement.where(ContentPost.status == status)
    if format:
        statement = statement.where(ContentPost.format == format)
    posts = list((await db.scalars(statement)).all())

    needle = q.strip().casefold() if q and q.strip() else None
    start, end = utc(scheduled_from), utc(scheduled_to)
    timelines: dict[str, list[datetime]] = {}
    kept: list[ContentPost] = []
    for post in posts:
        if needle is not None and not _matches_text(post, needle):
            continue
        instants = _post_instants(post, history=True)
        if unscheduled and instants:
            continue
        if (start is not None or end is not None) and not any(
            (start is None or instant >= start) and (end is None or instant < end)
            for instant in instants
        ):
            continue
        timelines[post.id] = instants
        kept.append(post)

    # Newest first, then a stable sort by schedule so ties keep that order. Posts
    # without any schedule go last.
    kept.sort(key=lambda post: (utc(post.created_at), post.id), reverse=True)
    kept.sort(
        key=lambda post: (
            not timelines[post.id],
            min(timelines[post.id]) if timelines[post.id] else datetime.max.replace(tzinfo=UTC),
        )
    )
    page = kept[offset : offset + limit]
    return {"items": [serialize_post(post) for post in page], "total": len(kept)}


def _matches_text(post: ContentPost, needle: str) -> bool:
    haystacks = [post.file_name or "", post.notes or ""]
    for channel in post.channels:
        haystacks.extend([channel.title or "", channel.description or ""])
    return any(needle in text.casefold() for text in haystacks)


async def create_post(db: AsyncSession, data: dict[str, Any]) -> dict[str, Any]:
    post_format = data["format"]
    if post_format not in rules.FORMATS:
        raise Invalid("invalid_format")
    requested = data.get("channels")
    if requested is None:
        defaults = (await get_settings(db))["default_channels"][post_format]
        requested = [{"platform": platform} for platform in defaults]
    seen: set[str] = set()
    for item in requested:
        _check_platform(post_format, item["platform"])
        if item["platform"] in seen:
            raise Invalid("duplicate_channel")
        seen.add(item["platform"])

    now = now_utc()
    post = ContentPost(
        id=str(uuid.uuid4()),
        format=post_format,
        status="new",
        file_name=data["file_name"],
        notes=data.get("notes") or "",
        scheduled_at=utc(data.get("scheduled_at")),
        sync_state="ok",
        ai_attempts=0,
        created_at=now,
        updated_at=now,
        channels=[],  # initialize the collection: lazy loading is unavailable in async code
    )
    for item in requested:
        platform = item["platform"]
        post.channels.append(
            ContentPostChannel(
                platform=platform,
                title=_clean_title(platform, item.get("title")),
                description=item.get("description") or "",
                hashtags=_clean_hashtags(item.get("hashtags") or []),
                scheduled_at=utc(item.get("scheduled_at")),
                status="pending",
                ai_fields=[],
            )
        )
    _recompute(post)
    db.add(post)
    await db.commit()
    return serialize_post(post)


async def update_post(db: AsyncSession, post_id: str, fields: dict[str, Any]) -> dict[str, Any]:
    post = await _load_post(db, post_id)
    previous = post.status
    if "file_name" in fields:
        post.file_name = fields["file_name"]
    if "notes" in fields:
        post.notes = fields["notes"] or ""
    if "scheduled_at" in fields:
        post.scheduled_at = utc(fields["scheduled_at"])
    _recompute(post)
    await drive_queue.on_status_change(db, post, previous)
    await db.commit()
    return serialize_post(post)


async def set_cover(db: AsyncSession, post_id: str) -> dict[str, Any]:
    """Record that the post has a cover now (the picture itself is stored by the caller, see ``covers``)."""
    post = await _load_post(db, post_id)
    now = now_utc()
    post.cover_set_at = now
    post.updated_at = now
    await db.commit()
    return serialize_post(post)


async def clear_cover(db: AsyncSession, post_id: str) -> dict[str, Any]:
    """Record that the post has no cover. A post without one is returned as it is."""
    post = await _load_post(db, post_id)
    if post.cover_set_at is not None:
        post.cover_set_at = None
        post.updated_at = now_utc()
        await db.commit()
    return serialize_post(post)


async def delete_post(db: AsyncSession, post_id: str) -> None:
    post = await _load_post(db, post_id)
    if post.source != "manual" and post.sync_state != "missing":
        raise Conflict("drive_linked")
    # SQLite does not enforce the FK cascade unless the pragma is on, so be explicit.
    await db.execute(delete(DriveMoveJob).where(DriveMoveJob.post_id == post.id))
    await db.execute(delete(YoutubeUploadJob).where(YoutubeUploadJob.post_id == post.id))
    await db.delete(post)
    await db.commit()


async def set_status(
    db: AsyncSession,
    post_id: str,
    status: str,
    *,
    scheduled_at: datetime | None = None,
) -> dict[str, Any]:
    post = await _load_post(db, post_id)
    previous = post.status
    channels = _ordered_channels(post)
    if status == "posted":
        if not channels:
            raise Conflict("no_channels")
        now = now_utc()
        for channel in channels:
            if channel.status != "posted":
                channel.status = "posted"
            if channel.posted_at is None:
                channel.posted_at = now
    elif status == "scheduled":
        new_schedule = utc(scheduled_at)
        has_schedule = (
            new_schedule is not None
            or post.scheduled_at is not None
            or any(channel.scheduled_at is not None for channel in channels)
        )
        if not has_schedule:
            raise Invalid("schedule_required")
        if new_schedule is not None:
            post.scheduled_at = new_schedule
        for channel in channels:
            _reset_channel(channel)
    elif status == "draft":
        post.scheduled_at = None
        for channel in channels:
            channel.scheduled_at = None
            _reset_channel(channel)
    else:
        raise Invalid("invalid_status")
    _recompute(post, touched=True)
    await drive_queue.on_status_change(db, post, previous)
    await db.commit()
    return serialize_post(post)


def _reset_channel(channel: ContentPostChannel) -> None:
    channel.status = "pending"
    channel.posted_at = None
    channel.post_url = None


# --------------------------------------------------------------------------- channels


async def upsert_channel(
    db: AsyncSession, post_id: str, platform: str, fields: dict[str, Any]
) -> dict[str, Any]:
    post = await _load_post(db, post_id)
    previous = post.status
    _check_platform(post.format, platform)
    channel = next((item for item in post.channels if item.platform == platform), None)
    title = _clean_title(platform, fields["title"]) if "title" in fields else None
    if channel is None:
        channel = ContentPostChannel(
            platform=platform, description="", hashtags=[], status="pending", ai_fields=[]
        )
        post.channels.append(channel)
    edited: set[str] = set()
    if "title" in fields:
        if (channel.title or "") != (title or ""):
            edited.add("title")
        channel.title = title
    if "description" in fields:
        description = fields["description"] or ""
        if (channel.description or "") != description:
            edited.add("description")
        channel.description = description
    if "hashtags" in fields:
        hashtags = _clean_hashtags(fields["hashtags"] or [])
        if list(channel.hashtags or []) != hashtags:
            edited.add("hashtags")
        channel.hashtags = hashtags
    if "scheduled_at" in fields:
        channel.scheduled_at = utc(fields["scheduled_at"])
    if edited:
        # The person changed text the AI wrote: it is theirs now, so the "by AI" mark goes.
        # Saving a field with the value it already has is not an edit, which keeps the mark
        # on the fields of a form that only changed one of them.
        channel.ai_fields = [
            name for name in caption_errors.clean_ai_fields(channel.ai_fields) if name not in edited
        ]
    _recompute(post)
    await drive_queue.on_status_change(db, post, previous)
    await db.commit()
    return serialize_post(post)


_AI_TITLE_MAX = 100
_AI_TEXT_MAX = 20_000
_AI_HASHTAG_MAX = 100
_AI_HASHTAGS_MAX = 30
# Where the single title of the AI answer goes: only the YouTube channels have one.
_AI_TITLE_PLATFORM = "youtube_shorts"


def _clean_ai_hashtags(values: Iterable[str]) -> list[str]:
    cleaned = [tag for tag in _clean_hashtags(values) if len(tag) <= _AI_HASHTAG_MAX]
    return cleaned[:_AI_HASHTAGS_MAX]


async def fill_ai_channel_fields(
    db: AsyncSession,
    post_id: str,
    title: str | None,
    channels: dict[str, tuple[str, list[str]]],
) -> dict[str, list[str]] | None:
    """Write AI captions into the fields the AI may write. Never touches text the person typed.

    A field is writable when it is blank *now*, or when the AI wrote it earlier and it is
    still listed in the channel's ``ai_fields`` (the person has not edited it since). The post
    is re-read inside this transaction, so whatever the person typed while the model was
    working wins. ``channels`` maps a platform to ``(description, hashtags)``; ``title`` goes
    to the ``youtube_shorts`` channel. Only channels the post already has are touched (none
    is created), and an empty answer for a field leaves it as it is.

    Fields that changed are recorded in the channel's ``ai_fields`` (they stay marked until
    the person edits them), the status is re-derived (filling text moves a ``new`` post to
    ``draft``), and the generation is closed as ``done``.

    Returns the fields written per platform, or ``None`` when the post is gone or no longer
    takes captions (posted, detached or missing): nothing is written and the generation is
    simply dropped.
    """
    post = await db.get(ContentPost, post_id, populate_existing=True)
    if post is None:
        return None
    reason = post_ineligible_reason(post)
    if reason in (
        caption_errors.NOT_A_SHORT,
        caption_errors.NO_FILE,
        caption_errors.ALREADY_POSTED,
    ):
        if post.ai_status == caption_errors.AI_GENERATING:
            post.ai_status = None
            post.ai_error = None
            post.ai_next_attempt_at = None
        await db.commit()
        return None

    previous = post.status
    now = now_utc()
    by_platform = {channel.platform: channel for channel in post.channels}
    writable = {platform: channel_writable_fields(channel) for platform, channel in by_platform.items()}
    written: dict[str, list[str]] = {}

    def record(platform: str, field: str) -> None:
        written.setdefault(platform, []).append(field)

    clean_title = " ".join((title or "").split())[:_AI_TITLE_MAX]
    title_channel = by_platform.get(_AI_TITLE_PLATFORM)
    if (
        clean_title
        and title_channel is not None
        and "title" in writable[_AI_TITLE_PLATFORM]
        and title_channel.title != clean_title
    ):
        title_channel.title = clean_title
        record(_AI_TITLE_PLATFORM, "title")

    for platform, (description, hashtags) in channels.items():
        channel = by_platform.get(platform)
        if channel is None:
            continue
        text = (description or "").strip()[:_AI_TEXT_MAX]
        if text and "description" in writable[platform] and channel.description != text:
            channel.description = text
            record(platform, "description")
        tags = _clean_ai_hashtags(hashtags or [])
        if tags and "hashtags" in writable[platform] and list(channel.hashtags or []) != tags:
            channel.hashtags = tags
            record(platform, "hashtags")

    for platform, fields in written.items():
        channel = by_platform[platform]
        channel.ai_fields = caption_errors.clean_ai_fields(
            [*caption_errors.clean_ai_fields(channel.ai_fields), *fields]
        )
    if written:
        _recompute(post)
    post.ai_status = caption_errors.AI_DONE
    post.ai_error = None
    post.ai_attempts = 0
    post.ai_next_attempt_at = None
    post.ai_generated_at = now
    await drive_queue.on_status_change(db, post, previous)
    await db.commit()
    return written


async def delete_channel(db: AsyncSession, post_id: str, platform: str) -> dict[str, Any]:
    post = await _load_post(db, post_id)
    previous = post.status
    channel = next((item for item in post.channels if item.platform == platform), None)
    if channel is None:
        raise NotFound("channel_not_found")
    post.channels.remove(channel)
    _recompute(post)
    await drive_queue.on_status_change(db, post, previous)
    await db.commit()
    return serialize_post(post)


async def set_channel_status(
    db: AsyncSession, post_id: str, platform: str, status: str, fields: dict[str, Any]
) -> dict[str, Any]:
    post = await _load_post(db, post_id)
    previous = post.status
    channel = next((item for item in post.channels if item.platform == platform), None)
    if channel is None:
        raise NotFound("channel_not_found")
    if status == "posted":
        channel.status = "posted"
        channel.posted_at = utc(fields.get("posted_at")) or now_utc()
        if "post_url" in fields:
            url = (fields["post_url"] or "").strip()
            channel.post_url = url or None
    elif status == "pending":
        _reset_channel(channel)
    else:
        raise Invalid("invalid_status")
    _recompute(post)
    await drive_queue.on_status_change(db, post, previous)
    await db.commit()
    return serialize_post(post)


# --------------------------------------------------------------------------- slots


def serialize_slot(slot: PostingSlot) -> dict[str, Any]:
    return {
        "id": slot.id,
        "weekdays": list(slot.weekdays or []),
        "time": slot.time,
        "format": slot.format,
        "platforms": list(slot.platforms or []),
        "active": bool(slot.active),
        "timezone": slot.timezone,
    }


def _slot_spec(slot: PostingSlot) -> slot_logic.SlotSpec:
    return slot_logic.SlotSpec(
        id=slot.id,
        weekdays=tuple(slot.weekdays or ()),
        time=slot.time,
        format=slot.format,
        platforms=tuple(slot.platforms or ()),
        active=bool(slot.active),
        timezone=slot.timezone,
    )


def _validate_slot(data: dict[str, Any]) -> dict[str, Any]:
    weekdays = sorted(set(data["weekdays"]))
    if not weekdays or any(day not in range(1, 8) for day in weekdays):
        raise Invalid("invalid_weekdays")
    if not slot_logic.is_valid_time(data["time"]):
        raise Invalid("invalid_time")
    if data["format"] not in rules.SLOT_FORMATS:
        raise Invalid("invalid_format")
    allowed = rules.platforms_for_slot_format(data["format"])
    platforms = list(dict.fromkeys(data.get("platforms") or []))
    if any(platform not in allowed for platform in platforms):
        raise Invalid("invalid_platform_for_format")
    if not slot_logic.is_valid_timezone(data["timezone"]):
        raise Invalid("invalid_timezone")
    return {
        "weekdays": weekdays,
        "time": data["time"],
        "format": data["format"],
        "platforms": [platform for platform in rules.PLATFORMS if platform in platforms],
        "active": bool(data.get("active", True)),
        "timezone": data["timezone"],
    }


async def list_slots(db: AsyncSession) -> list[dict[str, Any]]:
    rows = await db.scalars(
        select(PostingSlot).order_by(PostingSlot.time, PostingSlot.created_at, PostingSlot.id)
    )
    return [serialize_slot(slot) for slot in rows.all()]


async def create_slot(db: AsyncSession, data: dict[str, Any]) -> dict[str, Any]:
    clean = _validate_slot(data)
    now = now_utc()
    slot = PostingSlot(id=str(uuid.uuid4()), created_at=now, updated_at=now, **clean)
    db.add(slot)
    await db.commit()
    return serialize_slot(slot)


async def update_slot(db: AsyncSession, slot_id: str, data: dict[str, Any]) -> dict[str, Any]:
    slot = await db.get(PostingSlot, slot_id)
    if slot is None:
        raise NotFound("slot_not_found")
    for key, value in _validate_slot(data).items():
        setattr(slot, key, value)
    slot.updated_at = now_utc()
    await db.commit()
    return serialize_slot(slot)


async def delete_slot(db: AsyncSession, slot_id: str) -> None:
    slot = await db.get(PostingSlot, slot_id)
    if slot is None:
        raise NotFound("slot_not_found")
    await db.delete(slot)
    await db.commit()


async def _active_slot_specs(db: AsyncSession) -> list[slot_logic.SlotSpec]:
    rows = await db.scalars(select(PostingSlot).where(PostingSlot.active.is_(True)))
    return [_slot_spec(slot) for slot in rows.all()]


async def _scheduled_posts(db: AsyncSession) -> list[slot_logic.ScheduledPost]:
    """Non-posted posts that currently occupy at least one instant."""
    posts = (await db.scalars(select(ContentPost).where(ContentPost.status != "posted"))).all()
    scheduled = []
    for post in posts:
        instants = _post_instants(post, history=False)
        if instants:
            scheduled.append(slot_logic.ScheduledPost(post.id, post.format, tuple(instants)))
    return scheduled


def _serialize_occurrence(
    occurrence: slot_logic.Occurrence, index: dict[datetime, list[tuple[str, str]]]
) -> dict[str, Any]:
    return {
        "slot_id": occurrence.slot_id,
        "starts_at": iso(occurrence.starts_at),
        "format": occurrence.format,
        "platforms": list(occurrence.platforms),
        "occupied_by": slot_logic.occupants(occurrence, index),
    }


async def slot_occurrences(db: AsyncSession, start: datetime, end: datetime) -> list[dict[str, Any]]:
    if end < start or end - start > timedelta(days=slot_logic.MAX_OCCURRENCE_RANGE_DAYS):
        raise Invalid("invalid_range")
    specs = await _active_slot_specs(db)
    occurrences = slot_logic.expand_occurrences(specs, start, end)
    index = slot_logic.index_scheduled(await _scheduled_posts(db))
    return [_serialize_occurrence(occurrence, index) for occurrence in occurrences]


# --------------------------------------------------------------------------- scheduling


def _candidate(post: ContentPost, defaults: dict[str, list[str]]) -> slot_logic.Candidate:
    states = _states(post)
    platforms = tuple(state.platform for state in states) or tuple(defaults[post.format])
    return slot_logic.Candidate(
        post_id=post.id,
        format=post.format,
        platforms=platforms,
        ready=rules.derive_readiness(states).ready,
    )


async def preview_schedule(
    db: AsyncSession,
    *,
    post_ids: Sequence[str] | None = None,
    start: datetime | None = None,
    only_ready: bool = False,
) -> dict[str, Any]:
    """Propose slots for unscheduled posts without persisting anything."""
    start = utc(start) or now_utc()
    defaults = (await get_settings(db))["default_channels"]
    ineligible: list[str] = []
    if post_ids is None:
        rows = await db.scalars(
            select(ContentPost)
            .where(ContentPost.status.in_(EDITABLE_STATUSES))
            .order_by(ContentPost.created_at, ContentPost.id)
        )
        posts = list(rows.all())
    else:
        wanted = list(dict.fromkeys(post_ids))
        found = {
            post.id: post
            for post in (
                await db.scalars(select(ContentPost).where(ContentPost.id.in_(wanted)))
            ).all()
        }
        posts = []
        for post_id in wanted:
            post = found.get(post_id)
            if post is None or post.status not in EDITABLE_STATUSES:
                ineligible.append(post_id)
            else:
                posts.append(post)
    end = start + timedelta(days=slot_logic.SEARCH_WINDOW_DAYS)
    occurrences = slot_logic.expand_occurrences(await _active_slot_specs(db), start, end)
    plan = slot_logic.plan_assignments(
        [_candidate(post, defaults) for post in posts],
        occurrences,
        await _scheduled_posts(db),
        only_ready=only_ready,
    )
    return {
        "assignments": [
            {
                "post_id": item.post_id,
                "scheduled_at": iso(item.scheduled_at),
                "slot_id": item.slot_id,
            }
            for item in plan.assignments
        ],
        "unassigned": [*ineligible, *plan.unassigned],
    }


@dataclass(frozen=True)
class AssignmentInput:
    post_id: str
    scheduled_at: datetime
    slot_id: str


async def apply_schedule(
    db: AsyncSession, assignments: Sequence[AssignmentInput]
) -> dict[str, Any]:
    """Apply a previewed plan atomically: every assignment is re-validated first and
    nothing is written unless all of them still hold."""
    if not assignments:
        return {"items": [], "total": 0}
    post_ids = [item.post_id for item in assignments]
    if len(set(post_ids)) != len(post_ids):
        raise Invalid("duplicate_post")
    posts = {
        post.id: post
        for post in (await db.scalars(select(ContentPost).where(ContentPost.id.in_(post_ids)))).all()
    }
    slot_rows = {
        slot.id: slot
        for slot in (
            await db.scalars(
                select(PostingSlot).where(PostingSlot.id.in_({item.slot_id for item in assignments}))
            )
        ).all()
    }
    defaults = (await get_settings(db))["default_channels"]
    index = slot_logic.index_scheduled(await _scheduled_posts(db))

    chosen: list[tuple[ContentPost, datetime]] = []
    for item in assignments:
        post, slot = posts.get(item.post_id), slot_rows.get(item.slot_id)
        if post is None or post.status not in EDITABLE_STATUSES or slot is None or not slot.active:
            raise Conflict("slot_taken")
        occurrence = slot_logic.find_occurrence(_slot_spec(slot), item.scheduled_at)
        candidate = _candidate(post, defaults)
        if (
            occurrence is None
            or not slot_logic.format_compatible(slot.format, post.format)
            or not slot_logic.platforms_compatible(occurrence.platforms, candidate.platforms)
            or slot_logic.occupants(occurrence, index)
        ):
            raise Conflict("slot_taken")
        index.setdefault(occurrence.starts_at, []).append((post.id, post.format))
        chosen.append((post, occurrence.starts_at))

    for post, starts_at in chosen:
        post.scheduled_at = starts_at
        _recompute(post)
    await db.commit()
    return {"items": [serialize_post(post) for post, _ in chosen], "total": len(chosen)}


# --------------------------------------------------------------------------- the youtube block of a post view
#
# The login and the account's upload job, added to a post payload after ``serialize_post`` (which has neither).
# Built from what the view already carries (the Drive file facts and the YouTube channel's text) plus the job
# rows of the page, read in one query. Nothing here is ever a provider text, a path or an upload session URI: the
# job's error is one of the short stored codes, the video id is only turned into a link when it looks like an id,
# and the session URI is never read. Eligibility is the validation a publish request runs and ignores the login,
# which is reported next to it in ``connection``.

VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
WATCH_URL = "https://www.youtube.com/watch?v={}"
# What a job may show as its error: the codes the worker stores, and the ones a refused request can name.
_SHOWN_ERRORS = youtube_errors.STORED_ERROR_CODES | frozenset(youtube_metadata.VALIDATION_CODES)
_ERROR_STATES = (youtube_errors.QUEUED, youtube_errors.FAILED, youtube_errors.UNKNOWN)  # an upload that is running shows no error


def _safe_error(job: YoutubeUploadJob, status: str | None) -> str | None:
    if status not in _ERROR_STATES or not job.last_error:
        return None
    return job.last_error if job.last_error in _SHOWN_ERRORS else youtube_errors.OPERATION_FAILED


def _video_id(job: YoutubeUploadJob | None) -> str | None:
    value = job.video_id if job is not None else None
    return value if isinstance(value, str) and VIDEO_ID.fullmatch(value) else None


def build_block(
    post: dict[str, Any],
    job: YoutubeUploadJob | None,
    *,
    connection: str,
    add_shorts_tag: bool,
) -> dict[str, Any]:
    """The ``youtube`` block of one serialized post."""
    wanted = youtube_metadata.platform_for_format(post["format"])
    channel = next((item for item in post["channels"] if item["platform"] == wanted), None)
    platform = wanted if channel is not None else None

    status = job.state if job is not None and job.state in youtube_errors.JOB_STATES else None
    shown = job if status is not None else None
    video_id = _video_id(shown)
    published = job is not None and (bool(job.video_id) or job.state == youtube_errors.PUBLISHED)

    if platform is None:
        reason: str | None = youtube_metadata.INVALID_PLATFORM
    elif published:
        reason = youtube_metadata.ALREADY_PUBLISHED
    else:
        reason = youtube_metadata.validate(
            platform=platform,
            drive_file_id=post["drive_file_id"],
            sync_state=post["sync_state"],
            size_bytes=post["size_bytes"],
            title=channel["title"],
            description=channel["description"],
            hashtags=channel["hashtags"],
            add_shorts_tag=add_shorts_tag,
        )
    privacy = shown.privacy if shown is not None and shown.privacy in youtube_metadata.PRIVACIES else None
    return {
        "platform": platform,
        "connection": connection,
        "status": status,
        "error": _safe_error(shown, status) if shown is not None else None,
        "bytes_sent": int(shown.bytes_sent or 0) if shown is not None else 0,
        "bytes_total": int(shown.bytes_total) if shown is not None and shown.bytes_total is not None else None,
        "video_id": video_id,
        "video_url": WATCH_URL.format(video_id) if video_id else None,
        "privacy": privacy,
        "publish_at": iso(shown.publish_at) if shown is not None else None,
        "eligible": reason is None,
        "ineligible_reason": reason,
    }


async def decorate_with_youtube(db: AsyncSession, payload: dict[str, Any], connection: str) -> dict[str, Any]:
    """Set ``youtube`` on a post payload, or on every post of an ``{"items": [...]}`` page.

    One query reads the jobs of the whole page. Mutates and returns ``payload`` (the dicts are built per
    request, never shared)."""
    posts = payload["items"] if "items" in payload else [payload]
    if not posts:
        return payload
    rows = await db.scalars(
        select(YoutubeUploadJob).where(YoutubeUploadJob.post_id.in_([post["id"] for post in posts]))
    )
    jobs = {(job.post_id, job.platform): job for job in rows.all()}
    add_shorts_tag = bool((await get_settings(db))["youtube_add_shorts_tag"])
    for post in posts:
        platform = youtube_metadata.platform_for_format(post["format"])
        post["youtube"] = build_block(
            post, jobs.get((post["id"], platform)), connection=connection, add_shorts_tag=add_shorts_tag
        )
    return payload
