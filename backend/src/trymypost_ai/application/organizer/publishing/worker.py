"""Scaffolding of a per-account publishing worker: everything that does not depend on the platform.

* **Owner only.** A worker belongs to one account. Its loop runs inside ``use_user(owner)`` and ``_session``
  refuses to open a database session in any other context.
* **Taking turns.** Heavy work (download, upload) runs inside the shared gate (``DriveRuntime.work_gate``):
  one video at a time on the whole server, whatever the platform or the AI captions. ``_step`` decides how
  much of a step holds the gate; by default the whole step does.
* **The loop.** Wait for the app to finish starting, put back what a crash left half done (``recover``),
  then work through what is due and sleep until the next due job, the idle poll or a ``wake``.
* **Temporary folders.** ``<cache>/organizer/<kind>/<post uuid>``, only while a video is worked on. The
  ones a crash left behind are removed at startup.
* **Fetching.** ``fetch_and_probe`` checks the free disk, copies the Drive file, checks its size and runs
  ffprobe. ``fetch_video``, ``probe`` and ``disk_free`` are injectable so tests need neither Drive, ffmpeg
  nor a disk.

A subclass sets ``kind`` and ``label`` and implements ``_requeue_interrupted``, ``_process_next`` and
``_seconds_until_due``. Its log lines go to its own module's logger.
"""
from __future__ import annotations

import asyncio
import errno
import inspect
import logging
import re
import shutil
import uuid
from collections.abc import Awaitable, Callable
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from trymypost_ai.infrastructure.db.tenancy import get_current_user_id, use_user
from trymypost_ai.infrastructure.video import VideoRejected

if TYPE_CHECKING:
    from trymypost_ai.application.organizer.drive_engine import DriveSyncEngine
    from trymypost_ai.integrations.drive import DriveClient

VIDEO_NAME = "video.mp4"
STARTUP_DELAY_SECONDS = 5.0
IDLE_POLL_SECONDS = 60.0
MAX_PER_CYCLE = 25
MIN_FREE_AFTER_DOWNLOAD = 1024**3  # keep a GiB for the rest of the machine

FetchVideo = Callable[["DriveClient", str, Path, int, "int | None"], Awaitable[int]]
Probe = Callable[[Path], Any]
Sleep = Callable[[float], Awaitable[None]]
DiskFree = Callable[[Path], int]

_USER_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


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


@dataclass
class PublishReport:
    """What one ``run_cycle`` did."""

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


