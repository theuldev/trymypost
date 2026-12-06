"""HTTP routes for the post organizer, mounted under `/api/v1/organizer`.

Posts, channels, posting slots, scheduling, settings and the Drive sync controls. Every route runs as the
signed-in account (see `auth_dependencies.require_user`), so the service layer only ever sees that account's rows,
and the Drive engine, caption worker and YouTube login it talks to are that account's own.
"""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from contextlib import contextmanager
from datetime import datetime
from typing import Iterator

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from trymypost_ai.application.organizer import captions, covers, drive_moves, service, youtube_engine
from trymypost_ai.application.organizer.captions import CaptionEngine, get_caption_engine
from trymypost_ai.application.organizer.covers import CoverStore, get_cover_store
from trymypost_ai.application.organizer.drive_engine import DriveSyncEngine, get_drive_engine
from trymypost_ai.application.organizer.service import AssignmentInput
from trymypost_ai.application.organizer.youtube_engine import YoutubeEngine, get_youtube_engine
from trymypost_ai.application.organizer.youtube_runtime import YoutubeRuntime, get_youtube_runtime
from trymypost_ai.infrastructure.db.session import get_db
from trymypost_ai.infrastructure.db.tenancy import require_current_user_id
from trymypost_ai.transport.http.schemas.drive import DriveSyncStatusOut
from trymypost_ai.transport.http.schemas.organizer import (
    ApplyBody,
    ChannelBody,
    ChannelPlatform,
    ChannelStatusChange,
    OccurrenceOut,
    OrganizerSettingsBody,
    PostCreate,
    PostFormat,
    PostListOut,
    PostOut,
    PostStatus,
    PostUpdate,
    PreviewBody,
    PreviewOut,
    SlotBody,
    SlotOut,
    StatusChange,
    YoutubePublishBody,
)

router = APIRouter(prefix="/organizer", tags=["organizer"])

_STATUS_BY_ERROR = (
    (service.NotFound, 404),
    (service.Conflict, 409),
    (service.Invalid, 422),
)


async def ai_provider(
    db: AsyncSession = Depends(get_db), worker: CaptionEngine = Depends(get_caption_engine)
) -> str | None:
    """The AI provider captions would use (upper case), ``None`` when AI is not usable: the post views carry
    it as ``ai.provider`` so the UI can say where a video would be sent. A cheap local check, never fails."""
    return await captions.configured_provider(db, worker.load_settings)


PostDecorator = Callable[[dict], Awaitable[dict]]
"""Adds one publishing platform's block to a post payload (or to every post of an ``{"items": [...]}`` page)."""


def youtube_view(db: AsyncSession, runtime: YoutubeRuntime) -> PostDecorator:
    """The ``youtube`` block: the login and the account's upload job."""

    async def decorate(payload: dict) -> dict:
        connection = await youtube_engine.connection_state_of(runtime, db)
        return await service.decorate_with_youtube(db, payload, connection)

    return decorate


class PostViews:
    """What every route that returns a post adds to it: the AI provider (``ai.provider``) and one block per
    publishing platform (``youtube``: the login and the account's upload job). All are cheap local lookups that
    never fail the request."""

    def __init__(self, db: AsyncSession, provider: str | None, decorators: Sequence[PostDecorator]) -> None:
        self._db = db
        self._provider = provider
        self._decorators = tuple(decorators)

    async def apply(self, payload: dict) -> dict:
        service.with_ai_provider(payload, self._provider)
        for decorate in self._decorators:
            payload = await decorate(payload)
        return payload


async def post_views(
    db: AsyncSession = Depends(get_db),
    provider: str | None = Depends(ai_provider),
    runtime: YoutubeRuntime = Depends(get_youtube_runtime),
) -> PostViews:
    return PostViews(db, provider, [youtube_view(db, runtime)])


def _queue_moves(post: dict, engine: DriveSyncEngine) -> dict:
    """Start the move worker when the change queued a Drive move. Never fails the request."""
    if post.get("sync_state") == "moving":
        try:
            engine.kick_moves()
        except Exception:  # the loop will pick the job up on its next pass
            pass
    return post


@contextmanager
def _http_errors() -> Iterator[None]:
    """Translate framework-free service errors into `{"detail": code}` responses."""
    try:
        yield
    except service.OrganizerError as error:
        for error_type, status_code in _STATUS_BY_ERROR:
            if isinstance(error, error_type):
                raise HTTPException(status_code, error.code) from None
        raise


# --------------------------------------------------------------------------- posts


