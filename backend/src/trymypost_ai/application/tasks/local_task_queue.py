"""Database-persisted task queue, drained by the in-process task runner."""

import uuid

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from trymypost_ai.infrastructure.config import get_settings
from trymypost_ai.infrastructure.db.models.post import GenerationTask, PostStatus
from trymypost_ai.infrastructure.db.tenancy import get_current_user_id


class TaskLimitExceeded(Exception):
    """The account already has the maximum number of unfinished tasks."""


async def enqueue_task(
    db: AsyncSession,
    task_type: str,
    input_data: dict,
) -> str:
    user_id = get_current_user_id()
    limit = get_settings().max_active_tasks_per_user
    if user_id is not None and limit > 0:
        active = await db.scalar(
            select(func.count())
            .select_from(GenerationTask)
            .where(
                GenerationTask.user_id == user_id,
                GenerationTask.status.in_([PostStatus.PENDING, PostStatus.PROCESSING]),
            )
        )
        if (active or 0) >= limit:
            raise TaskLimitExceeded(limit)
    task_id = str(uuid.uuid4())
    db.add(
        GenerationTask(
            id=task_id,
            task_type=task_type,
            input_data=input_data,
            status=PostStatus.PENDING,
            current_step="Queued",
            progress=0,
        )
    )
    await db.commit()
    return task_id


async def claim_next_task(db: AsyncSession) -> GenerationTask | None:
    """Atomically claim the oldest pending task with a persisted payload."""
    candidate = await db.scalar(
        select(GenerationTask)
        .where(
            GenerationTask.status == PostStatus.PENDING,
            GenerationTask.input_data.is_not(None),
        )
        .order_by(GenerationTask.created_at, GenerationTask.id)
        .limit(1)
    )
    if candidate is None:
        return None

    result = await db.execute(
        update(GenerationTask)
        .where(
            GenerationTask.id == candidate.id,
            GenerationTask.status == PostStatus.PENDING,
        )
        .values(status=PostStatus.PROCESSING, current_step="Starting", progress=1)
    )
    if result.rowcount != 1:
        await db.rollback()
        return None

    await db.commit()
    await db.refresh(candidate)
    return candidate


async def recover_interrupted_tasks(db: AsyncSession) -> int:
    """Fail interrupted work and legacy tasks that have no durable payload."""
    result = await db.execute(
        update(GenerationTask)
        .where(
            or_(
                GenerationTask.status == PostStatus.PROCESSING,
                and_(
                    GenerationTask.status == PostStatus.PENDING,
                    GenerationTask.input_data.is_(None),
                ),
            )
        )
        .values(
            status=PostStatus.FAILED,
            current_step="Interrupted when TryMyPost closed",
            error=(
                "Task was interrupted or has no saved input payload. "
                "Review its status before starting a new generation."
            ),
        )
    )
    await db.commit()
    return result.rowcount or 0
