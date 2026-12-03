"""Testes de API (contrato HTTP).

Dois objetivos:
1. PRESERVAÇÃO: os endpoints RAG existentes mantêm o formato de
   resposta que o frontend e os pipelines consomem (content/title/score
   em /rag/search; id/title/chunk_count em /rag/documents; shape de
   /rag/status) — campos novos são opcionais;
2. NOVIDADES: POST /rag/job-context (200/422, buckets, matched/unmatched),
   `source` opcional na ingestão e POST /rag/documents/{id}/reindex.

Tudo com o vector store mockado (monkeypatch em rag_service) — nenhum
acesso a pgvector ou à API de embeddings.
"""
import pytest

from trymypost_ai.application.rag import service as rag_service

API = "/api/v1"


# ---------------------------------------------------------------------------
# Preservação de comportamento — /rag/search, /rag/documents, /rag/status
# ---------------------------------------------------------------------------

class TestExistingEndpointsPreserved:
    def test_embedding_provider_errors_are_returned_as_safe_codes(self, api_client, monkeypatch):
        class RateLimitError(Exception):
            status_code = 429

        async def fail_search(*args, **kwargs):
            raise RateLimitError("private provider response and key=secret")

        monkeypatch.setattr(rag_service, "search", fail_search)
        response = api_client.post(f"{API}/rag/search", json={"query": "q"})

        assert response.status_code == 429
        assert response.json()["detail"] == "provider_rate_limited"
        assert "secret" not in response.text

    def test_missing_embedding_credentials_returns_actionable_code(self, api_client, monkeypatch):
        async def ready_store(*args, **kwargs):
            return True

        monkeypatch.setattr(rag_service, "ensure_vector_store", ready_store)
        monkeypatch.setattr(rag_service, "_resolve_embedding_api_key", lambda _: "")
        response = api_client.post(
            f"{API}/rag/documents",
            files={"file": ("resume.txt", b"Synthetic resume with enough text for ingestion.")},
        )

        assert response.status_code == 503
        assert response.json()["detail"] == "provider_missing_credentials"

    def test_rag_search_contrato_historico(self, api_client, monkeypatch):
        """O consumidor histórico depende de content/title/score."""
        async def fake_search(query, app_settings=None, k=4, llm=None):
            return [{"content": "trecho", "title": "doc", "score": 0.9}]

        monkeypatch.setattr(rag_service, "search", fake_search)
        response = api_client.post(f"{API}/rag/search", json={"query": "q", "k": 2})
        assert response.status_code == 200
        data = response.json()
        assert data[0]["content"] == "trecho"
        assert data[0]["title"] == "doc"
        assert data[0]["score"] == 0.9

    def test_rag_search_expoem_metadata(self, api_client, monkeypatch):
        async def fake_search(query, app_settings=None, k=4, llm=None):
            return [{
                "id": "chunk-1",
                "content": "experiência com C#",
                "title": "Currículo",
                "score": 0.88,
                "source": "curriculum",
                "metadata": {
                    "type": "experience",
                    "section": "EXPERIÊNCIA",
                    "technologies": ["C#"],
                    "company": "Empresa Alfa",
                    "position": "Dev",
                },
            }]

        monkeypatch.setattr(rag_service, "search", fake_search)
        response = api_client.post(f"{API}/rag/search", json={"query": "C#"})
        item = response.json()[0]
        assert item["id"] == "chunk-1"
        assert item["source"] == "curriculum"
        assert item["metadata"]["type"] == "experience"
        assert item["metadata"]["company"] == "Empresa Alfa"

    def test_rag_search_metadata_legado_null(self, api_client, monkeypatch):
        async def fake_search(query, app_settings=None, k=4, llm=None):
            return [{"id": "old", "content": "x", "title": "doc", "score": 0.5,
                     "source": "document", "metadata": None}]

        monkeypatch.setattr(rag_service, "search", fake_search)
        response = api_client.post(f"{API}/rag/search", json={"query": "q"})
        assert response.status_code == 200
        assert response.json()[0]["metadata"] is None

    def test_rag_documents_create_contrato(self, api_client, monkeypatch):
        captured = {}

        async def fake_add_document(title, content, app_settings=None, source=None):
            captured["title"] = title
            captured["content"] = content
            captured["source"] = source
            return {"id": "doc-1", "title": title, "chunk_count": 3,
                    "source": source or "document"}

        monkeypatch.setattr(rag_service, "add_document", fake_add_document)
        response = api_client.post(
            f"{API}/rag/documents",
            data={"title": "Currículo 2026", "content": "x" * 40,
                  "source": "curriculum"},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["id"] == "doc-1"
        assert data["title"] == "Currículo 2026"
        assert data["chunk_count"] == 3
        assert data["source"] == "curriculum"
        assert captured["source"] == "curriculum"

    def test_rag_documents_create_sem_source(self, api_client, monkeypatch):
        async def fake_add_document(title, content, app_settings=None, source=None):
            assert source is None
            return {"id": "doc-2", "title": title, "chunk_count": 1, "source": "document"}

        monkeypatch.setattr(rag_service, "add_document", fake_add_document)
        response = api_client.post(
            f"{API}/rag/documents",
            data={"title": "Notas", "content": "y" * 40},
        )
        assert response.status_code == 200

    def test_rag_documents_create_valida_input(self, api_client, monkeypatch):
        async def fail_add(*args, **kwargs):
            raise AssertionError("não deve chamar add_document")

        monkeypatch.setattr(rag_service, "add_document", fail_add)
        response = api_client.post(
            f"{API}/rag/documents",
            data={"title": "", "content": "conteúdo suficiente aqui......"},
        )
        assert response.status_code == 422
        response = api_client.post(
            f"{API}/rag/documents",
            data={"title": "T", "content": "curto"},
        )
        assert response.status_code == 422

    def test_rag_status_shape(self, api_client, monkeypatch):
        async def fake_ensure(settings=None):
            return True

        monkeypatch.setattr(rag_service, "ensure_vector_store", fake_ensure)
        monkeypatch.setattr(
            rag_service, "store_status",
            lambda app_settings=None: {
                "available": True, "error": None,
                "database_url": "dbhost:5433/trymypost_rag",
                "embedding_model": "models/gemini-embedding-001",
                "vector_dim": 768,
            },
        )
        response = api_client.get(f"{API}/rag/status")
        assert response.status_code == 200
        data = response.json()
        assert data["available"] is True
        assert data["vector_dim"] == 768

    def test_rag_documents_list_inclui_source(self, api_client, monkeypatch):
        async def fake_list_documents(app_settings=None, db=None):
            return [{
                "id": "doc-1", "title": "Currículo", "chunk_count": 5,
                "embedding_model": "m", "source": "curriculum",
                "created_at": "2026-01-01T00:00:00Z", "preview": "...",
            }]

        monkeypatch.setattr(rag_service, "list_documents", fake_list_documents)
        response = api_client.get(f"{API}/rag/documents")
        assert response.status_code == 200
        assert response.json()[0]["source"] == "curriculum"

    def test_rag_delete_documento(self, api_client, monkeypatch):
        async def fake_delete(document_id, app_settings=None):
            return document_id == "exists"

        monkeypatch.setattr(rag_service, "delete_document", fake_delete)
        assert api_client.delete(f"{API}/rag/documents/exists").status_code == 200
        assert api_client.delete(f"{API}/rag/documents/missing").status_code == 404


# ---------------------------------------------------------------------------
# Novo endpoint — POST /rag/job-context
# ---------------------------------------------------------------------------

CHUNKS = [
    {
        "id": "c-exp",
        "content": (
            "Desenvolvedor .NET Sênior | Empresa Alfa (2021 - Presente)\n"
            "APIs REST com ASP.NET Core e C#, mensageria com RabbitMQ, "
            "deploy com Docker em microsserviços."
        ),
        "metadata": {
            "type": "experience", "section": "EXPERIÊNCIA PROFISSIONAL",
            "technologies": ["C#", "ASP.NET Core", "RabbitMQ", "Docker"],
            "company": "Empresa Alfa", "position": "Desenvolvedor .NET Sênior",
        },
        "title": "Currículo", "source": "curriculum",
    },
    {
        "id": "c-edu",
        "content": "Bacharelado em Ciência da Computação — Universidade Exemplo",
        "metadata": {"type": "education", "section": "FORMAÇÃO"},
        "title": "Currículo", "source": "curriculum",
    },
]


@pytest.fixture
def patch_rag(monkeypatch):
    async def fake_all_chunks(app_settings=None):
        return CHUNKS

    async def fake_ensure(settings=None):
        return True

    async def fake_search(query, app_settings=None, k=4, llm=None):
        if "contatos" in query.lower():
            return []
        return [{**CHUNKS[0], "score": 0.9}, {**CHUNKS[1], "score": 0.6}][:k]

    monkeypatch.setattr(rag_service, "ensure_vector_store", fake_ensure)
    monkeypatch.setattr(rag_service, "all_chunks", fake_all_chunks)
    monkeypatch.setattr(rag_service, "search", fake_search)


class TestJobContextEndpoint:
    def test_resposta_completa(self, api_client, patch_rag):
        response = api_client.post(f"{API}/rag/job-context", json={
            "job_description": "Vaga para desenvolvedor backend sênior .NET",
            "requirements": ["C#", "ASP.NET Core", "RabbitMQ", "Docker", "Kubernetes"],
        })
        assert response.status_code == 200
        data = response.json()
        assert set(data["matched_requirements"]) == {"C#", "ASP.NET Core", "RabbitMQ", "Docker"}
        assert data["unmatched_requirements"] == ["Kubernetes"]
        assert data["knowledge_base_available"] is True
        # buckets presentes no contrato
        for bucket in ("experiences", "projects", "skills", "education",
                       "courses", "certifications", "other"):
            assert bucket in data
        assert data["experiences"], "experiência deve ser recuperada"
        item = data["experiences"][0]
        assert item["relevance"] == pytest.approx(0.9)
        assert item["source"] == "curriculum"
        assert item["company"] == "Empresa Alfa"
        assert "RabbitMQ" in item["matched_requirements"]
        assert data["total_items"] >= 1

    def test_somente_requisitos(self, api_client, patch_rag):
        response = api_client.post(f"{API}/rag/job-context", json={
            "requirements": ["C#"],
        })
        assert response.status_code == 200
        assert response.json()["matched_requirements"] == ["C#"]

    def test_somente_descricao_da_vaga(self, api_client, patch_rag):
        response = api_client.post(f"{API}/rag/job-context", json={
            "job_description": "Vaga .NET com RabbitMQ e Docker",
        })
        assert response.status_code == 200
        data = response.json()
        assert data["matched_requirements"] == []
        assert data["total_items"] > 0

    def test_input_vazio_422(self, api_client, patch_rag):
        response = api_client.post(f"{API}/rag/job-context", json={})
        assert response.status_code == 422

    def test_requisitos_como_objetos_da_extracao(self, api_client, patch_rag):
        response = api_client.post(f"{API}/rag/job-context", json={
            "requirements": [
                {"description": "Experiência com ASP.NET Core",
                 "technology": "ASP.NET Core", "category": "technical"},
                {"description": "Kubernetes", "category": "technical"},
            ],
        })
        assert response.status_code == 200
        data = response.json()
        assert data["matched_requirements"] == ["Experiência com ASP.NET Core"]
        assert data["unmatched_requirements"] == ["Kubernetes"]

    def test_base_vazia_sem_crash(self, api_client, monkeypatch):
        async def fake_all_chunks(app_settings=None):
            return []

        async def fake_ensure(settings=None):
            return True

        async def fake_search(query, app_settings=None, k=4, llm=None):
            return []

        monkeypatch.setattr(rag_service, "ensure_vector_store", fake_ensure)
        monkeypatch.setattr(rag_service, "all_chunks", fake_all_chunks)
        monkeypatch.setattr(rag_service, "search", fake_search)

        response = api_client.post(f"{API}/rag/job-context", json={
            "requirements": ["C#"],
        })
        assert response.status_code == 200
        data = response.json()
        assert data["matched_requirements"] == []
        assert data["unmatched_requirements"] == ["C#"]
        assert data["knowledge_base_available"] is False


class TestReindexEndpoint:
    def test_reindex_ok(self, api_client, monkeypatch):
        async def fake_reindex(document_id, app_settings=None):
            return {"id": document_id, "title": "Currículo",
                    "chunk_count": 7, "source": "curriculum"}

        monkeypatch.setattr(rag_service, "reindex_document", fake_reindex)
        response = api_client.post(f"{API}/rag/documents/doc-1/reindex")
        assert response.status_code == 200
        data = response.json()
        assert data["chunk_count"] == 7
        assert data["source"] == "curriculum"

    def test_reindex_404(self, api_client, monkeypatch):
        async def fake_reindex(document_id, app_settings=None):
            return None

        monkeypatch.setattr(rag_service, "reindex_document", fake_reindex)
        response = api_client.post(f"{API}/rag/documents/nao-existe/reindex")
        assert response.status_code == 404

    def test_reindex_store_fora_503(self, api_client, monkeypatch):
        async def fake_reindex(document_id, app_settings=None):
            raise RuntimeError("Vector store indisponível: sem conexão")

        monkeypatch.setattr(rag_service, "reindex_document", fake_reindex)
        response = api_client.post(f"{API}/rag/documents/doc-1/reindex")
        assert response.status_code == 503
