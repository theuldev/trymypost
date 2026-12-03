from types import SimpleNamespace

import pytest

API = '/api/v1/resume-evaluation'
TEXT = 'Experience\nBuilt Python APIs at Example Company in 2022.'


def test_new_routes_validate_targets_without_requiring_provider(api_client):
    response = api_client.post(f'{API}/diagnostics', json={'text': TEXT, 'target_title': ' '})
    assert response.status_code == 422
    response = api_client.post(f'{API}/target-suggestions', json={'text': TEXT})
    assert response.status_code == 503
    assert response.json()['detail'] == 'provider_missing_credentials'


def test_search_without_credentials_explicitly_unavailable(api_client):
    response = api_client.post(f'{API}/opportunities/search', json={'text': TEXT, 'target_title': 'Engineer'})
    assert response.status_code == 200
    assert response.json()['status'] == 'unavailable'
    assert response.json()['jobs'] == []


def test_diagnostics_use_selected_text_without_indexing(api_client, monkeypatch):
    from trymypost_ai.transport.http import resume_analysis_routes as routes
    from trymypost_ai.transport.http.schemas.resume_analysis import DiagnosticResponse
    async def settings(db):
        return SimpleNamespace(tavily_api_key='', provider='TEST', model_name='test')
    async def diagnose(request, llm):
        assert request.text == TEXT
        assert request.target_title == 'Engineer'
        return DiagnosticResponse(findings=[], requirement_matches=[], follow_up_questions=[])
    monkeypatch.setattr(routes.AppSettingsRepository, 'get_for_use', settings)
    monkeypatch.setattr(routes.LLMService, 'create_llm', lambda settings: SimpleNamespace(with_config=lambda config: object()))
    monkeypatch.setattr(routes, 'diagnose_resume', diagnose)
    response = api_client.post(f'{API}/diagnostics', json={'text': TEXT, 'target_title': 'Engineer'})
    assert response.status_code == 200
    assert response.json()['analysis_version'] == '1.0.0'


def test_invalid_provider_response_is_sanitized(api_client, monkeypatch):
    from trymypost_ai.transport.http import resume_analysis_routes as routes
    async def settings(db):
        return SimpleNamespace(provider='TEST', model_name='test')
    async def invalid(*args):
        raise ValueError('resume_analysis_invalid')
    monkeypatch.setattr(routes.AppSettingsRepository, 'get_for_use', settings)
    monkeypatch.setattr(routes.LLMService, 'create_llm', lambda settings: SimpleNamespace(with_config=lambda config: object()))
    monkeypatch.setattr(routes, 'diagnose_resume', invalid)
    response = api_client.post(f'{API}/diagnostics', json={'text': TEXT, 'target_title': 'Engineer'})
    assert response.status_code == 502
    assert response.json()['detail'] == 'resume_analysis_invalid'
