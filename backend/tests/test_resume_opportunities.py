import json
from types import SimpleNamespace

import pytest

from trymypost_ai.domain.job_listing import normalize_job_url
from trymypost_ai.application.services.resume_opportunities_service import search_opportunities
from trymypost_ai.transport.http.schemas.resume_analysis import OpportunityRequest

TEXT = 'Example Candidate email@example.com\nExperience\nBuilt Python APIs at Private Employer.'

@pytest.mark.parametrize('url', ['http://jobs.lever.co/acme/123', 'https://evil.example/jobs/123', 'https://linkedin.com/jobs/search/', 'https://linkedin.com/in/person', 'https://jobs.lever.co.evil.example/acme/123', 'https://user:password@jobs.lever.co/acme/123'])
def test_rejects_unsafe_or_generic_links(url):
    assert normalize_job_url(url) is None


def test_canonicalizes_real_listing_and_drops_tracking():
    assert normalize_job_url('https://www.linkedin.com/jobs/view/123/?utm_source=x#fragment') == 'https://www.linkedin.com/jobs/view/123'
    assert normalize_job_url('https://boards.greenhouse.io/acme/jobs/123?gh_src=abc') == 'https://boards.greenhouse.io/acme/jobs/123'
    assert normalize_job_url('https://job-boards.greenhouse.io/acme?token=123') is None


async def test_no_search_credentials_never_uses_model_knowledge():
    async def forbidden(*args):
        raise AssertionError('Search must not run')
    result = await search_opportunities(OpportunityRequest(text=TEXT, target_title='Engineer'), None, '', search=forbidden)
    assert result.status == 'unavailable'
    assert not result.jobs
    assert 'search_missing_credentials' in result.warnings


async def test_sources_are_preserved_and_queries_do_not_contain_candidate_identity():
    queries = []
    async def search(key, query):
        queries.append(query)
        return [{'title': 'Python engineer', 'url': 'https://jobs.lever.co/acme/123?utm_source=x', 'content': 'Required: Python APIs.', 'published_date': None}]
    class LLM:
        async def ainvoke(self, messages):
            return SimpleNamespace(content=json.dumps({'requirement_matches': [{'requirement': 'Python APIs', 'required': True, 'status': 'matched', 'reason': 'APIs documented', 'resume_evidence': ['Built Python APIs'], 'job_evidence': 'Python APIs'}]}))
    result = await search_opportunities(OpportunityRequest(text=TEXT, target_title='Python engineer'), LLM(), 'key', search=search)
    assert len(queries) == 2
    assert all('Candidate' not in q and 'email@' not in q and 'Private Employer' not in q for q in queries)
    assert len(result.jobs) == 1
    assert result.jobs[0].url == 'https://jobs.lever.co/acme/123'
    assert result.jobs[0].excerpt == 'Required: Python APIs.'
    assert result.jobs[0].requirement_matches[0].status == 'matched'


async def test_partial_search_and_provider_failure_preserve_real_links():
    calls = 0
    async def search(key, query):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError('network')
        return [{'title': 'Engineer', 'url': 'https://acme.gupy.io/jobs/123', 'content': 'Short ad'}]
    class LLM:
        async def ainvoke(self, messages):
            raise RuntimeError('provider')
    result = await search_opportunities(OpportunityRequest(text=TEXT, target_title='Engineer'), LLM(), 'key', search=search)
    assert result.status == 'partial'
    assert result.jobs[0].url == 'https://acme.gupy.io/jobs/123'
    assert not result.jobs[0].requirement_matches
    assert result.jobs[0].warnings
