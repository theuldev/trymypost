"""Single-process worker that drains the SQLite-persisted task queue."""

import asyncio
import logging
from collections.abc import Awaitable, Callable

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from trymypost_ai.infrastructure.db.models.post import GenerationTask, PostStatus
from trymypost_ai.infrastructure.db.tenancy import use_user
from trymypost_ai.application.tasks.local_task_queue import claim_next_task, recover_interrupted_tasks

logger = logging.getLogger(__name__)
TaskHandler = Callable[[str, dict], Awaitable[None]]


class LocalTaskRunner:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        handlers: dict[str, TaskHandler],
        poll_interval: float = 0.5,
        shutdown_timeout: float = 10.0,
    ) -> None:
        self._session_factory = session_factory
        self._handlers = handlers
        self._poll_interval = poll_interval
        self._shutdown_timeout = shutdown_timeout
        self._stop = asyncio.Event()
        self._runner_task: asyncio.Task | None = None

    async def start(self) -> None:
        async with self._session_factory() as db:
            recovered = await recover_interrupted_tasks(db)
        if recovered:
            logger.warning("Marked %d interrupted task(s) as failed", recovered)
        self._stop.clear()
        self._runner_task = asyncio.create_task(self._run_forever())

    async def stop(self) -> None:
        self._stop.set()
        runner_task = self._runner_task
        if runner_task is None:
            return

        try:
            await asyncio.wait_for(
                asyncio.shield(runner_task),
                timeout=self._shutdown_timeout,
            )
        except asyncio.TimeoutError:
            logger.warning(
                "Task runner did not stop within %.1f seconds; cancelling active work",
                self._shutdown_timeout,
            )
            runner_task.cancel()
            try:
                await runner_task
            except asyncio.CancelledError:
                logger.info(
                    "Active task was interrupted during shutdown and will be recovered on next start"
                )
        finally:
            self._runner_task = None

    async def run_once(self) -> bool:
        async with self._session_factory() as db:
            task = await claim_next_task(db)
        if task is None:
            return False

        handler = self._handlers.get(task.task_type)
        if handler is None:
            await self._mark_failed(task.id, f"Unknown task type: {task.task_type}")
            return True

        try:
            # Run as the task's owner so every query the handler makes is scoped
            # to that account and new rows are stamped with it.
            with use_user(task.user_id):
                await handler(task.id, task.input_data or {})
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("Unhandled error in task %s", task.id)
            await self._mark_failed(task.id, str(exc))
        return True

    async def _run_forever(self) -> None:
        while not self._stop.is_set():
            if await self.run_once():
                continue
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=self._poll_interval)
            except asyncio.TimeoutError:
                pass

    async def _mark_failed(self, task_id: str, error: str) -> None:
        async with self._session_factory() as db:
            task = await db.get(GenerationTask, task_id)
            if task is None or task.status == PostStatus.CANCELLED:
                return
            task.status = PostStatus.FAILED
            task.current_step = "Task failed"
            task.error = error
            await db.commit()
