"""Publishing a post's video to YouTube: the request side and the upload worker.

The video of a Drive post is fetched to a temporary folder, checked with ffprobe and sent to the
person's YouTube channel in resumable chunks, with the title, description and hashtags already
saved in the channel. When YouTube has the video, the channel is marked ``posted`` (with the link
to it) and the existing Drive flow moves the file to "Postados". A scheduled video is uploaded
``private`` with ``publishAt``: YouTube itself publishes it at the slot, with the app closed.

Rules, in the order they matter:

* **A video is never uploaded twice.** The job row keeps ``video_id`` even when the person
  undoes "posted" (the video is still on YouTube): a job with a video id is never uploaded
  again, only the channel link is restored.
* **An upload whose end is not known is never repeated blindly.** If the connection drops while
  the LAST chunk is in flight (or after every byte was sent) the job becomes ``unknown`` and
  waits for the person: only an explicit retry asks YouTube what it has (``query_upload``).
* **One video at a time, server wide, no database write while a network call is in flight.** Every
  account's worker takes turns at the shared gate (``DriveRuntime.work_gate``). Claim, progress
  and result are short transactions between the calls; a slow network never holds SQLite's
  write lock. Progress (``session_uri``, ``bytes_sent``) is saved between chunks so a restart
  resumes where YouTube says the upload stands.
* **Claim, then work.** One optimistic ``UPDATE ... WHERE state = 'queued'`` takes a job; a
  second worker finds nothing. At startup, jobs left ``uploading`` go back to ``queued`` with
  their session.
* **The temporary folder is always removed**, whatever happened (it can hold 2 GiB).
* Errors are short codes (``youtube_errors``). Transient ones retry with backoff, the quota
  waits for midnight Pacific time, a dead login pauses the work without failing it, the rest
  fail the job at once. Session URIs are capability URLs: they live in the database row only,
  never in a log line, an exception or a response.

Everything a worker does runs as its owner: its loop runs inside ``use_user(owner)`` and ``_session``
refuses to open a database session in any other context. Nothing is started by importing this module;
the loops are started by the application lifespan next to the Drive and caption loops (and when an
account connects YouTube) and cancelled on shutdown.
"""
from __future__ import annotations

import asyncio
import errno
import inspect
import logging
import re
import shutil
import uuid
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import delete, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from trymypost_ai.application.organizer import rules, service
from trymypost_ai.application.organizer import youtube_errors as errors
from trymypost_ai.application.organizer import youtube_metadata as metadata
from trymypost_ai.application.organizer.drive_engine import (
    DriveSyncEngine,
    NotConnected,
    ReconnectRequired,
)
from trymypost_ai.application.organizer.youtube_errors import Failure
from trymypost_ai.application.organizer.youtube_metadata import MAX_YOUTUBE_BYTES
from trymypost_ai.application.organizer.youtube_runtime import (
    YoutubeNotConnected,
    YoutubeReconnectRequired,
    YoutubeRuntime,
)
from trymypost_ai.infrastructure.credentials import CredentialStoreError
from trymypost_ai.infrastructure.db.models.organizer import (
    ContentPost,
    ContentPostChannel,
    YoutubeUploadJob,
)
from trymypost_ai.infrastructure.db.tenancy import (
    get_current_user_id,
    require_current_user_id,
    use_user,
)
from trymypost_ai.infrastructure.video import VideoRejected
from trymypost_ai.integrations.drive import DriveAuthError, DriveClient
from trymypost_ai.integrations.youtube import CHUNK_SIZE, YoutubeClient

logger = logging.getLogger(__name__)

VIDEO_NAME = "video.mp4"
STARTUP_DELAY_SECONDS = 5.0
IDLE_POLL_SECONDS = 60.0
MAX_PER_CYCLE = 25
MIN_FREE_AFTER_DOWNLOAD = 1024**3  # keep a GiB for the rest of the machine
MAX_STALLS = 3  # consecutive chunks YouTube accepted nothing of
CONNECTION_STATES = ("connected", "needs_reconnect", "not_connected")

FetchVideo = Callable[[DriveClient, str, Path, int, "int | None"], Awaitable[int]]
Probe = Callable[[Path], Any]
Sleep = Callable[[float], Awaitable[None]]
DiskFree = Callable[[Path], int]

_USER_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
_VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
_MIME = re.compile(r"^video/[A-Za-z0-9][A-Za-z0-9.+-]{0,60}$")
_WORK_STATES = (errors.QUEUED, errors.UPLOADING)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


# --------------------------------------------------------------------------- request side (routes)


async def connection_state_of(runtime: Any, db: AsyncSession) -> str:
    """The login state, or ``not_connected`` when it cannot be read: it decorates responses
    and gates a publish request, so a broken lookup must not fail either."""
    try:
        state = await runtime.connection_state(db)
    except asyncio.CancelledError:
        raise
    except Exception as error:
        logger.info("could not read the YouTube connection (%s)", type(error).__name__)
        return "not_connected"
    return state if state in CONNECTION_STATES else "not_connected"


