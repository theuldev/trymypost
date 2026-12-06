"""Failure taxonomy of the YouTube upload worker: short stored codes and what each one means.

Everything a job stores (``last_error``) or an API returns about a failure is one of the codes
below. Provider text, video names, tokens and session URIs never reach a code, a log line or the
database: errors are classified by class and by short attributes (``reason``, ``retry_after``),
never by their message.

The YouTube classes are matched by name over the MRO, so this module imports nothing from the
YouTube integration (it can be loaded, and classify Drive failures, without it). Drive errors
get the same treatment as the AI captions worker (``caption_errors``) with ``youtube_*`` names.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from trymypost_ai.infrastructure.credentials import CredentialStoreError
from trymypost_ai.infrastructure.video import VideoRejected
from trymypost_ai.integrations.drive import (
    DriveAuthError,
    DriveError,
    DriveNotFoundError,
    DriveTransientError,
)

# --------------------------------------------------------------------------- job states

QUEUED = "queued"
UPLOADING = "uploading"
PUBLISHED = "published"
FAILED = "failed"
UNKNOWN = "unknown"
JOB_STATES = (QUEUED, UPLOADING, PUBLISHED, FAILED, UNKNOWN)

# --------------------------------------------------------------------------- codes stored in ``last_error``

QUOTA_EXCEEDED = "youtube_quota_exceeded"
UPLOAD_LIMIT = "youtube_upload_limit"
REJECTED = "youtube_rejected"
MEDIA_FORBIDDEN = "youtube_media_forbidden"
FILE_MISSING = "youtube_file_missing"
FILE_TOO_LARGE = "youtube_file_too_large"
VIDEO_INVALID = "youtube_video_invalid"
DRIVE_UNAVAILABLE = "youtube_drive_unavailable"
UNAVAILABLE = "youtube_unavailable"
OUTCOME_UNKNOWN = "youtube_outcome_unknown"
OPERATION_FAILED = "operation_failed"

STORED_ERROR_CODES = frozenset(
    {
        QUOTA_EXCEEDED,
        UPLOAD_LIMIT,
        REJECTED,
        MEDIA_FORBIDDEN,
        FILE_MISSING,
        FILE_TOO_LARGE,
        VIDEO_INVALID,
        DRIVE_UNAVAILABLE,
        UNAVAILABLE,
        OUTCOME_UNKNOWN,
        OPERATION_FAILED,
    }
)

# Transient errors are retried: ``MAX_ATTEMPTS`` tries in all, waiting ``BACKOFF_SECONDS[n-1]``
# after the n-th failed one. The last wait is the cap for any later step.
MAX_ATTEMPTS = 3
BACKOFF_SECONDS = (60.0, 300.0, 900.0)
RETRY_AFTER_CAP_SECONDS = 15 * 60.0

# The upload quota resets at midnight Pacific time.
QUOTA_TIMEZONE = ZoneInfo("America/Los_Angeles")


def backoff_seconds(failed_attempts: int) -> float:
    """Wait before the next try after ``failed_attempts`` failed ones."""
    index = min(max(failed_attempts, 1), len(BACKOFF_SECONDS)) - 1
    return BACKOFF_SECONDS[index]


def next_quota_reset(now: datetime) -> datetime:
    """The next midnight in Pacific time (the first one strictly after ``now``), as UTC."""
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    local = now.astimezone(QUOTA_TIMEZONE)
    midnight = datetime.combine((local + timedelta(days=1)).date(), datetime.min.time(), QUOTA_TIMEZONE)
    return midnight.astimezone(timezone.utc)


# --------------------------------------------------------------------------- failure taxonomy


@dataclass(frozen=True)
class Failure:
    """What a failed step means for the job.

    * ``transient``: retried with backoff (``retry_after`` is the server's hint in seconds);
    * ``pause``: not a failure at all, the work stays queued until the login named by
      ``reconnect`` (``"youtube"`` or ``"drive"``) is back;
    * ``quota``: stays queued until the quota resets, and is not an attempt;
    * ``restart``: the upload session is gone, the upload starts again from zero (an attempt);
    * anything else fails the job at once.
    """

    code: str
    transient: bool = False
    pause: bool = False
    retry_after: float | None = None
    quota: bool = False
    restart: bool = False
    reconnect: str | None = None


_VIDEO_CODES = {
    "video_too_large": FILE_TOO_LARGE,
    "video_too_long": VIDEO_INVALID,
    "video_invalid": VIDEO_INVALID,
}

_DRIVE_MEDIA_REASONS = {
    "media_too_large": FILE_TOO_LARGE,
    "media_forbidden": MEDIA_FORBIDDEN,
    "media_unexpected_type": VIDEO_INVALID,
    # The media route refused to follow a redirect: nothing to retry, Drive is not usable for it.
    "media_url_not_allowed": DRIVE_UNAVAILABLE,
    "media_redirects": DRIVE_UNAVAILABLE,
}


def _names(error: BaseException) -> frozenset[str]:
    return frozenset(cls.__name__ for cls in type(error).__mro__)


def _retry_after(error: BaseException) -> float | None:
    value = getattr(error, "retry_after", None)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        return None
    return float(value)


def classify_failure(error: BaseException) -> Failure:
    """Map what a fetch, probe or upload step raised to a ``Failure``.

    Looks at classes and short attributes only; the exception text is never read.
    """
    names = _names(error)
    if "YoutubeAuthError" in names:
        return Failure(UNAVAILABLE, pause=True, reconnect="youtube")
    if "YoutubeQuotaError" in names:
        code = UPLOAD_LIMIT if getattr(error, "reason", None) == "upload_limit" else QUOTA_EXCEEDED
        return Failure(code, quota=True)
    if "YoutubeSessionExpired" in names:
        return Failure(UNAVAILABLE, restart=True)
    if "YoutubeTransientError" in names:
        return Failure(UNAVAILABLE, transient=True, retry_after=_retry_after(error))
    if "YoutubeRejectedError" in names:
        return Failure(REJECTED)
    if "YoutubeError" in names:
        return Failure(OPERATION_FAILED)
    if isinstance(error, DriveAuthError):
        return Failure(DRIVE_UNAVAILABLE, pause=True, reconnect="drive")
    if isinstance(error, DriveNotFoundError):
        return Failure(FILE_MISSING)
    if isinstance(error, DriveTransientError):
        return Failure(DRIVE_UNAVAILABLE, transient=True, retry_after=_retry_after(error))
    if isinstance(error, DriveError):
        return Failure(_DRIVE_MEDIA_REASONS.get(error.reason or "", OPERATION_FAILED))
    if isinstance(error, CredentialStoreError):
        # The vault is not answering: nobody's fault but not final either.
        return Failure(UNAVAILABLE, pause=True)
    # ``VideoRejected`` is a ValueError: it must be matched before anything generic. A plain
    # ValueError (ffprobe missing, for one) is not a verdict on the video: operation_failed.
    if isinstance(error, VideoRejected):
        return Failure(_VIDEO_CODES.get(error.code, VIDEO_INVALID))
    # ``TimeoutError`` is an ``OSError`` since Python 3.11: ask for it first.
    if isinstance(error, (asyncio.TimeoutError, TimeoutError)):
        return Failure(UNAVAILABLE, transient=True)
    # Any other ``OSError`` (disk full, permissions) and everything unexpected.
    return Failure(OPERATION_FAILED)
