import asyncio
import io
import json
from pathlib import Path
import shutil
import uuid
import zipfile

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, Request
from fastapi.responses import FileResponse, Response
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from trymypost_ai.infrastructure.db.tenancy import singleton_id
from trymypost_ai.infrastructure.db.session import get_db
from trymypost_ai.infrastructure.db.models.business import CompanyProfile, BusinessVideo, VideoKit, VideoSettings
from trymypost_ai.infrastructure.db.models.post import GenerationTask, PostStatus
from trymypost_ai.infrastructure.credentials import CredentialReference, get_credential_store
from trymypost_ai.application.business import service
from trymypost_ai.infrastructure import video
from trymypost_ai.transport.http.schemas.business import (
    CompanyProfileInput, VideoAnalysis, PlatformCopy, CopyRequest, Briefing,
    ThumbnailConfig, FrameRequest, VideoSettingsInput,
)

router = APIRouter()
PLATFORMS = {"instagram", "tiktok", "linkedin", "youtube_shorts"}
FILES = {"original.mp4", "original.mov", "preview.mp4", "frame-0.png", "frame-1.png", "frame-2.png", "background.png", "thumbnail.png"}


@router.get("/company-profile")
async def get_profile(db: AsyncSession = Depends(get_db)):
    profile = await db.get(CompanyProfile, singleton_id())
    return profile.data if profile else None


@router.put("/company-profile")
async def put_profile(body: CompanyProfileInput, db: AsyncSession = Depends(get_db)):
    profile = await db.get(CompanyProfile, singleton_id())
    if not profile:
        profile = CompanyProfile(id=singleton_id())
        db.add(profile)
    profile.data = body.model_dump()
    await db.commit()
    return profile.data


@router.get("/video-settings")
async def get_video_settings(db: AsyncSession = Depends(get_db)):
    settings = await db.get(VideoSettings, singleton_id())
    return {"model": settings.model if settings else "gemini-flash-latest",
            "api_key_configured": bool(settings and settings.credential_ref)}


@router.put("/video-settings")
async def put_video_settings(body: VideoSettingsInput, db: AsyncSession = Depends(get_db)):
    settings = await db.get(VideoSettings, singleton_id())
    if not settings:
        settings = VideoSettings(id=singleton_id())
        db.add(settings)
    settings.model = body.model
    reference = None
    if body.api_key and body.api_key.get_secret_value():
        reference = CredentialReference.new()
        store = get_credential_store()
        try:
            await asyncio.to_thread(store.set, reference, body.api_key.get_secret_value())
        except Exception:
            raise HTTPException(503, "Não foi possível salvar a chave no cofre do dispositivo.") from None
        # Previous references remain in the vault for deletion of interrupted uploads.
        settings.credential_ref = str(reference)
    try:
        await db.commit()
    except Exception:
        if reference:
            await asyncio.to_thread(get_credential_store().delete, reference)
        raise
    return {"model": settings.model, "api_key_configured": bool(settings.credential_ref)}


async def get_kit(kit_id, db):
    kit = await db.get(VideoKit, kit_id)
    if not kit:
        raise HTTPException(404, "Kit não encontrado.")
    return kit


async def ensure_idle(kit, db):
    task = await db.get(GenerationTask, kit.task_id) if kit.task_id else None
    if (task and task.status in service.ACTIVE) or kit.id in service.running_kits:
        raise HTTPException(409, "Aguarde a etapa em andamento ou cancele para editar.")


async def serialize(kit, db, detail=True):
    await db.refresh(kit)  # SQL onupdate expires timestamps even with expire_on_commit=False.
    task = await db.get(GenerationTask, kit.task_id) if kit.task_id else None
    result = {"id": kit.id, "platforms": kit.platforms, "briefing": kit.briefing,
              "analysis_reviewed": kit.analysis_reviewed, "created_at": kit.created_at,
              "updated_at": kit.updated_at, "company_name": kit.company_snapshot.get("name"),
              "summary": (kit.analysis or {}).get("summary", ""),
              "has_thumbnail": (service.kit_directory(kit.id) / "thumbnail.png").is_file(),
              "task": {"id": task.id, "type": task.task_type, "status": "cancelling" if task.status == PostStatus.CANCELLED and kit.id in service.running_kits else task.status.value,
                       "progress": task.progress, "current_step": task.current_step, "error": task.error} if task else None}
    record = await db.get(BusinessVideo, kit.video_id)
    result["video"] = {"filename": record.filename, **record.metadata_json}
    if detail:
        result.update(company_snapshot=kit.company_snapshot, analysis=kit.analysis, copies=kit.copies,
                      thumbnail=kit.thumbnail, usage=kit.usage)
    return result