async def _load(db: AsyncSession, post_id: str, *, fresh: bool = False) -> ContentPost:
    post = await db.get(ContentPost, post_id, populate_existing=fresh)
    if post is None:
        raise service.NotFound("post_not_found")
    return post


def _channel(post: ContentPost, platform: str) -> ContentPostChannel:
    channel = next((item for item in post.channels if item.platform == platform), None)
    if channel is None:
        raise service.NotFound("channel_not_found")
    return channel


async def _job(
    db: AsyncSession, post_id: str, platform: str, *, fresh: bool = False
) -> YoutubeUploadJob | None:
    statement = select(YoutubeUploadJob).where(
        YoutubeUploadJob.post_id == post_id, YoutubeUploadJob.platform == platform
    )
    if fresh:
        statement = statement.execution_options(populate_existing=True)
    return await db.scalar(statement)


def _require_login(connection: str) -> None:
    if connection == "not_connected":
        raise service.Conflict("youtube_not_connected")
    if connection == "needs_reconnect":
        raise service.Conflict("youtube_needs_reconnect")


def _check_platform(platform: str) -> None:
    if platform not in metadata.YOUTUBE_PLATFORMS:
        raise service.Invalid(metadata.INVALID_PLATFORM)


def _requeue(job: YoutubeUploadJob, *, keep_session: bool, now: datetime) -> None:
    """Back to ``queued`` with the counters reset. The upload session is kept only when its
    outcome has to be resolved (``unknown``); a failed upload starts a fresh one."""
    job.state = errors.QUEUED
    job.attempts = 0
    job.last_error = None
    job.next_attempt_at = None
    if not keep_session:
        job.session_uri = None
        job.bytes_sent = 0
        job.bytes_total = None
    job.updated_at = now


async def _view(db: AsyncSession, post: ContentPost, connection: str) -> dict[str, Any]:
    """The post as the API shows it: with the ``youtube`` block (the login and this account's upload job)."""
    return await service.decorate_with_youtube(db, service.serialize_post(post), connection)


async def request_publish(
    db: AsyncSession,
    post_id: str,
    platform: str,
    *,
    mode: str,
    privacy: str = "public",
    connection: str,
    now: datetime | None = None,
) -> tuple[dict[str, Any], bool]:
    """Queue the video of a post's YouTube channel for upload ("Publicar no YouTube").

    ``mode="now"`` uploads with ``privacy``; ``mode="schedule"`` uploads ``private`` with
    ``publishAt`` taken from the channel's schedule (its own, else the post's). Returns
    ``(post, accepted)``; ``accepted`` is ``False`` when the job was already queued or
    uploading (a double click changes nothing, and is not re-validated). A failed or unknown
    job is reused (see ``_requeue``), so one row per post and platform ever exists.

    Raises ``NotFound`` (``post_not_found``, ``channel_not_found``), ``Conflict``
    (``youtube_already_published`` when the video is on YouTube already, ``youtube_not_connected``,
    ``youtube_needs_reconnect``) or ``Invalid`` with the first failing code of
    ``youtube_metadata.validate``, all checked before anything is queued; the caller maps them to
    HTTP codes.
    """
    now = now or _utc_now()
    post = await _load(db, post_id)
    _check_platform(platform)
    channel = _channel(post, platform)
    job = await _job(db, post_id, platform)
    if job is not None and (job.video_id or job.state == errors.PUBLISHED):
        raise service.Conflict(metadata.ALREADY_PUBLISHED)
    if job is not None and job.state in _WORK_STATES:
        return await _view(db, post, connection), False
    _require_login(connection)

    settings = await service.get_settings(db)
    scheduled_at = (
        service.utc(rules.effective_schedule(channel.scheduled_at, post.scheduled_at))
        if mode == "schedule"
        else None
    )
    code = metadata.validate(
        platform=platform,
        drive_file_id=post.drive_file_id,
        sync_state=post.sync_state,
        size_bytes=post.size_bytes,
        title=channel.title,
        description=channel.description,
        hashtags=channel.hashtags,
        add_shorts_tag=settings["youtube_add_shorts_tag"],
        mode=mode,
        scheduled_at=scheduled_at,
        now=now,
    )
    if code is not None:
        raise service.Invalid(code)

    chosen_privacy = "private" if mode == "schedule" else privacy
    if job is None:
        job = YoutubeUploadJob(
            id=str(uuid.uuid4()),
            post_id=post_id,
            platform=platform,
            created_at=now,
            bytes_sent=0,
            attempts=0,
        )
        db.add(job)
    job.privacy = chosen_privacy
    job.publish_at = scheduled_at
    _requeue(job, keep_session=job.state == errors.UNKNOWN, now=now)
    try:
        await db.commit()
    except IntegrityError:
        # A concurrent request created the row first: this one is a repeat of it.
        await db.rollback()
        return await _view(db, await _load(db, post_id, fresh=True), connection), False
    return await _view(db, post, connection), True


