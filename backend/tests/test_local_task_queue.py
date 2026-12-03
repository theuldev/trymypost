from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from trymypost_ai.infrastructure.db.session import Base
from trymypost_ai.infrastructure.db.models.post import GenerationTask, PostStatus
from trymypost_ai.application.tasks.local_task_queue import (
    claim_next_task,
    enqueue_task,
    recover_interrupted_tasks,
)
from trymypost_ai.application.services import pipeline_service
from trymypost_ai.infrastructure.db.session import _migrate_generation_tasks


@pytest.fixture
async def task_session_factory(tmp_path):
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{(tmp_path / 'tasks.db').as_posix()}"
    )
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        yield factory
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_enqueue_persists_task_type_and_payload(task_session_factory):
    payload = {"topic": "SQLite task queue", "quantity": 2}

    async with task_session_factory() as db:
        task_id = await enqueue_task(db, "post", payload)
        task = await db.get(GenerationTask, task_id)

    assert task is not None
    assert task.status == PostStatus.PENDING
    assert task.task_type == "post"
    assert task.input_data == payload


@pytest.mark.asyncio
async def test_claim_next_task_claims_oldest_pending_task(task_session_factory):
    async with task_session_factory() as db:
        first_id = await enqueue_task(db, "post", {"topic": "first"})
        second_id = await enqueue_task(db, "email", {"topic": "second"})
        await db.execute(
            update(GenerationTask)
            .where(GenerationTask.id == first_id)
            .values(created_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
        )
        await db.execute(
            update(GenerationTask)
            .where(GenerationTask.id == second_id)
            .values(created_at=datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=1))
        )
        await db.commit()

        claimed = await claim_next_task(db)
        next_claimed = await claim_next_task(db)

    assert claimed is not None and claimed.id == first_id
    assert claimed.status == PostStatus.PROCESSING
    assert claimed.input_data == {"topic": "first"}
    assert next_claimed is not None and next_claimed.id == second_id


@pytest.mark.asyncio
async def test_recover_interrupted_tasks_marks_only_processing_tasks_failed(
    task_session_factory,
):
    async with task_session_factory() as db:
        pending_id = await enqueue_task(db, "post", {"topic": "queued"})
        running_id = await enqueue_task(db, "email", {"job_description": "job"})
        await db.execute(
            update(GenerationTask)
            .where(GenerationTask.id == running_id)
            .values(status=PostStatus.PROCESSING)
        )
        await db.commit()

        recovered = await recover_interrupted_tasks(db)
        pending = await db.get(GenerationTask, pending_id)
        interrupted = await db.get(GenerationTask, running_id)

    assert recovered == 1
    assert pending is not None and pending.status == PostStatus.PENDING
    assert interrupted is not None and interrupted.status == PostStatus.FAILED
    assert "interrupted" in (interrupted.error or "").lower()


@pytest.mark.asyncio
async def test_recover_interrupted_tasks_fails_legacy_pending_tasks_without_payload(
    task_session_factory,
):
    async with task_session_factory() as db:
        legacy = GenerationTask(
            id="legacy-pending", task_type="legacy", input_data=None,
            status=PostStatus.PENDING, current_step="Queued", progress=0,
        )
        db.add(legacy)
        await db.commit()
        await db.execute(
            text("UPDATE generation_tasks SET input_data = NULL WHERE id = :id"),
            {"id": "legacy-pending"},
        )
        await db.commit()

        recovered = await recover_interrupted_tasks(db)
        legacy_after = await db.get(GenerationTask, "legacy-pending")
        await db.refresh(legacy_after)

    assert recovered == 1
    assert legacy_after is not None and legacy_after.status == PostStatus.FAILED
    assert "payload" in (legacy_after.error or "").lower()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("start", "task_type", "payload"),
    [
        (pipeline_service.start_generation_task, "post", {"topic": "post"}),
        (pipeline_service.start_email_generation_task, "email", {"job": "email"}),
        (pipeline_service.start_job_analysis_task, "job_analysis", {"job": "analysis"}),
        (pipeline_service.start_job_application_task, "job_application", {"job": "application"}),
    ],
)
async def test_pipeline_start_functions_enqueue_without_rabbitmq(
    task_session_factory, start, task_type, payload
):
    async with task_session_factory() as db:
        task_id = await start(db, payload)
        task = await db.get(GenerationTask, task_id)

    assert task is not None
    assert task.task_type == task_type
    assert task.input_data == payload
    assert task.status == PostStatus.PENDING


@pytest.mark.asyncio
async def test_generation_task_migration_adds_queue_columns_to_existing_sqlite(tmp_path):
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{(tmp_path / 'legacy.db').as_posix()}"
    )
    async with engine.begin() as connection:
        await connection.exec_driver_sql(
            "CREATE TABLE generation_tasks ("
            "id VARCHAR(36) PRIMARY KEY, status VARCHAR(20), current_step VARCHAR(100), "
            "progress INTEGER, result JSON, error TEXT, created_at DATETIME, updated_at DATETIME)"
        )
        await _migrate_generation_tasks(connection)
        columns = await connection.exec_driver_sql("PRAGMA table_info(generation_tasks)")
        names = {row[1] for row in columns.fetchall()}
    await engine.dispose()

    assert {"task_type", "input_data"} <= names
