"""Testes de API do recurso /jobs (análise de candidatura).

Cobrem: contrato do POST /jobs/analyze (validações), fluxo task
(status/cancel), histórico (list/detail/delete) e regressão dos
endpoints existentes. O worker real (RabbitMQ/LLM/RAG) não roda —
start_job_application_task é substituído por uma versão que só cria a
task no SQLite de teste (compartilhado entre requests via arquivo).
"""
import asyncio
import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from trymypost_ai.transport.http import routes as routes_module
from trymypost_ai.infrastructure.db.session import Base
from trymypost_ai.infrastructure.db.models.job_application import JobApplicationAnalysis
from trymypost_ai.infrastructure.db.models.post import GenerationTask, PostStatus

API = "/api/v1"

JOB_DESCRIPTION = (
    "Vaga para Desenvolvedor Backend .NET sênior com C#, ASP.NET Core, "
    "RabbitMQ e Docker. Desejável Kubernetes. Trabalho híbrido em São Paulo."
)


@pytest.fixture
def start_task_stub(monkeypatch):
    """start_job_application_task sem RabbitMQ: cria a task no banco."""
    created = []

    async def fake_start(db, payload):
        task_id = str(uuid.uuid4())
        db.add(GenerationTask(
            id=task_id, status=PostStatus.PENDING,
            current_step="Starting...", progress=0,
        ))
        await db.commit()
        created.append((task_id, payload))
        return task_id

    monkeypatch.setattr(routes_module, "start_job_application_task", fake_start)
    return created


def _seed_analysis(test_db_path, owner_id, analysis_id="analysis-1", **overrides):
    """Insere uma análise concluída direto no SQLite de teste."""

    async def _run():
        engine = create_async_engine(f"sqlite+aiosqlite:///{test_db_path.as_posix()}")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory() as db:
            db.add(JobApplicationAnalysis(
                id=analysis_id,
                user_id=owner_id,
                task_id="task-1",
                job_description=JOB_DESCRIPTION,
                job_url=None,
                job_title=overrides.get("job_title", "Desenvolvedor Backend .NET"),
                company_name=overrides.get("company_name", "Empresa X"),
                seniority="Senior",
                work_model="hybrid",
                location="São Paulo",
                fit_score=72,
                salary_confidence="medium",
                salary_recommended_min=13000,
                salary_recommended_max=16000,
                completed_at=datetime.now(timezone.utc),
                result={
                    "job": {
                        "title": "Desenvolvedor Backend .NET",
                        "company": "Empresa X",
                        "seniority": "Senior",
                        "work_model": "hybrid",
                        "location": "São Paulo",
                        "technologies": ["C#", "ASP.NET Core"],
                        "requirements": [
                            {"description": "Experiência com C#", "technology": "C#",
                             "category": "technical", "required": True,
                             "importance": "high"},
                        ],
                        "responsibilities": ["Desenvolver microsserviços"],
                        "source_url": None,
                    },
                    "candidate_analysis": {
                        "knowledge_base_available": True,
                        "matching_skills": ["C#"],
                        "relevant_experiences": [{
                            "content": "Desenvolvedor .NET na Empresa Alfa com C#",
                            "relevance": 0.9,
                            "matched_requirements": ["Experiência com C#"],
                            "technologies": ["C#"],
                            "company": "Empresa Alfa",
                            "position": "Desenvolvedor .NET",
                            "section": "EXPERIÊNCIA PROFISSIONAL",
                            "document_title": "Currículo",
                            "source": "curriculum",
                        }],
                        "relevant_projects": [],
                        "matched_requirements": ["Experiência com C#"],
                        "unmatched_requirements": ["Kubernetes"],
                        "points_of_attention": [{
                            "title": "Kubernetes sem evidência",
                            "description": "o currículo não apresenta evidências",
                            "severity": "low",
                        }],
                        "candidate_seniority": "Senior",
                        "fit_score": 72,
                        "fit_summary": "Boa aderência à stack.",
                        "fit_note": "Estimativa — não é uma avaliação objetiva.",
                    },
                    "salary_expectation": {
                        "recommended_range": {"min": 13000, "max": 16000, "currency": "BRL"},
                        "reasoning": "Dentro da faixa da vaga.",
                        "confidence": "medium",
                    },
                    "questions": [{
                        "question": "Descreva sua experiência com C#.",
                        "suggested_answer": "Trabalhei com C# na Empresa Alfa.",
                        "confidence": "high",
                        "sufficient_context": True,
                        "sources": [{
                            "type": "experience",
                            "content": "Desenvolvedor .NET na Empresa Alfa com C#",
                            "document_title": "Currículo",
                            "section": "EXPERIÊNCIA PROFISSIONAL",
                            "relevance": 0.9,
                        }],
                    }],
                    "knowledge_base_available": True,
                    "model_used": "gemini-2.5-flash",
                },
            ))
            await db.commit()
        await engine.dispose()

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# POST /jobs/analyze — validações e criação da task
# ---------------------------------------------------------------------------

