"""Worker for Drive move jobs (the only operation that writes to Drive).

A job moves one file between the two mapped folders of its own format. Moving to "posted"
files the video into a dated sub-folder of the posted folder (``dd-mm-yyyy HH-mm`` of the
posting time, created when missing); moving back takes it out of that sub-folder again.
Safety rules:

* Drive is asked first (``get_file``). Only a file whose parents are *exactly* the expected
  source folder (or a dated sub-folder of it) is moved; a file already in the destination (or
  in a dated sub-folder of it) just completes the job; anything else marks the post
  ``detached`` and nothing is touched.
* The job's folders must still be the post's mapped pair, the direction must still match the
  post's status, and ``auto_move_on_posted`` must still be on. Otherwise the job is
  cancelled, not executed.
* No database write happens while a Drive request is in flight, so a slow network never
  holds SQLite's write lock.
* Errors: transient -> retry with exponential backoff (max 8 attempts); not found, forbidden
  or any other Drive refusal -> the job fails and the post shows ``move_failed``; a dead
  login (``DriveAuthError``) propagates so the caller flags "reconnect" and the job stays
  pending untouched.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable

from sqlalchemy import func, select
from sqlalchemy.exc import InvalidRequestError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from trymypost_ai.application.organizer import drive_folders, drive_queue, service
from trymypost_ai.infrastructure.db.models.organizer import ContentPost, DriveMoveJob
from trymypost_ai.integrations.drive import (
    DriveAuthError,
    DriveClient,
    DriveError,
    DriveFile,
    DriveNotAFolderError,
    DriveNotFoundError,
    DriveTransientError,
)

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 8
BACKOFF_BASE_SECONDS = 30.0
BACKOFF_CAP_SECONDS = 15 * 60.0
RETRY_AFTER_CAP_SECONDS = 60 * 60.0
BATCH_LIMIT = 25
_EPOCH = datetime.min.replace(tzinfo=service.UTC)


def backoff_seconds(attempts: int) -> float:
    """Wait before the next try after ``attempts`` failed ones: 30 s, 1 min, 2 min, ..., 15 min."""
    return min(BACKOFF_CAP_SECONDS, BACKOFF_BASE_SECONDS * 2 ** max(0, attempts - 1))


@dataclass
class MoveReport:
    done: int = 0
    retried: int = 0
    failed: int = 0
    cancelled: int = 0

    @property
    def processed(self) -> int:
        return self.done + self.retried + self.failed + self.cancelled

    def add(self, outcome: str) -> None:
        if outcome == "done":
            self.done += 1
        elif outcome == "retry":
            self.retried += 1
        elif outcome == "failed":
            self.failed += 1
        elif outcome == "cancelled":
            self.cancelled += 1


# --------------------------------------------------------------------------- queries


def _due(job: DriveMoveJob, now: datetime) -> bool:
    return job.next_attempt_at is None or service.utc(job.next_attempt_at) <= now


async def count_pending(db: AsyncSession) -> int:
    """Jobs waiting to run or waiting for their next retry."""
    return int(
        await db.scalar(
            select(func.count()).select_from(DriveMoveJob).where(
                DriveMoveJob.state == drive_queue.JOB_PENDING
            )
        )
        or 0
    )


async def count_failed_posts(db: AsyncSession) -> int:
    """Posts whose move gave up."""
    return int(
        await db.scalar(
            select(func.count()).select_from(ContentPost).where(ContentPost.sync_state == "move_failed")
        )
        or 0
    )


async def next_due_at(db: AsyncSession) -> datetime | None:
    """When the earliest pending job can run; ``None`` if nothing is pending."""
    jobs = await drive_queue.pending_jobs(db)
    if not jobs:
        return None
    return min(
        service.utc(job.next_attempt_at) if job.next_attempt_at is not None else _EPOCH
        for job in jobs
    )


# --------------------------------------------------------------------------- retry endpoint


async def retry_failed_move(db: AsyncSession, post_id: str) -> None:
    """Reset the post's latest failed job so the worker tries again from scratch."""
    post = await db.get(ContentPost, post_id)
    if post is None:
        raise service.NotFound("post_not_found")
    job = await db.scalar(
        select(DriveMoveJob)
        .where(DriveMoveJob.post_id == post_id)
        .order_by(DriveMoveJob.created_at.desc(), DriveMoveJob.id.desc())
        .limit(1)
    )
    if job is None or job.state != drive_queue.JOB_FAILED:
        raise service.Conflict("no_failed_move")
    now = service.now_utc()
    job.state = drive_queue.JOB_PENDING
    job.attempts = 0
    job.last_error = None
    job.next_attempt_at = None
    job.updated_at = now
    post.sync_state = "moving"
    post.updated_at = now
    await db.commit()


