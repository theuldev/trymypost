"""Pure rules for publishing a post's video to YouTube: limits, validation, the API resource.

Nothing here touches the database, the network or the web layer. The same ``validate`` runs
three times with the same answer: for the ``eligible`` flag of a post, before a publish request
is queued, and again when the worker starts the upload (the text may have changed in between).

What is sent is what the person wrote in the channel (title, description, hashtags), nothing
else: no file name, no note, no Drive id. Hashtags are normalised here because the app stores
them without ``#`` (typed by hand) or with it (written by the AI); the description YouTube
shows is the description, a blank line and one line of hashtags.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Mapping

# --------------------------------------------------------------------------- limits

MAX_YOUTUBE_BYTES = 2 * 1024**3  # the file is copied to the local disk first (see the engine)
TITLE_MAX_CHARS = 100
DESCRIPTION_MAX_BYTES = 5000
TAGS_MAX_CHARS = 450  # the API allows 500 in all, commas included
TAG_MAX_CHARS = 30
MIN_SCHEDULE_LEAD = timedelta(minutes=2)
DEFAULT_CATEGORY_ID = "28"  # Science & Technology
SHORTS_TAG = "#Shorts"

YOUTUBE_PLATFORMS = ("youtube", "youtube_shorts")
PRIVACIES = ("public", "unlisted", "private")
MODES = ("now", "schedule")

_PLATFORM_BY_FORMAT = {"short": "youtube_shorts", "long": "youtube"}

# --------------------------------------------------------------------------- 422 codes

INVALID_PLATFORM = "youtube_invalid_platform"
ALREADY_PUBLISHED = "youtube_already_published"  # a 409 in the routes; also an ineligible reason
NO_FILE = "youtube_no_file"
FILE_TOO_LARGE = "youtube_file_too_large"
TITLE_REQUIRED = "youtube_title_required"
TITLE_TOO_LONG = "youtube_title_too_long"
DESCRIPTION_TOO_LONG = "youtube_description_too_long"
INVALID_CHARACTERS = "youtube_invalid_characters"
SCHEDULE_REQUIRED = "youtube_schedule_required"
SCHEDULE_IN_PAST = "youtube_schedule_in_past"

# The order the checks run in, and the only codes ``validate`` can return.
VALIDATION_CODES = (
    INVALID_PLATFORM,
    NO_FILE,
    FILE_TOO_LARGE,
    TITLE_REQUIRED,
    TITLE_TOO_LONG,
    DESCRIPTION_TOO_LONG,
    INVALID_CHARACTERS,
    SCHEDULE_REQUIRED,
    SCHEDULE_IN_PAST,
)

# What ``PostOut.youtube.ineligible_reason`` can say (the schedule codes depend on the request).
INELIGIBLE_REASONS = (
    INVALID_PLATFORM,
    ALREADY_PUBLISHED,
    NO_FILE,
    FILE_TOO_LARGE,
    TITLE_REQUIRED,
    TITLE_TOO_LONG,
    DESCRIPTION_TOO_LONG,
    INVALID_CHARACTERS,
)

# ``#Shorts`` as a whole hashtag inside the description text (not ``##shorts`` or ``#shortsy``).
_SHORTS_IN_TEXT = re.compile(r"(?<![\w#])#shorts(?!\w)", re.IGNORECASE)
_CATEGORY_ID = re.compile(r"^[0-9]{1,6}$")


# --------------------------------------------------------------------------- helpers


def platform_for_format(post_format: str) -> str | None:
    """The YouTube channel a post of this format has: shorts for a short, youtube for a long."""
    return _PLATFORM_BY_FORMAT.get(post_format)


def _text(value: object) -> str:
    """A string without lone surrogates (JSON can carry them; UTF-8 and the API cannot)."""
    return str(value or "").encode("utf-8", "replace").decode("utf-8")


def clean_title(value: object) -> str:
    """The title as sent: whitespace (newlines included) collapsed to single spaces."""
    return " ".join(_text(value).split())


def normalize_hashtags(values: Iterable[object] | None) -> list[str]:
    """Hashtags as ``#Tag``: leading ``#`` stripped, spaces removed, duplicates (ignoring case)
    dropped, order kept. The first spelling wins."""
    seen: set[str] = set()
    tags: list[str] = []
    for raw in values or []:
        if not isinstance(raw, str):
            continue
        tag = "".join(_text(raw).split()).lstrip("#")
        key = tag.casefold()
        if not tag or key in seen:
            continue
        seen.add(key)
        tags.append(f"#{tag}")
    return tags


def _has_shorts_tag(description: str, tags: list[str]) -> bool:
    return any(tag.casefold() == SHORTS_TAG.casefold() for tag in tags) or bool(
        _SHORTS_IN_TEXT.search(description)
    )


def hashtag_line(platform: str, description: object, hashtags: Iterable[object] | None, *, add_shorts_tag: bool) -> list[str]:
    """The hashtags that end the description (``#Shorts`` added to a short's when missing)."""
    tags = normalize_hashtags(hashtags)
    base = _text(description)
    if add_shorts_tag and platform == "youtube_shorts" and not _has_shorts_tag(base, tags):
        tags.append(SHORTS_TAG)
    return tags


def final_description(
    platform: str,
    description: object,
    hashtags: Iterable[object] | None,
    *,
    add_shorts_tag: bool = True,
) -> str:
    """What YouTube gets as the description: the text, a blank line, the hashtag line."""
    base = _text(description).replace("\r\n", "\n").replace("\r", "\n").strip()
    line = " ".join(hashtag_line(platform, base, hashtags, add_shorts_tag=add_shorts_tag))
    if base and line:
        return f"{base}\n\n{line}"
    return base or line


def api_tags(hashtags: list[str]) -> list[str]:
    """The ``snippet.tags`` for these ``#Tag`` hashtags: no ``#``, none longer than the API
    allows, and no more than ``TAGS_MAX_CHARS`` characters in all (the rest stay in the text)."""
    tags: list[str] = []
    used = 0
    for hashtag in hashtags:
        tag = hashtag[1:]
        if not tag or len(tag) > TAG_MAX_CHARS or any(char in tag for char in "<>,\""):
            continue
        cost = len(tag) + (1 if tags else 0)
        if used + cost > TAGS_MAX_CHARS:
            break
        tags.append(tag)
        used += cost
    return tags


def publish_at_value(moment: datetime) -> str:
    """``publishAt`` in the shape the API documents: UTC, milliseconds, ``Z``."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def clean_category_id(value: object) -> str:
    """A numeric category id, or the default for anything else."""
    text = str(value or "").strip()
    return text if _CATEGORY_ID.match(text) else DEFAULT_CATEGORY_ID


# --------------------------------------------------------------------------- validation


def validate(
    *,
    platform: str | None,
    drive_file_id: str | None,
    sync_state: str | None,
    size_bytes: int | None,
    title: object,
    description: object,
    hashtags: Iterable[object] | None,
    add_shorts_tag: bool = True,
    mode: str | None = None,
    scheduled_at: datetime | None = None,
    now: datetime | None = None,
) -> str | None:
    """The first reason this video cannot be published as it stands, or ``None``.

    Checked in this order: not a YouTube channel, no usable file, file too large, no title,
    title too long, description too long (the FINAL one, hashtags included), ``<`` or ``>`` in
    the text, and only for ``mode="schedule"``: no schedule, a schedule that is not at least two
    minutes ahead. Only what Drive already told us is checked for the file: an unknown size does
    not block (the download enforces the cap). Whether the channel is connected is not asked here.
    """
    if platform not in YOUTUBE_PLATFORMS:
        return INVALID_PLATFORM
    if not drive_file_id or sync_state in ("missing", "detached"):
        return NO_FILE
    if size_bytes is not None and size_bytes > MAX_YOUTUBE_BYTES:
        return FILE_TOO_LARGE
    clean = clean_title(title)
    if not clean:
        return TITLE_REQUIRED
    if len(clean) > TITLE_MAX_CHARS:
        return TITLE_TOO_LONG
    final = final_description(platform, description, hashtags, add_shorts_tag=add_shorts_tag)
    if len(final.encode("utf-8")) > DESCRIPTION_MAX_BYTES:
        return DESCRIPTION_TOO_LONG
    if any(char in text for text in (clean, final) for char in "<>"):
        return INVALID_CHARACTERS
    if mode == "schedule":
        if scheduled_at is None:
            return SCHEDULE_REQUIRED
        moment = scheduled_at if scheduled_at.tzinfo is not None else scheduled_at.replace(tzinfo=timezone.utc)
        current = now or datetime.now(timezone.utc)
        if moment < current + MIN_SCHEDULE_LEAD:
            return SCHEDULE_IN_PAST
    return None


# --------------------------------------------------------------------------- the API resource


def build_resource(
    channel: Any,
    post: Any,
    settings: Mapping[str, Any],
    *,
    mode: str,
    privacy: str = "public",
    publish_at: datetime | None = None,
) -> dict[str, Any]:
    """The ``videos.insert`` body for this channel's text.

    ``channel`` has ``platform``, ``title``, ``description`` and ``hashtags``; ``settings`` is the
    organizer settings dict (``youtube_category_id``, ``youtube_add_shorts_tag``). ``post`` is
    accepted so a caller passes what it has, and is deliberately never read: nothing about the
    post (its file name, notes, Drive ids) may end up on YouTube.

    ``mode="schedule"`` always uploads ``private`` with ``publishAt`` (YouTube publishes it at
    that time, whether or not the app is open); ``mode="now"`` uses ``privacy``. Kids content is
    always declared ``False`` explicitly. The caller validates first (``validate``).
    """
    del post
    if mode not in MODES:
        raise ValueError("mode must be now or schedule")
    status: dict[str, Any] = {}
    if mode == "schedule":
        if publish_at is None:
            raise ValueError("a scheduled upload needs publish_at")
        status["privacyStatus"] = "private"
        status["publishAt"] = publish_at_value(publish_at)
    else:
        if privacy not in PRIVACIES:
            raise ValueError("privacy must be public, unlisted or private")
        status["privacyStatus"] = privacy
    status["selfDeclaredMadeForKids"] = False
    add_shorts_tag = bool(settings.get("youtube_add_shorts_tag", True))
    platform = str(channel.platform)
    base = _text(channel.description)
    tags = hashtag_line(platform, base, channel.hashtags, add_shorts_tag=add_shorts_tag)
    return {
        "snippet": {
            "title": clean_title(channel.title),
            "description": final_description(
                platform, base, channel.hashtags, add_shorts_tag=add_shorts_tag
            ),
            "tags": api_tags(tags),
            "categoryId": clean_category_id(settings.get("youtube_category_id")),
        },
        "status": status,
    }
