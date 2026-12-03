"""Pipeline de Análise de Candidatura ("Analisar vaga" para aplicação).

Fluxo (executado pelo worker job-application-worker):
  1. Extração estruturada da vaga (LLM)       — job_application_extraction.yaml
     (job, requisitos obrigatórios/desejáveis, tecnologias e perguntas
     que a candidatura pede para responder)
  2. Contexto do candidato via RAG            — job_context_service.build_job_context
     (DETERMINÍSTICO: matched/unmatched por evidência textual + buckets
     por categoria; nenhum LLM nesta etapa)
  3. Análise de compatibilidade (LLM)        — job_compatibility.yaml
     (senioridade percebida, aderência estimada, pontos de atenção)
  4. Respostas das perguntas (LLM por lote)  — job_question_answerer.yaml
     (recuperação RAG direcionada por pergunta + resposta fundamentada
     APENAS nas evidências; sem contexto → sufficient_context=false)
  5. Pretensão salarial (LLM)                — job_salary.yaml
     (faixa da vaga + senioridade + pretensão declarada no currículo;
     sem dados → range nulo + confidence "low")
  6. Persistência em job_application_analyses + resultado na task

matched/unmatched e matching_skills são determinísticos (etapa RAG) — o
LLM nunca decide se o candidato "tem" um requisito sem evidência escrita.
Reutiliza as abstrações do pipeline de e-mail (_set_task_state,
_rate_limit_feedback, _parse_json), o vector store existente e o
job_context_service preparado na etapa anterior. Nenhuma infraestrutura
paralela é criada.
"""
import json
import logging
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from langchain_core.prompts import PromptTemplate
from langchain_core.output_parsers import StrOutputParser

from trymypost_ai.infrastructure.db.session import AsyncSessionLocal
from trymypost_ai.infrastructure.db.models.post import GenerationTask, PostStatus
from trymypost_ai.infrastructure.db.repositories.job_application_repository import JobApplicationRepository
from trymypost_ai.infrastructure.db.repositories.candidate_profile_repository import CandidateProfileRepository
from trymypost_ai.transport.http.schemas.job_application import JobApplicationResult
from trymypost_ai.domain import rag_metadata
from trymypost_ai.application.rag import service as rag_service
from trymypost_ai.application.services import candidate_profile_service, job_context_service
from trymypost_ai.application.services.llm_service import LLMService
from trymypost_ai.application.services.llm_retry import invoke_with_rate_limit_retry
from trymypost_ai.application.services.usage_service import UsageTracker
from trymypost_ai.application.tasks.task_events import build_task_payload, notify_task_event
from trymypost_ai.application.prompts import get_prompt
from trymypost_ai.application.services.audit_service import AuditService
from trymypost_ai.infrastructure.provider_errors import classify_provider_error
from trymypost_ai.application.services.email_pipeline_service import (
    _set_task_state,
    _rate_limit_feedback,
    _parse_json,
)

logger = logging.getLogger(__name__)

MAX_QUESTIONS = 10            # teto de perguntas da candidatura respondidas
QUESTION_BATCH_SIZE = 5       # perguntas por chamada de LLM
QUESTION_CONTEXT_K = 4        # chunks recuperados por pergunta
SOURCE_CONTENT_MAX_CHARS = 600  # trecho da fonte preservado na rastreabilidade
MAX_TECHNOLOGIES = 30

# Disclaimers fixos (não gerados por LLM)
FIT_NOTE = (
    "Estimativa baseada apenas nas informações disponíveis na base de "
    "conhecimento no momento da análise — não é uma avaliação objetiva da "
    "capacidade profissional."
)
INSUFFICIENT_ANSWER = (
    "Não há informações suficientes na base de conhecimento para gerar uma "
    "resposta confiável a esta pergunta. Recomendo revisar e complementar "
    "manualmente com experiências reais."
)

CONFIDENCE_LEVELS = {"low", "medium", "high"}

