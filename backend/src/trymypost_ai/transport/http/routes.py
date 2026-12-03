import asyncio

from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks, Query, Form, UploadFile, File, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, or_, update
from typing import List, Optional
from datetime import datetime, timezone
import json
import re
import uuid
from dataclasses import asdict
from pydantic import SecretStr

from trymypost_ai.infrastructure.db.tenancy import require_current_user_id, singleton_id
from trymypost_ai.transport.http.gmail_oauth_routes import gmail_redirect_uri
from trymypost_ai.infrastructure.config import get_settings as get_app_settings
from trymypost_ai.infrastructure.provider_errors import classify_provider_error
from trymypost_ai.infrastructure.candidate_resume import store_resume, resume_chunk, remove_resume, registered_resume
from trymypost_ai.infrastructure.db.models.rag_document import RagDocument as RagDocumentRecord
from trymypost_ai.infrastructure.credentials import CredentialReference, CredentialStoreError, get_credential_store
from trymypost_ai.infrastructure.file_import import (
    MAX_DOCUMENT_BYTES,
    DocumentImportError,
    extract_document_text,
)
from trymypost_ai.infrastructure.db.session import get_db, AsyncSessionLocal
from trymypost_ai.infrastructure.db.models.post import PostHistory, PostStatus, EditorialStatus, GenerationTask
from trymypost_ai.infrastructure.db.models.code_example import CodeExample
from trymypost_ai.infrastructure.db.models.code_preset import CodeImagePreset
from trymypost_ai.infrastructure.db.models.app_settings import AppSettings
from trymypost_ai.infrastructure.db.models.stored_credential import StoredCredential
from trymypost_ai.infrastructure.db.models.post_edit import PostEdit
from trymypost_ai.infrastructure.db.models.post_usage import PostUsage
from trymypost_ai.infrastructure.db.models.suggested_topic import SuggestedTopic
from trymypost_ai.infrastructure.db.models.email_generation import EmailGeneration
from trymypost_ai.infrastructure.db.models.gmail_connection import GmailConnection
from trymypost_ai.transport.http.schemas.usage import (
    PostUsageRecord, PostUsageSummary, GlobalUsageSummary, GenerateImageResponse,
)
from trymypost_ai.application.services import job_context_service
from trymypost_ai.application.rag import service as rag_service
from trymypost_ai.integrations.image.image_service import is_configured, build_image_prompt, generate_image
from trymypost_ai.transport.http.schemas.rag import (
    RagStatusResponse, RagDocument, RagDocumentCreated,
    RagSearchRequest, RagSearchResult,
    RagJobContextRequest, RagJobContextResponse,
)
from trymypost_ai.transport.http.schemas.post import (
    GeneratePostRequest, GeneratePostResponse, TaskStatusResponse,
    PostHistoryListResponse, PostHistoryDetail, PostHistoryBase,
    ToggleFavoriteRequest, UpdateTagsRequest, CodeFromPostRequest,
    CodeFromPostResponse, SuggestTopicsRequest, SuggestTopicsResponse,
    UpdateEditorialStatusRequest, CalendarItem,
)
from trymypost_ai.transport.http.schemas.code_example import CodeExampleResponse
from trymypost_ai.transport.http.schemas.code_preset import CodePresetCreate, CodePresetResponse
from trymypost_ai.transport.http.schemas.app_settings import (
    AppSettingsUpdate,
    AppSettingsResponse,
    CredentialSelectionRequest,
)
from trymypost_ai.transport.http.schemas.post_edit import PostEditCreate, PostEditResponse
from trymypost_ai.transport.http.schemas.email_generation import (
    GenerateEmailRequest, GenerateEmailResponse,
    EmailGenerationResult, EmailGenerationHistoryItem,
    EmailGenerationHistoryResponse, EmailBodyUpdate,
    AuditLogResponse, AuditLogListResponse, AuditSummaryResponse,
    GmailOAuthStartRequest, GmailSendRequest, GmailSendResponse,
)
from trymypost_ai.integrations.gmail import encode_gmail_message
from trymypost_ai.integrations.gmail_oauth import gmail_oauth_manager
from trymypost_ai.transport.http.schemas.job_analysis import (
    AnalyzeJobRequest, AnalyzeJobResponse,
    JobAnalysisHistoryItem, JobAnalysisHistoryResponse,
    JobAnalysisDetail,
)
from trymypost_ai.transport.http.schemas.job_application import (
    JobsAnalyzeRequest, JobsAnalyzeResponse,
    JobApplicationHistoryItem, JobApplicationHistoryResponse,
    JobApplicationDetail,
)
from trymypost_ai.transport.http.schemas.candidate_profile import (
    CandidateProfileUpdate, CandidateProfileResponse,
    CandidateProfileExtractionRequest, CandidateProfileExtractionResponse,
)
from trymypost_ai.transport.http.schemas.autofill import AutofillSuggestionRequest, AutofillSuggestionResponse
from trymypost_ai.application.services.autofill_suggestion_service import suggest_answers
from trymypost_ai.infrastructure.db.models.job_analysis import JobAnalysis
from trymypost_ai.infrastructure.db.repositories.app_settings_repository import AppSettingsRepository
from trymypost_ai.infrastructure.db.repositories.email_generation_repository import EmailGenerationRepository
from trymypost_ai.integrations.gmail import encode_gmail_message
from trymypost_ai.integrations.gmail_oauth import gmail_oauth_manager
from trymypost_ai.transport.http.schemas.email_generation import GmailOAuthStartRequest, GmailSendRequest, GmailSendResponse
from trymypost_ai.infrastructure.db.repositories.job_analysis_repository import JobAnalysisRepository
from trymypost_ai.infrastructure.db.repositories.job_application_repository import JobApplicationRepository
from trymypost_ai.infrastructure.db.repositories.candidate_profile_repository import CandidateProfileRepository
from trymypost_ai.application.services.candidate_profile_service import apply_profile_update, profile_to_dict
from trymypost_ai.application.services.candidate_profile_extraction_service import (
    MAX_RESUME_EXTRACTION_CHARS,
    extract_candidate_profile,
)
from trymypost_ai.application.services.llm_service import LLMService
from trymypost_ai.application.services.pipeline_service import (
    start_generation_task, start_email_generation_task, start_job_analysis_task,
    start_job_application_task,
)
from trymypost_ai.application.tasks.task_events import (
    TERMINAL_STATUSES,
    build_task_payload,
    notify_task_event,
)
from trymypost_ai.integrations.llm.code_generator import CodeGenerator
from trymypost_ai.application.prompts import get_prompt
from trymypost_ai.application.services.audit_service import AuditService
from trymypost_ai.transport.http.schemas.resume_evaluation import (
    ResumePreview, ResumeEvaluationRequest, ResumeEvaluationResponse,
    StoredResumeDocument, ImprovementsRequest, ImprovementsResponse, FindingResponse,
)
from trymypost_ai.domain.resume_evaluation import evaluate_resume, evaluate_job_coverage, is_readable_resume_text
from trymypost_ai.application.services.resume_evaluation_service import generate_improvements, MAX_PROVIDER_CHARS
from trymypost_ai.infrastructure.db.models.rag_document import RagDocument as RagDocumentModel

router = APIRouter()


def _resume_preview(text: str) -> ResumePreview:
    cleaned = text.strip()
    readable = is_readable_resume_text(cleaned)
    return ResumePreview(
        text=text,
        readable=readable,
        warnings=[] if readable else ["resume_text_unreadable"],
    )


@router.post("/resume-evaluation/preview", response_model=ResumePreview)
async def preview_resume(file: UploadFile = File(...)):
    raw = await file.read(MAX_DOCUMENT_BYTES + 1)
    return _resume_preview(_extract_file_text(file.filename or "", raw))


@router.get("/resume-evaluation/documents/{document_id}/preview", response_model=ResumePreview)
async def preview_stored_resume(document_id: str, db: AsyncSession = Depends(get_db)):
    document = await rag_service.get_document_content(document_id, db)
    if document is None:
        raise HTTPException(status_code=404, detail="resume_document_not_found")
    return _resume_preview(document.get("content") or "")


@router.get("/resume-evaluation/documents", response_model=list[StoredResumeDocument])
async def list_stored_resumes(db: AsyncSession = Depends(get_db)):
    rows = (await db.scalars(select(RagDocumentModel).order_by(RagDocumentModel.created_at.desc()))).all()
    return [StoredResumeDocument(id=row.id, title=row.title) for row in rows]