# --------------------------------------------------------------------------- the worker


async def run_pending_moves(
    session_factory: async_sessionmaker[AsyncSession],
    client: DriveClient,
    *,
    clock: Callable[[], datetime],
    limit: int = BATCH_LIMIT,
) -> MoveReport:
    """Run every job that is due. Raises ``DriveAuthError`` (job left pending) on a dead login."""
    report = MoveReport()
    async with session_factory() as db:
        now = clock()
        due = [job.id for job in await drive_queue.pending_jobs(db) if _due(job, now)][:limit]
    for job_id in due:
        async with session_factory() as db:
            report.add(await _process(db, client, job_id, clock))
    return report


def _finish(job: DriveMoveJob, state: str, error: str | None, now: datetime) -> None:
    job.state = state
    job.last_error = error
    job.next_attempt_at = None
    job.updated_at = now


async def _settle(
    db: AsyncSession,
    job: DriveMoveJob,
    post: ContentPost,
    now: datetime,
    state: str,
    error: str,
    post_state: str | None = None,
) -> str:
    """Close a job without moving anything. ``post_state`` of ``None`` only undoes "moving"."""
    _finish(job, state, error, now)
    if post_state is not None:
        post.sync_state = post_state
        post.updated_at = now
    elif post.sync_state == "moving":
        post.sync_state = "ok"
        post.updated_at = now
    await db.commit()
    return "failed" if state == drive_queue.JOB_FAILED else "cancelled"


async def _process(
    db: AsyncSession, client: DriveClient, job_id: str, clock: Callable[[], datetime]
) -> str:
    job = await db.get(DriveMoveJob, job_id)
    if job is None or job.state != drive_queue.JOB_PENDING:
        return "skipped"
    post = await db.get(ContentPost, job.post_id)
    now = clock()
    if post is None or not post.drive_file_id:
        _finish(job, drive_queue.JOB_CANCELLED, "post_unavailable", now)
        await db.commit()
        return "cancelled"

    config = await drive_queue.load_move_config(db)
    pair = config.pairs.get(post.format)
    if not config.auto_move:
        return await _settle(db, job, post, now, drive_queue.JOB_CANCELLED, "auto_move_disabled")
    if pair is None or {job.from_folder_id, job.to_folder_id} != {pair.unposted, pair.posted}:
        return await _settle(
            db, job, post, now, drive_queue.JOB_FAILED, "folders_changed", "move_failed"
        )
    if job.to_folder_id != pair.desired(post.status):
        return await _settle(db, job, post, now, drive_queue.JOB_CANCELLED, "superseded")

    file_id, source, target = post.drive_file_id, job.from_folder_id, job.to_folder_id

    # --- Drive is the source of truth for where the file is. No DB writes until it answers.
    try:
        remote = await client.get_file(file_id)
    except DriveAuthError:
        raise
    except DriveTransientError as error:
        return await _retry(db, job, error, now)
    except DriveNotFoundError:
        return await _settle(
            db, job, post, now, drive_queue.JOB_FAILED, "file_not_found", "move_failed"
        )
    except DriveError as error:
        return await _settle(
            db, job, post, now, drive_queue.JOB_FAILED, _error_code(error), "move_failed"
        )

    if remote.trashed:
        return await _settle(db, job, post, now, drive_queue.JOB_FAILED, "file_trashed", "missing")

    parents = set(remote.parents)
    try:
        if target in parents:
            # Already there (a retry after a lost response, or the user moved it): nothing to do.
            return await _complete(db, job, post, target, target, now, config)
        remove_from = source
        if parents != {source}:
            # Not directly in the source folder. The only other place a file of ours can be is a dated
            # sub-folder of the POSTED folder, so look one level up, and only there: a sub-folder of the
            # unposted folder (or of anything else) is somewhere that is not ours to touch.
            folder = await _only_parent_folder(client, parents)
            if folder is not None and target == pair.posted and target in folder.parents:
                # Already filed in its dated folder (a retry after a lost response): nothing to do.
                return await _complete(db, job, post, folder.id, target, now, config)
            if folder is not None and source == pair.posted and source in folder.parents:
                remove_from = folder.id  # coming back out of its dated folder
            else:
                return await _settle(
                    db, job, post, now, drive_queue.JOB_FAILED, "unexpected_parents", "detached"
                )
        destination = target
        if target == pair.posted:
            name = drive_folders.posted_folder_name(service.utc(post.posted_at) or now, config.timezone)
            destination = (await client.find_or_create_folder(name, target)).id
        moved = await client.move_file(file_id, add_parent=destination, remove_parent=remove_from)
    except DriveAuthError:
        raise
    except DriveTransientError as error:
        return await _retry(db, job, error, now)
    except DriveNotFoundError:
        return await _settle(
            db, job, post, now, drive_queue.JOB_FAILED, "move_target_not_found", "move_failed"
        )
    except DriveError as error:
        return await _settle(
            db, job, post, now, drive_queue.JOB_FAILED, _error_code(error), "move_failed"
        )

    if moved.parents and destination not in moved.parents:
        return await _settle(
            db, job, post, now, drive_queue.JOB_FAILED, "move_not_applied", "move_failed"
        )
    return await _complete(db, job, post, destination, target, now, config)