STATED_EXPECTATION_QUERY = (
    "Pretensão salarial, expectativa salarial ou faixa de salário desejada pelo candidato"
)


def _truncate(value: Optional[str], size: int) -> Optional[str]:
    if not value:
        return None
    return str(value)[:size]


def _normalize_confidence(value: Any) -> str:
    s = str(value or "").strip().lower()
    return s if s in CONFIDENCE_LEVELS else "low"


def _normalize_str_list(raw: Any, limit: int) -> List[str]:
    if not isinstance(raw, list):
        return []
    out: List[str] = []
    seen: set = set()
    for item in raw:
        text = str(item or "").strip()
        if text and text.lower() not in seen:
            seen.add(text.lower())
            out.append(text)
        if len(out) >= limit:
            break
    return out


def _normalize_requirements(raw: Any) -> List[Dict[str, Any]]:
    """Normaliza os requisitos extraídos com defaults seguros e dedupe."""
    requirements: List[Dict[str, Any]] = []
    seen: set = set()
    if not isinstance(raw, list):
        return requirements
    for item in raw:
        if not isinstance(item, dict):
            continue
        description = str(item.get("description") or "").strip()
        if not description:
            continue
        key = description.lower()
        if key in seen:
            continue
        seen.add(key)
        required = item.get("required")
        requirements.append({
            "description": description,
            "technology": item.get("technology") or None,
            "category": str(item.get("category") or "technical").strip().lower(),
            "required": bool(required) if required is not None else True,
            "importance": str(item.get("importance") or "medium").strip().lower(),
        })
    return requirements


def _normalize_salary_range(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    try:
        min_value = int(raw.get("min")) if raw.get("min") is not None else None
        max_value = int(raw.get("max")) if raw.get("max") is not None else None
    except (TypeError, ValueError):
        return None
    if min_value is None and max_value is None:
        return None
    currency = str(raw.get("currency") or "BRL").strip()[:10] or "BRL"
    return {"min": min_value, "max": max_value, "currency": currency}


def _normalize_extraction(
    parsed: Dict[str, Any],
    provided_title: Optional[str],
    provided_company: Optional[str],
) -> Tuple[Dict[str, Any], List[Dict[str, Any]], List[str]]:
    """Normaliza a extração da vaga. Título/empresa informados pelo usuário
    prevalecem sobre a extração (são dados diretos, não inferência)."""
    job = parsed.get("job") if isinstance(parsed.get("job"), dict) else {}
    requirements = _normalize_requirements(parsed.get("requirements"))
    questions = _normalize_str_list(parsed.get("questions"), MAX_QUESTIONS)

    job_info = {
        "title": (provided_title or "").strip() or _truncate(job.get("title"), 200),
        "company": (provided_company or "").strip() or _truncate(job.get("company"), 200),
        "seniority": _truncate(job.get("seniority"), 50),
        "work_mode": _truncate(job.get("work_model"), 50),
        "location": _truncate(job.get("location"), 200),
        "contract_type": _truncate(job.get("contract_type"), 100),
        "workload": _truncate(job.get("workload"), 100),
        "experience_required": _truncate(job.get("experience_required"), 200),
        "salary_raw": _truncate(job.get("salary_raw"), 300),
        "salary_range": _normalize_salary_range(job.get("salary_range")),
        "benefits": _normalize_str_list(job.get("benefits"), 20),
        "responsibilities": _normalize_str_list(job.get("responsibilities"), 20),
        "technologies": _normalize_str_list(job.get("technologies"), MAX_TECHNOLOGIES),
    }
    return job_info, requirements, questions


async def _invoke_prompt(
    prompt_name: str,
    variables: Dict[str, Any],
    llm,
    tracker,
    task_id: str,
    description: str,
) -> Any:
    """Executa um prompt YAML com o LLM (retry de rate limit + feedback SSE)."""
    prompt_data = get_prompt(prompt_name)
    if not prompt_data:
        return None
    prompt = PromptTemplate(
        template=prompt_data.get("template", ""),
        input_variables=prompt_data.get("input_variables", []),
    )
    chain = prompt | llm | StrOutputParser()
    run_config = {"callbacks": [tracker]} if tracker else None
    raw = await invoke_with_rate_limit_retry(
        lambda: chain.ainvoke(variables, config=run_config),
        description=description,
        on_retry=_rate_limit_feedback(task_id, description) if task_id else None,
    )
    return _parse_json(raw)


async def _run_extraction(
    llm,
    description: str,
    job_url: Optional[str],
    provided_title: Optional[str],
    provided_company: Optional[str],
    tracker,
    task_id: str,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]], List[str]]:
    """Step 1: extração estruturada da vaga (+ perguntas da candidatura)."""
    parsed = await _invoke_prompt(
        "job_application_extraction",
        {
            "job_description": description,
            "job_url": job_url or "(not provided)",
            "provided_title": provided_title or "(not provided)",
            "provided_company": provided_company or "(not provided)",
        },
        llm, tracker, task_id, "extração da vaga",
    )
    if not isinstance(parsed, dict):
        parsed = {}
    return _normalize_extraction(parsed, provided_title, provided_company)