@router.get("/posts", response_model=PostListOut)
async def list_posts(
    status: PostStatus | None = None,
    format: PostFormat | None = None,
    q: str | None = Query(default=None, max_length=200),
    scheduled_from: datetime | None = None,
    scheduled_to: datetime | None = None,
    unscheduled: bool = False,
    limit: int = Query(default=500, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db),
    views: PostViews = Depends(post_views),
):
    for bound in (scheduled_from, scheduled_to):
        if bound is not None and bound.tzinfo is None:
            raise HTTPException(422, "scheduled_from and scheduled_to must include an offset")
    with _http_errors():
        page = await service.list_posts(
            db,
            status=status,
            format=format,
            q=q,
            scheduled_from=scheduled_from,
            scheduled_to=scheduled_to,
            unscheduled=unscheduled,
            limit=limit,
            offset=offset,
        )
    return await views.apply(page)


@router.post("/posts", response_model=PostOut, status_code=201)
async def create_post(
    body: PostCreate, db: AsyncSession = Depends(get_db), views: PostViews = Depends(post_views)
):
    with _http_errors():
        post = await service.create_post(db, body.model_dump())
    return await views.apply(post)


@router.get("/posts/{post_id}", response_model=PostOut)
async def get_post(
    post_id: str, db: AsyncSession = Depends(get_db), views: PostViews = Depends(post_views)
):
    with _http_errors():
        post = await service.get_post(db, post_id)
    return await views.apply(post)


@router.patch("/posts/{post_id}", response_model=PostOut)
async def update_post(
    post_id: str,
    body: PostUpdate,
    db: AsyncSession = Depends(get_db),
    views: PostViews = Depends(post_views),
):
    fields = {name: getattr(body, name) for name in body.model_fields_set}
    with _http_errors():
        post = await service.update_post(db, post_id, fields)
    return await views.apply(post)


@router.delete("/posts/{post_id}", status_code=204, response_class=Response)
async def delete_post(
    post_id: str,
    db: AsyncSession = Depends(get_db),
    engine: DriveSyncEngine = Depends(get_drive_engine),
    store: CoverStore = Depends(get_cover_store),
):
    with _http_errors():
        await service.delete_post(db, post_id)
    await engine.forget_thumbnail(post_id)
    await asyncio.to_thread(store.remove, require_current_user_id(), post_id)
    return Response(status_code=204)


@router.patch("/posts/{post_id}/status", response_model=PostOut)
async def change_status(
    post_id: str,
    body: StatusChange,
    db: AsyncSession = Depends(get_db),
    engine: DriveSyncEngine = Depends(get_drive_engine),
    views: PostViews = Depends(post_views),
):
    with _http_errors():
        post = await service.set_status(db, post_id, body.status, scheduled_at=body.scheduled_at)
    return await views.apply(_queue_moves(post, engine))


@router.get("/posts/{post_id}/thumbnail")
async def get_thumbnail(
    post_id: str,
    db: AsyncSession = Depends(get_db),
    engine: DriveSyncEngine = Depends(get_drive_engine),
    store: CoverStore = Depends(get_cover_store),
):
    """Serve the post's picture: the cover the person uploaded, else the cached Drive thumbnail (fetched once
    more if the cache lost it)."""
    with _http_errors():
        post = await service.get_post(db, post_id)  # 404 unless the post is this account's
    content = None
    if post["has_cover"]:
        content = await asyncio.to_thread(store.read, require_current_user_id(), post_id)
    if content is None:
        content = await engine.read_thumbnail(post_id)
    if content is None and post["drive_file_id"]:
        content = await engine.refetch_thumbnail(post_id)
    if content is None:
        raise HTTPException(404, "no_thumbnail")
    return Response(
        content=content,
        media_type=covers.MEDIA_TYPE,
        headers={"Cache-Control": "private, max-age=300"},
    )


@router.put("/posts/{post_id}/cover", response_model=PostOut)
async def set_cover(
    post_id: str,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    store: CoverStore = Depends(get_cover_store),
    views: PostViews = Depends(post_views),
):
    """Give the post a cover picture (or replace it): any raster image up to 8 MB, stored as a JPEG of at most
    1280 px. 413 `cover_too_large`, 422 `cover_not_an_image`."""
    with _http_errors():
        await service.get_post(db, post_id)  # 404 unless the post is this account's, before anything is read
    content = await file.read(covers.MAX_UPLOAD_BYTES + 1)
    if len(content) > covers.MAX_UPLOAD_BYTES:
        raise HTTPException(413, "cover_too_large")
    try:
        jpeg = await asyncio.to_thread(covers.prepare_cover, content)
    except ValueError:
        raise HTTPException(422, "cover_not_an_image") from None
    await asyncio.to_thread(store.write, require_current_user_id(), post_id, jpeg)
    with _http_errors():
        post = await service.set_cover(db, post_id)
    return await views.apply(post)


