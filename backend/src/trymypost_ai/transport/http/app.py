from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy import inspect, update
from starlette.middleware.trustedhost import TrustedHostMiddleware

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
from trymypost_ai.application.tasks.local_task_runner import LocalTaskRunner
from trymypost_ai.infrastructure.config import get_settings
from trymypost_ai.infrastructure.db.session import (
    AsyncSessionLocal,
    engine,
    init_db,
)
from trymypost_ai.infrastructure.db.models.email_generation import EmailGeneration
from trymypost_ai.transport.http.desktop_security import DesktopSessionMiddleware
from trymypost_ai.transport.http.routes import router as api_router
from trymypost_ai.transport.http.business_routes import router as business_router
from trymypost_ai.transport.http.resume_analysis_routes import router as resume_analysis_router
from trymypost_ai.application.business.service import run_video_task, cleanup_remote_files, recover_business_files
from trymypost_ai.integrations.gmail_oauth import gmail_oauth_manager

settings = get_settings()
desktop_mode = os.environ.get("TRYMYPOST_SIDECAR_MODE") == "1"
desktop_origins = ["http://tauri.localhost"]
if os.environ.get("TRYMYPOST_DESKTOP_DEV") == "1":
    desktop_origins.append("http://127.0.0.1:1420")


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
                await engine.dispose()


app = FastAPI(
    title=settings.app_name,
    debug=settings.debug,
    lifespan=lifespan,
    docs_url=None if desktop_mode else "/docs",
    redoc_url=None if desktop_mode else "/redoc",
    openapi_url=None if desktop_mode else "/openapi.json",
)

if desktop_mode:
    def desktop_token_provider(scope):
        app_instance = scope.get("app")
        return getattr(getattr(app_instance, "state", None), "desktop_session_token", None)

    app.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=["127.0.0.1"],
    )
    app.add_middleware(
        DesktopSessionMiddleware,
        token_provider=desktop_token_provider,
        allowed_origins=desktop_origins,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=desktop_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Accept", "Authorization", "Content-Type", "X-TryMyPost-Session"],
    )
else:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_origin_regex=r"chrome-extension://.*",
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

app.include_router(api_router, prefix=settings.api_prefix)
app.include_router(business_router, prefix=settings.api_prefix)
app.include_router(resume_analysis_router, prefix=settings.api_prefix)

from trymypost_ai.integrations.image.image_service import get_media_dir

_media_dir = Path(get_media_dir())
_media_dir.mkdir(parents=True, exist_ok=True)
app.mount("/media", StaticFiles(directory=str(_media_dir)), name="media")


@app.get("/")
async def root():
    return {"message": "TryMyPost API", "version": "1.0.0"}
