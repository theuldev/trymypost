"""Evidence-based suggestions for browser application questions."""

import asyncio
import json
import logging
import re

from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import PromptTemplate

from trymypost_ai.application.prompts import get_prompt
from trymypost_ai.application.rag import service as rag_service
from trymypost_ai.application.services.candidate_profile_extraction_service import _parse_json
from trymypost_ai.application.services.candidate_profile_service import profile_to_dict
from trymypost_ai.infrastructure.candidate_resume import resume_text
from trymypost_ai.transport.http.schemas.autofill import (
    AutofillSuggestionRequest, AutofillSuggestionResponse, FormSuggestion,
)

MANUAL_QUESTION = re.compile(
    r"\b(consent|agree|terms|privacy|authorize|authorization|citizen|visa|disab|gender|race|ethnic|veteran|"
    r"consentimento|aceito|termos|privacidade|autoriz|cidadani|visto|defici|g[eê]nero|ra[cç]a|etnia)\w*\b",
    re.IGNORECASE,
)
logger = logging.getLogger(__name__)


async def suggest_answers(request: AutofillSuggestionRequest, profile, settings, llm) -> AutofillSuggestionResponse:
    profile_data = profile_to_dict(profile)
    evidence = {
        "professional": profile_data["professional"],
        "education": profile_data["education"],
        "experiences": profile_data["experiences"],
        "projects": profile_data["projects"],
        "skills": profile_data["skills"],
    }
    result: dict[str, FormSuggestion] = {}
    prompts = []
    source_titles: dict[str, list[str]] = {}
    attached_resume = ""
    if any(not MANUAL_QUESTION.search(question.label) for question in request.questions):
        try:
            attached_resume = await asyncio.to_thread(resume_text, profile_data["resume"])
        except (OSError, ValueError, KeyError):
            logger.warning("Attached resume could not be read for autofill; using profile and search evidence")
    for question in request.questions:
        if MANUAL_QUESTION.search(question.label):
            result[question.id] = FormSuggestion(id=question.id)
            continue
        matches = []
        try:
            matches = await rag_service.search(question.label, app_settings=settings, k=3)
        except Exception:
            pass
        titles = [str(item.get("title") or "Currículo")[:200] for item in matches if item.get("content")]
        if attached_resume:
            titles.insert(0, str(profile_data["resume"].get("filename") or "Currículo")[:200])
        source_titles[question.id] = list(dict.fromkeys(titles))
        snippets = [str(item.get("content") or "")[:600] for item in matches if item.get("content")]
        has_profile_evidence = any(evidence[key] for key in ("education", "experiences", "projects", "skills")) or any(
            evidence["professional"].get(key) for key in ("desired_position", "availability", "work_mode")
        )
        if not attached_resume and not snippets and not has_profile_evidence:
            result[question.id] = FormSuggestion(id=question.id)
            continue
        prompts.append({
            "id": question.id,
            "question": question.label,
            "type": question.type,
            "options": question.options,
            "resume_evidence": snippets,
        })
    if prompts:
        prompt_data = get_prompt("autofill_suggestions")
        prompt = PromptTemplate(
            template=prompt_data["template"],
            input_variables=prompt_data["input_variables"],
        )
        raw = await (prompt | llm | StrOutputParser()).ainvoke({
            "job_context": json.dumps({"title": request.job_title, "description": request.job_description}, ensure_ascii=False),
            "profile_evidence": json.dumps(evidence, ensure_ascii=False)[:12000],
            "attached_resume_evidence": json.dumps(attached_resume[:24000], ensure_ascii=False),
            "questions_json": json.dumps(prompts, ensure_ascii=False),
        })
        parsed = _parse_json(raw)
        returned = {str(item.get("id")): item for item in parsed.get("answers", []) if isinstance(item, dict)}
        for question in request.questions:
            if question.id in result:
                continue
            item = returned.get(question.id) or {}
            raw_answer = item.get("answer")
            answer: str | list[str] | None
            if question.type == "checkbox" and isinstance(raw_answer, list):
                answer = [str(value).strip()[:1000] for value in raw_answer if str(value).strip()]
            elif question.type != "checkbox" and isinstance(raw_answer, str):
                answer = raw_answer.strip()[:3000]
            else:
                answer = None
            supported = item.get("supported") is True and bool(answer)
            if question.options and supported:
                if question.type == "checkbox":
                    requested = answer if isinstance(answer, list) else []
                    matches = [next((option for option in question.options if option.casefold() == value.casefold()), None) for value in requested]
                    supported = bool(matches) and all(matches) and len(set(matches)) == len(matches)
                else:
                    requested = answer.strip() if isinstance(answer, str) else ""
                    match = next((option for option in question.options if option.casefold() == requested.casefold()), None)
                    matches = [match] if match else []
                    supported = bool(match)
                if supported:
                    answer = matches if question.type == "checkbox" else matches[0]
            result[question.id] = FormSuggestion(
                id=question.id,
                answer=answer if supported else None,
                supported=supported,
                sources=source_titles.get(question.id, []) if supported else [],
            )
    return AutofillSuggestionResponse(answers=[result[question.id] for question in request.questions])