@router.delete("/posts/{post_id}/cover", response_model=PostOut)
async def remove_cover(
    post_id: str,
    db: AsyncSession = Depends(get_db),
    store: CoverStore = Depends(get_cover_store),
    views: PostViews = Depends(post_views),
):
    """Take the cover off the post (the Drive thumbnail, if it has one, shows again). A repeat changes nothing."""
    with _http_errors():
        post = await service.clear_cover(db, post_id)
    await asyncio.to_thread(store.remove, require_current_user_id(), post_id)
    return await views.apply(post)


@router.post("/posts/{post_id}/drive/retry", response_model=PostOut)
async def retry_drive_move(
    post_id: str,
    db: AsyncSession = Depends(get_db),
    engine: DriveSyncEngine = Depends(get_drive_engine),
    views: PostViews = Depends(post_views),
):
    """Give a failed move another go (attempts reset, runs right away)."""
    with _http_errors():
        await drive_moves.retry_failed_move(db, post_id)
        post = await service.get_post(db, post_id)
    return await views.apply(_queue_moves(post, engine))


@router.post("/posts/{post_id}/captions/generate", response_model=PostOut, status_code=202)
async def generate_captions(
    post_id: str,
    response: Response,
    db: AsyncSession = Depends(get_db),
    worker: CaptionEngine = Depends(get_caption_engine),
    views: PostViews = Depends(post_views),
):
    """Queue AI captions for a short video (works with the automatic mode off).

    202 with the post as soon as it is queued; 200 with the current post when it was already
    queued or generating, so a double click is harmless. Only blank fields and fields the AI
    wrote earlier (and the person has not edited) are written; typed text is never touched.
    """
    with _http_errors():
        post, accepted = await captions.request_generation(db, post_id, load_settings=worker.load_settings)
    if accepted:
        worker.wake()
    else:
        response.status_code = 200
    return await views.apply(post)


# --------------------------------------------------------------------------- channels


@router.put("/posts/{post_id}/channels/{platform}", response_model=PostOut)
async def put_channel(
    post_id: str,
    platform: ChannelPlatform,
    body: ChannelBody,
    db: AsyncSession = Depends(get_db),
    engine: DriveSyncEngine = Depends(get_drive_engine),
    views: PostViews = Depends(post_views),
):
    fields = {name: getattr(body, name) for name in body.model_fields_set}
    with _http_errors():
        post = await service.upsert_channel(db, post_id, platform, fields)
    return await views.apply(_queue_moves(post, engine))


@router.delete("/posts/{post_id}/channels/{platform}", response_model=PostOut)
async def remove_channel(
    post_id: str,
    platform: ChannelPlatform,
    db: AsyncSession = Depends(get_db),
    engine: DriveSyncEngine = Depends(get_drive_engine),
    views: PostViews = Depends(post_views),
):
    with _http_errors():
        post = await service.delete_channel(db, post_id, platform)
    return await views.apply(_queue_moves(post, engine))


@router.patch("/posts/{post_id}/channels/{platform}/status", response_model=PostOut)
async def change_channel_status(
    post_id: str,
    platform: ChannelPlatform,
    body: ChannelStatusChange,
    db: AsyncSession = Depends(get_db),
    engine: DriveSyncEngine = Depends(get_drive_engine),
    views: PostViews = Depends(post_views),
):
    fields = {name: getattr(body, name) for name in body.model_fields_set if name != "status"}
    with _http_errors():
        post = await service.set_channel_status(db, post_id, platform, body.status, fields)
    return await views.apply(_queue_moves(post, engine))


# --------------------------------------------------------------------------- YouTube


@router.post("/posts/{post_id}/channels/{platform}/youtube/publish", response_model=PostOut, status_code=202)
async def publish_to_youtube(
    post_id: str,
    platform: ChannelPlatform,
    body: YoutubePublishBody,
    response: Response,
    db: AsyncSession = Depends(get_db),
    runtime: YoutubeRuntime = Depends(get_youtube_runtime),
    worker: YoutubeEngine = Depends(get_youtube_engine),
    views: PostViews = Depends(post_views),
):
    """Queue the video of a post's YouTube channel for upload ("Publicar no YouTube").

    202 with the post as soon as it is queued; 200 with the current post when an upload was already queued or
    running (a repeat changes nothing). ``mode=schedule`` uploads private and YouTube publishes it at the
    channel's schedule. Every refusal is checked before anything is queued (see ``request_publish``).
    """
    connection = await youtube_engine.connection_state_of(runtime, db)
    with _http_errors():
        post, accepted = await youtube_engine.request_publish(
            db, post_id, platform, mode=body.mode, privacy=body.privacy, connection=connection
        )
    if accepted:
        worker.wake()
    else:
        response.status_code = 200
    return await views.apply(post)


