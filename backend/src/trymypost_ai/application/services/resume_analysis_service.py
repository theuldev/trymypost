"""Contextual interpretation with validated, source-grounded outputs; no persistence."""
import json
import re

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import ValidationError

from trymypost_ai.application.prompts import get_prompt
from trymypost_ai.application.services.llm_retry import invoke_with_rate_limit_retry
from trymypost_ai.domain.job_listing import source_evidence, has_negated_context
from trymypost_ai.domain.resume_evaluation import is_readable_resume_text
from trymypost_ai.transport.http.schemas.resume_analysis import (
    AnalysisRequest, DiagnosticResponse, RequirementMatch, TargetSuggestions,
)


async def invoke_analysis(llm, operation: str, payload: dict) -> dict:
    response = await invoke_with_rate_limit_retry(
        lambda: llm.ainvoke([SystemMessage(content=get_prompt('resume_analysis')['system']),
                            HumanMessage(content=json.dumps({'operation': operation, **payload}, ensure_ascii=False))]),
        description='Resume contextual analysis',
    )
    try:
        content = response.content
        if isinstance(content, list):
            content = ''.join(item.get('text', '') for item in content if isinstance(item, dict))
        parsed = json.loads(content)
        if not isinstance(parsed, dict):
            raise ValueError
        return parsed
    except (ValueError, TypeError, AttributeError):
        raise ValueError('resume_analysis_invalid') from None


def readable(text: str):
    if not is_readable_resume_text(text):
        raise ValueError('resume_text_unreadable')


def validate_matches(items: list, text: str, job: str) -> list[RequirementMatch]:
    if not isinstance(items, list) or len(items) > 30:
        raise ValueError('resume_analysis_invalid')
    matches = []
    for raw in items:
        item = dict(raw)
        item['job_evidence'] = source_evidence(job, item['job_evidence'])
        quotes = item['resume_evidence']
        if not isinstance(quotes, list) or len(quotes) > 5:
            raise ValueError('resume_analysis_invalid')
        item['resume_evidence'] = [source_evidence(text, quote) for quote in quotes]
        if item['status'] in ('matched', 'partial_match'):
            if not quotes or any(has_negated_context(text, q) for q in quotes):
                raise ValueError('resume_analysis_invalid')
        matches.append(RequirementMatch.model_validate(item))
    return matches


async def suggest_targets(text: str, language: str, llm) -> TargetSuggestions:
    readable(text)
    parsed = await invoke_analysis(llm, 'targets', {'resume': text, 'language': language})
    try:
        suggestions = parsed['suggestions']
        if not isinstance(suggestions, list) or len(suggestions) > 3:
            raise ValueError
        return TargetSuggestions(suggestions=[{**item, 'evidence': [source_evidence(text, q) for q in item['evidence']]} for item in suggestions],
                                 warnings=[] if suggestions else ['resume_target_insufficient_evidence'])
    except (ValueError, ValidationError, TypeError, KeyError):
        raise ValueError('resume_analysis_invalid') from None


async def diagnose_resume(request: AnalysisRequest, llm) -> DiagnosticResponse:
    readable(request.text)
    parsed = await invoke_analysis(llm, 'diagnostics', request.model_dump())
    try:
        findings = [{**item, 'evidence': [source_evidence(request.text, q) for q in item['evidence']]} for item in parsed['findings']]
        questions = parsed['follow_up_questions']
        if not isinstance(questions, list) or any(not isinstance(q, str) or len(q) > 500 or re.search(r'\b(cpf|rg|passport|ssn|gender|gênero|idade|age|marital|civil|health|saúde|address|endereço)\b', q, re.I) for q in questions):
            raise ValueError
        return DiagnosticResponse(findings=findings, requirement_matches=validate_matches(parsed['requirement_matches'], request.text, request.job_description or ''), follow_up_questions=questions)
    except (ValueError, ValidationError, TypeError, KeyError):
        raise ValueError('resume_analysis_invalid') from None
