import json
import time
import uuid
from datetime import datetime, timezone
from typing import Dict, Any, Optional, List, Tuple

from sqlalchemy.ext.asyncio import AsyncSession

from langchain_core.prompts import PromptTemplate
from langchain_core.output_parsers import StrOutputParser

from trymypost_ai.infrastructure.db.session import AsyncSessionLocal
from trymypost_ai.infrastructure.db.models.post import GenerationTask, PostStatus
from trymypost_ai.infrastructure.db.models.email_generation import EmailGeneration
from trymypost_ai.infrastructure.db.repositories.email_generation_repository import EmailGenerationRepository
from trymypost_ai.application.services.llm_service import LLMService
from trymypost_ai.application.services.llm_retry import invoke_with_rate_limit_retry
from trymypost_ai.application.services.usage_service import UsageTracker
from trymypost_ai.application.tasks.task_events import (
    TaskCancelledError,
    build_task_payload,
    notify_task_event,
)
from trymypost_ai.application.prompts import get_prompt
from trymypost_ai.integrations.search.search_service import run_with_web_search
from trymypost_ai.application.services.audit_service import AuditService
from trymypost_ai.infrastructure.provider_errors import classify_provider_error
from trymypost_ai.application.services.candidate_context_service import (
    _parse_json,
    build_job_aligned_queries,
    ensure_resume_available,
    extract_candidate_data,
    format_evidence_pool,
    retrieve_candidate_evidence,
)
import re


# _parse_json moved to candidate_context_service (shared by both pipelines);
# re-exported above so existing importers keep working.


async def _set_task_state(
    db: AsyncSession,
    task_id: str,
    *,
    status=None,
    step: Optional[str] = None,
    progress: Optional[int] = None,
    error: Optional[str] = None,
) -> None:
    """Atualiza a linha da task e registra o novo estado (o progresso é lido por polling).

    Se a task foi cancelada pelo usuário durante o processamento, levanta
    TaskCancelledError: o pipeline aborta no próximo limite de passo e o
    status CANCELLED é preservado (nunca sobrescrito)."""
    task = await db.get(GenerationTask, task_id)
    if task is None:
        return
    if task.status == PostStatus.CANCELLED:
        raise TaskCancelledError(task_id)
    if status is not None:
        task.status = status
    if step is not None:
        task.current_step = step
    if progress is not None:
        task.progress = progress
    if error is not None:
        task.error = error
    await notify_task_event(
        db,
        build_task_payload(
            task_id,
            task.status,
            current_step=task.current_step,
            progress=task.progress,
            error=task.error,
        ),
    )
    await db.commit()


def _should_research(extracted_info: Dict[str, Any]) -> Tuple[bool, List[str]]:
    """Determine if Tavily research is needed and what fields are missing."""
    missing = []

    # Critical fields that trigger research if missing
    if not extracted_info.get("company_name"):
        missing.append("company_name")
    if not extracted_info.get("recruiter_email"):
        missing.append("recruiter_email")
    if not extracted_info.get("job_title"):
        missing.append("job_title")

    # Salary expectation ambiguity
    salary_req = extracted_info.get("salary_expectation_required")
    if salary_req is None:
        missing.append("salary_expectation_required")

    return len(missing) > 0, missing


def _rate_limit_feedback(task_id: str, description: str):
    """Callback de retry que informa o usuário em tempo real via SSE.

    Se a task foi cancelada durante a espera de rate limit, levanta
    TaskCancelledError — o pipeline aborta imediatamente em vez de
    continuar gastando retries numa task morta."""
    async def on_retry(attempt: int, max_retries: int, wait: float) -> None:
        async with AsyncSessionLocal() as sdb:
            task = await sdb.get(GenerationTask, task_id)
            if task is None:
                return
            if task.status == PostStatus.CANCELLED:
                raise TaskCancelledError(task_id)
            task.current_step = (
                f"Limite de uso da API de IA atingido ({description}). "
                f"Aguardando {wait:.0f}s para nova tentativa ({attempt}/{max_retries})..."
            )[:100]
            await notify_task_event(
                sdb,
                build_task_payload(
                    task_id,
                    task.status,
                    current_step=task.current_step,
                    progress=task.progress,
                    error=task.error,
                ),
            )
            await sdb.commit()
    return on_retry