async def request_retry(
    db: AsyncSession, post_id: str, platform: str, *, connection: str, now: datetime | None = None
) -> tuple[dict[str, Any], bool]:
    """Queue a failed or unknown upload again, with what was asked the first time.

    An ``unknown`` job keeps its session: the worker asks YouTube what it has before sending
    anything, so a video that did arrive is found instead of uploaded twice. Returns
    ``(post, accepted)``; ``False`` when it was already queued or uploading.
    """
    now = now or _utc_now()
    post = await _load(db, post_id)
    _check_platform(platform)
    channel = _channel(post, platform)
    job = await _job(db, post_id, platform)
    if job is None:
        raise service.Conflict("youtube_cannot_retry")
    if job.video_id or job.state == errors.PUBLISHED:
        raise service.Conflict(metadata.ALREADY_PUBLISHED)
    if job.state in _WORK_STATES:
        return await _view(db, post, connection), False
    if job.state not in (errors.FAILED, errors.UNKNOWN):
        raise service.Conflict("youtube_cannot_retry")
    _require_login(connection)

    settings = await service.get_settings(db)
    code = metadata.validate(
        platform=platform,
        drive_file_id=post.drive_file_id,
        sync_state=post.sync_state,
        size_bytes=post.size_bytes,
        title=channel.title,
        description=channel.description,
        hashtags=channel.hashtags,
        add_shorts_tag=settings["youtube_add_shorts_tag"],
    )
    if code is not None:
        raise service.Invalid(code)
    publish_at = service.utc(job.publish_at)
    if publish_at is not None and publish_at < now + metadata.MIN_SCHEDULE_LEAD:
        raise service.Invalid(metadata.SCHEDULE_IN_PAST)

    _requeue(job, keep_session=job.state == errors.UNKNOWN, now=now)
    await db.commit()
    return await _view(db, post, connection), True


async def request_cancel(db: AsyncSession, post_id: str, platform: str) -> dict[str, Any]:
    """Drop a queued or failed upload (the job row goes, nothing was published).

    A repeat finds nothing and changes nothing. ``Conflict("youtube_cannot_cancel")`` for a job
    that is uploading, published (it has a video id) or unknown: those cannot be taken back.
    """
    post = await _load(db, post_id)
    _check_platform(platform)
    job = await _job(db, post_id, platform)
    if job is None:
        return service.serialize_post(post)
    result = await db.execute(
        delete(YoutubeUploadJob)
        .where(
            YoutubeUploadJob.id == job.id,
            YoutubeUploadJob.state.in_((errors.QUEUED, errors.FAILED)),
            YoutubeUploadJob.video_id.is_(None),
        )
        .execution_options(synchronize_session=False)
    )
    await db.commit()
    if result.rowcount != 1 and await _job(db, post_id, platform, fresh=True) is not None:
        raise service.Conflict("youtube_cannot_cancel")
    return service.serialize_post(post)


# --------------------------------------------------------------------------- default hooks


async def _default_fetch_video(
    client: DriveClient,
    file_id: str,
    destination: Path,
    max_bytes: int,
    expected_size: int | None,
) -> int:
    return await client.stream_video_to_file(
        file_id, destination, max_bytes=max_bytes, expected_size=expected_size
    )


def _default_probe(path: Path) -> Any:
    from trymypost_ai.infrastructure.video import probe_for_upload

    return probe_for_upload(path)


def _default_disk_free(path: Path) -> int:
    return shutil.disk_usage(path).free


def _file_size(path: Path) -> int:
    return path.stat().st_size


def _read_chunk(path: Path, offset: int, length: int) -> bytes:
    with path.open("rb") as handle:
        handle.seek(offset)
        data = handle.read(length)
    if len(data) != length:
        raise OSError(errno.EIO, "the local copy of the video changed while it was uploaded")
    return data


def _mime_type(value: object) -> str:
    text = str(value or "").strip().lower()
    return text if _MIME.match(text) else "video/*"


# --------------------------------------------------------------------------- the engine


class _JobGone(Exception):
    """The job row is gone or no longer ours (the post was deleted): stop quietly."""


class _OutcomeUnknown(Exception):
    """The last bytes were sent and YouTube's answer was lost: only the person can resolve it."""