class TestJobsAnalyzePost:
    def test_descricao_muito_curta_422(self, api_client):
        response = api_client.post(f"{API}/jobs/analyze", json={"description": "curta"})
        assert response.status_code == 422

    def test_url_invalida_422(self, api_client):
        response = api_client.post(f"{API}/jobs/analyze", json={
            "description": JOB_DESCRIPTION,
            "job_url": "ftp://exemplo.com",
        })
        assert response.status_code == 422

    def test_cria_task_pendente(self, api_client, start_task_stub):
        response = api_client.post(f"{API}/jobs/analyze", json={
            "description": JOB_DESCRIPTION,
            "title": "Dev .NET",
            "company": "Empresa X",
            "job_url": "https://exemplo.com/vaga",
        })
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "pending"
        assert data["task_id"]

        task_id, payload = start_task_stub[0]
        assert data["task_id"] == task_id
        assert payload["title"] == "Dev .NET"
        assert payload["company"] == "Empresa X"
        assert payload["job_url"] == "https://exemplo.com/vaga"
        assert payload["description"] == JOB_DESCRIPTION

    def test_campos_opcionais_ausentes(self, api_client, start_task_stub):
        """Vaga sem empresa/título/URL continua funcionando."""
        response = api_client.post(f"{API}/jobs/analyze", json={
            "description": JOB_DESCRIPTION,
        })
        assert response.status_code == 200
        _task_id, payload = start_task_stub[0]
        assert payload["title"] is None
        assert payload["company"] is None
        assert payload["job_url"] is None


# ---------------------------------------------------------------------------
# Status / cancel
# ---------------------------------------------------------------------------

class TestJobsTaskStatus:
    def test_status_pendente_e_404(self, api_client, start_task_stub):
        api_client.post(f"{API}/jobs/analyze", json={"description": JOB_DESCRIPTION})
        task_id = start_task_stub[0][0]

        response = api_client.get(f"{API}/jobs/analyze/{task_id}")
        assert response.status_code == 200
        data = response.json()
        assert data["task_id"] == task_id
        assert data["status"] == "pending"
        assert data["progress"] == 0

        assert api_client.get(f"{API}/jobs/analyze/nao-existe").status_code == 404

    def test_cancel_flow(self, api_client, start_task_stub):
        api_client.post(f"{API}/jobs/analyze", json={"description": JOB_DESCRIPTION})
        task_id = start_task_stub[0][0]

        assert api_client.post(f"{API}/jobs/analyze/{task_id}/cancel").status_code == 200
        # status de task cancelada → 409
        assert api_client.get(f"{API}/jobs/analyze/{task_id}").status_code == 409
        # cancelar de novo → 400
        assert api_client.post(f"{API}/jobs/analyze/{task_id}/cancel").status_code == 400
        assert api_client.post(f"{API}/jobs/analyze/nao-existe/cancel").status_code == 404


