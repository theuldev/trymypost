import asyncio
from datetime import datetime, timezone
from urllib.parse import urlsplit

from trymypost_ai.application.services.resume_analysis_service import invoke_analysis, readable, validate_matches
from trymypost_ai.domain.job_listing import normalize_job_url
from trymypost_ai.integrations.search.job_search import search_job_sources
from trymypost_ai.transport.http.schemas.resume_analysis import JobOpportunity, OpportunitiesResponse, OpportunityRequest


async def search_opportunities(request: OpportunityRequest, llm, api_key: str, *, search=search_job_sources) -> OpportunitiesResponse:
    readable(request.text)
    result = OpportunitiesResponse(status='complete', searched_at=datetime.now(timezone.utc).isoformat())
    if not api_key:
        result.status = 'unavailable'
        result.warnings.append('search_missing_credentials')
        return result
    terms = ' '.join([request.target_title, *request.filters.model_dump().values()])
    seen = set()
    for query in [f'{terms} (site:linkedin.com/jobs/view OR site:gupy.io/jobs)', f'{terms} (site:greenhouse.io OR site:jobs.lever.co OR site:apply.workable.com OR site:jobs.ashbyhq.com)']:
        try:
            sources = await search(api_key, query)
        except Exception:
            result.status = 'partial'
            result.warnings.append('search_failed')
            continue
        for source in sources[:5]:
            if not isinstance(source, dict):
                continue
            url = normalize_job_url(source.get('url', ''))
            title = source.get('title')
            if not url or url in seen or not isinstance(title, str) or not title.strip():
                continue
            seen.add(url)
            excerpt = source.get('content') or ''
            result.jobs.append(JobOpportunity(title=title[:300], url=url, source=urlsplit(url).hostname or '', excerpt=str(excerpt)[:4000],
                                               retrieved_at=result.searched_at, published_at=source.get('published_date') if isinstance(source.get('published_date'), str) else None))
    if not result.jobs:
        if result.warnings:
            result.status = 'unavailable'
        return result
    # One bounded model call for all discovered snippets, preserving source metadata.
    try:
        if llm is None:
            raise ValueError('provider_missing_credentials')
        async with asyncio.timeout(60):
            parsed = await invoke_analysis(llm, 'matching', {'resume': request.text, 'target_title': request.target_title, 'language': request.language,
                                                           'jobs': [{'id': i, 'snippet': job.excerpt} for i, job in enumerate(result.jobs)]})
        # Single-job response also makes the contract useful for direct matching.
        analyses = parsed.get('jobs', [{'id': 0, **parsed}] if len(result.jobs) == 1 else [])
        if not isinstance(analyses, list):
            raise ValueError
        if any(not isinstance(item, dict) or type(item.get('id')) is not int for item in analyses):
            raise ValueError
        by_id = {item['id']: item for item in analyses}
        if len(by_id) != len(analyses) or set(by_id) != set(range(len(result.jobs))):
            raise ValueError
        for i, job in enumerate(result.jobs):
            try:
                job.requirement_matches = validate_matches(by_id[i]['requirement_matches'], request.text, job.excerpt)
                if not job.requirement_matches:
                    job.warnings.append('job_evidence_insufficient')
            except (ValueError, TypeError, KeyError):
                job.warnings.append('job_matching_unavailable')
                result.status = 'partial'
    except Exception:
        result.status = 'partial'
        for job in result.jobs:
            job.warnings.append('job_matching_unavailable')
    result.jobs.sort(key=lambda job: (-sum(m.required and m.status == 'matched' for m in job.requirement_matches),
                                     -sum(not m.required and m.status == 'matched' for m in job.requirement_matches)))
    return result