class _Reject(Exception):
    """The job cannot be uploaded as it stands; ``code`` is the stored reason."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass
class YoutubeReport:
    done: int = 0
    retried: int = 0
    failed: int = 0
    unknown: int = 0
    skipped: int = 0
    paused: bool = False

    @property
    def processed(self) -> int:
        return self.done + self.retried + self.failed + self.unknown + self.skipped

    def add(self, outcome: str) -> None:
        if outcome == "done":
            self.done += 1
        elif outcome == "retry":
            self.retried += 1
        elif outcome == "failed":
            self.failed += 1
        elif outcome == "unknown":
            self.unknown += 1
        elif outcome == "skipped":
            self.skipped += 1


@dataclass(frozen=True)
class _Job:
    """What the worker needs of a claimed job (a snapshot: nothing here is re-read mid-upload)."""

    id: str
    post_id: str
    platform: str
    file_id: str | None
    size_hint: int | None
    mime_type: str
    privacy: str
    publish_at: datetime | None
    video_id: str | None
    session_uri: str | None = field(default=None, repr=False)
    bytes_sent: int = 0
    bytes_total: int | None = None


class YoutubeEngine:
    """Serial worker that uploads queued videos to YouTube.

    ``fetch_video`` and ``probe`` are the steps that touch Drive and ffmpeg; ``disk_free`` the
    one that reads the disk: all three are injectable so tests need neither. ``runtime`` is
    the YouTube login (``youtube_runtime.YoutubeRuntime``); ``chunk_size`` must stay a
    multiple of 256 KiB.
    """

    def __init__(
        self,
        user_id: str,
        session_factory: async_sessionmaker[AsyncSession],
        drive: DriveSyncEngine,
        runtime: YoutubeRuntime,
        *,
        clock: Callable[[], datetime] = _utc_now,
        sleep: Sleep | None = None,
        fetch_video: FetchVideo | None = None,
        probe: Probe | None = None,
        disk_free: DiskFree | None = None,
        chunk_size: int = CHUNK_SIZE,
        gate: asyncio.Lock | None = None,
    ) -> None:
        if not _USER_ID.fullmatch(user_id):
            raise ValueError("invalid user id")
        if drive.user_id != user_id or runtime.user_id != user_id:
            raise ValueError("a YouTube worker needs its own account's Drive engine and login")
        self.user_id = user_id
        self._session_factory = session_factory
        self._drive = drive
        self._runtime = runtime
        self._gate = gate
        self._clock = clock
        self._sleep = sleep or self._wait_or_wake
        self._fetch_video = fetch_video or _default_fetch_video
        self._probe = probe or _default_probe
        self._disk_free = disk_free or _default_disk_free
        self._chunk_size = chunk_size
        self._wake = asyncio.Event()
        self._run_lock = asyncio.Lock()
        self._loop_task: asyncio.Task[Any] | None = None
        self.drive.add_sync_listener(self.wake)

    # ------------------------------------------------------------------ plumbing

    @property
    def drive(self) -> DriveSyncEngine:
        return self._drive

    @property
    def runtime(self) -> YoutubeRuntime:
        return self._runtime

    def _session(self) -> AsyncSession:
        """A database session, only inside the owner's context (fails closed)."""
        if get_current_user_id() != self.user_id:
            raise RuntimeError("YouTube worker used outside its owner's context")
        return self._session_factory()

    @property
    def work_root(self) -> Path:
        """``<cache>/organizer/youtube``: one folder per post, only while its video is worked on."""
        return self.drive.cache_dir / "organizer" / "youtube"

    def work_dir(self, post_id: str) -> Path:
        """The temporary folder of one post. ``ValueError`` unless ``post_id`` is a UUID."""
        try:
            canonical = str(uuid.UUID(post_id))
        except (AttributeError, TypeError, ValueError):
            raise ValueError("work folders are named after post UUIDs") from None
        if canonical != post_id:
            raise ValueError("work folders are named after canonical post UUIDs")
        return self.work_root / canonical

    def wake(self) -> None:
        """Ask the loop to look for work now instead of waiting out its interval."""
        self._wake.set()

    async def _wait_or_wake(self, seconds: float) -> None:
        try:
            await asyncio.wait_for(self._wake.wait(), timeout=seconds)
        except asyncio.TimeoutError:
            pass
        self._wake.clear()

    # ------------------------------------------------------------------ startup recovery

    async def recover(self) -> int:
        """Run once at startup: jobs left ``uploading`` by a crash go back to ``queued`` (their
        session is kept: the next run asks YouTube where the upload stands) and the temporary
        folders of that crash are removed. Returns how many jobs were put back."""
        async with self._session() as db:
            result = await db.execute(
                update(YoutubeUploadJob)
                .where(YoutubeUploadJob.state == errors.UPLOADING)
                .values(state=errors.QUEUED, next_attempt_at=None)
                .execution_options(synchronize_session=False)
            )
            await db.commit()
        recovered = int(result.rowcount or 0)
        await asyncio.to_thread(self._remove_stale_work_dirs)
        if recovered:
            logger.info("%d interrupted YouTube upload(s) queued again", recovered)
        return recovered

    def _remove_stale_work_dirs(self) -> None:
        root = self.work_root
        if not root.is_dir():
            return
        for entry in root.iterdir():
            if entry.is_dir():
                shutil.rmtree(entry, ignore_errors=True)

    # ------------------------------------------------------------------ one cycle

    async def run_cycle(self) -> YoutubeReport:
        """Upload what is due, one video after another, until nothing is left (or a login is
        missing). Never overlaps itself."""
        report = YoutubeReport()
        async with self._run_lock:
            for _ in range(MAX_PER_CYCLE):
                if self._gate is None:
                    outcome = await self._process_next()
                else:
                    async with self._gate:  # one video at a time across all accounts, taking turns
                        outcome = await self._process_next()
                if outcome == "idle":
                    break
                if outcome == "paused":
                    report.paused = True
                    break
                report.add(outcome)
        return report

    async def _process_next(self) -> str:
        """Take the next due job and run it. One of idle, paused, lost, done, retry, failed,
        unknown, skipped."""
        async with self._session() as db:
            picked = await self._pick(db)
        if picked is None:
            return "idle"
        job_id, has_video = picked
        clients: tuple[DriveClient, YoutubeClient] | None = None
        if not has_video:  # a video that is on YouTube already needs neither login
            clients = await self._clients()
            if clients is None:
                return "paused"  # leave it queued: it is not the video's fault
        claimed = await self._claim(job_id)
        if isinstance(claimed, str):
            return claimed
        return await self._run(clients, claimed)

    async def _clients(self) -> tuple[DriveClient, YoutubeClient] | None:
        """Both logins, or ``None`` (and a reconnect flag when one is dead)."""
        try:
            drive_client = await self.drive.get_client()
        except (NotConnected, ReconnectRequired, CredentialStoreError):
            return None
        except DriveAuthError:
            await self.drive.flag_needs_reconnect()
            return None
        try:
            youtube_client = await self.runtime.get_client()
        except (YoutubeNotConnected, YoutubeReconnectRequired, CredentialStoreError):
            return None
        except asyncio.CancelledError:
            raise
        except Exception as error:
            if errors.classify_failure(error).reconnect == "youtube":
                await self.runtime.flag_needs_reconnect()
            else:
                logger.warning("the YouTube client is unavailable (%s)", type(error).__name__)
            return None
        return drive_client, youtube_client

    async def _pick(self, db: AsyncSession) -> tuple[str, bool] | None:
        """The next due job (read only), oldest first, and whether it has a video id already."""
        now = self._clock()
        rows = (
            await db.execute(
                select(
                    YoutubeUploadJob.id, YoutubeUploadJob.next_attempt_at, YoutubeUploadJob.video_id
                )
                .where(YoutubeUploadJob.state == errors.QUEUED)
                .order_by(YoutubeUploadJob.created_at, YoutubeUploadJob.id)
            )
        ).all()
        for job_id, due, video_id in rows:
            if due is None or service.utc(due) <= now:
                return job_id, bool(video_id)
        return None

    async def _claim(self, job_id: str) -> _Job | str:
        """Take the job (``uploading``) and check it is still worth working on.

        Returns the job, or the outcome when there is nothing to run: ``lost`` (someone else
        took it), ``skipped`` (the post or channel is gone) or ``failed`` (it can never work).
        """
        async with self._session() as db:
            now = self._clock()
            taken = await db.execute(
                update(YoutubeUploadJob)
                .where(
                    YoutubeUploadJob.id == job_id,
                    YoutubeUploadJob.state == errors.QUEUED,
                    or_(
                        YoutubeUploadJob.next_attempt_at.is_(None),
                        YoutubeUploadJob.next_attempt_at <= now,
                    ),
                )
                .values(state=errors.UPLOADING, last_error=None, updated_at=now)
                .execution_options(synchronize_session=False)
            )
            if taken.rowcount != 1:
                await db.rollback()
                return "lost"
            row = await db.get(YoutubeUploadJob, job_id, populate_existing=True)
            if row is None:
                await db.rollback()
                return "lost"
            post = await db.get(ContentPost, row.post_id, populate_existing=True)
            channel = (
                next((item for item in post.channels if item.platform == row.platform), None)
                if post is not None
                else None
            )
            if post is None or channel is None:
                if row.video_id:  # nothing to apply it to, but never lose the id
                    row.state = errors.PUBLISHED
                else:
                    await db.delete(row)
                await db.commit()
                return "skipped"

            job = _Job(
                id=row.id,
                post_id=row.post_id,
                platform=row.platform,
                file_id=post.drive_file_id,
                size_hint=post.size_bytes,
                mime_type=_mime_type(post.mime_type),
                privacy=row.privacy,
                publish_at=service.utc(row.publish_at),
                video_id=row.video_id,
                session_uri=row.session_uri,
                bytes_sent=int(row.bytes_sent or 0),
                bytes_total=int(row.bytes_total) if row.bytes_total is not None else None,
            )
            if row.video_id:
                await db.commit()
                return job
            settings = await service.get_settings(db)
            code = metadata.validate(
                platform=row.platform,
                drive_file_id=post.drive_file_id,
                sync_state=post.sync_state,
                size_bytes=post.size_bytes,
                title=channel.title,
                description=channel.description,
                hashtags=channel.hashtags,
                add_shorts_tag=settings["youtube_add_shorts_tag"],
            )
            if code is None and job.publish_at is not None and job.publish_at <= now:
                code = metadata.SCHEDULE_IN_PAST
            if code is not None:
                row.state = errors.FAILED
                row.last_error = errors.FILE_MISSING if code == metadata.NO_FILE else code
                row.next_attempt_at = None
                row.session_uri = None
                row.updated_at = now
                await db.commit()
                logger.info("YouTube upload not started (%s)", row.last_error)
                return "failed"
            await db.commit()
            return job

    # ------------------------------------------------------------------ the work (no database)

    async def _run(
        self, clients: tuple[DriveClient, YoutubeClient] | None, job: _Job
    ) -> str:
        """Fetch, probe and upload one video, then record the result. The download folder is
        removed whatever happens."""
        video: Mapping[str, Any] | None = None
        failure: Failure | None = None
        unknown = False
        workdir: Path | None = None
        try:
            if job.video_id is None:
                if clients is None:
                    raise RuntimeError("an upload needs both logins")
                workdir = self.work_dir(job.post_id)
                await asyncio.to_thread(self._prepare, workdir)
                video = await self._upload_from_drive(clients[0], clients[1], job, workdir)
        except asyncio.CancelledError:
            raise
        except _JobGone:
            return "skipped"
        except _OutcomeUnknown:
            unknown = True
        except _Reject as rejection:
            failure = Failure(rejection.code)
        except Exception as error:
            failure = errors.classify_failure(error)
            logger.info(
                "YouTube upload step failed (%s, %s)", failure.code, type(error).__name__
            )
        finally:
            # Synchronous on purpose: this must also run when the task is being cancelled.
            if workdir is not None:
                shutil.rmtree(workdir, ignore_errors=True)

        try:
            if unknown:
                return await self._finish_unknown(job)
            if failure is None:
                return await self._finish_success(job, video)
            return await self._finish_failure(job, failure)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            # The job stays "uploading"; the next start puts it back in the queue.
            logger.warning("could not record a YouTube upload result (%s)", type(error).__name__)
            return "failed"

    @staticmethod
    def _prepare(workdir: Path) -> None:
        shutil.rmtree(workdir, ignore_errors=True)  # never start from someone's leftovers
        workdir.mkdir(parents=True, exist_ok=True)

    async def _probe_video(self, video: Path) -> Any:
        if inspect.iscoroutinefunction(self._probe):
            return await self._probe(video)
        outcome = await asyncio.to_thread(self._probe, video)
        return await outcome if inspect.isawaitable(outcome) else outcome

    async def _upload_from_drive(
        self,
        drive_client: DriveClient,
        youtube_client: YoutubeClient,
        job: _Job,
        workdir: Path,
    ) -> Mapping[str, Any] | None:
        if not job.file_id:
            raise _Reject(errors.FILE_MISSING)
        free = await asyncio.to_thread(self._disk_free, workdir)
        if job.size_hint is not None and free - MIN_FREE_AFTER_DOWNLOAD < job.size_hint:
            logger.info("not enough free disk space to fetch a video for YouTube")
            raise OSError(errno.ENOSPC, "not enough free disk space")
        video = workdir / VIDEO_NAME
        await self._fetch_video(drive_client, job.file_id, video, MAX_YOUTUBE_BYTES, job.size_hint)
        size = await asyncio.to_thread(_file_size, video)
        if size <= 0:
            raise VideoRejected("video_invalid")
        if size > MAX_YOUTUBE_BYTES:
            raise VideoRejected("video_too_large")
        await self._probe_video(video)
        return await self._upload(youtube_client, job, video, size)

    async def _build_metadata(self, job: _Job) -> tuple[dict[str, Any], bool]:
        """The ``videos.insert`` body from the text as it is NOW, and whether to notify."""
        async with self._session() as db:
            post = await db.get(ContentPost, job.post_id, populate_existing=True)
            channel = (
                next((item for item in post.channels if item.platform == job.platform), None)
                if post is not None
                else None
            )
            settings = await service.get_settings(db)
        if post is None or channel is None:
            raise _JobGone()
        code = metadata.validate(
            platform=job.platform,
            drive_file_id=post.drive_file_id,
            sync_state=post.sync_state,
            size_bytes=post.size_bytes,
            title=channel.title,
            description=channel.description,
            hashtags=channel.hashtags,
            add_shorts_tag=settings["youtube_add_shorts_tag"],
        )
        if code is None and job.publish_at is not None and job.publish_at <= self._clock():
            code = metadata.SCHEDULE_IN_PAST  # the download outlasted the slot
        if code is not None:
            raise _Reject(errors.FILE_MISSING if code == metadata.NO_FILE else code)
        resource = metadata.build_resource(
            channel,
            post,
            settings,
            mode="schedule" if job.publish_at is not None else "now",
            privacy=job.privacy,
            publish_at=job.publish_at,
        )
        return resource, bool(settings["youtube_notify_subscribers"])

    async def _update(self, job_id: str, **values: Any) -> None:
        """A short write on the job while it is still ours (``uploading``). ``_JobGone`` when
        the row was deleted (the post was removed): the upload stops."""
        async with self._session() as db:
            result = await db.execute(
                update(YoutubeUploadJob)
                .where(YoutubeUploadJob.id == job_id, YoutubeUploadJob.state == errors.UPLOADING)
                .values(**values, updated_at=self._clock())
                .execution_options(synchronize_session=False)
            )
            await db.commit()
        if result.rowcount != 1:
            raise _JobGone()

    async def _upload(
        self, client: YoutubeClient, job: _Job, video: Path, size: int
    ) -> Mapping[str, Any] | None:
        """Resolve the session (resume it, or start one), then send the chunks.

        Returns the YouTube video resource when the upload is complete. ``_OutcomeUnknown``
        when the end could not be confirmed after every byte was handed over.
        """
        session = job.session_uri
        # Every byte was handed over to YouTube in an earlier run (the last chunk was in flight):
        # whatever fails while resolving it must not become a plain failure.
        all_sent = job.bytes_total is not None and job.bytes_sent >= job.bytes_total
        sent = job.bytes_sent
        offset = 0
        if session and job.bytes_total is not None and job.bytes_total != size:
            session, all_sent, sent = None, False, 0  # the file in Drive changed: a new upload
        if session:
            try:
                progress = await client.query_upload(session, total=size)
            except asyncio.CancelledError:
                raise
            except Exception as error:
                if all_sent and errors.classify_failure(error).transient:
                    raise _OutcomeUnknown() from error
                raise
            if progress.done:
                return progress.video
            offset = progress.next_offset
            if not 0 <= offset < size:
                raise _OutcomeUnknown()
        else:
            resource, notify = await self._build_metadata(job)
            session = await client.start_upload(
                resource, size=size, mime_type=job.mime_type, notify_subscribers=notify
            )
            sent = 0
            await self._update(job.id, session_uri=session, bytes_total=size, bytes_sent=0)

        stalls = 0
        while offset < size:
            length = min(self._chunk_size, size - offset)
            chunk = await asyncio.to_thread(_read_chunk, video, offset, length)
            last = offset + length >= size
            if last:
                # Written BEFORE the call: from here on a lost answer is not a plain failure.
                sent = size
                await self._update(job.id, bytes_sent=size)
            try:
                progress = await client.upload_chunk(session, chunk, start=offset, total=size)
            except asyncio.CancelledError:
                raise
            except Exception as error:
                if last and errors.classify_failure(error).transient:
                    raise _OutcomeUnknown() from error
                raise
            if progress.done:
                return progress.video
            if not 0 <= progress.next_offset <= size:
                raise RuntimeError("YouTube reported an impossible upload offset")
            stalls = stalls + 1 if progress.next_offset <= offset else 0
            if stalls >= MAX_STALLS:
                raise RuntimeError("YouTube accepted no bytes")
            offset = progress.next_offset
            if offset > sent:
                sent = offset
                await self._update(job.id, bytes_sent=sent)

        # Every byte is there but no video came back: ask once before giving up on knowing.
        try:
            progress = await client.query_upload(session, total=size)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            if errors.classify_failure(error).transient:
                raise _OutcomeUnknown() from error
            raise
        if progress.done:
            return progress.video
        raise _OutcomeUnknown()

    # ------------------------------------------------------------------ recording the result

    async def _finish_success(self, job: _Job, video: Mapping[str, Any] | None) -> str:
        """The video is on YouTube: record its id, mark the channel posted, move the Drive file."""
        video_id = job.video_id
        returned_privacy: str | None = None
        if video_id is None:
            raw = video.get("id") if isinstance(video, Mapping) else None
            if not isinstance(raw, str) or not _VIDEO_ID.match(raw):
                return await self._finish_unknown(job)  # uploaded, but we cannot name it
            video_id = raw
            status = video.get("status") if isinstance(video, Mapping) else None
            value = status.get("privacyStatus") if isinstance(status, Mapping) else None
            returned_privacy = value if value in metadata.PRIVACIES else None
        async with self._session() as db:
            now = self._clock()
            row = await db.get(YoutubeUploadJob, job.id, populate_existing=True)
            if row is None:
                return "skipped"
            self._mark_published(row, video_id, returned_privacy, now)
            posted_at = service.utc(row.publish_at) or now
            fields = {
                "posted_at": posted_at,
                "post_url": f"https://www.youtube.com/watch?v={video_id}",
            }
            try:
                # One transaction: the job's new state and the channel's "posted" together.
                await service.set_channel_status(db, row.post_id, row.platform, "posted", fields)
            except service.NotFound:
                await db.commit()  # the post or channel is gone: keep only the job
            except Exception as error:
                # Never lose the video id: record the job alone, the person can mark it posted.
                await db.rollback()
                logger.warning("could not mark the channel posted (%s)", type(error).__name__)
                row = await db.get(YoutubeUploadJob, job.id, populate_existing=True)
                if row is not None:
                    self._mark_published(row, video_id, returned_privacy, now)
                await db.commit()
        try:
            self.drive.kick_moves()
        except Exception:  # the Drive loop picks the move up on its next pass
            pass
        return "done"

    @staticmethod
    def _mark_published(
        row: YoutubeUploadJob, video_id: str, privacy: str | None, now: datetime
    ) -> None:
        row.state = errors.PUBLISHED
        row.video_id = video_id
        row.last_error = None
        row.next_attempt_at = None
        row.session_uri = None  # a capability URL: nothing needs it any more
        if privacy is not None:
            row.privacy = privacy  # an account can force a video private
        if row.bytes_total is not None:
            row.bytes_sent = row.bytes_total
        row.updated_at = now

    async def _finish_unknown(self, job: _Job) -> str:
        """The end of the upload is not known: wait for the person (never retried by itself)."""
        async with self._session() as db:
            row = await db.get(YoutubeUploadJob, job.id, populate_existing=True)
            if row is None or row.state != errors.UPLOADING:
                return "skipped"
            row.state = errors.UNKNOWN
            row.last_error = errors.OUTCOME_UNKNOWN
            row.next_attempt_at = None
            row.updated_at = self._clock()
            await db.commit()
        logger.warning("a YouTube upload ended without confirmation")
        return "unknown"

    async def _finish_failure(self, job: _Job, failure: Failure) -> str:
        outcome = "failed"
        async with self._session() as db:
            now = self._clock()
            row = await db.get(YoutubeUploadJob, job.id, populate_existing=True)
            if row is None or row.state != errors.UPLOADING:
                return "skipped"
            all_sent = (
                bool(row.session_uri)
                and row.bytes_total is not None
                and int(row.bytes_sent or 0) >= int(row.bytes_total)
            )
            row.updated_at = now
            if failure.pause:
                row.state, row.last_error, row.next_attempt_at = errors.QUEUED, None, None
                outcome = "paused"
            elif failure.quota:
                # Not an attempt: nothing is wrong with the video, the day's quota is spent.
                row.state, row.last_error = errors.QUEUED, failure.code
                row.next_attempt_at = errors.next_quota_reset(now)
                outcome = "retry"
            elif failure.transient or failure.restart:
                attempts = int(row.attempts or 0) + 1
                row.attempts = attempts
                row.last_error = failure.code
                if failure.restart:
                    # Google forgot the session: begin again, with a new one.
                    row.session_uri, row.bytes_sent, row.bytes_total = None, 0, None
                if attempts >= errors.MAX_ATTEMPTS:
                    row.next_attempt_at = None
                    if failure.transient and all_sent:
                        # Every byte was handed over once: never end in a plain failure.
                        row.state, row.last_error = errors.UNKNOWN, errors.OUTCOME_UNKNOWN
                        outcome = "unknown"
                    else:
                        row.state, row.session_uri = errors.FAILED, None
                else:
                    wait = (
                        max(
                            errors.backoff_seconds(attempts),
                            min(failure.retry_after or 0.0, errors.RETRY_AFTER_CAP_SECONDS),
                        )
                        if failure.transient
                        else 0.0
                    )
                    row.state = errors.QUEUED
                    row.next_attempt_at = now + timedelta(seconds=wait) if wait else None
                    outcome = "retry"
            else:
                row.state, row.last_error = errors.FAILED, failure.code
                row.next_attempt_at, row.session_uri = None, None
            await db.commit()
        if failure.pause and failure.reconnect == "youtube":
            await self.runtime.flag_needs_reconnect()
        elif failure.pause and failure.reconnect == "drive":
            await self.drive.flag_needs_reconnect()
        return outcome

    # ------------------------------------------------------------------ loop

    async def _seconds_until_due(self) -> float | None:
        """Seconds until the earliest queued retry; ``None`` when none is waiting."""
        try:
            async with self._session() as db:
                rows = await db.scalars(
                    select(YoutubeUploadJob.next_attempt_at).where(
                        YoutubeUploadJob.state == errors.QUEUED,
                        YoutubeUploadJob.next_attempt_at.is_not(None),
                    )
                )
                dues = [service.utc(value) for value in rows.all()]
        except Exception:
            return None
        if not dues:
            return None
        return max(0.0, (min(dues) - self._clock()).total_seconds())

    async def run_forever(self) -> None:
        # Let the app finish starting (and the first Drive sync, which wakes us) before the
        # first look at the queue.
        await self._sleep(STARTUP_DELAY_SECONDS)
        try:
            await self.recover()
        except asyncio.CancelledError:
            raise
        except Exception as error:
            logger.warning("YouTube recovery failed (%s)", type(error).__name__)
        while True:
            try:
                await self.run_cycle()
            except asyncio.CancelledError:
                raise
            except Exception as error:
                logger.warning("YouTube cycle failed (%s)", type(error).__name__)
            delay = IDLE_POLL_SECONDS
            due = await self._seconds_until_due()
            if due is not None:
                delay = min(delay, max(due, 1.0))
            await self._sleep(delay)

    async def _run_as_owner(self) -> None:
        with use_user(self.user_id):
            await self.run_forever()

    def start(self) -> None:
        if self._loop_task is None or self._loop_task.done():
            self._loop_task = asyncio.get_running_loop().create_task(self._run_as_owner())

    async def stop(self) -> None:
        """Cancel the loop (an unfinished upload goes back to the queue at the next start)."""
        task, self._loop_task = self._loop_task, None
        self.drive.remove_sync_listener(self.wake)
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


# --------------------------------------------------------------------------- the signed-in account's worker


def get_youtube_engine() -> YoutubeEngine:
    """The signed-in account's worker (also a FastAPI dependency; needs an authenticated request)."""
    from trymypost_ai.application.organizer.youtube_hub import get_youtube_hub

    return get_youtube_hub().engine_for(require_current_user_id())