def _all_context_items(job_context: Dict[str, Any]) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    for bucket in job_context_service.BUCKET_NAMES:
        items.extend(job_context.get(bucket) or [])
    return items


def _compute_matching_skills(
    job_technologies: List[str],
    candidate_items: List[Dict[str, Any]],
) -> List[str]:
    """Tecnologias da vaga com evidência textual no currículo (determinístico).

    Sem LLM: uma tecnologia só entra aqui se requirement_matches_text
    encontrar evidência escrita em algum chunk recuperado.
    """
    skills: List[str] = []
    if not job_technologies or not candidate_items:
        return skills
    for technology in job_technologies:
        for item in candidate_items:
            technologies = item.get("technologies") or []
            if rag_metadata.requirement_matches_text(
                technology, item.get("content") or "", technologies
            ):
                skills.append(technology)
                break
    return skills


async def _run_compatibility(
    llm,
    job_info: Dict[str, Any],
    requirements: List[Dict[str, Any]],
    job_context: Dict[str, Any],
    candidate_profile_json: str,
    tracker,
    task_id: str,
) -> Dict[str, Any]:
    """Step 3: análise de compatibilidade (senioridade percebida, aderência
    estimada, pontos de atenção). matched/unmatched/matching_skills são
    determinísticos e não vêm desta chamada. O perfil do candidato entra
    como fatos declarados (cargo desejado, pretensão, disponibilidade,
    localização) — sem dados de contato (privacidade)."""
    parsed = await _invoke_prompt(
        "job_compatibility",
        {
            "job_json": json.dumps(job_info, ensure_ascii=False),
            "requirements_json": json.dumps(requirements, ensure_ascii=False),
            "candidate_context_json": json.dumps(job_context, ensure_ascii=False),
            "candidate_profile_json": candidate_profile_json,
        },
        llm, tracker, task_id, "análise de compatibilidade",
    )
    return parsed if isinstance(parsed, dict) else {}


def _normalize_points_of_attention(raw: Any) -> List[Dict[str, Any]]:
    points: List[Dict[str, Any]] = []
    if not isinstance(raw, list):
        return points
    for item in raw:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        if not title:
            continue
        points.append({
            "title": title[:200],
            "description": _truncate(item.get("description"), 600),
            "severity": str(item.get("severity") or "medium").strip().lower()[:20],
        })
        if len(points) >= 5:
            break
    return points


async def _retrieve_question_context(question: str, settings) -> List[Dict[str, Any]]:
    try:
        return await rag_service.search(question, app_settings=settings, k=QUESTION_CONTEXT_K)
    except Exception:
        logger.warning(
            "RAG: falha ao recuperar contexto para pergunta '%s'", question[:80], exc_info=True
        )
        return []


