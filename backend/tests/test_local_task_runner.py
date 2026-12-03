import asyncio

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from trymypost_ai.infrastructure.db.session import Base
from trymypost_ai.infrastructure.db.models.post import GenerationTask, PostStatus
from trymypost_ai.application.tasks.local_task_queue import enqueue_task
from trymypost_ai.application.tasks.local_task_runner import LocalTaskRunner


async def make_factory(path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{path.as_posix()}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    return engine, async_sessionmaker(engine, expire_on_commit=False)


async def read_tasks(factory):
    async with factory() as db:
        return list((await db.scalars(select(GenerationTask))).all())


async def test_runner_dispatches_persisted_payload_to_matching_pipeline(tmp_path):
    engine, factory = await make_factory(tmp_path / "runner.db")
    try:
        async with factory() as db:
            task_id = await enqueue_task(db, "email", {"job_description": "role"})

        received = []

        async def email_pipeline(received_id, payload):
            received.append((received_id, payload))

        runner = LocalTaskRunner(factory, {"email": email_pipeline})
        assert await runner.run_once() is True

        task = (await read_tasks(factory))[0]
        assert received == [(task_id, {"job_description": "role"})]
        assert task.status == PostStatus.PROCESSING
    finally:
        await engine.dispose()


async def test_runner_marks_dispatch_errors_failed_without_losing_payload(tmp_path):
    engine, factory = await make_factory(tmp_path / "runner-error.db")
    try:
        async with factory() as db:
            task_id = await enqueue_task(db, "post", {"topic": "retry me"})

        async def broken_pipeline(_task_id, _payload):
            raise RuntimeError("provider unavailable")

        runner = LocalTaskRunner(factory, {"post": broken_pipeline})
        assert await runner.run_once() is True

        async with factory() as db:
            task = await db.get(GenerationTask, task_id)
        assert task is not None
        assert task.status == PostStatus.FAILED
        assert task.error == "provider unavailable"
        assert task.input_data == {"topic": "retry me"}
    finally:
        await engine.dispose()


async def test_runner_ignores_unknown_task_type_as_failed(tmp_path):
    engine, factory = await make_factory(tmp_path / "runner-unknown.db")
    try:
        async with factory() as db:
            task_id = await enqueue_task(db, "unknown", {"x": 1})

        runner = LocalTaskRunner(factory, {})
        assert await runner.run_once() is True

        async with factory() as db:
            task = await db.get(GenerationTask, task_id)
        assert task is not None
        assert task.status == PostStatus.FAILED
        assert "unknown task type" in (task.error or "").lower()
    finally:
        await engine.dispose()


async def test_stop_cancels_a_stalled_handler_and_recovers_the_interrupted_task(tmp_path):
    engine, factory = await make_factory(tmp_path / "runner-shutdown.db")
    try:
        async with factory() as db:
            task_id = await enqueue_task(db, "post", {"topic": "slow provider"})

        handler_started = asyncio.Event()

        async def stalled_pipeline(_task_id, _payload):
            handler_started.set()
            await asyncio.Event().wait()

        runner = LocalTaskRunner(
            factory,
            {"post": stalled_pipeline},
            poll_interval=0.01,
            shutdown_timeout=0.01,
        )
        await runner.start()
        await asyncio.wait_for(handler_started.wait(), timeout=1)
        await asyncio.wait_for(runner.stop(), timeout=1)

        async with factory() as db:
            interrupted = await db.get(GenerationTask, task_id)
        assert interrupted is not None
        assert interrupted.status == PostStatus.PROCESSING

        recovery_runner = LocalTaskRunner(factory, {})
        await recovery_runner.start()
        await recovery_runner.stop()

        async with factory() as db:
            recovered = await db.get(GenerationTask, task_id)
        assert recovered is not None
        assert recovered.status == PostStatus.FAILED
        assert recovered.current_step == "Interrupted when TryMyPost closed"
    finally:
        await engine.dispose()