class PublishWorker:
    """Serial worker of one account for one platform (see the module docstring)."""

    kind: ClassVar[str]  # names the temporary folders: <cache>/organizer/<kind>
    label: ClassVar[str]  # the platform in log lines and errors
    startup_delay: ClassVar[float] = STARTUP_DELAY_SECONDS
    idle_poll: ClassVar[float] = IDLE_POLL_SECONDS
    max_per_cycle: ClassVar[int] = MAX_PER_CYCLE

    def __init__(
        self,
        user_id: str,
        session_factory: async_sessionmaker[AsyncSession],
        drive: DriveSyncEngine,
        runtime: Any,
        *,
        clock: Callable[[], datetime] = _utc_now,
        sleep: Sleep | None = None,
        fetch_video: FetchVideo | None = None,
        probe: Probe | None = None,
        disk_free: DiskFree | None = None,
        gate: asyncio.Lock | None = None,
    ) -> None:
        if not _USER_ID.fullmatch(user_id):
            raise ValueError("invalid user id")
        if drive.user_id != user_id or runtime.user_id != user_id:
            raise ValueError(f"a {self.label} worker needs its own account's Drive engine and login")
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
        self._wake = asyncio.Event()
        self._run_lock = asyncio.Lock()
        self._loop_task: asyncio.Task[Any] | None = None
        self.drive.add_sync_listener(self.wake)

    # ------------------------------------------------------------------ plumbing

    @property
    def log(self) -> logging.Logger:
        """The logger of the platform's module, so its lines keep their origin."""
        return logging.getLogger(type(self).__module__)

    @property
    def drive(self) -> DriveSyncEngine:
        return self._drive

    def _session(self) -> AsyncSession:
        """A database session, only inside the owner's context (fails closed)."""
        if get_current_user_id() != self.user_id:
            raise RuntimeError(f"{self.label} worker used outside its owner's context")
        return self._session_factory()

    @property
    def work_root(self) -> Path:
        """``<cache>/organizer/<kind>``: one folder per post, only while its video is worked on."""
        return self.drive.cache_dir / "organizer" / self.kind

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

    def _gated(self) -> Any:
        """The shared gate, or nothing when this worker has none (tests)."""
        return self._gate if self._gate is not None else nullcontext()

    # ------------------------------------------------------------------ what a platform implements

    async def _requeue_interrupted(self) -> int:
        """Put back in the queue what a crash left half done; return how many jobs."""
        raise NotImplementedError

    async def _process_next(self) -> str:
        """Take the next due job and advance it. ``idle`` when nothing is due, ``paused`` when a login
        is missing; any other outcome is counted by ``PublishReport.add``."""
        raise NotImplementedError

    async def _seconds_until_due(self) -> float | None:
        """Seconds until the earliest job that waits for a time; ``None`` when none does."""
        raise NotImplementedError

    def _new_report(self) -> PublishReport:
        return PublishReport()

    # ------------------------------------------------------------------ startup recovery

    async def recover(self) -> int:
        """Run once at startup: what a crash left half done goes back to the queue and the temporary
        folders of that crash are removed. Returns how many jobs were put back."""
        recovered = await self._requeue_interrupted()
        await asyncio.to_thread(self._remove_stale_work_dirs)
        if recovered:
            self.log.info("%d interrupted %s job(s) queued again", recovered, self.label)
        return recovered

    def _remove_stale_work_dirs(self) -> None:
        root = self.work_root
        if not root.is_dir():
            return
        for entry in root.iterdir():
            if entry.is_dir():
                shutil.rmtree(entry, ignore_errors=True)

    # ------------------------------------------------------------------ one cycle

    async def run_cycle(self) -> PublishReport:
        """Work through what is due, one step after another, until nothing is left (or a login is
        missing). Never overlaps itself."""
        report = self._new_report()
        async with self._run_lock:
            for _ in range(self.max_per_cycle):
                outcome = await self._step()
                if outcome == "idle":
                    break
                if outcome == "paused":
                    report.paused = True
                    break
                report.add(outcome)
        return report

    async def _step(self) -> str:
        """One step, inside the shared gate (one video at a time across all accounts, taking turns). A
        platform whose steps include long waits overrides this to hold the gate for the heavy part only."""
        async with self._gated():
            return await self._process_next()

    # ------------------------------------------------------------------ fetching the video

    @staticmethod
    def _prepare(workdir: Path) -> None:
        shutil.rmtree(workdir, ignore_errors=True)  # never start from someone's leftovers
        workdir.mkdir(parents=True, exist_ok=True)

    async def _probe_video(self, video: Path) -> Any:
        if inspect.iscoroutinefunction(self._probe):
            return await self._probe(video)
        outcome = await asyncio.to_thread(self._probe, video)
        return await outcome if inspect.isawaitable(outcome) else outcome

    async def fetch_and_probe(
        self,
        drive_client: DriveClient,
        file_id: str,
        size_hint: int | None,
        workdir: Path,
        *,
        max_bytes: int,
    ) -> tuple[Path, int]:
        """Copy the Drive file into ``workdir`` and check it: ``(path, size)``.

        ``OSError(ENOSPC)`` when the disk would keep less than a GiB free, ``VideoRejected`` when the
        copy is empty or larger than ``max_bytes`` or ffprobe refuses it.
        """
        free = await asyncio.to_thread(self._disk_free, workdir)
        if size_hint is not None and free - MIN_FREE_AFTER_DOWNLOAD < size_hint:
            self.log.info("not enough free disk space to fetch a video for %s", self.label)
            raise OSError(errno.ENOSPC, "not enough free disk space")
        video = workdir / VIDEO_NAME
        await self._fetch_video(drive_client, file_id, video, max_bytes, size_hint)
        size = await asyncio.to_thread(_file_size, video)
        if size <= 0:
            raise VideoRejected("video_invalid")
        if size > max_bytes:
            raise VideoRejected("video_too_large")
        await self._probe_video(video)
        return video, size

    # ------------------------------------------------------------------ loop

    async def run_forever(self) -> None:
        # Let the app finish starting (and the first Drive sync, which wakes us) before the
        # first look at the queue.
        await self._sleep(self.startup_delay)
        try:
            await self.recover()
        except asyncio.CancelledError:
            raise
        except Exception as error:
            self.log.warning("%s recovery failed (%s)", self.label, type(error).__name__)
        while True:
            try:
                await self.run_cycle()
            except asyncio.CancelledError:
                raise
            except Exception as error:
                self.log.warning("%s cycle failed (%s)", self.label, type(error).__name__)
            delay = self.idle_poll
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
        """Cancel the loop (unfinished work goes back to the queue at the next start)."""
        task, self._loop_task = self._loop_task, None
        self.drive.remove_sync_listener(self.wake)
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