@router.post("/video-kits")
async def create_kit(file: UploadFile = File(...), platforms: str = Form(...), objective: str = Form(""),
                     cta: str = Form(""), db: AsyncSession = Depends(get_db)):
    profile = await db.get(CompanyProfile, singleton_id())
    if not profile:
        raise HTTPException(409, "Cadastre o perfil da empresa antes de criar conteúdo.")
    suffix = Path(file.filename or "").suffix.lower()
    try:
        selected = json.loads(platforms)
        if not isinstance(selected, list) or not selected or any(p not in PLATFORMS for p in selected):
            raise ValueError()
        briefing = Briefing(objective=objective, cta=cta).model_dump()
    except (ValueError, TypeError):
        raise HTTPException(422, "Selecione plataformas válidas e um briefing dentro do limite.") from None
    if suffix not in (".mp4", ".mov"):
        raise HTTPException(422, "Envie um arquivo MP4 ou MOV.")
    kit_id = str(uuid.uuid4())
    directory = service.kit_directory(kit_id)
    directory.mkdir(parents=True)
    try:
        path = directory / f"original{suffix}"
        total = 0
        with path.open("wb") as destination:
            while chunk := await file.read(1024 * 1024):
                total += len(chunk)
                if total > video.MAX_VIDEO_BYTES:
                    raise ValueError("O vídeo excede 250 MB.")
                destination.write(chunk)
        metadata = await video.inspect_and_prepare(path, directory)
        video_id = str(uuid.uuid4())
        db.add(BusinessVideo(id=video_id, filename=(file.filename or "vídeo")[:255],
                             duration=metadata["duration"], metadata_json=metadata))
        kit = VideoKit(id=kit_id, video_id=video_id, company_snapshot=profile.data,
                       platforms=list(dict.fromkeys(selected)), briefing=briefing)
        db.add(kit)
        await db.commit()
        await db.refresh(kit)
        return await serialize(kit, db)
    except BaseException as error:
        await db.rollback()
        await asyncio.to_thread(shutil.rmtree, directory, True)
        if isinstance(error, (ValueError, asyncio.TimeoutError)):
            raise HTTPException(422, str(error) or "O vídeo não pôde ser validado a tempo.") from None
        raise
    finally:
        await file.close()


@router.get("/video-kits")
async def list_kits(db: AsyncSession = Depends(get_db)):
    kits = (await db.scalars(select(VideoKit).order_by(VideoKit.created_at.desc()).limit(200))).all()
    return [await serialize(kit, db, detail=False) for kit in kits]


@router.get("/video-kits/{kit_id}")
async def detail(kit_id: str, db: AsyncSession = Depends(get_db)):
    return await serialize(await get_kit(kit_id, db), db)


@router.put("/video-kits/{kit_id}/analysis")
async def review_analysis(kit_id: str, body: VideoAnalysis, db: AsyncSession = Depends(get_db)):
    kit = await get_kit(kit_id, db)
    await ensure_idle(kit, db)
    kit.analysis, kit.analysis_reviewed = body.model_dump(), True
    await db.commit()
    return await serialize(kit, db)


@router.put("/video-kits/{kit_id}/briefing")
async def update_briefing(kit_id: str, body: Briefing, db: AsyncSession = Depends(get_db)):
    kit = await get_kit(kit_id, db)
    await ensure_idle(kit, db)
    kit.briefing = body.model_dump()
    await db.commit()
    return await serialize(kit, db)


