"""HTTP routes for the post organizer, mounted under `/api/v1/organizer`.

Posts, channels, posting slots, scheduling, settings and the Drive sync controls. Every route runs as the
signed-in account (see `auth_dependencies.require_user`), so the service layer only ever sees that account's rows,
and the Drive engine it talks to is that account's own. AI captions and YouTube publishing add their own routes in
later stages.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime
from typing import Iterator

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from trymypost_ai.application.organizer import drive_moves, service
from trymypost_ai.application.organizer.drive_engine import DriveSyncEngine, get_drive_engine
from trymypost_ai.application.organizer.service import AssignmentInput
from trymypost_ai.infrastructure.db.session import get_db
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
)

router = APIRouter(prefix="/organizer", tags=["organizer"])

_STATUS_BY_ERROR = (
    (service.NotFound, 404),
    (service.Conflict, 409),
    (service.Invalid, 422),
)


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
):
    for bound in (scheduled_from, scheduled_to):
        if bound is not None and bound.tzinfo is None:
            raise HTTPException(422, "scheduled_from and scheduled_to must include an offset")
    with _http_errors():
        return await service.list_posts(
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


@router.post("/posts", response_model=PostOut, status_code=201)
async def create_post(body: PostCreate, db: AsyncSession = Depends(get_db)):
    with _http_errors():
        return await service.create_post(db, body.model_dump())


@router.get("/posts/{post_id}", response_model=PostOut)
async def get_post(post_id: str, db: AsyncSession = Depends(get_db)):
    with _http_errors():
        return await service.get_post(db, post_id)


@router.patch("/posts/{post_id}", response_model=PostOut)
async def update_post(post_id: str, body: PostUpdate, db: AsyncSession = Depends(get_db)):
    fields = {name: getattr(body, name) for name in body.model_fields_set}
    with _http_errors():
        return await service.update_post(db, post_id, fields)


@router.delete("/posts/{post_id}", status_code=204, response_class=Response)
async def delete_post(
    post_id: str,
    db: AsyncSession = Depends(get_db),
    engine: DriveSyncEngine = Depends(get_drive_engine),
):
    with _http_errors():
        await service.delete_post(db, post_id)
    await engine.forget_thumbnail(post_id)
    return Response(status_code=204)


@router.patch("/posts/{post_id}/status", response_model=PostOut)
async def change_status(
    post_id: str,
    body: StatusChange,
    db: AsyncSession = Depends(get_db),
    engine: DriveSyncEngine = Depends(get_drive_engine),
):
    with _http_errors():
        post = await service.set_status(db, post_id, body.status, scheduled_at=body.scheduled_at)
    return _queue_moves(post, engine)


@router.get("/posts/{post_id}/thumbnail")
async def get_thumbnail(
    post_id: str,
    db: AsyncSession = Depends(get_db),
    engine: DriveSyncEngine = Depends(get_drive_engine),
):
    """Serve the cached Drive thumbnail; fetch it once more if the cache lost it."""
    with _http_errors():
        post = await service.get_post(db, post_id)  # 404 unless the post is this account's
    content = await engine.read_thumbnail(post_id)
    if content is None and post["drive_file_id"]:
        content = await engine.refetch_thumbnail(post_id)
    if content is None:
        raise HTTPException(404, "no_thumbnail")
    return Response(
        content=content,
        media_type="image/jpeg",
        headers={"Cache-Control": "private, max-age=300"},
    )


@router.post("/posts/{post_id}/drive/retry", response_model=PostOut)
async def retry_drive_move(
    post_id: str,
    db: AsyncSession = Depends(get_db),
    engine: DriveSyncEngine = Depends(get_drive_engine),
):
    """Give a failed move another go (attempts reset, runs right away)."""
    with _http_errors():
        await drive_moves.retry_failed_move(db, post_id)
        post = await service.get_post(db, post_id)
    return _queue_moves(post, engine)


# --------------------------------------------------------------------------- channels


@router.put("/posts/{post_id}/channels/{platform}", response_model=PostOut)
async def put_channel(
    post_id: str,
    platform: ChannelPlatform,
    body: ChannelBody,
    db: AsyncSession = Depends(get_db),
    engine: DriveSyncEngine = Depends(get_drive_engine),
):
    fields = {name: getattr(body, name) for name in body.model_fields_set}
    with _http_errors():
        post = await service.upsert_channel(db, post_id, platform, fields)
    return _queue_moves(post, engine)


@router.delete("/posts/{post_id}/channels/{platform}", response_model=PostOut)
async def remove_channel(
    post_id: str,
    platform: ChannelPlatform,
    db: AsyncSession = Depends(get_db),
    engine: DriveSyncEngine = Depends(get_drive_engine),
):
    with _http_errors():
        post = await service.delete_channel(db, post_id, platform)
    return _queue_moves(post, engine)


@router.patch("/posts/{post_id}/channels/{platform}/status", response_model=PostOut)
async def change_channel_status(
    post_id: str,
    platform: ChannelPlatform,
    body: ChannelStatusChange,
    db: AsyncSession = Depends(get_db),
    engine: DriveSyncEngine = Depends(get_drive_engine),
):
    fields = {name: getattr(body, name) for name in body.model_fields_set if name != "status"}
    with _http_errors():
        post = await service.set_channel_status(db, post_id, platform, body.status, fields)
    return _queue_moves(post, engine)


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
async def apply_schedule(body: ApplyBody, db: AsyncSession = Depends(get_db)) -> PostListOut:
    assignments = [
        AssignmentInput(item.post_id, item.scheduled_at, item.slot_id) for item in body.assignments
    ]
    with _http_errors():
        return await service.apply_schedule(db, assignments)


# --------------------------------------------------------------------------- settings


@router.get("/settings", response_model=OrganizerSettingsBody)
async def get_settings(db: AsyncSession = Depends(get_db)):
    return await service.get_settings(db)


@router.put("/settings", response_model=OrganizerSettingsBody)
async def put_settings(
    body: OrganizerSettingsBody,
    db: AsyncSession = Depends(get_db),
    engine: DriveSyncEngine = Depends(get_drive_engine),
):
    with _http_errors():
        saved = await service.save_settings(db, body.model_dump())
    engine.wake()  # a new folder mapping should be imported now, not after the next interval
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