@router.post("/posts/{post_id}/channels/{platform}/youtube/retry", response_model=PostOut, status_code=202)
async def retry_youtube_upload(
    post_id: str,
    platform: ChannelPlatform,
    response: Response,
    db: AsyncSession = Depends(get_db),
    runtime: YoutubeRuntime = Depends(get_youtube_runtime),
    worker: YoutubeEngine = Depends(get_youtube_engine),
    views: PostViews = Depends(post_views),
):
    """Queue a failed or unknown upload again with what was asked the first time (200 when it already runs)."""
    connection = await youtube_engine.connection_state_of(runtime, db)
    with _http_errors():
        post, accepted = await youtube_engine.request_retry(db, post_id, platform, connection=connection)
    if accepted:
        worker.wake()
    else:
        response.status_code = 200
    return await views.apply(post)


@router.post("/posts/{post_id}/channels/{platform}/youtube/cancel", response_model=PostOut)
async def cancel_youtube_upload(
    post_id: str,
    platform: ChannelPlatform,
    db: AsyncSession = Depends(get_db),
    views: PostViews = Depends(post_views),
):
    """Drop a queued or failed upload. 409 for one that may already exist on YouTube."""
    with _http_errors():
        post = await youtube_engine.request_cancel(db, post_id, platform)
    return await views.apply(post)


# --------------------------------------------------------------------------- slots


@router.get("/slots", response_model=list[SlotOut])
async def list_slots(db: AsyncSession = Depends(get_db)):
    return await service.list_slots(db)


@router.get("/slots/occurrences", response_model=list[OccurrenceOut])
async def slot_occurrences(
    from_: datetime = Query(alias="from"),
    to: datetime = Query(),
    db: AsyncSession = Depends(get_db),
):
    if from_.tzinfo is None or to.tzinfo is None:
        raise HTTPException(422, "from and to must include an offset")
    with _http_errors():
        return await service.slot_occurrences(db, from_, to)


@router.post("/slots", response_model=SlotOut, status_code=201)
async def create_slot(body: SlotBody, db: AsyncSession = Depends(get_db)):
    with _http_errors():
        return await service.create_slot(db, body.model_dump())


@router.put("/slots/{slot_id}", response_model=SlotOut)
async def replace_slot(slot_id: str, body: SlotBody, db: AsyncSession = Depends(get_db)):
    with _http_errors():
        return await service.update_slot(db, slot_id, body.model_dump())


@router.delete("/slots/{slot_id}", status_code=204, response_class=Response)
async def remove_slot(slot_id: str, db: AsyncSession = Depends(get_db)):
    with _http_errors():
        await service.delete_slot(db, slot_id)
    return Response(status_code=204)


# --------------------------------------------------------------------------- scheduling


@router.post("/schedule/preview", response_model=PreviewOut)
async def preview_schedule(body: PreviewBody, db: AsyncSession = Depends(get_db)):
    with _http_errors():
        return await service.preview_schedule(
            db, post_ids=body.post_ids, start=body.from_, only_ready=body.only_ready
        )


@router.post("/schedule/apply")
async def apply_schedule(
    body: ApplyBody, db: AsyncSession = Depends(get_db), views: PostViews = Depends(post_views)
) -> PostListOut:
    assignments = [
        AssignmentInput(item.post_id, item.scheduled_at, item.slot_id) for item in body.assignments
    ]
    with _http_errors():
        page = await service.apply_schedule(db, assignments)
    return await views.apply(page)


# --------------------------------------------------------------------------- settings


@router.get("/settings", response_model=OrganizerSettingsBody)
async def get_settings(db: AsyncSession = Depends(get_db)):
    return await service.get_settings(db)


@router.put("/settings", response_model=OrganizerSettingsBody)
async def put_settings(
    body: OrganizerSettingsBody,
    db: AsyncSession = Depends(get_db),
    engine: DriveSyncEngine = Depends(get_drive_engine),
    worker: CaptionEngine = Depends(get_caption_engine),
):
    with _http_errors():
        saved = await service.save_settings(db, body.model_dump())
    engine.wake()  # a new folder mapping should be imported now, not after the next interval
    if saved["ai_auto_generate"]:
        worker.wake()  # turning the automatic mode on should pick up what is already waiting
    return saved


# --------------------------------------------------------------------------- Drive sync


@router.get("/sync/status", response_model=DriveSyncStatusOut)
async def sync_status(
    db: AsyncSession = Depends(get_db), engine: DriveSyncEngine = Depends(get_drive_engine)
):
    return await engine.status(db)


@router.post("/sync", response_model=DriveSyncStatusOut)
async def sync_now(
    db: AsyncSession = Depends(get_db), engine: DriveSyncEngine = Depends(get_drive_engine)
):
    """Start a sync run in the background and return the status (the UI polls it)."""
    with _http_errors():
        await engine.check_ready(db)
    engine.trigger_sync()
    return await engine.status(db)