async def schedule(kit_id, db, task_type, extra=None):
    kit = await get_kit(kit_id, db)
    await ensure_idle(kit, db)
    if task_type == "video_copy":
        if not kit.analysis_reviewed or not kit.analysis:
            raise HTTPException(409, "Revise e salve a análise antes de gerar os textos.")
        if (kit.analysis.get("needs_more_context") or not kit.analysis.get("summary", "").strip()) and not kit.briefing.get("complement", "").strip():
            raise HTTPException(422, "Complete as informações do vídeo antes de gerar.")
        platform = (extra or {}).get("platform")
        if platform and platform not in kit.platforms:
            raise HTTPException(422, "Plataforma não selecionada neste kit.")
    if task_type == "video_thumbnail" and (extra or {}).get("config", {}).get("mode") == "ai" and not kit.analysis_reviewed:
        raise HTTPException(409, "Revise a análise do vídeo antes de gerar um fundo por IA.")
    # Register the task and its kit pointer in the same transaction.
    task_id = str(uuid.uuid4())
    claimed = await db.execute(update(VideoKit).where(VideoKit.id == kit.id, VideoKit.task_id == kit.task_id)
                               .values(task_id=task_id).execution_options(synchronize_session=False))
    if claimed.rowcount != 1:
        await db.rollback()
        raise HTTPException(409, "Outra etapa acabou de iniciar. Atualize o kit.")
    task = GenerationTask(id=task_id, task_type=task_type, input_data={"kit_id": kit.id, **(extra or {})},
                          status=PostStatus.PENDING, progress=0, current_step="Na fila")
    db.add(task)
    await db.commit()
    return {"task_id": task_id}


@router.post("/video-kits/{kit_id}/retry")
async def retry(kit_id: str, db: AsyncSession = Depends(get_db)):
    kit = await get_kit(kit_id, db)
    await ensure_idle(kit, db)
    previous = await db.get(GenerationTask, kit.task_id) if kit.task_id else None
    if not previous or previous.status not in (PostStatus.FAILED, PostStatus.CANCELLED):
        raise HTTPException(409, "Não há etapa com erro ou cancelada para repetir.")
    extra = {k: v for k, v in (previous.input_data or {}).items() if k != "kit_id"}
    return await schedule(kit_id, db, previous.task_type, extra)


@router.post("/video-kits/{kit_id}/analysis")
async def start_analysis(kit_id: str, db: AsyncSession = Depends(get_db)):
    return await schedule(kit_id, db, "video_analysis")


@router.post("/video-kits/{kit_id}/copy")
async def start_copy(kit_id: str, body: CopyRequest, db: AsyncSession = Depends(get_db)):
    return await schedule(kit_id, db, "video_copy", body.model_dump())


@router.put("/video-kits/{kit_id}/copy/{platform}")
async def edit_copy(kit_id: str, platform: str, body: PlatformCopy, db: AsyncSession = Depends(get_db)):
    kit = await get_kit(kit_id, db)
    await ensure_idle(kit, db)
    if platform not in kit.platforms:
        raise HTTPException(422, "Plataforma não selecionada.")
    kit.copies = {**kit.copies, platform: body.model_dump()}
    await db.commit()
    return await serialize(kit, db)


@router.post("/video-kits/{kit_id}/thumbnail")
async def start_thumbnail(kit_id: str, body: ThumbnailConfig, db: AsyncSession = Depends(get_db)):
    return await schedule(kit_id, db, "video_thumbnail", {"config": body.model_dump()})


@router.put("/video-kits/{kit_id}/thumbnail")
async def edit_thumbnail(kit_id: str, body: ThumbnailConfig, db: AsyncSession = Depends(get_db)):
    kit = await get_kit(kit_id, db)
    await ensure_idle(kit, db)
    try:
        await asyncio.to_thread(service.compose_thumbnail, service.kit_directory(kit.id), kit.company_snapshot, body.model_dump())
    except (ValueError, OSError):
        raise HTTPException(422, "Escolha um frame ou gere o fundo por IA antes de salvar a capa.") from None
    kit.thumbnail = body.model_dump()
    await db.commit()
    return await serialize(kit, db)