@router.post("/resume-evaluation/evaluate", response_model=ResumeEvaluationResponse)
async def evaluate_resume_route(request: ResumeEvaluationRequest):
    if len(request.text) > MAX_DOCUMENT_BYTES or len(request.job_description or "") > 60_000:
        raise HTTPException(status_code=413, detail="resume_content_too_long")
    assessment = asdict(evaluate_resume(request.text))
    assessment["job_coverage"] = (
        asdict(evaluate_job_coverage(request.text, request.job_description))
        if request.job_description and request.job_description.strip()
        else None
    )
    return ResumeEvaluationResponse.model_validate(assessment)


@router.post("/resume-evaluation/improvements", response_model=ImprovementsResponse)
async def resume_improvements(request: ImprovementsRequest, db: AsyncSession = Depends(get_db)):
    if len(request.text) > MAX_PROVIDER_CHARS or len(request.job_description or "") > MAX_PROVIDER_CHARS:
        raise HTTPException(status_code=413, detail="resume_content_too_long")
    assessment = evaluate_resume(request.text)
    if assessment.score is None:
        raise HTTPException(status_code=422, detail="resume_text_unreadable")
    if [item.model_dump() for item in request.findings] != [FindingResponse.model_validate(asdict(item)).model_dump() for item in assessment.findings]:
        raise HTTPException(status_code=422, detail="resume_findings_mismatch")
    settings = await AppSettingsRepository.get_for_use(db)
    if settings is None:
        raise HTTPException(status_code=503, detail="provider_missing_credentials")
    try:
        llm = LLMService.create_llm(settings)
        suggestions = await generate_improvements(request.text, assessment.findings, llm)
        return ImprovementsResponse.model_validate({"suggestions": suggestions})
    except ValueError as exc:
        if str(exc) == "resume_improvements_invalid":
            raise HTTPException(status_code=502, detail="resume_improvements_invalid") from None
        raise _provider_http_error(exc) from exc
    except Exception as exc:
        raise _provider_http_error(exc) from exc


@router.get("/integrations/gmail")
async def get_gmail_connection(db: AsyncSession = Depends(get_db)):
    connection = await db.get(GmailConnection, singleton_id())
    return {"connected": bool(connection), "email": connection.email if connection else None}


@router.get("/integrations/gmail/oauth/redirect-uri")
async def get_gmail_redirect_uri():
    return {"redirect_uri": gmail_redirect_uri()}


@router.post("/integrations/gmail/oauth/start")
async def start_gmail_oauth(request: GmailOAuthStartRequest):
    try:
        transaction_id, authorization_url = await gmail_oauth_manager.start(
            require_current_user_id(), request.client_id, request.client_secret, gmail_redirect_uri()
        )
    except ValueError:
        raise HTTPException(status_code=422, detail="oauth_client_not_configured") from None
    except RuntimeError:
        raise HTTPException(status_code=409, detail="oauth_already_pending") from None
    return {"transaction_id": transaction_id, "authorization_url": authorization_url}


@router.get("/integrations/gmail/oauth/{transaction_id}")
async def get_gmail_oauth_status(transaction_id: str):
    return gmail_oauth_manager.status(require_current_user_id(), transaction_id)


@router.post("/integrations/gmail/oauth/{transaction_id}/cancel")
async def cancel_gmail_oauth(transaction_id: str):
    await gmail_oauth_manager.cancel(require_current_user_id(), transaction_id)
    return {"status": "cancelled"}


@router.delete("/integrations/gmail")
async def disconnect_gmail(db: AsyncSession = Depends(get_db)):
    connection = await db.get(GmailConnection, singleton_id())
    if not connection:
        return {"connected": False}
    store = get_credential_store()
    refs = [connection.client_secret_credential_ref, connection.refresh_token_credential_ref]
    try:
        refresh_token = await asyncio.to_thread(
            store.get, CredentialReference.parse(connection.refresh_token_credential_ref)
        )
        if refresh_token:
            import httpx
            async with httpx.AsyncClient(timeout=8) as client:
                await client.post("https://oauth2.googleapis.com/revoke", data={"token": refresh_token})
    except Exception:
        pass
    await db.delete(connection)
    await db.commit()
    for ref in refs:
        try:
            await asyncio.to_thread(store.delete, CredentialReference.parse(ref))
        except CredentialStoreError:
            pass
    return {"connected": False}


def _provider_http_error(error: BaseException) -> HTTPException:
    normalized_message = str(error).lower()
    if str(error) == "local_storage_unavailable" or (
        "vector store" in normalized_message
        and ("unavailable" in normalized_message or "indispon" in normalized_message)
    ):
        return HTTPException(status_code=503, detail="local_storage_unavailable")
    code = classify_provider_error(error)
    status_code = {
        "provider_missing_credentials": 503,
        "provider_rate_limited": 429,
        "provider_unavailable": 503,
        "provider_rejected": 502,
        "operation_failed": 500,
    }[code]
    return HTTPException(status_code=status_code, detail=code)


