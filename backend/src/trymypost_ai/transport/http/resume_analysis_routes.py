"""Optional contextual resume operations; local rubric remains on its existing routes."""
import asyncio

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from trymypost_ai.application.services.resume_analysis_service import diagnose_resume, readable, suggest_targets
from trymypost_ai.application.services.resume_opportunities_service import search_opportunities
from trymypost_ai.application.services.llm_service import LLMService
from trymypost_ai.application.services.usage_service import UsageTracker
from trymypost_ai.infrastructure.config import get_settings
from trymypost_ai.infrastructure.db.repositories.app_settings_repository import AppSettingsRepository
from trymypost_ai.infrastructure.db.session import get_db
from trymypost_ai.infrastructure.provider_errors import classify_provider_error
from trymypost_ai.transport.http.schemas.resume_analysis import (
    AnalysisRequest, DiagnosticResponse, OpportunitiesResponse, OpportunityRequest,
    ResumeContext, TargetSuggestions,
)

router = APIRouter(prefix='/resume-evaluation')


def provider(settings):
    if settings is None:
        raise HTTPException(503, 'provider_missing_credentials')
    tracker = UsageTracker(settings.provider, settings.model_name)
    tracker.set_step('resume_analysis')
    return LLMService.create_llm(settings).with_config({'callbacks': [tracker]})


async def execute(action):
    try:
        async with asyncio.timeout(120):
            return await action()
    except TimeoutError:
        raise HTTPException(504, 'resume_analysis_timeout') from None
    except HTTPException:
        raise
    except ValueError as exc:
        if str(exc) in ('resume_analysis_invalid', 'resume_text_unreadable'):
            raise HTTPException(502 if str(exc) == 'resume_analysis_invalid' else 422, str(exc)) from None
        code = classify_provider_error(exc)
        raise HTTPException(503 if code == 'provider_missing_credentials' else 502, code) from None
    except Exception as exc:
        code = classify_provider_error(exc)
        raise HTTPException(429 if code == 'provider_rate_limited' else 503, code) from None


@router.post('/target-suggestions', response_model=TargetSuggestions)
async def target_suggestions(request: ResumeContext, db: AsyncSession = Depends(get_db)):
    async def action():
        readable(request.text)
        settings = await AppSettingsRepository.get_for_use(db)
        return await suggest_targets(request.text, request.language, provider(settings))
    return await execute(action)


@router.post('/diagnostics', response_model=DiagnosticResponse)
async def diagnostics(request: AnalysisRequest, db: AsyncSession = Depends(get_db)):
    async def action():
        readable(request.text)
        settings = await AppSettingsRepository.get_for_use(db)
        return await diagnose_resume(request, provider(settings))
    return await execute(action)


@router.post('/opportunities/search', response_model=OpportunitiesResponse)
async def opportunities(request: OpportunityRequest, db: AsyncSession = Depends(get_db)):
    async def action():
        readable(request.text)
        settings = await AppSettingsRepository.get_for_use(db)
        key = (getattr(settings, 'tavily_api_key', '') or get_settings().tavily_api_key or '').strip()
        llm = None
        if key:
            try:
                llm = provider(settings)
            except (HTTPException, ValueError):
                pass  # Discovery still works; matching will be marked unavailable.
        return await search_opportunities(request, llm, key)
    return await execute(action)