# ---------------------------------------------------------------------------
# Histórico
# ---------------------------------------------------------------------------

class TestJobsHistory:
    def test_lista_historico(self, api_client, test_db_path):
        _seed_analysis(test_db_path, api_client.user_id)
        response = api_client.get(f"{API}/jobs/history")
        assert response.status_code == 200
        data = response.json()
        assert data["total"] == 1
        item = data["items"][0]
        assert item["job_title"] == "Desenvolvedor Backend .NET"
        assert item["company_name"] == "Empresa X"
        assert item["fit_score"] == 72
        assert item["salary_confidence"] == "medium"

    def test_lista_historico_vazia(self, api_client):
        response = api_client.get(f"{API}/jobs/history")
        assert response.status_code == 200
        assert response.json()["total"] == 0

    def test_busca_no_historico(self, api_client, test_db_path):
        _seed_analysis(test_db_path, api_client.user_id)
        assert api_client.get(
            f"{API}/jobs/history", params={"search": "Empresa X"}
        ).json()["total"] == 1
        assert api_client.get(
            f"{API}/jobs/history", params={"search": "inexistente"}
        ).json()["total"] == 0

    def test_detalhe_completo(self, api_client, test_db_path):
        _seed_analysis(test_db_path, api_client.user_id)
        response = api_client.get(f"{API}/jobs/history/analysis-1")
        assert response.status_code == 200
        data = response.json()
        assert data["id"] == "analysis-1"
        assert data["description"] == JOB_DESCRIPTION
        assert data["job"]["title"] == "Desenvolvedor Backend .NET"
        assert data["candidate_analysis"]["fit_score"] == 72
        assert data["candidate_analysis"]["unmatched_requirements"] == ["Kubernetes"]
        assert data["salary_expectation"]["recommended_range"]["min"] == 13000
        assert data["questions"][0]["question"] == "Descreva sua experiência com C#."
        assert data["questions"][0]["sources"][0]["type"] == "experience"
        assert data["knowledge_base_available"] is True

    def test_delete_e_404s(self, api_client, test_db_path):
        _seed_analysis(test_db_path, api_client.user_id)
        assert api_client.delete(f"{API}/jobs/history/analysis-1").status_code == 200
        assert api_client.get(f"{API}/jobs/history/analysis-1").status_code == 404
        assert api_client.delete(f"{API}/jobs/history/analysis-1").status_code == 404
        assert api_client.get(f"{API}/jobs/history/nao-existe").status_code == 404


# ---------------------------------------------------------------------------
# Regressão — endpoints existentes seguem funcionando
# ---------------------------------------------------------------------------

class TestRegression:
    def test_health(self, api_client):
        assert api_client.get(f"{API}/health").status_code == 200

    def test_rag_search_continua_ok(self, api_client, monkeypatch):
        from trymypost_ai.application.rag import service as rag_service

        async def fake_search(query, app_settings=None, k=4, llm=None):
            return [{"content": "x", "title": "doc", "score": 0.9}]

        monkeypatch.setattr(rag_service, "search", fake_search)
        response = api_client.post(f"{API}/rag/search", json={"query": "q"})
        assert response.status_code == 200
        assert response.json()[0]["content"] == "x"

    def test_job_analysis_endpoint_existente_continua_ok(self, api_client, monkeypatch):
        """O recurso /job-analysis (WIP do usuário) não foi afetado."""
        async def fake_start(db, payload):
            task_id = str(uuid.uuid4())
            db.add(GenerationTask(
                id=task_id, status=PostStatus.PENDING,
                current_step="Starting...", progress=0,
            ))
            await db.commit()
            return task_id

        monkeypatch.setattr(routes_module, "start_job_analysis_task", fake_start)
        response = api_client.post(f"{API}/job-analysis/analyze", json={
            "job_description": JOB_DESCRIPTION,
        })
        assert response.status_code == 200
        assert response.json()["status"] == "pending"