@router.post("/posts/generate", response_model=GeneratePostResponse)
async def generate_post(
    request: GeneratePostRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    payload = request.model_dump(mode="json", exclude_none=True)
    if payload.get("input_mode") == "description":
        if not (payload.get("description") or "").strip():
            raise HTTPException(
                status_code=422,
                detail="description é obrigatória no modo 'description'",
            )
    elif not payload.get("topic"):
        raise HTTPException(status_code=422, detail="topic é obrigatório")
    task_id = await start_generation_task(db, payload)
    return GeneratePostResponse(task_id=task_id, status="pending")


def _task_event_payload(task: GenerationTask) -> dict:
    return build_task_payload(
        task.id,
        task.status,
        current_step=task.current_step,
        progress=task.progress,
        error=task.error,
    )


@router.get("/posts/generate/{task_id}", response_model=TaskStatusResponse)
async def get_generation_status(task_id: str, db: AsyncSession = Depends(get_db)):
    task = await db.get(GenerationTask, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    if task.status == PostStatus.FAILED:
        raise HTTPException(
            status_code=500, detail=task.error or "Generation failed"
        )
    if task.status == PostStatus.CANCELLED:
        raise HTTPException(status_code=409, detail="Task was cancelled")
    return TaskStatusResponse(
        task_id=task.id,
        status=task.status.value,
        current_step=task.current_step,
        progress=task.progress,
        result=task.result,
        error=task.error,
    )


@router.get("/posts/generate/{task_id}/events")
async def generation_events(task_id: str, request: Request):
    return await _stream_task_events(task_id, request)


@router.post("/posts/generate/{task_id}/cancel")
async def cancel_generation(task_id: str, db: AsyncSession = Depends(get_db)):
    task = await db.get(GenerationTask, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    if task.status in [PostStatus.COMPLETED, PostStatus.FAILED, PostStatus.CANCELLED]:
        raise HTTPException(status_code=400, detail="Task already finished")
    task.status = PostStatus.CANCELLED
    await notify_task_event(db, _task_event_payload(task))
    await db.commit()
    await AuditService.log_event(
        db=db,
        event_type="generation_cancelled",
        event_category="post",
        action="cancel",
        status="cancelled",
        resource_type="generation_task",
        resource_id=task_id,
        message=f"Post generation cancelled for task {task_id}",
    )
    return {"message": "Generation cancelled"}


@router.get("/history", response_model=PostHistoryListResponse)
async def list_history(
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=50),
    search: Optional[str] = None,
    status: Optional[str] = None,
    editorial_status: Optional[str] = None,
    favorito: Optional[bool] = None,
    has_code: Optional[bool] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    sort_by: Optional[str] = "created_at",
    sort_order: Optional[str] = "desc",
    db: AsyncSession = Depends(get_db),
):
    sort_column = (
        PostHistory.updated_at if sort_by == "updated_at" else PostHistory.created_at
    )
    if sort_order == "asc":
        query = select(PostHistory).order_by(sort_column.asc())
    else:
        query = select(PostHistory).order_by(sort_column.desc())

    if search:
        query = query.where(PostHistory.topic.ilike(f"%{search}%"))
    if status:
        try:
            query = query.where(PostHistory.status == PostStatus(status))
        except ValueError:
            pass
    if editorial_status:
        try:
            query = query.where(
                PostHistory.editorial_status == EditorialStatus(editorial_status)
            )
        except ValueError:
            pass
    if favorito is not None:
        query = query.where(PostHistory.is_favorite == favorito)
    if has_code is not None:
        code_exists = select(CodeExample.id).where(
            CodeExample.post_id == PostHistory.id
        ).exists()
        query = query.where(code_exists if has_code else ~code_exists)
    if start_date:
        try:
            query = query.where(
                PostHistory.created_at >= datetime.fromisoformat(start_date)
            )
        except ValueError:
            pass
    if end_date:
        try:
            # Inclui o dia final inteiro
            end = datetime.fromisoformat(end_date)
            end = end.replace(hour=23, minute=59, second=59)
            query = query.where(PostHistory.created_at <= end)
        except ValueError:
            pass

    total_query = select(func.count()).select_from(query.subquery())
    total = await db.scalar(total_query)

    query = query.offset((page - 1) * page_size).limit(page_size)
    result = await db.execute(query)
    items = result.scalars().all()

    # Anexa custo/totais de uso estimado por post (dashboard de custo)
    if items:
        usage_rows = await db.execute(
            select(
                PostUsage.post_id,
                func.sum(PostUsage.cost_usd),
                func.sum(PostUsage.total_tokens),
            )
            .where(PostUsage.post_id.in_([i.id for i in items]))
            .group_by(PostUsage.post_id)
        )
        usage_map = {row[0]: (float(row[1] or 0), int(row[2] or 0)) for row in usage_rows.all()}
        for item in items:
            cost, tokens = usage_map.get(item.id, (None, None))
            item.total_cost_usd = cost
            item.total_tokens = tokens

    return PostHistoryListResponse(
        items=[PostHistoryBase.model_validate(item) for item in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/history/{history_id}", response_model=PostHistoryDetail)
async def get_history_detail(history_id: str, db: AsyncSession = Depends(get_db)):
    history = await db.get(PostHistory, history_id)
    if not history:
        raise HTTPException(status_code=404, detail="History not found")

    code_examples_result = await db.execute(
        select(CodeExample).where(CodeExample.post_id == history_id).order_by(CodeExample.created_at.asc())
    )
    code_examples = list(code_examples_result.scalars().all())

    # Convert ORM to dict and parse review string if needed
    data = {
        "id": history.id,
        "topic": history.topic,
        "style": history.style,
        "audience": history.audience,
        "experience": history.experience,
        "objective": history.objective,
        "format": history.format,
        "include_code": history.include_code,
        "include_visual": history.include_visual,
        "status": history.status.value if hasattr(history.status, 'value') else history.status,
        "editorial_status": history.editorial_status.value if hasattr(history.editorial_status, 'value') else history.editorial_status,
        "scheduled_at": history.scheduled_at,
        "published_at": history.published_at,
        "generated_image_url": history.generated_image_url,
        "is_favorite": history.is_favorite,
        "tags": history.tags or [],
        "created_at": history.created_at,
        "updated_at": history.updated_at,
        "completed_at": history.completed_at,
        "error_message": history.error_message,
        "posts_data": history.content,
        "researched_topics": history.researched_topics,
        "hashtags": history.hashtags,
        "hooks": history.hooks,
        "review": history.review,
        "visual_suggestion": history.visual_suggestion,
        "code_examples": [CodeExampleResponse.model_validate(ce) for ce in code_examples],
    }

    return PostHistoryDetail.model_validate(data)


@router.delete("/history/{history_id}")
async def delete_history(history_id: str, db: AsyncSession = Depends(get_db)):
    history = await db.get(PostHistory, history_id)
    if not history:
        raise HTTPException(status_code=404, detail="History not found")
    await db.delete(history)
    await db.commit()
    return {"message": "Deleted"}


@router.patch("/history/{history_id}/favorite", response_model=PostHistoryBase)
async def toggle_favorite(
    history_id: str,
    request: ToggleFavoriteRequest,
    db: AsyncSession = Depends(get_db),
):
    history = await db.get(PostHistory, history_id)
    if not history:
        raise HTTPException(status_code=404, detail="History not found")
    history.is_favorite = request.is_favorite
    await db.commit()
    await db.refresh(history)
    return PostHistoryBase.model_validate(history)


@router.patch("/history/{history_id}/tags", response_model=PostHistoryBase)
async def update_tags(
    history_id: str,
    request: UpdateTagsRequest,
    db: AsyncSession = Depends(get_db),
):
    history = await db.get(PostHistory, history_id)
    if not history:
        raise HTTPException(status_code=404, detail="History not found")
    history.tags = request.tags
    await db.commit()
    await db.refresh(history)
    return PostHistoryBase.model_validate(history)


@router.patch("/history/{history_id}/editorial", response_model=PostHistoryBase)
async def update_editorial_status(
    history_id: str,
    request: UpdateEditorialStatusRequest,
    db: AsyncSession = Depends(get_db),
):
    history = await db.get(PostHistory, history_id)
    if not history:
        raise HTTPException(status_code=404, detail="History not found")

    new_status = EditorialStatus(request.editorial_status.value)

    if new_status == EditorialStatus.SCHEDULED:
        scheduled_at = request.scheduled_at or history.scheduled_at
        if not scheduled_at:
            raise HTTPException(
                status_code=400,
                detail="scheduled_at é obrigatório para agendar um post",
            )
        history.scheduled_at = scheduled_at
        history.published_at = None
    elif new_status == EditorialStatus.PUBLISHED:
        history.published_at = request.published_at or datetime.now(timezone.utc)
    else:
        # draft / approved: limpa agendamento e publicação
        history.scheduled_at = None
        history.published_at = None

    history.editorial_status = new_status
    await db.commit()
    await db.refresh(history)
    return PostHistoryBase.model_validate(history)


@router.get("/calendar", response_model=List[CalendarItem])
async def get_calendar(
    limit: int = Query(500, ge=1, le=1000),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(PostHistory)
        .where(PostHistory.status == PostStatus.COMPLETED)
        .order_by(PostHistory.created_at.desc())
        .limit(limit)
    )
    items = result.scalars().all()
    return [CalendarItem.model_validate(item) for item in items]


# --- Usage / Cost tracking ---

@router.get("/history/{history_id}/usage", response_model=PostUsageSummary)
async def get_post_usage(history_id: str, db: AsyncSession = Depends(get_db)):
    history = await db.get(PostHistory, history_id)
    if not history:
        raise HTTPException(status_code=404, detail="History not found")
    result = await db.execute(
        select(PostUsage)
        .where(PostUsage.post_id == history_id)
        .order_by(PostUsage.created_at.asc())
    )
    records = result.scalars().all()
    return PostUsageSummary(
        records=[PostUsageRecord.model_validate(r) for r in records],
        total_input_tokens=sum(r.input_tokens for r in records),
        total_output_tokens=sum(r.output_tokens for r in records),
        total_tokens=sum(r.total_tokens for r in records),
        total_cost_usd=sum(r.cost_usd for r in records),
    )


@router.get("/usage/summary", response_model=GlobalUsageSummary)
async def get_usage_summary(db: AsyncSession = Depends(get_db)):
    total_cost = await db.scalar(select(func.coalesce(func.sum(PostUsage.cost_usd), 0.0)))
    total_tokens = await db.scalar(select(func.coalesce(func.sum(PostUsage.total_tokens), 0)))
    posts_count = await db.scalar(
        select(func.count(func.distinct(PostUsage.post_id)))
        .where(PostUsage.post_id.isnot(None))
    )

    by_model_rows = await db.execute(
        select(
            PostUsage.provider,
            PostUsage.model_name,
            func.sum(PostUsage.total_tokens),
            func.sum(PostUsage.cost_usd),
        ).group_by(PostUsage.provider, PostUsage.model_name)
    )
    by_step_rows = await db.execute(
        select(PostUsage.step, func.sum(PostUsage.cost_usd))
        .group_by(PostUsage.step)
    )

    posts_count = posts_count or 0
    total_cost = float(total_cost or 0)

    return GlobalUsageSummary(
        total_cost_usd=total_cost,
        total_tokens=int(total_tokens or 0),
        posts_with_usage=posts_count,
        avg_cost_per_post=(total_cost / posts_count) if posts_count else 0.0,
        by_model=[
            {
                "provider": row[0],
                "model_name": row[1],
                "total_tokens": int(row[2] or 0),
                "cost_usd": float(row[3] or 0),
            }
            for row in by_model_rows.all()
        ],
        by_step=[
            {"step": row[0], "cost_usd": float(row[1] or 0)}
            for row in by_step_rows.all()
        ],
    )


@router.post("/history/{history_id}/image", response_model=GenerateImageResponse)
async def generate_post_image(history_id: str, db: AsyncSession = Depends(get_db)):
    history = await db.get(PostHistory, history_id)
    if not history:
        raise HTTPException(status_code=404, detail="History not found")

    settings = await AppSettingsRepository.get_for_use(db)
    if not settings or not is_configured(settings):
        raise HTTPException(
            status_code=503,
            detail="provider_missing_credentials",
        )

    prompt = build_image_prompt(history.visual_suggestion, history.topic)
    try:
        image_url, cost = await generate_image(settings, prompt)
    except RuntimeError as exc:
        if str(exc) == "local_storage_unavailable":
            raise HTTPException(status_code=503, detail="local_storage_unavailable") from exc
        raise _provider_http_error(exc) from exc
    except Exception as exc:
        raise _provider_http_error(exc) from exc

    history.generated_image_url = image_url
    db.add(PostUsage(
        id=str(uuid.uuid4()),
        post_id=history.id,
        step="image_generation",
        provider=settings.image_provider,
        model_name=settings.image_model or "default",
        input_tokens=0,
        output_tokens=0,
        total_tokens=0,
        cost_usd=cost,
    ))
    await db.commit()

    return GenerateImageResponse(image_url=image_url, cost_usd=cost)


def _extract_file_text(filename: str, raw: bytes) -> str:
    """Compatibility wrapper used by the existing HTTP route and tests."""
    try:
        return extract_document_text(filename, raw)
    except DocumentImportError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


# --- RAG / Knowledge Base ---

@router.get("/rag/status", response_model=RagStatusResponse)
async def rag_status(db: AsyncSession = Depends(get_db)):
    settings = await AppSettingsRepository.get_for_use(db)
    await rag_service.ensure_vector_store(settings)
    return RagStatusResponse(**rag_service.store_status(settings))


@router.get("/rag/documents", response_model=List[RagDocument])
async def rag_list_documents(db: AsyncSession = Depends(get_db)):
    settings = await AppSettingsRepository.get(db)
    documents = await rag_service.list_documents(settings, db=db)
    return [
        RagDocument.model_validate({**doc, "created_at": doc["created_at"]})
        for doc in documents
    ]


@router.post("/rag/documents", response_model=RagDocumentCreated)
async def rag_add_document(
    title: str = Form(""),
    content: str = Form(""),
    source: Optional[str] = Form(None),
    file: Optional[UploadFile] = File(None),
    db: AsyncSession = Depends(get_db),
):
    if file is not None:
        raw = await file.read(MAX_DOCUMENT_BYTES + 1)
        if len(raw) > MAX_DOCUMENT_BYTES:
            raise HTTPException(status_code=413, detail="Arquivo excede o limite de 25 MiB")
        content = _extract_file_text(file.filename or "", raw)
        if not title and file.filename:
            title = file.filename

    if not title.strip():
        raise HTTPException(status_code=422, detail="Título é obrigatório")
    if len(content.strip()) < 20:
        raise HTTPException(status_code=422, detail="Conteúdo muito curto")

    settings = await AppSettingsRepository.get_for_use(db)
    original_file = None
    if file is not None and (file.filename or "").lower().endswith((".pdf", ".docx")):
        original_file = await asyncio.to_thread(store_resume, file.filename, raw)
    saved = False
    try:
        original_options = {"original_file": original_file} if original_file else {}
        result = await rag_service.add_document(title, content, settings, source=source, **original_options)
        saved = True
    except ValueError as exc:
        if classify_provider_error(exc) != "operation_failed":
            raise _provider_http_error(exc) from exc
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        if str(exc) == "local_storage_unavailable":
            raise HTTPException(status_code=503, detail="local_storage_unavailable") from exc
        raise _provider_http_error(exc) from exc
    except Exception as exc:
        raise _provider_http_error(exc) from exc
    finally:
        if original_file and not saved:
            await asyncio.to_thread(remove_resume, original_file)
    return RagDocumentCreated(**result)


@router.delete("/rag/documents/{document_id}")
async def rag_delete_document(document_id: str, db: AsyncSession = Depends(get_db)):
    settings = await AppSettingsRepository.get(db)
    deleted = await rag_service.delete_document(document_id, settings)
    if not deleted:
        raise HTTPException(status_code=404, detail="Documento não encontrado")
    return {"message": "Deleted"}


@router.post("/rag/documents/{document_id}/reindex", response_model=RagDocumentCreated)
async def rag_reindex_document(document_id: str, db: AsyncSession = Depends(get_db)):
    """Reprocessa um documento ingerido antes do pipeline de metadata:
    recria os chunks com metadata estrutural (type/section/technologies/
    company/position) sem precisar reenviar o arquivo."""
    settings = await AppSettingsRepository.get_for_use(db)
    try:
        result = await rag_service.reindex_document(document_id, settings)
    except ValueError as exc:
        # Dimensão incompatível é erro de configuração local; mensagens do
        # provedor passam pelo mapeador que só expõe um código estável.
        if classify_provider_error(exc) != "operation_failed":
            raise _provider_http_error(exc) from exc
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise _provider_http_error(exc) from exc
    if not result:
        raise HTTPException(status_code=404, detail="Documento não encontrado")
    return RagDocumentCreated(**result)


@router.post("/rag/search", response_model=List[RagSearchResult])
async def rag_search(request: RagSearchRequest, db: AsyncSession = Depends(get_db)):
    settings = await AppSettingsRepository.get_for_use(db)
    try:
        matches = await rag_service.search(request.query, app_settings=settings, k=min(request.k, 10))
    except ValueError as exc:
        if classify_provider_error(exc) != "operation_failed":
            raise _provider_http_error(exc) from exc
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise _provider_http_error(exc) from exc
    return [RagSearchResult(**m) for m in matches]


@router.post("/rag/job-context", response_model=RagJobContextResponse)
async def rag_job_context(request: RagJobContextRequest, db: AsyncSession = Depends(get_db)):
    """Recupera do currículo/base de conhecimento os trechos relevantes
    para uma vaga: requisitos matched/unmatched (determinísticos, por
    evidência textual) e buckets por categoria. Não gera respostas de
    candidatura — apenas recupera e organiza o conhecimento do candidato."""
    settings = await AppSettingsRepository.get_for_use(db)
    llm = None
    if getattr(settings, "rag_rerank", False):
        try:
            from trymypost_ai.application.services.llm_service import LLMService
            llm = LLMService.create_llm(settings)
        except Exception:
            llm = None
    try:
        result = await job_context_service.build_job_context(
            job_description=request.job_description,
            requirements_raw=request.requirements,
            settings=settings,
            llm=llm,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return RagJobContextResponse(**result)


def _parse_json_array(raw) -> List[dict]:
    if raw is None:
        return []
    if isinstance(raw, list):
        return raw
    s = raw if isinstance(raw, str) else str(raw)
    fence = re.search(r'```(?:json)?\s*([\s\S]*?)```', s)
    if fence:
        s = fence.group(1)
    s = s.strip()
    try:
        parsed = json.loads(s)
        return parsed if isinstance(parsed, list) else []
    except Exception:
        pass
    m = re.search(r'\[[\s\S]*\]', s)
    if m:
        try:
            parsed = json.loads(m.group(0))
            return parsed if isinstance(parsed, list) else []
        except Exception:
            pass
    return []


TOPIC_EXCLUSION_LIMIT = 40


@router.post("/topics/suggest", response_model=SuggestTopicsResponse)
async def suggest_topics(request: SuggestTopicsRequest, db: AsyncSession = Depends(get_db)):
    from trymypost_ai.application.services.llm_service import LLMService
    from trymypost_ai.integrations.search.search_service import run_with_web_search
    from langchain_core.prompts import PromptTemplate

    settings = await LLMService.get_settings(db)
    llm = LLMService.create_llm(settings)

    prompt_data = get_prompt("topic_suggest")
    template = prompt_data.get("template", "")

    if not template:
        return SuggestTopicsResponse(topics=[])

    input_variables = prompt_data.get("input_variables") or ["area", "country", "quantity"]
    prompt = PromptTemplate(template=template, input_variables=input_variables)

    context = (request.context or "software development").strip()
    country = (request.country or "Brazil").strip()

    previous = (await db.execute(
        select(SuggestedTopic)
        .where(
            SuggestedTopic.context == context,
            SuggestedTopic.country == country,
        )
        .order_by(SuggestedTopic.created_at.desc())
        .limit(TOPIC_EXCLUSION_LIMIT)
    )).scalars().all()

    if previous:
        exclude_topics = "\n".join(f"- {row.topic}" for row in previous)
    else:
        exclude_topics = "(none yet — no restrictions)"

    raw = await run_with_web_search(
        llm,
        prompt.format(
            area=context,
            country=country,
            quantity=request.quantity,
            exclude_topics=exclude_topics,
        ),
        api_key=settings.tavily_api_key,
    )

    topics = _parse_json_array(raw)

    if topics:
        db.add_all([
            SuggestedTopic(
                topic=str(t.get("topic", ""))[:500],
                justification=str(t.get("justification", "")),
                context=context,
                country=country,
            )
            for t in topics
            if t.get("topic")
        ])
        await db.commit()

    return SuggestTopicsResponse(topics=topics)


@router.post("/code/from-post", response_model=CodeFromPostResponse)
async def generate_code_from_post(request: CodeFromPostRequest):
    result = await code_generator.generate(request.post)
    return CodeFromPostResponse(**result)


@router.get("/code-presets", response_model=List[CodePresetResponse])
async def list_code_presets(db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(CodeImagePreset).order_by(CodeImagePreset.created_at.desc())
    )
    presets = result.scalars().all()
    return [CodePresetResponse.model_validate(p) for p in presets]


@router.post("/code-presets", response_model=CodePresetResponse)
async def create_code_preset(
    request: CodePresetCreate,
    db: AsyncSession = Depends(get_db),
):
    preset = CodeImagePreset(
        id=str(uuid.uuid4()),
        **request.model_dump(),
    )
    db.add(preset)
    await db.commit()
    await db.refresh(preset)
    return CodePresetResponse.model_validate(preset)


@router.delete("/code-presets/{preset_id}")
async def delete_code_preset(preset_id: str, db: AsyncSession = Depends(get_db)):
    preset = await db.get(CodeImagePreset, preset_id)
    if not preset:
        raise HTTPException(status_code=404, detail="Preset not found")
    await db.delete(preset)
    await db.commit()
    return {"message": "Deleted"}


# --- Settings ---

@router.get("/settings", response_model=AppSettingsResponse)
async def get_settings(db: AsyncSession = Depends(get_db)):
    settings = await AppSettingsRepository.get(db)
    if not settings:
        settings = AppSettings(id=str(uuid.uuid4()))
        db.add(settings)
        await db.commit()
        await db.refresh(settings)
    return AppSettingsResponse.model_validate(
        await AppSettingsRepository.credential_response(db, settings)
    )


@router.put("/settings", response_model=AppSettingsResponse)
async def update_settings(
    request: AppSettingsUpdate,
    db: AsyncSession = Depends(get_db),
):
    settings = await AppSettingsRepository.get(db)
    if not settings:
        settings = AppSettings(id=str(uuid.uuid4()))
        db.add(settings)
    request_values = request.model_dump(exclude_unset=True)
    secret_fields = (
        "api_key",
        "embedding_api_key",
        "tavily_api_key",
        "image_api_key",
    )
    secrets = {}
    for field in secret_fields:
        value = request_values.pop(field, None)
        if isinstance(value, SecretStr):
            raw_value = value.get_secret_value().strip()
            if raw_value:
                secrets[field] = raw_value
    for field, value in request_values.items():
        if value is not None:
            setattr(settings, field, value)
    new_references: list[CredentialReference] = []
    old_references: list[CredentialReference] = []
    try:
        new_references, old_references = await AppSettingsRepository.replace_secrets(
            db,
            settings,
            secrets,
        )
        await db.commit()
    except CredentialStoreError:
        await db.rollback()
        raise HTTPException(
            status_code=503,
            detail="Secure credential storage is unavailable. Settings were not saved.",
        ) from None
    except Exception:
        await db.rollback()
        store = get_credential_store() if new_references else None
        if store:
            for reference in new_references:
                try:
                    store.delete(reference)
                except Exception:
                    pass
        raise HTTPException(status_code=503, detail="Settings could not be saved.") from None
    await db.refresh(settings)
    if old_references:
        await AppSettingsRepository.remove_replaced_credentials(db, old_references)
        await db.commit()
    return AppSettingsResponse.model_validate(
        await AppSettingsRepository.credential_response(db, settings)
    )


@router.put("/settings/credentials/{credential_type}/select")
async def select_stored_credential(
    credential_type: str,
    request: CredentialSelectionRequest,
    db: AsyncSession = Depends(get_db),
):
    if credential_type not in AppSettingsRepository.SECRET_FIELDS:
        raise HTTPException(status_code=404, detail="Credential type not found")
    try:
        reference = CredentialReference.parse(request.reference)
    except ValueError:
        raise HTTPException(status_code=400, detail="Credential reference is invalid") from None
    entry = await db.get(StoredCredential, str(reference))
    if entry is None or entry.credential_type != credential_type:
        raise HTTPException(status_code=404, detail="Stored credential not found")
    try:
        if get_credential_store().get(reference) is None:
            raise HTTPException(status_code=409, detail="Stored credential is unavailable")
    except CredentialStoreError:
        raise HTTPException(status_code=503, detail="Secure credential storage is unavailable") from None

    settings = await AppSettingsRepository.get(db)
    if not settings:
        settings = AppSettings(id=str(uuid.uuid4()))
        db.add(settings)
    reference_field = AppSettingsRepository.SECRET_FIELDS[credential_type]
    setattr(settings, reference_field, str(reference))
    setattr(settings, credential_type, None)
    await db.commit()
    await db.refresh(settings)
    return AppSettingsResponse.model_validate(
        await AppSettingsRepository.credential_response(db, settings)
    )


@router.delete("/settings/credentials/{credential_type}/{credential_reference}")
async def delete_stored_credential(
    credential_type: str,
    credential_reference: str,
    db: AsyncSession = Depends(get_db),
):
    if credential_type not in AppSettingsRepository.SECRET_FIELDS:
        raise HTTPException(status_code=404, detail="Credential type not found")
    try:
        reference = CredentialReference.parse(credential_reference)
    except ValueError:
        raise HTTPException(status_code=400, detail="Credential reference is invalid") from None
    entry = await db.get(StoredCredential, str(reference))
    if entry is None or entry.credential_type != credential_type:
        raise HTTPException(status_code=404, detail="Stored credential not found")

    settings = await AppSettingsRepository.get(db)
    secret_value: str | None = None
    store = get_credential_store()
    try:
        secret_value = store.get(reference)
        store.delete(reference)
    except CredentialStoreError:
        raise HTTPException(status_code=503, detail="Secure credential storage is unavailable") from None

    if settings and getattr(settings, AppSettingsRepository.SECRET_FIELDS[credential_type]) == str(reference):
        setattr(settings, AppSettingsRepository.SECRET_FIELDS[credential_type], None)
    await db.delete(entry)
    try:
        await db.commit()
    except Exception:
        await db.rollback()
        if secret_value is not None:
            try:
                store.set(reference, secret_value)
            except Exception:
                pass
        raise HTTPException(status_code=503, detail="Credential could not be removed") from None
    return {"deleted": True}


# --- Post Edits ---

@router.get("/history/{history_id}/edits", response_model=List[PostEditResponse])
async def list_post_edits(history_id: str, db: AsyncSession = Depends(get_db)):
    history = await db.get(PostHistory, history_id)
    if not history:
        raise HTTPException(status_code=404, detail="History not found")
    result = await db.execute(
        select(PostEdit)
        .where(PostEdit.post_id == history_id)
        .order_by(PostEdit.created_at.desc(), PostEdit.id.desc())
    )
    edits = result.scalars().all()
    return [PostEditResponse.model_validate(e) for e in edits]


@router.post("/history/{history_id}/edits", response_model=PostEditResponse)
async def create_post_edit(
    history_id: str,
    request: PostEditCreate,
    db: AsyncSession = Depends(get_db),
):
    history = await db.get(PostHistory, history_id)
    if not history:
        raise HTTPException(status_code=404, detail="History not found")
    if not isinstance(history.content, list) or request.post_index >= len(history.content):
        raise HTTPException(status_code=422, detail="Invalid post index")
    edit = PostEdit(
        id=str(uuid.uuid4()),
        post_id=history_id,
        **request.model_dump(),
    )
    db.add(edit)
    await db.commit()
    await db.refresh(edit)
    return PostEditResponse.model_validate(edit)


# --- Email Generation ---

@router.post("/emails/generate", response_model=GenerateEmailResponse)
async def generate_email(
    request: GenerateEmailRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    if not request.job_description.strip():
        raise HTTPException(status_code=422, detail="Job description is required")

    task_id = await start_email_generation_task(db, {"job_description": request.job_description})
    return GenerateEmailResponse(task_id=task_id, status="pending")


@router.get("/emails/generate/{task_id}", response_model=TaskStatusResponse)
async def get_email_generation_status(task_id: str, db: AsyncSession = Depends(get_db)):
    task = await db.get(GenerationTask, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    if task.status == PostStatus.FAILED:
        raise HTTPException(
            status_code=500, detail=task.error or "Generation failed"
        )
    if task.status == PostStatus.CANCELLED:
        raise HTTPException(status_code=409, detail="Task was cancelled")
    return TaskStatusResponse(
        task_id=task.id,
        status=task.status.value,
        current_step=task.current_step,
        progress=task.progress,
        result=task.result,
        error=task.error,
    )


@router.get("/emails/generate/{task_id}/events")
async def email_generation_events(task_id: str, request: Request):
    return await _stream_task_events(task_id, request)


@router.post("/emails/generate/{task_id}/cancel")
async def cancel_email_generation(task_id: str, db: AsyncSession = Depends(get_db)):
    task = await db.get(GenerationTask, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    if task.status in [PostStatus.COMPLETED, PostStatus.FAILED, PostStatus.CANCELLED]:
        raise HTTPException(status_code=400, detail="Task already finished")
    task.status = PostStatus.CANCELLED
    await notify_task_event(db, _task_event_payload(task))
    await db.commit()
    await AuditService.log_event(
        db=db,
        event_type="email_generation_cancelled",
        event_category="email",
        action="cancel",
        status="cancelled",
        resource_type="email_generation",
        resource_id=task_id,
        message=f"Email generation cancelled for task {task_id}",
    )
    return {"message": "Generation cancelled"}


@router.get("/emails/history", response_model=EmailGenerationHistoryResponse)
async def list_email_history(
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=50),
    search: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
):
    items, total = await EmailGenerationRepository.list_history(db, page, page_size, search)
    return EmailGenerationHistoryResponse(
        items=[EmailGenerationHistoryItem.model_validate(item) for item in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/emails/history/{email_id}", response_model=EmailGenerationResult)
async def get_email_detail(email_id: str, db: AsyncSession = Depends(get_db)):
    email_gen = await db.get(EmailGeneration, email_id)
    if not email_gen:
        raise HTTPException(status_code=404, detail="Email generation not found")

    extracted_info = {
        "job_title": email_gen.job_title,
        "company_name": email_gen.company_name,
        "recruiter_name": email_gen.recruiter_name,
        "recruiter_email": email_gen.recruiter_email,
        "key_requirements": email_gen.key_requirements or [],
        "technologies": email_gen.technologies or [],
        "experience_desired": email_gen.experience_desired or [],
        "location_modality": email_gen.location_modality,
        "salary_info": email_gen.salary_info,
        "salary_expectation_required": email_gen.salary_expectation_required,
    }

    return EmailGenerationResult(
        recipient_email=email_gen.recipient_email,
        subject=email_gen.subject,
        body=email_gen.body,
        extracted_info=extracted_info,
        email_id=email_gen.id,
        send_status=email_gen.send_status,
        sent_at=email_gen.sent_at,
        sent_from_email=email_gen.sent_from_email,
        gmail_message_id=email_gen.gmail_message_id,
    )


@router.patch("/emails/history/{email_id}", response_model=EmailGenerationResult)
async def update_email_body(
    email_id: str,
    request: EmailBodyUpdate,
    db: AsyncSession = Depends(get_db),
):
    """Atualiza o corpo do e-mail gerado (edição pelo usuário)."""
    email_gen = await db.get(EmailGeneration, email_id)
    if not email_gen:
        raise HTTPException(status_code=404, detail="Email generation not found")
    email_gen.body = request.body.strip()
    await db.commit()
    await db.refresh(email_gen)

    extracted_info = {
        "job_title": email_gen.job_title,
        "company_name": email_gen.company_name,
        "recruiter_name": email_gen.recruiter_name,
        "recruiter_email": email_gen.recruiter_email,
        "key_requirements": email_gen.key_requirements or [],
        "technologies": email_gen.technologies or [],
        "experience_desired": email_gen.experience_desired or [],
        "location_modality": email_gen.location_modality,
        "salary_info": email_gen.salary_info,
        "salary_expectation_required": email_gen.salary_expectation_required,
    }

    return EmailGenerationResult(
        recipient_email=email_gen.recipient_email,
        subject=email_gen.subject,
        body=email_gen.body,
        extracted_info=extracted_info,
        email_id=email_gen.id,
        send_status=email_gen.send_status,
        sent_at=email_gen.sent_at,
        sent_from_email=email_gen.sent_from_email,
        gmail_message_id=email_gen.gmail_message_id,
    )


@router.delete("/emails/history/{email_id}")
async def delete_email_history(email_id: str, db: AsyncSession = Depends(get_db)):
    email_gen = await db.get(EmailGeneration, email_id)
    if not email_gen:
        raise HTTPException(status_code=404, detail="Email generation not found")
    await db.delete(email_gen)
    await db.commit()
    return {"message": "Deleted"}


@router.post("/emails/history/{email_id}/send", response_model=GmailSendResponse)
async def send_email_with_gmail(
    email_id: str,
    request: GmailSendRequest,
    db: AsyncSession = Depends(get_db),
):
    import httpx

    email_record = await db.get(EmailGeneration, email_id)
    if not email_record:
        raise HTTPException(status_code=404, detail="email_not_found")
    if email_record.send_status in {"sending", "sent", "unknown"}:
        raise HTTPException(status_code=409, detail=f"email_send_{email_record.send_status}")
    connection = await db.get(GmailConnection, singleton_id())
    if not connection:
        raise HTTPException(status_code=409, detail="gmail_not_connected")
    recipient = request.recipient.strip()
    subject = request.subject.strip()
    body = request.body.strip()
    try:
        raw_message = encode_gmail_message(recipient=recipient, subject=subject, body=body)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None

    claimed = await db.execute(
        update(EmailGeneration)
        .where(
            EmailGeneration.id == email_id,
            EmailGeneration.send_status.notin_(["sending", "sent", "unknown"]),
        )
        .values(recipient_email=recipient, subject=subject, body=body,
                send_status="sending", send_error_code=None)
    )
    if claimed.rowcount != 1:
        await db.rollback()
        raise HTTPException(status_code=409, detail="email_send_in_progress")
    await db.commit()
    await db.refresh(email_record)

    send_started = False
    try:
        store = get_credential_store()
        client_secret = await asyncio.to_thread(
            store.get, CredentialReference.parse(connection.client_secret_credential_ref)
        )
        refresh_token = await asyncio.to_thread(
            store.get, CredentialReference.parse(connection.refresh_token_credential_ref)
        )
        if not client_secret or not refresh_token:
            raise CredentialStoreError("Gmail authorization is unavailable")
        async with httpx.AsyncClient(timeout=20) as client:
            refreshed = await client.post(
                "https://oauth2.googleapis.com/token",
                data={
                    "client_id": connection.client_id,
                    "client_secret": client_secret,
                    "refresh_token": refresh_token,
                    "grant_type": "refresh_token",
                },
            )
            refreshed.raise_for_status()
            access_token = refreshed.json().get("access_token")
            if not access_token:
                raise ValueError("gmail_access_token_missing")
            send_started = True
            response = await client.post(
                "https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
                headers={"Authorization": f"Bearer {access_token}"},
                json={"raw": raw_message},
            )
            if response.status_code >= 500:
                email_record.send_status = "unknown"
                email_record.send_error_code = "gmail_result_ambiguous"
                await db.commit()
                return GmailSendResponse(status="unknown", error="gmail_result_ambiguous")
            if response.status_code >= 400:
                email_record.send_status = "failed"
                email_record.send_error_code = "gmail_rejected"
                await db.commit()
                return GmailSendResponse(status="failed", error="gmail_rejected")
            result = response.json()
            email_record.send_status = "sent"
            email_record.sent_at = datetime.now(timezone.utc)
            email_record.sent_from_email = connection.email
            email_record.gmail_message_id = result.get("id")
            await db.commit()
            return GmailSendResponse(
                status="sent", sent_at=email_record.sent_at,
                sent_from_email=connection.email, gmail_message_id=email_record.gmail_message_id,
            )
    except httpx.TimeoutException:
        email_record.send_status = "unknown" if send_started else "failed"
        email_record.send_error_code = "gmail_result_ambiguous" if send_started else "gmail_authorization_timeout"
        await db.commit()
        return GmailSendResponse(status=email_record.send_status, error=email_record.send_error_code)
    except httpx.HTTPStatusError as error:
        email_record.send_status = "failed"
        if send_started and error.response.status_code >= 500:
            email_record.send_status = "unknown"
        email_record.send_error_code = "gmail_result_ambiguous" if email_record.send_status == "unknown" else "gmail_authorization_failed"
        await db.commit()
        return GmailSendResponse(status=email_record.send_status, error=email_record.send_error_code)
    except CredentialStoreError:
        email_record.send_status = "failed"
        email_record.send_error_code = "gmail_credentials_unavailable"
        await db.commit()
        return GmailSendResponse(status="failed", error="gmail_credentials_unavailable")
    except httpx.TransportError:
        email_record.send_status = "unknown" if send_started else "failed"
        email_record.send_error_code = "gmail_result_ambiguous" if send_started else "gmail_authorization_unavailable"
        await db.commit()
        return GmailSendResponse(status=email_record.send_status, error=email_record.send_error_code)
    except Exception:
        email_record.send_status = "failed"
        email_record.send_error_code = "gmail_send_failed"
        await db.commit()
        return GmailSendResponse(status="failed", error="gmail_send_failed")


# --- Job Analysis ("Analisar uma vaga") ---


@router.post("/job-analysis/analyze", response_model=AnalyzeJobResponse)
async def analyze_job(
    request: AnalyzeJobRequest,
    db: AsyncSession = Depends(get_db),
):
    if len(request.job_description.strip()) < 50:
        raise HTTPException(status_code=422, detail="A descrição da vaga deve ter pelo menos 50 caracteres.")

    job_url = (request.job_url or "").strip() or None
    if job_url and not re.match(r"^https?://", job_url):
        raise HTTPException(status_code=422, detail="URL da vaga inválida (use http:// ou https://).")

    task_id = await start_job_analysis_task(db, {
        "job_description": request.job_description.strip(),
        "job_url": job_url,
    })
    return AnalyzeJobResponse(task_id=task_id, status="pending")


@router.get("/job-analysis/analyze/{task_id}", response_model=TaskStatusResponse)
async def get_job_analysis_status(task_id: str, db: AsyncSession = Depends(get_db)):
    task = await db.get(GenerationTask, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    if task.status == PostStatus.FAILED:
        raise HTTPException(status_code=500, detail=task.error or "Analysis failed")
    if task.status == PostStatus.CANCELLED:
        raise HTTPException(status_code=409, detail="Task was cancelled")
    return TaskStatusResponse(
        task_id=task.id,
        status=task.status.value,
        current_step=task.current_step,
        progress=task.progress,
        result=task.result,
        error=task.error,
    )


@router.get("/job-analysis/analyze/{task_id}/events")
async def job_analysis_events(task_id: str, request: Request):
    return await _stream_task_events(task_id, request)


@router.post("/job-analysis/analyze/{task_id}/cancel")
async def cancel_job_analysis(task_id: str, db: AsyncSession = Depends(get_db)):
    task = await db.get(GenerationTask, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    if task.status in [PostStatus.COMPLETED, PostStatus.FAILED, PostStatus.CANCELLED]:
        raise HTTPException(status_code=400, detail="Task already finished")
    task.status = PostStatus.CANCELLED
    await notify_task_event(db, _task_event_payload(task))
    await db.commit()
    await AuditService.log_event(
        db=db,
        event_type="job_analysis_cancelled",
        event_category="job_analysis",
        action="cancel",
        status="cancelled",
        resource_type="job_analysis",
        resource_id=task_id,
        message=f"Job analysis cancelled for task {task_id}",
    )
    return {"message": "Generation cancelled"}


@router.get("/job-analysis/history", response_model=JobAnalysisHistoryResponse)
async def list_job_analysis_history(
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=50),
    search: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
):
    items, total = await JobAnalysisRepository.list_history(
        db, page=page, page_size=page_size, search=search
    )
    return JobAnalysisHistoryResponse(
        items=[JobAnalysisHistoryItem.model_validate(item) for item in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/job-analysis/history/{analysis_id}", response_model=JobAnalysisDetail)
async def get_job_analysis_detail(analysis_id: str, db: AsyncSession = Depends(get_db)):
    analysis = await JobAnalysisRepository.get_by_id(db, analysis_id)
    if not analysis:
        raise HTTPException(status_code=404, detail="Job analysis not found")

    result = dict(analysis.result or {})
    return JobAnalysisDetail(
        id=analysis.id,
        job_description=analysis.job_description,
        job_url=analysis.job_url,
        task_id=analysis.task_id,
        created_at=analysis.created_at,
        **result,
    )


@router.delete("/job-analysis/history/{analysis_id}")
async def delete_job_analysis_history(analysis_id: str, db: AsyncSession = Depends(get_db)):
    analysis = await db.get(JobAnalysis, analysis_id)
    if not analysis:
        raise HTTPException(status_code=404, detail="Job analysis not found")
    await JobAnalysisRepository.delete(db, analysis)
    return {"message": "Deleted"}


# --- Jobs ("Análise de candidatura") ---


async def _stream_task_events(task_id: str, request: Request):
    """Stream task progress by polling SQLite, without PostgreSQL LISTEN."""
    async with AsyncSessionLocal() as db:
        task = await db.get(GenerationTask, task_id)
        if not task:
            raise HTTPException(status_code=404, detail="Task not found")
        initial = _task_event_payload(task)

    def sse(data: dict) -> str:
        return f"data: {json.dumps(data, ensure_ascii=False)}\n\n"

    async def stream():
        last = initial
        last_ping = asyncio.get_running_loop().time()
        yield sse(last)
        if last["status"] in TERMINAL_STATUSES:
            return

        while not await request.is_disconnected():
            await asyncio.sleep(0.5)
            async with AsyncSessionLocal() as db:
                task_now = await db.get(GenerationTask, task_id)
            if task_now is None:
                return

            current = _task_event_payload(task_now)
            if current != last:
                yield sse(current)
                last = current
                if last["status"] in TERMINAL_STATUSES:
                    return
                last_ping = asyncio.get_running_loop().time()
                continue

            now = asyncio.get_running_loop().time()
            if now - last_ping >= 15:
                yield ": ping\n\n"
                last_ping = now

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/jobs/analyze", response_model=JobsAnalyzeResponse)
async def jobs_analyze(request: JobsAnalyzeRequest, db: AsyncSession = Depends(get_db)):
    """Análise de candidatura: estrutura a vaga, consulta o RAG (currículo),
    avalia compatibilidade com evidências, sugere respostas para as
    perguntas da aplicação e estima pretensão salarial."""
    description = request.description.strip()
    if len(description) < 50:
        raise HTTPException(status_code=422, detail="A descrição da vaga deve ter pelo menos 50 caracteres.")

    job_url = (request.job_url or "").strip() or None
    if job_url and not re.match(r"^https?://", job_url):
        raise HTTPException(status_code=422, detail="URL da vaga inválida (use http:// ou https://).")

    task_id = await start_job_application_task(db, {
        "description": description,
        "title": (request.title or "").strip() or None,
        "company": (request.company or "").strip() or None,
        "job_url": job_url,
    })
    return JobsAnalyzeResponse(task_id=task_id, status="pending")


@router.get("/jobs/analyze/{task_id}", response_model=TaskStatusResponse)
async def get_job_application_status(task_id: str, db: AsyncSession = Depends(get_db)):
    task = await db.get(GenerationTask, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    if task.status == PostStatus.FAILED:
        raise HTTPException(status_code=500, detail=task.error or "Analysis failed")
    if task.status == PostStatus.CANCELLED:
        raise HTTPException(status_code=409, detail="Task was cancelled")
    return TaskStatusResponse(
        task_id=task.id,
        status=task.status.value,
        current_step=task.current_step,
        progress=task.progress,
        result=task.result,
        error=task.error,
    )


@router.get("/jobs/analyze/{task_id}/events")
async def job_application_events(task_id: str, request: Request):
    """Stream SSE com o progresso da análise de candidatura."""
    return await _stream_task_events(task_id, request)


@router.post("/jobs/analyze/{task_id}/cancel")
async def cancel_job_application(task_id: str, db: AsyncSession = Depends(get_db)):
    task = await db.get(GenerationTask, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    if task.status in [PostStatus.COMPLETED, PostStatus.FAILED, PostStatus.CANCELLED]:
        raise HTTPException(status_code=400, detail="Task already finished")
    task.status = PostStatus.CANCELLED
    await notify_task_event(db, _task_event_payload(task))
    await db.commit()
    return {"message": "Generation cancelled"}


@router.get("/jobs/history", response_model=JobApplicationHistoryResponse)
async def list_job_application_history(
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=50),
    search: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
):
    items, total = await JobApplicationRepository.list_history(
        db, page=page, page_size=page_size, search=search
    )
    return JobApplicationHistoryResponse(
        items=[JobApplicationHistoryItem.model_validate(item) for item in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/jobs/history/{analysis_id}", response_model=JobApplicationDetail)
async def get_job_application_detail(analysis_id: str, db: AsyncSession = Depends(get_db)):
    analysis = await JobApplicationRepository.get_by_id(db, analysis_id)
    if not analysis:
        raise HTTPException(status_code=404, detail="Job application analysis not found")

    result = dict(analysis.result or {})
    return JobApplicationDetail(
        id=analysis.id,
        description=analysis.job_description,
        job_url=analysis.job_url,
        task_id=analysis.task_id,
        created_at=analysis.created_at,
        **result,
    )


@router.delete("/jobs/history/{analysis_id}")
async def delete_job_application_history(analysis_id: str, db: AsyncSession = Depends(get_db)):
    analysis = await JobApplicationRepository.get_by_id(db, analysis_id)
    if not analysis:
        raise HTTPException(status_code=404, detail="Job application analysis not found")
    await JobApplicationRepository.delete(db, analysis)
    return {"message": "Deleted"}


# --- Candidate Profile (dados determinísticos do candidato) ---
_resume_upload_lock = asyncio.Lock()


async def _get_or_create_candidate_profile(db: AsyncSession):
    """Settings + perfil do candidato (singleton), criando se necessário —
    mesmo padrão dos antigos endpoints /profile."""
    settings = await AppSettingsRepository.get(db)
    if not settings:
        settings = AppSettings(id=str(uuid.uuid4()))
        db.add(settings)
        await db.commit()
    profile = await CandidateProfileRepository.get_or_create(db, settings.id)
    return profile


@router.get("/candidate-profile", response_model=CandidateProfileResponse)
async def get_candidate_profile(db: AsyncSession = Depends(get_db)):
    """Perfil estruturado do candidato — leitura determinística (sem RAG,
    sem LLM). Perfil inexistente retorna um perfil vazio (nulls), com
    shape estável para a futura extensão de navegador."""
    profile = await _get_or_create_candidate_profile(db)
    return CandidateProfileResponse(**profile_to_dict(profile))


async def _save_candidate_resume(db: AsyncSession, metadata: dict):
    committed = False
    try:
        async with _resume_upload_lock:
            profile = await _get_or_create_candidate_profile(db)
            previous = profile.resume_file
            profile.resume_file = metadata
            await db.commit()
            committed = True
            await db.refresh(profile)
    finally:
        await asyncio.to_thread(remove_resume, previous if committed else metadata)
    return CandidateProfileResponse(**profile_to_dict(profile))


@router.post("/candidate-profile/resume", response_model=CandidateProfileResponse)
async def upload_candidate_resume(file: UploadFile = File(...), db: AsyncSession = Depends(get_db)):
    raw = await file.read(MAX_DOCUMENT_BYTES + 1)
    metadata = await asyncio.to_thread(store_resume, file.filename or "resume", raw)
    return await _save_candidate_resume(db, metadata)


@router.post("/candidate-profile/resume/from-document", response_model=CandidateProfileResponse)
async def reuse_candidate_resume(request: CandidateProfileExtractionRequest, db: AsyncSession = Depends(get_db)):
    document = await db.get(RagDocumentRecord, request.document_id)
    if document is None:
        raise HTTPException(404, "O currículo cadastrado não foi encontrado.")
    metadata = await asyncio.to_thread(registered_resume, document.title, document.content, document.id, document.original_file)
    return await _save_candidate_resume(db, metadata)


@router.get("/candidate-profile/resume")
async def get_candidate_resume(resume_id: str, offset: int = Query(0, ge=0), db: AsyncSession = Depends(get_db)):
    profile = await _get_or_create_candidate_profile(db)
    return await asyncio.to_thread(resume_chunk, profile.resume_file, resume_id, offset)


@router.post(
    "/candidate-profile/extract",
    response_model=CandidateProfileExtractionResponse,
)
async def extract_candidate_profile_from_resume(
    request: CandidateProfileExtractionRequest,
    db: AsyncSession = Depends(get_db),
):
    """Extract editable profile suggestions from one locally stored resume.

    This endpoint only returns suggestions. It does not update the saved
    candidate profile; the desktop UI requires the user to review and save.
    """
    document = await rag_service.get_document_content(request.document_id, db)
    if document is None:
        raise HTTPException(status_code=404, detail="resume_document_not_found")
    content = (document.get("content") or "").strip()
    if not content:
        raise HTTPException(status_code=422, detail="resume_content_empty")
    if len(content) > MAX_RESUME_EXTRACTION_CHARS:
        raise HTTPException(status_code=413, detail="resume_content_too_long")

    try:
        settings = await AppSettingsRepository.get_for_use(db)
        if settings is None:
            raise HTTPException(status_code=503, detail="provider_missing_credentials")
        llm = LLMService.create_llm(settings)
        return await extract_candidate_profile(content, llm)
    except HTTPException:
        raise
    except ValueError as exc:
        if str(exc) == "candidate_profile_extraction_invalid":
            raise HTTPException(
                status_code=502,
                detail="candidate_profile_extraction_invalid",
            ) from None
        raise _provider_http_error(exc) from exc
    except Exception as exc:
        raise _provider_http_error(exc) from exc


@router.post("/candidate-profile", response_model=CandidateProfileResponse)
async def create_candidate_profile(
    request: CandidateProfileUpdate,
    db: AsyncSession = Depends(get_db),
):
    """Cria/atualiza o perfil (upsert). Grupos presentes substituem o
    grupo inteiro; grupos ausentes são preservados."""
    profile = await _get_or_create_candidate_profile(db)
    try:
        apply_profile_update(profile, request, partial=False)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    profile = await CandidateProfileRepository.save(db, profile)
    return CandidateProfileResponse(**profile_to_dict(profile))


@router.put("/candidate-profile", response_model=CandidateProfileResponse)
async def update_candidate_profile(
    request: CandidateProfileUpdate,
    db: AsyncSession = Depends(get_db),
):
    """Atualização completa (mesmo upsert do POST): grupos presentes
    substituem o grupo inteiro — campos omitidos dentro do grupo são
    limpos; grupos ausentes são preservados."""
    profile = await _get_or_create_candidate_profile(db)
    try:
        apply_profile_update(profile, request, partial=False)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    profile = await CandidateProfileRepository.save(db, profile)
    return CandidateProfileResponse(**profile_to_dict(profile))


@router.patch("/candidate-profile", response_model=CandidateProfileResponse)
async def patch_candidate_profile(
    request: CandidateProfileUpdate,
    db: AsyncSession = Depends(get_db),
):
    """Atualização parcial: merge campo a campo — apenas os campos
    enviados mudam (null explícito limpa o campo). A pretensão salarial é
    mesclada com a existente e o resultado re-validado (min <= max)."""
    profile = await _get_or_create_candidate_profile(db)
    try:
        apply_profile_update(profile, request, partial=True)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    profile = await CandidateProfileRepository.save(db, profile)
    return CandidateProfileResponse(**profile_to_dict(profile))


@router.post("/autofill/suggestions", response_model=AutofillSuggestionResponse)
async def suggest_autofill_answers(
    request: AutofillSuggestionRequest,
    db: AsyncSession = Depends(get_db),
):
    settings = await AppSettingsRepository.get_for_use(db)
    if settings is None:
        raise HTTPException(status_code=503, detail="provider_missing_credentials")
    profile = await CandidateProfileRepository.get_or_create(db, settings.id)
    try:
        llm = LLMService.create_llm(settings)
        return await suggest_answers(request, profile, settings, llm)
    except Exception as exc:
        raise _provider_http_error(exc) from exc


# --- Audit Logs ---

from trymypost_ai.transport.http.schemas.email_generation import (
    AuditLogResponse, AuditLogListResponse, AuditSummaryResponse,
)
from trymypost_ai.application.services.audit_service import AuditService


@router.get("/audit/logs", response_model=AuditLogListResponse)
async def list_audit_logs(
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
    event_type: Optional[str] = None,
    event_category: Optional[str] = None,
    resource_type: Optional[str] = None,
    resource_id: Optional[str] = None,
    status: Optional[str] = None,
    start_date: Optional[datetime] = None,
    end_date: Optional[datetime] = None,
    correlation_id: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
):
    items, total = await AuditService.get_audit_logs(
        db=db,
        page=page,
        page_size=page_size,
        event_type=event_type,
        event_category=event_category,
        resource_type=resource_type,
        resource_id=resource_id,
        status=status,
        start_date=start_date,
        end_date=end_date,
        correlation_id=correlation_id,
    )
    return AuditLogListResponse(
        items=[AuditLogResponse.model_validate(item) for item in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/audit/logs/{log_id}", response_model=AuditLogResponse)
async def get_audit_log(log_id: str, db: AsyncSession = Depends(get_db)):
    log = await AuditService.get_audit_log_by_id(db, log_id)
    if not log:
        raise HTTPException(status_code=404, detail="Audit log not found")
    return AuditLogResponse.model_validate(log)


@router.get("/audit/summary", response_model=AuditSummaryResponse)
async def get_audit_summary(
    start_date: Optional[datetime] = None,
    end_date: Optional[datetime] = None,
    db: AsyncSession = Depends(get_db),
):
    summary = await AuditService.get_audit_summary(db, start_date, end_date)
    return AuditSummaryResponse(**summary)
