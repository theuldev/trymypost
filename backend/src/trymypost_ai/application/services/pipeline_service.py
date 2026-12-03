"""Create persistent local tasks for the single-user desktop runtime."""

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from trymypost_ai.application.tasks.local_task_queue import enqueue_task


async def start_generation_task(db: AsyncSession, input_data: dict[str, Any]) -> str:
    return await enqueue_task(db, "post", input_data)


async def start_email_generation_task(db: AsyncSession, input_data: dict[str, Any]) -> str:
    return await enqueue_task(db, "email", input_data)


async def start_job_analysis_task(db: AsyncSession, input_data: dict[str, Any]) -> str:
    return await enqueue_task(db, "job_analysis", input_data)


async def start_job_application_task(db: AsyncSession, input_data: dict[str, Any]) -> str:
    return await enqueue_task(db, "job_application", input_data)