def _question_context_blocks(matches: List[Dict[str, Any]]) -> str:
    if not matches:
        return "(no evidence found in the knowledge base for this question)"
    return "\n".join(
        f"[S{i}] (fonte: {m.get('title') or 'documento'}) "
        f"{(m.get('content') or '').strip()[:SOURCE_CONTENT_MAX_CHARS]}"
        for i, m in enumerate(matches, 1)
    )


def _sources_from_matches(matches: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Fontes rastreáveis: os chunks fornecidos ao LLM para esta pergunta."""
    sources: List[Dict[str, Any]] = []
    for match in matches:
        metadata = match.get("metadata") or {}
        if not isinstance(metadata, dict):
            metadata = {}
        sources.append({
            "type": metadata.get("type") or "other",
            "content": (match.get("content") or "").strip()[:SOURCE_CONTENT_MAX_CHARS],
            "document_title": match.get("title"),
            "section": metadata.get("section"),
            "relevance": round(float(match.get("score") or 0.0), 4),
        })
    return sources


def _job_context_for_answers(
    job_info: Dict[str, Any],
    stated_expectation: str,
) -> str:
    context = {
        "title": job_info.get("title"),
        "company": job_info.get("company"),
        "seniority": job_info.get("seniority"),
        "work_model": job_info.get("work_model"),
        "location": job_info.get("location"),
        "salary_range": job_info.get("salary_range"),
        "salary_raw": job_info.get("salary_raw"),
        "candidate_stated_salary_expectation": stated_expectation,
    }
    return json.dumps(context, ensure_ascii=False)


async def _answer_questions(
    llm,
    questions: List[str],
    job_info: Dict[str, Any],
    settings,
    stated_expectation: str,
    tracker,
    task_id: str,
) -> List[Dict[str, Any]]:
    """Step 4: responde as perguntas da candidatura por lotes.

    Cada pergunta recebe recuperação RAG própria; as fontes usadas são
    preservadas na resposta (rastreabilidade). Sem contexto suficiente →
    sufficient_context=false (nunca inventa).
    """
    answers: List[Dict[str, Any]] = []
    selected = questions[:MAX_QUESTIONS]
    for start in range(0, len(selected), QUESTION_BATCH_SIZE):
        batch = selected[start:start + QUESTION_BATCH_SIZE]
        prompt_questions: List[Dict[str, Any]] = []
        contexts: Dict[str, List[Dict[str, Any]]] = {}
        for index, question in enumerate(batch):
            question_id = f"Q{start + index + 1}"
            matches = await _retrieve_question_context(question, settings)
            contexts[question_id] = matches
            prompt_questions.append({
                "id": question_id,
                "question": question,
                "context": _question_context_blocks(matches),
            })

        parsed = await _invoke_prompt(
            "job_question_answerer",
            {
                "job_context": _job_context_for_answers(job_info, stated_expectation),
                "questions_json": json.dumps(prompt_questions, ensure_ascii=False),
            },
            llm, tracker, task_id,
            f"respostas das perguntas (lote {start // QUESTION_BATCH_SIZE + 1})",
        )
        raw_answers = parsed.get("answers") if isinstance(parsed, dict) else None
        by_id: Dict[str, Dict[str, Any]] = {}
        for item in raw_answers or []:
            if isinstance(item, dict) and item.get("id"):
                by_id[str(item["id"]).strip().upper()] = item

        for entry in prompt_questions:
            question_id = entry["id"]
            llm_answer = by_id.get(question_id) or {}
            suggested = str(llm_answer.get("answer") or "").strip()
            sufficient = bool(llm_answer.get("sufficient_context")) and bool(suggested)
            if not suggested:
                sufficient = False
                suggested = INSUFFICIENT_ANSWER
            answers.append({
                "question": entry["question"],
                "suggested_answer": suggested,
                "confidence": _normalize_confidence(llm_answer.get("confidence")),
                "sufficient_context": sufficient,
                "sources": _sources_from_matches(contexts[question_id]),
            })
    return answers


async def _retrieve_stated_expectation(settings) -> str:
    """Pretensão salarial declarada no currículo (RAG), se existir."""
    try:
        matches = await rag_service.search(STATED_EXPECTATION_QUERY, app_settings=settings, k=3)
    except Exception:
        logger.warning("RAG: falha ao buscar pretensão salarial declarada", exc_info=True)
        return "(não encontrada)"
    if not matches:
        return "(não encontrada)"
    blocks = [
        f"- (fonte: {m.get('title') or 'documento'}) {(m.get('content') or '').strip()[:400]}"
        for m in matches
    ]
    return "\n".join(blocks)


async def _run_salary(
    llm,
    job_info: Dict[str, Any],
    compatibility: Dict[str, Any],
    profile_facts: Dict[str, Any],
    stated_expectation: str,
    tracker,
    task_id: str,
) -> Dict[str, Any]:
    """Step 5: pretensão salarial estimada (sugestão, não valor objetivo).

    A pretensão CONFIGURADA no perfil (determinística) tem prioridade
    sobre a declarada no currículo (RAG) como âncora. A recomendação
    calculada NUNCA sobrescreve a pretensão do perfil — é apenas uma
    sugestão para aquela vaga, devolvida no resultado da análise."""
    candidate_context = {
        "candidate_seniority": compatibility.get("candidate_seniority"),
        "fit_score": compatibility.get("fit_score"),
        "fit_summary": compatibility.get("fit_summary"),
        "candidate_profile": profile_facts,
    }
    parsed = await _invoke_prompt(
        "job_salary",
        {
            "job_json": json.dumps(job_info, ensure_ascii=False),
            "technologies_json": json.dumps(job_info.get("technologies") or [], ensure_ascii=False),
            "candidate_context": json.dumps(candidate_context, ensure_ascii=False),
            "stated_expectation": stated_expectation,
        },
        llm, tracker, task_id, "estimativa de pretensão salarial",
    )
    if not isinstance(parsed, dict):
        parsed = {}
    salary_range = _normalize_salary_range(parsed.get("recommended_range"))
    return {
        "recommended_range": salary_range,
        "reasoning": _truncate(parsed.get("reasoning"), 2000),
        "confidence": _normalize_confidence(parsed.get("confidence")),
    }


async def run_job_application_pipeline(task_id: str, input_data: Dict[str, Any]) -> None:
    """Executa o pipeline completo de análise de candidatura (fila
    job_application_tasks)."""
    start_time = time.time()
    correlation_id = str(uuid.uuid4())

    async with AsyncSessionLocal() as db:
        try:
            # Mensagem re-entregue (worker reiniciou)? Task terminal não reprocessa.
            existing = await db.get(GenerationTask, task_id)
            if existing and existing.status in (
                PostStatus.COMPLETED,
                PostStatus.FAILED,
                PostStatus.CANCELLED,
            ):
                return

            await _set_task_state(db, task_id, status=PostStatus.PROCESSING, step="Starting...", progress=5)

            settings = await LLMService.get_settings(db)
            llm = LLMService.create_llm(settings)
            tracker = UsageTracker(settings.provider, settings.model_name)

            # Perfil do candidato (determinístico — sem RAG/LLM). Fornece
            # fatos profissionais para a análise; nunca é sobrescrito por
            # recomendações da IA.
            profile = await CandidateProfileRepository.get_or_create(db, settings.id)
            profile_facts = candidate_profile_service.facts_for_job_analysis(profile)

            description = (input_data.get("description") or "").strip()
            job_url = (input_data.get("job_url") or "").strip() or None
            provided_title = (input_data.get("title") or "").strip() or None
            provided_company = (input_data.get("company") or "").strip() or None
            if not description:
                raise ValueError("Job description is required")

            await AuditService.log_event(
                db=db,
                event_type="job_application_started",
                event_category="job_application",
                action="analyze",
                status="pending",
                resource_type="job_application",
                resource_id=task_id,
                message=f"Job application analysis started for task {task_id}",
                request_data={
                    "job_description_length": len(description),
                    "has_url": bool(job_url),
                    "has_title": bool(provided_title),
                    "has_company": bool(provided_company),
                },
                correlation_id=correlation_id,
            )

            # Step 1: extração estruturada da vaga (+ requisitos + perguntas)
            await _set_task_state(db, task_id, step="Extracting job information...", progress=15)
            job_info, requirements, questions = await _run_extraction(
                llm, description, job_url, provided_title, provided_company, tracker, task_id
            )

            # Step 2: contexto do candidato via RAG (determinístico)
            await _set_task_state(db, task_id, step="Consulting your resume (knowledge base)...", progress=35)
            job_context = await job_context_service.build_job_context(
                job_description=description,
                requirements_raw=requirements,
                settings=settings,
            )
            knowledge_base_available = bool(job_context.get("knowledge_base_available"))

            # Step 3: análise de compatibilidade (LLM) — só com contexto do
            # currículo disponível; sem ele, a análise segue com ausência
            # de evidência sinalizada (não é evidência negativa).
            compatibility: Dict[str, Any] = {}
            points_of_attention: List[Dict[str, Any]] = []
            if knowledge_base_available:
                await _set_task_state(db, task_id, step="Analyzing compatibility...", progress=50)
                compatibility = await _run_compatibility(
                    llm, job_info, requirements, job_context,
                    candidate_profile_service.facts_json_for_prompt(profile),
                    tracker, task_id,
                )
                points_of_attention = _normalize_points_of_attention(
                    compatibility.get("points_of_attention")
                )
            else:
                points_of_attention = [{
                    "title": "Currículo não disponível para esta análise",
                    "description": (
                        "A base de conhecimento está vazia ou indisponível: os requisitos "
                        "aparecem sem verificação de evidência. Cadastre/reindexe seu "
                        "currículo na página Armazenamento e reexecute a análise."
                    ),
                    "severity": "high",
                }]

            candidate_analysis: Dict[str, Any] = {
                "knowledge_base_available": knowledge_base_available,
                "matching_skills": _compute_matching_skills(
                    job_info.get("technologies") or [], _all_context_items(job_context)
                ),
                "relevant_experiences": job_context.get("experiences") or [],
                "relevant_projects": job_context.get("projects") or [],
                "matched_requirements": job_context.get("matched_requirements") or [],
                "unmatched_requirements": job_context.get("unmatched_requirements") or [],
                "points_of_attention": points_of_attention,
                "candidate_seniority": compatibility.get("candidate_seniority"),
                "fit_score": compatibility.get("fit_score"),
                "fit_summary": compatibility.get("fit_summary"),
                "fit_note": FIT_NOTE,
            }

            # Pretensão salarial: a CONFIGURADA no perfil (determinística)
            # tem prioridade; sem ela, usa a declarada no currículo (RAG).
            # Usada nas respostas e na estimativa salarial.
            profile_salary = candidate_profile_service.salary_expectation_text(profile)
            if profile_salary:
                stated_expectation = profile_salary
            else:
                stated_expectation = await _retrieve_stated_expectation(settings)

            # Step 4: respostas das perguntas da candidatura
            suggested_answers: List[Dict[str, Any]] = []
            if questions:
                await _set_task_state(db, task_id, step="Answering application questions...", progress=70)
                suggested_answers = await _answer_questions(
                    llm, questions, job_info, settings, stated_expectation, tracker, task_id
                )

            # Step 5: pretensão salarial estimada
            await _set_task_state(db, task_id, step="Estimating salary expectation...", progress=85)
            salary_expectation = await _run_salary(
                llm, job_info, compatibility, profile_facts, stated_expectation, tracker, task_id
            )

            # Resultado final validado pelo schema (sanitiza saída do LLM)
            job_result = dict(job_info)
            job_result["requirements"] = requirements
            job_result["source_url"] = job_url

            result = JobApplicationResult.model_validate({
                "job": job_result,
                "candidate_analysis": candidate_analysis,
                "salary_expectation": salary_expectation,
                "questions": suggested_answers,
                "knowledge_base_available": knowledge_base_available,
                "model_used": settings.model_name,
            }).model_dump(mode="json")

            # Step 6: persistir análise + concluir task
            await _set_task_state(db, task_id, step="Saving analysis...", progress=95)
            recommended_range = salary_expectation.get("recommended_range") or {}
            analysis = await JobApplicationRepository.create(db, {
                "task_id": task_id,
                "job_description": description,
                "job_url": job_url,
                "job_title": _truncate(job_info.get("title"), 200),
                "company_name": _truncate(job_info.get("company"), 200),
                "seniority": _truncate(job_info.get("seniority"), 50),
                "work_model": _truncate(job_info.get("work_mode"), 50),
                "location": _truncate(job_info.get("location"), 200),
                "contract_type": _truncate(job_info.get("contract_type"), 100),
                "fit_score": candidate_analysis.get("fit_score"),
                "salary_confidence": _truncate(salary_expectation.get("confidence"), 20),
                "salary_recommended_min": recommended_range.get("min"),
                "salary_recommended_max": recommended_range.get("max"),
                "result": result,
                "model_used": settings.model_name,
                "completed_at": datetime.now(timezone.utc),
            })

            task = await db.get(GenerationTask, task_id)
            if task:
                task.status = PostStatus.COMPLETED
                task.current_step = "Completed"
                task.progress = 100
                task.result = {"analysis_id": analysis.id}
                task.completed_at = datetime.now(timezone.utc)
                await notify_task_event(
                    db,
                    build_task_payload(task_id, task.status, current_step="Completed", progress=100),
                )
            await db.commit()

            await AuditService.log_event(
                db=db,
                event_type="job_application_completed",
                event_category="job_application",
                action="analyze",
                status="success",
                resource_type="job_application",
                resource_id=analysis.id,
                message=f"Job application analysis completed for task {task_id}",
                response_data={
                    "analysis_id": analysis.id,
                    "fit_score": candidate_analysis.get("fit_score"),
                    "matched_requirements": len(candidate_analysis.get("matched_requirements") or []),
                    "unmatched_requirements": len(candidate_analysis.get("unmatched_requirements") or []),
                    "questions_answered": len(suggested_answers),
                    "knowledge_base_available": knowledge_base_available,
                },
                duration_ms=int((time.time() - start_time) * 1000),
                correlation_id=correlation_id,
            )

            logger.info(f"[Task {task_id}] Job application analysis completed (analysis {analysis.id})")

        except Exception as exc:
            error_code = classify_provider_error(exc)
            logger.error("[Task %s] Job application analysis failed (%s)", task_id, error_code)

            task = await db.get(GenerationTask, task_id)
            if task:
                task.status = PostStatus.FAILED
                task.current_step = "Analysis failed"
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

            try:
                await AuditService.log_event(
                    db=db,
                    event_type="job_application_failed",
                    event_category="job_application",
                    action="analyze",
                    status="failure",
                    resource_type="job_application",
                    resource_id=task_id,
                    message=f"Job application analysis failed for task {task_id}",
                    error_details={"error": str(exc)[:500]},
                    duration_ms=int((time.time() - start_time) * 1000),
                    correlation_id=correlation_id,
                )
            except Exception:
                logger.warning("Falha ao registrar audit log de erro", exc_info=True)
