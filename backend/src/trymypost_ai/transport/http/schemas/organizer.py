"""Request and response models for the `/organizer` routes (snake_case JSON).

Input datetimes must carry an offset (`AwareDatetime`); naive values fail validation
with 422. Output datetimes are already ISO-8601 UTC strings ending in "Z".
"""
from __future__ import annotations

from typing import Annotated, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from trymypost_ai.application.organizer import rules
from trymypost_ai.application.organizer.slots import is_valid_timezone

PostFormat = Literal["short", "long"]
PostStatus = Literal["new", "draft", "scheduled", "posted"]
PostSource = Literal["manual", "drive"]
SyncState = Literal["ok", "moving", "move_failed", "missing", "detached"]
ChannelPlatform = Literal["tiktok", "instagram_reels", "youtube_shorts", "youtube"]
ChannelStatus = Literal["pending", "posted"]
SlotFormat = Literal["short", "long", "any"]
ReadinessCode = Literal["no_channels", "title", "description"]
AiStatus = Literal["queued", "generating", "done", "failed"]
AiField = Literal["title", "description", "hashtags"]
AiIneligibleReason = Literal[
    "ai_not_a_short",
    "ai_video_too_long",
    "ai_video_too_large",
    "ai_no_file",
    "ai_already_posted",
    "ai_nothing_to_fill",
]
YoutubePlatform = Literal["youtube", "youtube_shorts"]
YoutubeConnection = Literal["connected", "needs_reconnect", "not_connected"]
YoutubeStatus = Literal["queued", "uploading", "published", "failed", "unknown"]
YoutubePrivacy = Literal["public", "unlisted", "private"]
YoutubeIneligibleReason = Literal[
    "youtube_invalid_platform",
    "youtube_already_published",
    "youtube_no_file",
    "youtube_file_too_large",
    "youtube_title_required",
    "youtube_title_too_long",
    "youtube_description_too_long",
    "youtube_invalid_characters",
]

FileName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
Hashtag = Annotated[str, StringConstraints(max_length=100)]
Hashtags = Annotated[list[Hashtag], Field(max_length=100)]

# Generous sanity bounds. Per-platform character limits are advisory and live in the
# client; the server never rejects text for being "too long for TikTok".
TITLE_MAX = 500
DESCRIPTION_MAX = 20000
NOTES_MAX = 20000
URL_MAX = 2000


# --------------------------------------------------------------------------- posts (input)


class ChannelBody(BaseModel):
    """Channel fields. On PUT, fields that were not sent keep their stored value."""

    title: str | None = Field(default=None, max_length=TITLE_MAX)
    description: str = Field(default="", max_length=DESCRIPTION_MAX)
    hashtags: Hashtags = Field(default_factory=list)
    scheduled_at: AwareDatetime | None = None


class ChannelCreate(ChannelBody):
    platform: ChannelPlatform


class PostCreate(BaseModel):
    format: PostFormat
    file_name: FileName
    notes: str = Field(default="", max_length=NOTES_MAX)
    scheduled_at: AwareDatetime | None = None
    channels: list[ChannelCreate] | None = None


class PostUpdate(BaseModel):
    file_name: FileName | None = None
    notes: str | None = Field(default=None, max_length=NOTES_MAX)
    scheduled_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def reject_null_text(self) -> "PostUpdate":
        for name in ("file_name", "notes"):
            if name in self.model_fields_set and getattr(self, name) is None:
                raise ValueError(f"{name} cannot be null")
        return self


class StatusChange(BaseModel):
    status: Literal["draft", "scheduled", "posted"]
    scheduled_at: AwareDatetime | None = None


class ChannelStatusChange(BaseModel):
    status: ChannelStatus
    posted_at: AwareDatetime | None = None
    post_url: str | None = Field(default=None, max_length=URL_MAX)


class YoutubePublishBody(BaseModel):
    """"Publicar no YouTube". ``privacy`` only matters for ``now``: a scheduled video is always
    uploaded private and YouTube makes it public at the channel's scheduled time."""

    model_config = ConfigDict(extra="forbid")

    mode: Literal["now", "schedule"]
    privacy: YoutubePrivacy = "public"


# --------------------------------------------------------------------------- posts (output)


class ChannelOut(BaseModel):
    platform: ChannelPlatform
    title: str | None
    description: str
    hashtags: list[str]
    scheduled_at: str | None
    status: ChannelStatus
    posted_at: str | None
    post_url: str | None
    ai_fields: list[AiField]


class MissingItem(BaseModel):
    code: ReadinessCode
    platform: ChannelPlatform | None


class ReadinessOut(BaseModel):
    ready: bool
    missing: list[MissingItem]


class AiOut(BaseModel):
    """State of the AI caption generation of a post and whether it can be requested."""

    status: AiStatus | None
    error: str | None
    generated_at: str | None
    eligible: bool
    ineligible_reason: AiIneligibleReason | None
    provider: str | None  # the configured AI provider (upper case); None when AI is not usable