@router.post("/video-kits/{kit_id}/frame")
async def capture_frame(kit_id: str, body: FrameRequest, db: AsyncSession = Depends(get_db)):
    kit = await get_kit(kit_id, db)
    await ensure_idle(kit, db)
    record = await db.get(BusinessVideo, kit.video_id)
    if body.seconds >= record.duration:
        raise HTTPException(422, "Selecione um momento dentro do vídeo.")
    directory = service.kit_directory(kit.id)
    try:
        await video.extract_frame(directory / "preview.mp4", directory / "frame-0.png", body.seconds)
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    return {"frame_index": 0}


@router.get("/video-kits/{kit_id}/files/{filename}")
async def get_file(kit_id: str, filename: str, db: AsyncSession = Depends(get_db)):
    kit = await get_kit(kit_id, db)
    if filename not in FILES:
        raise HTTPException(404)
    path = service.kit_directory(kit.id) / filename
    if not path.is_file():
        raise HTTPException(404, "Arquivo indisponível.")
    return FileResponse(path, media_type="image/png" if filename.endswith("png") else "video/mp4",
                        headers={"Cache-Control": "no-store"})


@router.get("/video-kits/{kit_id}/events")
async def events(kit_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    from trymypost_ai.transport.http.routes import _stream_task_events
    kit = await get_kit(kit_id, db)
    if not kit.task_id:
        raise HTTPException(404)
    return await _stream_task_events(kit.task_id, request)


@router.post("/video-kits/{kit_id}/cancel")
async def cancel(kit_id: str, db: AsyncSession = Depends(get_db)):
    kit = await get_kit(kit_id, db)
    task = await db.get(GenerationTask, kit.task_id) if kit.task_id else None
    if task and task.status in service.ACTIVE:
        changed = await db.execute(update(GenerationTask).where(GenerationTask.id == task.id, GenerationTask.status.in_(service.ACTIVE))
                                   .values(status=PostStatus.CANCELLED).execution_options(synchronize_session=False))
        if changed.rowcount:
            await db.refresh(task)
            await service.task_progress(db, task, "Cancelado", task.progress)
        else:
            await db.rollback()
    return {"status": "cancelled"}


@router.get("/video-kits/{kit_id}/export")
async def export_kit(kit_id: str, db: AsyncSession = Depends(get_db)):
    kit = await get_kit(kit_id, db)
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for platform, copy in kit.copies.items():
            archive.writestr(f"{platform}.txt", f"{copy['title']}\n\n{copy['description']}\n")
        archive.writestr("leia-me.txt", "Materiais para publicação manual. Revise os textos. A aplicação da capa depende das opções disponíveis em cada plataforma.\n")
        thumb = service.kit_directory(kit.id) / "thumbnail.png"
        if thumb.is_file():
            archive.write(thumb, "thumb.png")
    return Response(output.getvalue(), media_type="application/zip", headers={"Content-Disposition": 'attachment; filename="kit-divulgacao.zip"'})


@router.delete("/video-kits/{kit_id}")
async def delete_kit(kit_id: str, db: AsyncSession = Depends(get_db)):
    kit = await get_kit(kit_id, db)
    await ensure_idle(kit, db)
    directory = service.kit_directory(kit.id)
    if list(directory.glob("remote-*.json")):
        await service.cleanup_remote_files(directory)
        for manifest in directory.glob("remote-*.json"):
            pending = service.business_root() / "_cleanup"
            pending.mkdir(exist_ok=True)
            manifest.replace(pending / f"{kit.id}-{manifest.name}")
    record = await db.get(BusinessVideo, kit.video_id)
    try:
        await asyncio.to_thread(shutil.rmtree, directory)
    except FileNotFoundError:
        pass  # An interrupted deletion may have removed files before committing the row.
    except OSError:
        raise HTTPException(409, "Os arquivos estão em uso. Feche o vídeo e tente excluir novamente.") from None
    await db.delete(kit)
    if record:
        await db.delete(record)
    await db.commit()
    return {"deleted": True}
