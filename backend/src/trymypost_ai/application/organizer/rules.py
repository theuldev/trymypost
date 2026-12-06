"""Pure rules for the post organizer: vocabulary, status and readiness derivation.

Nothing here touches the database or the web layer, so every branch is unit tested.
A channel row existing means the channel is enabled for the post.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Iterable, Sequence

FORMATS: tuple[str, ...] = ("short", "long")
POST_STATUSES: tuple[str, ...] = ("new", "draft", "scheduled", "posted")
SYNC_STATES: tuple[str, ...] = ("ok", "moving", "move_failed", "missing", "detached")
CHANNEL_STATUSES: tuple[str, ...] = ("pending", "posted")
SLOT_FORMATS: tuple[str, ...] = ("short", "long", "any")

# Display order of a post's channels.
PLATFORMS: tuple[str, ...] = ("tiktok", "instagram_reels", "youtube_shorts", "youtube")
PLATFORMS_BY_FORMAT: dict[str, tuple[str, ...]] = {
    "short": ("tiktok", "instagram_reels", "youtube_shorts"),
    "long": ("youtube",),
}
PLATFORMS_WITH_TITLE: tuple[str, ...] = ("youtube_shorts", "youtube")

DEFAULT_CHANNELS: dict[str, tuple[str, ...]] = {
    "short": ("tiktok", "instagram_reels", "youtube_shorts"),
    "long": ("youtube",),
}


def platforms_for_format(post_format: str) -> tuple[str, ...]:
    return PLATFORMS_BY_FORMAT.get(post_format, ())


def platforms_for_slot_format(slot_format: str) -> tuple[str, ...]:
    """Channels a slot of this format may target; `any` allows all four."""
    return PLATFORMS if slot_format == "any" else platforms_for_format(slot_format)


def platform_order(platform: str) -> int:
    return PLATFORMS.index(platform) if platform in PLATFORMS else len(PLATFORMS)


def requires_title(platform: str) -> bool:
    return platform in PLATFORMS_WITH_TITLE


@dataclass(frozen=True)
class ChannelState:
    """The facts about one channel that status and readiness depend on."""

    platform: str
    title: str | None = None
    description: str = ""
    hashtags: tuple[str, ...] = ()
    scheduled_at: datetime | None = None
    status: str = "pending"
    posted_at: datetime | None = None

    @property
    def has_content(self) -> bool:
        return bool(
            (self.title or "").strip()
            or self.description.strip()
            or any(tag.strip() for tag in self.hashtags)
        )


@dataclass(frozen=True)
class Readiness:
    ready: bool
    missing: tuple[tuple[str, str | None], ...] = field(default_factory=tuple)


def effective_schedule(
    channel_scheduled_at: datetime | None, post_scheduled_at: datetime | None
) -> datetime | None:
    """A channel's own schedule overrides the post-level one."""
    return channel_scheduled_at if channel_scheduled_at is not None else post_scheduled_at


def derive_status(
    *,
    previous: str,
    post_scheduled_at: datetime | None,
    notes: str,
    channels: Sequence[ChannelState],
    touched: bool = False,
) -> str:
    """Single source of truth for a post's status, recomputed after every mutation.

    1. every channel posted (and at least one channel)  -> posted
    2. a pending channel has an effective schedule (or no channels and a post schedule) -> scheduled
    3. the user edited the post: content exists, the previous status was past `new`, or
       `touched` says an explicit action happened                                    -> draft
    4. otherwise                                                                     -> new
    """
    if channels and all(channel.status == "posted" for channel in channels):
        return "posted"
    if channels:
        if any(
            channel.status != "posted"
            and effective_schedule(channel.scheduled_at, post_scheduled_at) is not None
            for channel in channels
        ):
            return "scheduled"
    elif post_scheduled_at is not None:
        return "scheduled"
    if (
        touched
        or previous in ("draft", "scheduled", "posted")
        or notes.strip()
        or any(channel.has_content for channel in channels)
    ):
        return "draft"
    return "new"


def derive_posted_at(status: str, channels: Iterable[ChannelState]) -> datetime | None:
    """Latest channel `posted_at`, only while the whole post is posted."""
    if status != "posted":
        return None
    stamps = [channel.posted_at for channel in channels if channel.posted_at is not None]
    return max(stamps) if stamps else None


def derive_readiness(channels: Sequence[ChannelState]) -> Readiness:
    """Checklist of what is still missing before the post can be published."""
    if not channels:
        return Readiness(False, (("no_channels", None),))
    missing: list[tuple[str, str | None]] = []
    for channel in sorted(channels, key=lambda item: platform_order(item.platform)):
        if requires_title(channel.platform) and not (channel.title or "").strip():
            missing.append(("title", channel.platform))
        if not channel.description.strip():
            missing.append(("description", channel.platform))
    return Readiness(not missing, tuple(missing))


def schedule_instants(
    *,
    status: str,
    post_scheduled_at: datetime | None,
    channels: Sequence[ChannelState],
    include_posted_channels: bool = False,
) -> list[datetime]:
    """Every instant a post occupies on the calendar.

    That is the post-level schedule plus the effective schedule of each channel that is
    not posted yet. With `include_posted_channels`, a posted post also reports its posted
    channels' effective schedule, so history stays visible on the calendar.
    """
    instants: list[datetime] = []
    if post_scheduled_at is not None:
        instants.append(post_scheduled_at)
    for channel in channels:
        if channel.status == "posted" and not (include_posted_channels and status == "posted"):
            continue
        effective = effective_schedule(channel.scheduled_at, post_scheduled_at)
        if effective is not None:
            instants.append(effective)
    return instants