class YoutubeOut(BaseModel):
    """Publishing the video to YouTube: the channel, the login, the upload and whether it can start.

    ``platform`` is the post's own YouTube channel (a short has ``youtube_shorts``, a long one
    ``youtube``), ``None`` when it has none. ``eligible`` ignores the login (``connection``).
    ``error`` is a short code, ``bytes_total`` is ``None`` until the file size is known.
    """

    platform: YoutubePlatform | None
    connection: YoutubeConnection
    status: YoutubeStatus | None
    error: str | None
    bytes_sent: int
    bytes_total: int | None
    video_id: str | None
    video_url: str | None
    privacy: YoutubePrivacy | None
    publish_at: str | None
    eligible: bool
    ineligible_reason: YoutubeIneligibleReason | None


class PostOut(BaseModel):
    id: str
    format: PostFormat
    status: PostStatus
    source: PostSource
    file_name: str
    drive_file_id: str | None
    mime_type: str | None
    size_bytes: int | None
    duration_ms: int | None
    width: int | None
    height: int | None
    has_thumbnail: bool
    # A picture the person uploaded for the post (it is also what `has_thumbnail` then serves).
    has_cover: bool
    # Changes whenever the picture shown for the post does: ask for the thumbnail with it so a copy is never stale.
    thumbnail_version: str | None
    scheduled_at: str | None
    posted_at: str | None
    sync_state: SyncState
    notes: str
    channels: list[ChannelOut]
    readiness: ReadinessOut
    ai: AiOut
    youtube: YoutubeOut
    created_at: str
    updated_at: str


class PostListOut(BaseModel):
    items: list[PostOut]
    total: int


# --------------------------------------------------------------------------- slots


class SlotBody(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    weekdays: list[Annotated[int, Field(ge=1, le=7)]] = Field(min_length=1, max_length=7)
    time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    format: SlotFormat = "any"
    platforms: list[ChannelPlatform] = Field(default_factory=list, max_length=4)
    active: bool = True
    timezone: str = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def check_slot(self) -> "SlotBody":
        allowed = rules.platforms_for_slot_format(self.format)
        if any(platform not in allowed for platform in self.platforms):
            raise ValueError("platforms must be valid for the slot format")
        if not is_valid_timezone(self.timezone):
            raise ValueError("timezone must be a valid IANA name")
        return self


class SlotOut(BaseModel):
    id: str
    weekdays: list[int]
    time: str
    format: SlotFormat
    platforms: list[ChannelPlatform]
    active: bool
    timezone: str


class OccurrenceOut(BaseModel):
    slot_id: str
    starts_at: str
    format: SlotFormat
    platforms: list[ChannelPlatform]
    occupied_by: list[str]


# --------------------------------------------------------------------------- scheduling


class PreviewBody(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    post_ids: list[str] | None = Field(default=None, max_length=1000)
    from_: AwareDatetime | None = Field(default=None, alias="from")
    only_ready: bool = False


class AssignmentBody(BaseModel):
    post_id: str = Field(min_length=1, max_length=36)
    scheduled_at: AwareDatetime
    slot_id: str = Field(min_length=1, max_length=36)


class AssignmentOut(BaseModel):
    post_id: str
    scheduled_at: str
    slot_id: str


class PreviewOut(BaseModel):
    assignments: list[AssignmentOut]
    unassigned: list[str]


class ApplyBody(BaseModel):
    assignments: list[AssignmentBody] = Field(max_length=500)

    @model_validator(mode="after")
    def unique_posts(self) -> "ApplyBody":
        post_ids = [item.post_id for item in self.assignments]
        if len(set(post_ids)) != len(post_ids):
            raise ValueError("a post can only be assigned once")
        return self


# --------------------------------------------------------------------------- settings


class FolderRef(BaseModel):
    id: str = Field(min_length=1, max_length=128)
    name: str = Field(default="", max_length=255)


class Folders(BaseModel):
    short_unposted: FolderRef | None = None
    short_posted: FolderRef | None = None
    long_unposted: FolderRef | None = None
    long_posted: FolderRef | None = None


def _default_channels(post_format: str) -> list[str]:
    return list(rules.DEFAULT_CHANNELS[post_format])


class DefaultChannels(BaseModel):
    short: list[ChannelPlatform] = Field(default_factory=lambda: _default_channels("short"))
    long: list[ChannelPlatform] = Field(default_factory=lambda: _default_channels("long"))

    @model_validator(mode="after")
    def valid_for_format(self) -> "DefaultChannels":
        for post_format in rules.FORMATS:
            channels = getattr(self, post_format)
            allowed = rules.platforms_for_format(post_format)
            if len(set(channels)) != len(channels) or any(item not in allowed for item in channels):
                raise ValueError(f"default channels for {post_format} must be unique and valid for it")
        return self


class OrganizerSettingsBody(BaseModel):
    folders: Folders = Field(default_factory=Folders)
    auto_move_on_posted: bool = True
    import_already_posted: bool = True
    default_channels: DefaultChannels = Field(default_factory=DefaultChannels)
    poll_interval_seconds: int = Field(default=60, ge=30, le=3600)
    ai_auto_generate: bool = False
    youtube_category_id: str = Field(default="28", pattern=r"^[0-9]{1,6}$")
    youtube_add_shorts_tag: bool = True
    youtube_notify_subscribers: bool = True

