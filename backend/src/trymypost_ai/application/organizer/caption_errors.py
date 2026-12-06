"""Pure rules for the AI captions of organizer videos: limits, eligibility, error taxonomy.

Nothing here touches the database, the network or the web layer, and it imports nothing
from the rest of the organizer, so ``service`` (post views), ``captions`` (the worker) and
the tests can all use it without an import cycle.

Everything a post stores or an API returns about a failure is one of the short machine codes
below. Provider text, video names, tokens and file contents never reach a code, a log line or
the database.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass

from trymypost_ai.infrastructure.credentials import CredentialStoreError
from trymypost_ai.infrastructure.provider_errors import ProviderFailure
from trymypost_ai.infrastructure.video import VideoRejected
from trymypost_ai.integrations.drive import (
    DriveAuthError,
    DriveError,
    DriveNotFoundError,
    DriveTransientError,
)

# --------------------------------------------------------------------------- limits

MAX_DURATION_MS = 180_000  # 3 minutes
MAX_SIZE_BYTES = 262_144_000  # 250 MiB

# --------------------------------------------------------------------------- providers

# Providers the captions can be generated with. Google reads the whole video through the Files
# API; every other one gets one image with a few frames plus the locally transcribed speech
# (``integrations.frame_captions``), so the chosen model has to accept images.
GOOGLE = "GOOGLE"
SUPPORTED_PROVIDERS = frozenset(
    {GOOGLE, "OPENAI", "ANTHROPIC", "OPENROUTER", "NVIDIA", "HUGGINGFACE"}
)

# --------------------------------------------------------------------------- ai_status

AI_QUEUED = "queued"
AI_GENERATING = "generating"
AI_DONE = "done"
AI_FAILED = "failed"
AI_STATUSES = (AI_QUEUED, AI_GENERATING, AI_DONE, AI_FAILED)

AI_FIELDS = ("title", "description", "hashtags")

# --------------------------------------------------------------------------- reasons a post cannot be generated

NOT_A_SHORT = "ai_not_a_short"
TOO_LONG = "ai_video_too_long"
TOO_LARGE = "ai_video_too_large"
NO_FILE = "ai_no_file"
ALREADY_POSTED = "ai_already_posted"
NOTHING_TO_FILL = "ai_nothing_to_fill"

# --------------------------------------------------------------------------- codes stored in ``ai_error``

NOT_CONFIGURED = "ai_not_configured"
VIDEO_TOO_LONG = "ai_video_too_long"
VIDEO_TOO_LARGE = "ai_video_too_large"
VIDEO_INVALID = "ai_video_invalid"
MEDIA_FORBIDDEN = "ai_media_forbidden"
FILE_MISSING = "ai_file_missing"
DRIVE_UNAVAILABLE = "ai_drive_unavailable"
RATE_LIMITED = "provider_rate_limited"
PROVIDER_UNAVAILABLE = "provider_unavailable"
PROVIDER_REJECTED = "provider_rejected"
SPEECH_UNAVAILABLE = "ai_speech_unavailable"
OPERATION_FAILED = "operation_failed"

STORED_ERROR_CODES = frozenset(
    {
        NOT_CONFIGURED,
        VIDEO_TOO_LONG,
        VIDEO_TOO_LARGE,
        VIDEO_INVALID,
        MEDIA_FORBIDDEN,
        FILE_MISSING,
        DRIVE_UNAVAILABLE,
        RATE_LIMITED,
        PROVIDER_UNAVAILABLE,
        PROVIDER_REJECTED,
        SPEECH_UNAVAILABLE,
        OPERATION_FAILED,
    }
)

# Transient errors are retried: ``MAX_ATTEMPTS`` tries in all, waiting ``BACKOFF_SECONDS[n-1]``
# after the n-th failed one. The last wait is the cap for any later step.
MAX_ATTEMPTS = 3
BACKOFF_SECONDS = (60.0, 300.0, 900.0)
RETRY_AFTER_CAP_SECONDS = 15 * 60.0


def backoff_seconds(failed_attempts: int) -> float:
    """Wait before the next try after ``failed_attempts`` failed ones."""
    index = min(max(failed_attempts, 1), len(BACKOFF_SECONDS)) - 1
    return BACKOFF_SECONDS[index]


# --------------------------------------------------------------------------- eligibility


def ineligible_reason(
    *,
    format: str,
    drive_file_id: str | None,
    sync_state: str,
    status: str,
    duration_ms: int | None,
    size_bytes: int | None,
    has_writable_field: bool = True,
) -> str | None:
    """Why captions cannot be generated for this post, or ``None`` when they can.

    The reasons are checked in this order: not a short, already posted, no usable file, too
    long, too large, nothing left to fill. Only what Drive already told us is checked for the
    video: a duration or size that is not known yet does not block (the real file is probed
    after it is fetched); the automatic mode additionally requires both to be known.
    ``has_writable_field`` says whether any channel still has a field the AI may write (see
    ``writable_fields``).
    """
    if format != "short":
        return NOT_A_SHORT
    if status == "posted":
        return ALREADY_POSTED
    if not drive_file_id or sync_state in ("missing", "detached"):
        return NO_FILE
    if duration_ms is not None and duration_ms > MAX_DURATION_MS:
        return TOO_LONG
    if size_bytes is not None and size_bytes > MAX_SIZE_BYTES:
        return TOO_LARGE
    if not has_writable_field:
        return NOTHING_TO_FILL
    return None


def clean_ai_fields(value: object) -> list[str]:
    """``ai_fields`` as stored (any JSON) reduced to the known fields, in display order."""
    if not isinstance(value, (list, tuple)):
        return []
    return [name for name in AI_FIELDS if name in value]


def writable_fields(
    *,
    requires_title: bool,
    title: str | None,
    description: str | None,
    hashtags: object,
    ai_fields: object,
) -> list[str]:
    """The fields of one channel the AI may write: blank ones, and ones it wrote itself and
    the person has not edited since (still listed in ``ai_fields``). Text the person typed is
    never in this list."""
    marked = clean_ai_fields(ai_fields)
    fields: list[str] = []
    if requires_title and (not (title or "").strip() or "title" in marked):
        fields.append("title")
    if not (description or "").strip() or "description" in marked:
        fields.append("description")
    no_tags = not any(isinstance(tag, str) and tag.strip() for tag in hashtags or [])  # type: ignore[union-attr]
    if no_tags or "hashtags" in marked:
        fields.append("hashtags")
    return fields


# --------------------------------------------------------------------------- failure taxonomy


@dataclass(frozen=True)
class Failure:
    """What a failed step means for the post.

    ``transient`` failures are retried with backoff (``retry_after`` is a hint from the
    server in seconds); ``pause`` is not a failure at all: the work is left queued until the
    Drive login is back; everything else fails the post at once.
    """

    code: str
    transient: bool = False
    pause: bool = False
    retry_after: float | None = None


_VIDEO_CODES = {
    "video_too_long": VIDEO_TOO_LONG,
    "video_too_large": VIDEO_TOO_LARGE,
    "video_invalid": VIDEO_INVALID,
}

_DRIVE_MEDIA_REASONS = {
    "media_too_large": VIDEO_TOO_LARGE,
    "media_forbidden": MEDIA_FORBIDDEN,
    "media_unexpected_type": VIDEO_INVALID,
    # The media route refused to follow a redirect: nothing to retry, Drive is not usable for it.
    "media_url_not_allowed": DRIVE_UNAVAILABLE,
    "media_redirects": DRIVE_UNAVAILABLE,
}


def _is_speech_unavailable(error: BaseException) -> bool:
    """Whether the error is ``integrations.speech.SpeechUnavailable``.

    Matched by class name so this module stays free of the speech integration (which pulls
    in numpy and the Whisper runtime lazily): nothing here may import it just to classify.
    """
    return any(cls.__name__ == "SpeechUnavailable" for cls in type(error).__mro__)


def classify_failure(error: BaseException) -> Failure:
    """Map what a fetch, probe or generation step raised to a ``Failure``.

    Looks at classes and short attributes only; the exception text is never read, so nothing
    a provider, Drive or the transcript wrote can leak into a stored code.
    """
    if isinstance(error, DriveAuthError):
        return Failure(DRIVE_UNAVAILABLE, pause=True)
    if isinstance(error, DriveNotFoundError):
        return Failure(FILE_MISSING)
    if isinstance(error, DriveTransientError):
        return Failure(DRIVE_UNAVAILABLE, transient=True, retry_after=error.retry_after)
    if isinstance(error, DriveError):
        return Failure(_DRIVE_MEDIA_REASONS.get(error.reason or "", OPERATION_FAILED))
    if isinstance(error, CredentialStoreError):
        return Failure(NOT_CONFIGURED)
    if isinstance(error, ProviderFailure):
        if error.code == "provider_missing_credentials":
            return Failure(NOT_CONFIGURED)
        if error.code == "provider_rate_limited":
            return Failure(RATE_LIMITED, transient=True)
        if error.code == "provider_unavailable":
            return Failure(PROVIDER_UNAVAILABLE, transient=True)
        if error.code == "provider_rejected":
            return Failure(PROVIDER_REJECTED)
        return Failure(OPERATION_FAILED)
    if _is_speech_unavailable(error):
        # The speech model could not be downloaded or loaded (usually: no network the first
        # time), or the audio could not be decoded: worth the same retries as a provider outage.
        return Failure(SPEECH_UNAVAILABLE, transient=True)
    # ``VideoRejected`` is a ValueError: it must be matched before anything generic. A plain
    # ValueError (ffprobe missing, for one) is not a verdict on the video: operation_failed.
    if isinstance(error, VideoRejected):
        return Failure(_VIDEO_CODES.get(error.code, VIDEO_INVALID))
    if isinstance(error, asyncio.TimeoutError):
        return Failure(PROVIDER_UNAVAILABLE, transient=True)
    return Failure(OPERATION_FAILED)