async def _only_parent_folder(client: DriveClient, parents: set[str]) -> DriveFile | None:
    """The folder a file sits in when it has exactly one parent and that folder still exists."""
    if len(parents) != 1:
        return None
    try:
        folder = await client.get_folder(next(iter(parents)))
    except (DriveNotFoundError, DriveNotAFolderError):
        return None
    return None if folder.trashed else folder


async def _complete(
    db: AsyncSession,
    job: DriveMoveJob,
    post: ContentPost,
    parent_id: str,
    root_id: str,
    now: datetime,
    config: drive_queue.MoveConfig,
) -> str:
    _finish(job, drive_queue.JOB_DONE, None, now)
    # Recording the new parent is what turns the echo of this move in the changes feed into
    # a no-op.
    post.drive_parent_id = parent_id
    post.drive_root_id = root_id
    post.sync_state = "ok"
    post.updated_at = now
    await db.commit()
    # The status may have flipped again while the request was in flight; if so, queue the
    # way back now instead of waiting for a user action.
    try:
        await db.refresh(post)
    except InvalidRequestError:  # the post was deleted meanwhile
        return "done"
    await drive_queue.queue_move_for_status(db, post, config=config)
    await db.commit()
    return "done"


async def _retry(
    db: AsyncSession, job: DriveMoveJob, error: DriveTransientError, now: datetime
) -> str:
    attempts = job.attempts + 1
    job.attempts = attempts
    job.updated_at = now
    if attempts >= MAX_ATTEMPTS:
        post = await db.get(ContentPost, job.post_id)
        _finish(job, drive_queue.JOB_FAILED, "drive_unavailable", now)
        if post is not None:
            post.sync_state = "move_failed"
            post.updated_at = now
        await db.commit()
        return "failed"
    delay = max(backoff_seconds(attempts), min(error.retry_after or 0.0, RETRY_AFTER_CAP_SECONDS))
    job.last_error = "drive_unavailable"
    job.next_attempt_at = now + timedelta(seconds=delay)
    await db.commit()
    return "retry"


def _error_code(error: DriveError) -> str:
    return f"drive_error_{error.status_code}" if error.status_code else "drive_error"

