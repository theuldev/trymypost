"""Queueing of Drive move jobs when a post enters or leaves ``posted``.

This module only decides *whether a move is needed* and records it; the worker that talks
to Drive is ``drive_moves``. The decision runs inside the same database transaction as the
status change (the status is written locally first, the job rides along), so a crash can
never leave a posted post without its job.

Rules (docs/features/post-organizer-roadmap.md, "Movimentação"):

* only Drive-linked posts whose file is not ``missing``/``detached``;
* the file must currently sit in one of the two mapped folders of the post's own format;
  anything else is never touched;
* nothing is queued while ``auto_move_on_posted`` is off (the post still changes locally);
* a pending job that points the wrong way (the status flipped again before it ran) is
  cancelled instead of executed.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Mapping

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from trymypost_ai.infrastructure.db.tenancy import singleton_id
from trymypost_ai.application.organizer import rules
from trymypost_ai.application.organizer.drive_folders import FolderPair, pair_for
from trymypost_ai.infrastructure.db.models.organizer import (
    ContentPost,
    DriveMoveJob,
    OrganizerSettings,
    PostingSlot,
)

JOB_PENDING = "pending"
JOB_DONE = "done"
JOB_FAILED = "failed"
JOB_CANCELLED = "cancelled"

# A post in one of these states has no usable file location to move from.
UNMOVABLE_STATES = ("missing", "detached")


@dataclass(frozen=True)
class MoveConfig:
    auto_move: bool = True
    pairs: Mapping[str, FolderPair] = field(default_factory=dict)
    # Time zone of the date and time folders a posted video is filed into: the account's first active
    # posting slot, if any.
    timezone: str | None = None


async def load_move_config(db: AsyncSession) -> MoveConfig:
    row = await db.get(OrganizerSettings, singleton_id())
    if row is None:
        return MoveConfig()
    pairs = {
        post_format: pair
        for post_format in rules.FORMATS
        if (pair := pair_for(row.folders, post_format)) is not None
    }
    zone = await db.scalar(
        select(PostingSlot.timezone)
        .where(PostingSlot.active.is_(True))
        .order_by(PostingSlot.created_at, PostingSlot.id)
        .limit(1)
    )
    return MoveConfig(bool(row.auto_move_on_posted), pairs, zone)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def cancel_job(job: DriveMoveJob, reason: str, now: datetime | None = None) -> None:
    job.state = JOB_CANCELLED
    job.last_error = reason
    job.next_attempt_at = None
    job.updated_at = now or _now()


async def pending_jobs(db: AsyncSession) -> list[DriveMoveJob]:
    rows = await db.scalars(
        select(DriveMoveJob)
        .where(DriveMoveJob.state == JOB_PENDING)
        .order_by(DriveMoveJob.created_at, DriveMoveJob.id)
    )
    return list(rows.all())


async def pending_job(db: AsyncSession, post_id: str) -> DriveMoveJob | None:
    rows = await db.scalars(
        select(DriveMoveJob)
        .where(DriveMoveJob.post_id == post_id, DriveMoveJob.state == JOB_PENDING)
        .order_by(DriveMoveJob.created_at.desc(), DriveMoveJob.id)
    )
    return rows.first()


async def queue_move_for_status(
    db: AsyncSession, post: ContentPost, *, config: MoveConfig | None = None
) -> DriveMoveJob | None:
    """Make the queue match where the post's file *should* be, given its current status.

    Posted belongs in the "posted" folder, everything else in "unposted". Returns the job
    that was queued, if any. The caller commits.
    """
    if not post.drive_file_id or post.sync_state in UNMOVABLE_STATES:
        return None
    config = config or await load_move_config(db)
    pair = config.pairs.get(post.format)
    if pair is None:
        return None
    desired = pair.desired(post.status)

    pending = await pending_job(db, post.id)
    if pending is not None:
        if pending.to_folder_id == desired:
            return None  # already on its way
        cancel_job(pending, "superseded")
        if post.sync_state == "moving":
            post.sync_state = "ok"

    # A posted file sits in the folders it was filed into: what matters is the mapped folder it belongs to.
    current = post.drive_root_id or post.drive_parent_id
    if current == desired:
        if post.sync_state in ("moving", "move_failed"):
            post.sync_state = "ok"
        return None
    if pair.kind_of(current) is None:
        return None  # not where we expect it: never move from an unknown place
    if not config.auto_move:
        return None

    now = _now()
    job = DriveMoveJob(
        id=str(uuid.uuid4()),
        post_id=post.id,
        from_folder_id=current,
        to_folder_id=desired,
        state=JOB_PENDING,
        attempts=0,
        created_at=now,
        updated_at=now,
    )
    db.add(job)
    post.sync_state = "moving"
    return job


async def on_status_change(db: AsyncSession, post: ContentPost, previous_status: str) -> None:
    """Hook for every mutation that may move a post into or out of ``posted``."""
    if post.status != previous_status:
        await queue_move_for_status(db, post)

