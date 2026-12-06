from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import inspect, update

from trymypost_ai.application.services.email_pipeline_service import (
    run_email_generation_pipeline,
)
from trymypost_ai.application.services.job_analysis_pipeline_service import (
    run_job_analysis_pipeline,
)
from trymypost_ai.application.services.job_application_pipeline_service import (
    run_job_application_pipeline,
)
from trymypost_ai.application.posts.worker import run_generation_pipeline
from trymypost_ai.application.tasks.local_task_queue import TaskLimitExceeded
from trymypost_ai.application.organizer.captions import get_caption_runtime, shutdown_caption_runtime
from trymypost_ai.application.organizer.drive_engine import get_drive_runtime, shutdown_drive_runtime
from trymypost_ai.application.organizer.youtube_hub import get_youtube_hub, shutdown_youtube_hub
from trymypost_ai.application.tasks.local_task_runner import LocalTaskRunner
from trymypost_ai.infrastructure.config import get_settings
from trymypost_ai.infrastructure.db.session import (
    AsyncSessionLocal,
    engine,
    init_db,
)
from trymypost_ai.infrastructure.db.models.email_generation import EmailGeneration
from trymypost_ai.transport.http.auth_dependencies import require_user
from trymypost_ai.transport.http.auth_routes import account_router, public_router
from trymypost_ai.transport.http.drive_routes import public_router as drive_callback_router
from trymypost_ai.transport.http.drive_routes import router as drive_router
from trymypost_ai.transport.http.gmail_oauth_routes import public_router as gmail_callback_router
from trymypost_ai.transport.http.youtube_routes import public_router as youtube_callback_router
from trymypost_ai.transport.http.youtube_routes import router as youtube_router
from trymypost_ai.transport.http.organizer_routes import router as organizer_router
from trymypost_ai.transport.http.routes import router as api_router
from trymypost_ai.transport.http.business_routes import router as business_router
from trymypost_ai.transport.http.resume_analysis_routes import router as resume_analysis_router
from trymypost_ai.application.business.service import run_video_task, cleanup_remote_files, recover_business_files
from trymypost_ai.integrations.gmail_oauth import gmail_oauth_manager

settings = get_settings()


def _task_handlers():
    return {
        "post": run_generation_pipeline,
        "email": run_email_generation_pipeline,
        "job_analysis": run_job_analysis_pipeline,
        "job_application": run_job_application_pipeline,
        "video_analysis": run_video_task,
        "video_copy": run_video_task,
        "video_thumbnail": run_video_task,
    }


@asynccontextmanager
async def lifespan(app: FastAPI):
    task_runner = None
    runner_started = False
    try:
        await init_db()
        has_send_status = False
        if hasattr(engine, "connect"):
            await recover_business_files()
            async with engine.connect() as connection:
                has_send_status = await connection.run_sync(
                    lambda sync_connection: (
                        "email_generations" in inspect(sync_connection).get_table_names()
                        and "send_status" in {
                            column["name"]
                            for column in inspect(sync_connection).get_columns("email_generations")
                        }
                    )
                )
        if has_send_status:
            async with AsyncSessionLocal() as db:
                await db.execute(
                    update(EmailGeneration)
                    .where(EmailGeneration.send_status == "sending")
                    .values(send_status="unknown", send_error_code="gmail_result_ambiguous")
                )
                await db.commit()
        task_runner = LocalTaskRunner(AsyncSessionLocal, _task_handlers())
        await task_runner.start()
        app.state.business_cleanup = asyncio.create_task(cleanup_remote_files())
        runner_started = True
        app.state.task_runner = task_runner
        await get_drive_runtime().start_loops()  # one Drive loop per account that is connected
        await get_caption_runtime().start_loops()  # and its caption worker
        await get_youtube_hub().start_loops()  # and its YouTube upload worker
        yield
    finally:
        cleanup = getattr(app.state, "business_cleanup", None)
        if cleanup is not None:
            cleanup.cancel()
            try:
                await cleanup
            except asyncio.CancelledError:
                pass
        try:
            if task_runner is not None and runner_started:
                await task_runner.stop()
        finally:
            try:
                await gmail_oauth_manager.close()
            finally:
                try:
                    await shutdown_youtube_hub()  # the workers read videos from the Drive engines
                finally:
                    try:
                        await shutdown_caption_runtime()
                    finally:
                        try:
                            await shutdown_drive_runtime()
                        finally:
                            await engine.dispose()


app = FastAPI(
    title=settings.app_name,
    debug=settings.debug,
    lifespan=lifespan,
    docs_url="/docs" if settings.debug else None,
    redoc_url="/redoc" if settings.debug else None,
    openapi_url="/openapi.json" if settings.debug else None,
)

@app.exception_handler(TaskLimitExceeded)
async def task_limit_exceeded(_request: Request, _error: TaskLimitExceeded):
    return JSONResponse(status_code=429, content={"detail": "too_many_active_tasks"}, headers={"Retry-After": "30"})


app.add_middleware(
    CORSMiddleware,
    # The browser extension calls the API from its service worker with host
    # permissions, which does not go through CORS, so it is deliberately not listed.
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(public_router, prefix=settings.api_prefix)
app.include_router(account_router, prefix=settings.api_prefix)
app.include_router(gmail_callback_router, prefix=settings.api_prefix)
app.include_router(drive_callback_router, prefix=settings.api_prefix)
app.include_router(youtube_callback_router, prefix=settings.api_prefix)
_protected = [Depends(require_user)]
app.include_router(api_router, prefix=settings.api_prefix, dependencies=_protected)
app.include_router(business_router, prefix=settings.api_prefix, dependencies=_protected)
app.include_router(resume_analysis_router, prefix=settings.api_prefix, dependencies=_protected)
app.include_router(organizer_router, prefix=settings.api_prefix, dependencies=_protected)
app.include_router(drive_router, prefix=settings.api_prefix, dependencies=_protected)
app.include_router(youtube_router, prefix=settings.api_prefix, dependencies=_protected)

from trymypost_ai.integrations.image.image_service import get_media_dir

_media_dir = Path(get_media_dir())
_media_dir.mkdir(parents=True, exist_ok=True)


class PublicMediaFiles(StaticFiles):
    """Serves generated images. Anything that holds personal documents is refused,
    even if an older version left such files inside the media directory."""

    PRIVATE_PREFIXES = ("candidate-resumes", "private")

    async def get_response(self, path: str, scope):
        first = path.replace("\\", "/").lstrip("/").split("/", 1)[0].lower()
        if first in self.PRIVATE_PREFIXES:
            raise HTTPException(status_code=404)
        return await super().get_response(path, scope)


app.mount("/media", PublicMediaFiles(directory=str(_media_dir)), name="media")


@app.get("/")
async def root():
    return {"message": "TryMyPost API", "version": "1.0.0"}