async def _run_job_analysis(
    llm,
    job_description: str,
    tavily_api_key: Optional[str],
    tracker: Optional[UsageTracker],
    task_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Step 1: Analyze job description and extract structured info."""
    if tracker:
        tracker.set_step("job_analysis")
    run_config = {"callbacks": [tracker]} if tracker else None

    prompt_data = get_prompt("email_analyzer")
    if not prompt_data:
        return {}

    template = prompt_data.get("template", "")
    input_variables = prompt_data.get("input_variables", ["job_description"])

    prompt = PromptTemplate(template=template, input_variables=input_variables)
    chain = prompt | llm | StrOutputParser()

    raw = await invoke_with_rate_limit_retry(
        lambda: chain.ainvoke({"job_description": job_description}, config=run_config),
        description="job analysis",
        on_retry=_rate_limit_feedback(task_id, "análise da vaga") if task_id else None,
    )

    parsed = _parse_json(raw)
    if isinstance(parsed, dict):
        return parsed
    return {}


async def _run_tavily_research(
    llm,
    job_description: str,
    missing_fields: List[str],
    extracted_info: Dict[str, Any],
    tavily_api_key: Optional[str],
    tracker: Optional[UsageTracker],
) -> Dict[str, Any]:
    """Step 2: Run Tavily research for missing fields."""
    if tracker:
        tracker.set_step("tavily_research")
    run_config = {"callbacks": [tracker]} if tracker else None

    prompt_data = get_prompt("email_tavily_researcher")
    if not prompt_data:
        return {}

    template = prompt_data.get("template", "")
    input_variables = prompt_data.get("input_variables", ["job_description", "missing_fields", "extracted_info"])

    prompt = PromptTemplate(template=template, input_variables=input_variables)

    missing_str = ", ".join(missing_fields)
    extracted_str = json.dumps(extracted_info, ensure_ascii=False)

    raw = await run_with_web_search(
        llm,
        prompt.format(
            job_description=job_description,
            missing_fields=missing_str,
            extracted_info=extracted_str,
        ),
        api_key=tavily_api_key,
        max_tool_calls=3,
        config=run_config,
    )

    parsed = _parse_json(raw)
    if isinstance(parsed, dict):
        return parsed
    return {}


def _merge_info(original: Dict[str, Any], researched: Dict[str, Any]) -> Dict[str, Any]:
    """Merge researched info into original, preferring researched for missing fields."""
    merged = original.copy()
    for key, value in researched.items():
        if value and (not merged.get(key) or key == "salary_expectation_required"):
            merged[key] = value
    return merged


def _build_contact_signature(candidate_data: Dict[str, Any]) -> str:
    """Build the closing signature block from non-empty candidate fields
    extracted from the resume (knowledge base).

    Garantia: nome + contatos SEMPRE entram no e-mail final, independente
    de o LLM ter os incluído ou não.
    """
    name = (candidate_data.get("full_name") or "").strip()
    lines = []
    if name:
        lines.append(name)
    for field in ("phone_or_whatsapp", "linkedin_url", "github_url"):
        value = (candidate_data.get(field) or "").strip()
        if value:
            lines.append(value)
    if not lines:
        return ""
    return "\n\nAtenciosamente,\n\n" + "\n".join(lines)


def _apply_signature(body: str, candidate_data: Dict[str, Any]) -> str:
    """Append the deterministic signature if not already present."""
    signature = _build_contact_signature(candidate_data)
    if not signature:
        return body
    cleaned = body.strip()
    if signature in cleaned:
        return cleaned
    # Remove qualquer fechamento solto do LLM ('Atenciosamente,') para não duplicar
    cleaned = re.sub(r"atenciosamente[,!.\u2026]*\s*$", "", cleaned, flags=re.IGNORECASE).strip()
    return cleaned + signature


async def _run_email_generation(
    llm,
    job_description: str,
    merged_info: Dict[str, Any],
    candidate_data: Dict[str, Any],
    evidence_pool: List[Dict[str, Any]],
    salary_expectation_required: bool,
    tracker: Optional[UsageTracker],
    global_guidelines: Optional[str] = None,
    task_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Step 3: Generate the email using appropriate template."""
    if tracker:
        tracker.set_step("email_generation")
    run_config = {"callbacks": [tracker]} if tracker else None

    prompt_data = get_prompt("email_generator")
    if not prompt_data:
        return {}

    template = prompt_data.get("template", "")
    input_variables = prompt_data.get("input_variables", [
        "job_description", "extracted_info", "full_name", "phone_or_whatsapp",
        "linkedin_url", "github_url", "salary_expectation_required",
        "job_title", "recruiter_name", "key_requirements", "technologies",
        "candidate_evidence", "salary_expectation", "global_guidelines",
    ])

    prompt = PromptTemplate(template=template, input_variables=input_variables)
    chain = prompt | llm | StrOutputParser()

    # Determine recruiter name or fallback
    recruiter_name_or_team = merged_info.get("recruiter_name") or "Time de Seleção"

    extracted_str = json.dumps(merged_info, ensure_ascii=False)

    raw = await invoke_with_rate_limit_retry(
        lambda: chain.ainvoke({
            "job_description": job_description,
            "extracted_info": extracted_str,
            "full_name": candidate_data.get("full_name") or "",
            "phone_or_whatsapp": candidate_data.get("phone_or_whatsapp") or "",
            "linkedin_url": candidate_data.get("linkedin_url") or "",
            "github_url": candidate_data.get("github_url") or "",
            "salary_expectation_required": str(salary_expectation_required).lower(),
            "job_title": merged_info.get("job_title", "Vaga"),
            "recruiter_name": merged_info.get("recruiter_name", ""),
            "recruiter_name_or_team": recruiter_name_or_team,
            "key_requirements": merged_info.get("key_requirements", []),
            "technologies": merged_info.get("technologies", []),
            "candidate_evidence": format_evidence_pool(evidence_pool),
            "salary_expectation": candidate_data.get("salary_expectation") or "",
            "global_guidelines": (global_guidelines or "").strip() or "(nenhuma)",
        }, config=run_config),
        description="email generation",
        on_retry=_rate_limit_feedback(task_id, "geração do e-mail") if task_id else None,
    )

    parsed = _parse_json(raw)
    if isinstance(parsed, dict):
        return parsed
    return {}


async def run_email_generation_pipeline(
    task_id: str,
    input_data: Dict[str, Any],
) -> None:
    """Run the complete email generation pipeline."""
    start_time = time.time()
    correlation_id = str(uuid.uuid4())

    async with AsyncSessionLocal() as db:
        try:
            # Mensagem re-entregue (worker reiniciou no meio do processamento)?
            # Se a task já está em estado terminal, não reprocessa.
            existing = await db.get(GenerationTask, task_id)
            if existing and existing.status in (
                PostStatus.COMPLETED,
                PostStatus.FAILED,
                PostStatus.CANCELLED,
            ):
                return

            await _set_task_state(
                db, task_id, status=PostStatus.PROCESSING, step="Starting...", progress=5
            )

            settings = await LLMService.get_settings(db)
            llm = LLMService.create_llm(settings)
            tracker = UsageTracker(settings.provider, settings.model_name)

            job_description = input_data.get("job_description", "")
            if not job_description:
                raise ValueError("Job description is required")

            # Audit: Log email generation started
            await AuditService.log_email_generation_started(
                db=db,
                task_id=task_id,
                job_description=job_description,
                correlation_id=correlation_id,
            )
            pipeline_start_time = time.time()

            # Step 1: Analyze job description
            await _set_task_state(db, task_id, step="Analyzing job description...", progress=15)
            extracted_info = await _run_job_analysis(llm, job_description, settings.tavily_api_key, tracker, task_id=task_id)

            # Step 2: Check if research needed
            await _set_task_state(db, task_id, step="Checking if research needed...", progress=30)
            needs_research, missing_fields = _should_research(extracted_info)

            tavily_searches = 0
            if needs_research and settings.tavily_api_key:
                await _set_task_state(db, task_id, step="Researching missing information...", progress=45)
                researched_info = await _run_tavily_research(
                    llm, job_description, missing_fields, extracted_info, settings.tavily_api_key, tracker
                )
                extracted_info = _merge_info(extracted_info, researched_info)
                tavily_searches = 1  # Simplified count

            # Step 3: Candidate data from the knowledge base (resume)
            await _set_task_state(db, task_id, step="Checking your resume (knowledge base)...", progress=55)
            await ensure_resume_available(settings)

            await _set_task_state(db, task_id, step="Retrieving candidate data from your resume...", progress=60)
            evidence_pool, _rag_available = await retrieve_candidate_evidence(
                settings,
                extra_queries=build_job_aligned_queries(
                    extracted_info.get("key_requirements"),
                    extracted_info.get("technologies"),
                ),
            )
            candidate_data = await extract_candidate_data(
                llm, evidence_pool, tracker,
                on_retry=_rate_limit_feedback(task_id, "extração de dados do currículo"),
            )

            # Garantia de identidade: sem nome extraído do currículo, o e-mail
            # sai sem assinatura — melhor falhar com mensagem clara.
            if not (candidate_data.get("full_name") or "").strip():
                raise ValueError(
                    "Não foi possível extrair seu nome do currículo cadastrado "
                    "na Base de Conhecimento. Verifique se o documento na "
                    "página Armazenamento contém seu nome completo e tente "
                    "novamente."
                )

            # Step 4: Generate email
            await _set_task_state(db, task_id, step="Generating email...", progress=75)
            salary_required = bool(extracted_info.get("salary_expectation_required", False))
            email_result = await _run_email_generation(
                llm, job_description, extracted_info, candidate_data, evidence_pool, salary_required, tracker,
                global_guidelines=getattr(settings, "guidelines", "") or "",
                task_id=task_id,
            )

            # Validate result
            if not email_result.get("subject") or not email_result.get("body"):
                raise ValueError("Failed to generate valid email")

            # Garante nome + contatos reais do currículo no corpo do e-mail
            email_result["body"] = _apply_signature(email_result["body"], candidate_data)

            # Step 5: Persist results
            await _set_task_state(db, task_id, step="Saving results...", progress=90)

            generation_time_ms = int((time.time() - start_time) * 1000)

            # Create EmailGeneration record
            email_gen_data = {
                "task_id": task_id,
                "job_description": input_data.get("job_description", ""),
                "job_title": extracted_info.get("job_title"),
                "company_name": extracted_info.get("company_name"),
                "recruiter_name": extracted_info.get("recruiter_name"),
                "recruiter_email": extracted_info.get("recruiter_email"),
                "key_requirements": extracted_info.get("key_requirements", []),
                "technologies": extracted_info.get("technologies", []),
                "experience_desired": extracted_info.get("experience_desired", []),
                "location_modality": extracted_info.get("location_modality"),
                "salary_info": extracted_info.get("salary_info"),
                "salary_expectation_required": extracted_info.get("salary_expectation_required", False),
                "recipient_email": email_result.get("recipient_email"),
                "subject": email_result.get("subject"),
                "body": email_result.get("body"),
                "model_used": settings.model_name,
                "tavily_searches_performed": str(tavily_searches),
                "generation_time_ms": str(generation_time_ms),
            }

            email_gen = await EmailGenerationRepository.create(db, email_gen_data)

            # Update GenerationTask
            task = await db.get(GenerationTask, task_id)
            if task:
                task.status = PostStatus.COMPLETED
                task.current_step = 'Completed'
                task.progress = 100
                task.result = {
                    "email_id": email_gen.id,
                    "recipient_email": email_result.get("recipient_email"),
                    "subject": email_result.get("subject"),
                    "body": email_result.get("body"),
                    "extracted_info": extracted_info,
                }
                task.completed_at = datetime.now(timezone.utc)

            # Persist usage records
            for record in tracker.records:
                from trymypost_ai.infrastructure.db.models.post_usage import PostUsage
                db.add(PostUsage(
                    id=str(uuid.uuid4()),
                    post_id=None,
                    task_id=task_id,
                    **record,
                ))

            await notify_task_event(
                db,
                build_task_payload(
                    task_id, task.status,
                    current_step="Completed", progress=100,
                ),
            )
            await db.commit()

            # Audit: Log successful completion
            pipeline_duration_ms = int((time.time() - pipeline_start_time) * 1000)
            await AuditService.log_email_generation_completed(
                db=db,
                task_id=task_id,
                result=email_result,
                duration_ms=pipeline_duration_ms,
                correlation_id=correlation_id,
            )

        except TaskCancelledError:
            # Cancelada pelo usuário mid-pipeline: preserva o status CANCELLED
            # (o endpoint de cancel já notificou o SSE) e não persiste nada.
            import logging
            logging.getLogger(__name__).info(
                f"[Task {task_id}] Email generation cancelled by user mid-pipeline"
            )
            return

        except Exception as exc:
            import logging
            logger = logging.getLogger(__name__)
            error_code = classify_provider_error(exc)
            logger.error("[Task %s] Email generation failed (%s)", task_id, error_code)
            task = await db.get(GenerationTask, task_id)
            if task:
                if task.status == PostStatus.CANCELLED:
                    # Cancelada pelo usuário enquanto a falha acontecia:
                    # preserva o status CANCELLED (nunca vira FAILED).
                    logging.getLogger(__name__).info(
                        f"[Task {task_id}] Task was cancelled by user; keeping CANCELLED status"
                    )
                    return
                task.status = PostStatus.FAILED
                task.current_step = 'Generation failed'
                task.progress = 0
                task.error = error_code
                task.completed_at = datetime.now(timezone.utc)
                await notify_task_event(
                    db,
                    build_task_payload(
                        task_id, task.status,
                        current_step=task.current_step,
                        progress=task.progress,
                        error=task.error,
                    ),
                )
                await db.commit()

            # Audit: Log failure
            pipeline_duration_ms = int((time.time() - pipeline_start_time) * 1000)
            await AuditService.log_email_generation_failed(
                db=db,
                task_id=task_id,
                error=error_code,
                duration_ms=pipeline_duration_ms,
                correlation_id=correlation_id,
            )
