"""Testes do modelo de embedding configurável (settings do app > .env).

O modelo de embedding do RAG deixou de ser fixo no .env: passa a aceitar
override pela linha de app_settings (editada na página Armazenamento),
com fallback para GOOGLE_EMBEDDING_MODEL do .env quando vazio.

Cobre também a proteção contra troca de modelo com dimensão incompatível:
a tabela pgvector é criada com uma dimensão fixa — embedder diferente
deve falhar com mensagem clara, não com erro bruto do banco.
"""
from types import SimpleNamespace

import pytest

from trymypost_ai.infrastructure.config import get_settings
from trymypost_ai.application.rag import service as rag_service

API = "/api/v1"


def _fake_app_settings(embedding_model="", provider="GOOGLE", api_key="key-from-settings"):
    return SimpleNamespace(
        embedding_model=embedding_model,
        provider=provider,
        api_key=api_key,
        embedding_api_key="",
    )


class TestResolveEmbeddingModel:
    def test_settings_do_app_tem_prioridade(self):
        settings = _fake_app_settings(embedding_model="models/gemini-embedding-custom")
        assert (
            rag_service._resolve_embedding_model(settings)
            == "models/gemini-embedding-custom"
        )

    def test_vazio_ou_none_cai_no_env(self):
        env_model = get_settings().google_embedding_model
        assert rag_service._resolve_embedding_model(None) == env_model
        assert rag_service._resolve_embedding_model(_fake_app_settings()) == env_model
        assert (
            rag_service._resolve_embedding_model(
                _fake_app_settings(embedding_model="   ")
            )
            == env_model
        )


class TestCreateEmbeddingsUsesConfiguredModel:
    def test_constructor_recebe_modelo_e_chave_resolvidos(self, monkeypatch):
        import langchain_google_genai as lgg

        captured = {}

        class FakeEmbeddings:
            def __init__(self, **kwargs):
                captured.update(kwargs)

        monkeypatch.setattr(lgg, "GoogleGenerativeAIEmbeddings", FakeEmbeddings)

        settings = _fake_app_settings(embedding_model="models/gemini-embedding-custom")
        rag_service._create_embeddings(settings)

        assert captured["model"] == "models/gemini-embedding-custom"
        assert captured["google_api_key"] == "key-from-settings"

    def test_sem_override_usa_modelo_do_env(self, monkeypatch):
        import langchain_google_genai as lgg

        captured = {}

        class FakeEmbeddings:
            def __init__(self, **kwargs):
                captured.update(kwargs)

        monkeypatch.setattr(lgg, "GoogleGenerativeAIEmbeddings", FakeEmbeddings)
        rag_service._create_embeddings(None)
        assert captured["model"] == get_settings().google_embedding_model

    def test_embedding_key_can_be_configured_separately(self):
        settings = _fake_app_settings(provider="OPENAI", api_key="openai-key")
        settings.embedding_api_key = "google-embedding-key"
        assert rag_service._resolve_embedding_api_key(settings) == "google-embedding-key"


class TestDimensionGuard:
    def test_search_com_dim_incompativel_erro_claro(self, monkeypatch):
        async def fake_ensure(settings=None):
            return True

        class FakeEmbedder:
            async def aembed_query(self, query):
                return [0.1] * 5  # dim 5, base criada com dim 4

        monkeypatch.setattr(rag_service, "ensure_vector_store", fake_ensure)
        monkeypatch.setattr(rag_service, "_create_embeddings", lambda s=None: FakeEmbedder())
        monkeypatch.setattr(rag_service, "_vector_dim", 4)

        with pytest.raises(ValueError, match="dimensão"):
            import asyncio

            asyncio.run(rag_service.search("consulta", app_settings=_fake_app_settings()))


class TestValidateVectorDimGreenPath:
    def test_dimensao_igual_nao_levanta(self, monkeypatch):
        monkeypatch.setattr(rag_service, "_vector_dim", 4)
        # mesmo modelo → mesma dimensão → nenhum erro
        rag_service._validate_vector_dim([0.1, 0.2, 0.3, 0.4], None)

    def test_vetor_vazio_ignorado(self, monkeypatch):
        monkeypatch.setattr(rag_service, "_vector_dim", 4)
        rag_service._validate_vector_dim([], None)


class TestReindexDimMismatchContract:
    def test_reindex_com_dim_incompativel_retorna_422(self, api_client, monkeypatch):
        """O guarda de dimensão no reindex deve vir como 422 com mensagem
        clara — não como 500 com a mensagem descartada."""

        async def fake_reindex(document_id, app_settings=None):
            raise ValueError(
                "O modelo de embedding 'x' gera vetores de dimensão 5, mas a "
                "base de conhecimento foi criada com dimensão 4."
            )

        monkeypatch.setattr(rag_service, "reindex_document", fake_reindex)
        response = api_client.post(f"{API}/rag/documents/doc-1/reindex")
        assert response.status_code == 422
        assert "dimensão" in response.json()["detail"]


class TestSettingsThreadingToListAndDelete:
    def test_list_e_delete_recebem_settings_do_app(self, api_client, monkeypatch):
        """A inicialização da base não pode ignorar o modelo configurado:
        list/delete precisam passar a linha de settings adiante."""

        captured = {}

        async def fake_list_documents(app_settings=None, db=None):
            captured["list"] = getattr(app_settings, "embedding_model", None)
            return []

        async def fake_delete(document_id, app_settings=None):
            captured["delete"] = getattr(app_settings, "embedding_model", None)
            return True

        monkeypatch.setattr(rag_service, "list_documents", fake_list_documents)
        monkeypatch.setattr(rag_service, "delete_document", fake_delete)

        api_client.put(
            f"{API}/settings",
            json={"embedding_model": "models/gemini-embedding-custom"},
        )
        assert api_client.get(f"{API}/rag/documents").status_code == 200
        assert captured["list"] == "models/gemini-embedding-custom"

        assert api_client.delete(f"{API}/rag/documents/doc-1").status_code == 200
        assert captured["delete"] == "models/gemini-embedding-custom"


class TestSettingsApiContract:
    def test_google_embedding_key_is_write_only_in_settings_api(
        self,
        api_client,
        monkeypatch,
    ):
        from trymypost_ai.infrastructure.db.repositories import app_settings_repository
        from trymypost_ai.transport.http import routes

        class FakeCredentialStore:
            def __init__(self):
                self.values = {}

            def set(self, reference, value):
                self.values[str(reference)] = value

            def get(self, reference):
                return self.values.get(str(reference))

            def replace(self, reference, value):
                self.set(reference, value)

            def delete(self, reference):
                self.values.pop(str(reference), None)

        store = FakeCredentialStore()
        monkeypatch.setattr(app_settings_repository, "get_credential_store", lambda: store)
        monkeypatch.setattr(routes, "get_credential_store", lambda: store)
        marker = "google-embedding-key"
        response = api_client.put(
            f"{API}/settings",
            json={"embedding_api_key": marker},
        )
        assert response.status_code == 200
        assert "embedding_api_key" not in response.json()
        assert response.json()["embedding_api_key_configured"] is True
        assert marker not in response.text
        fetched = api_client.get(f"{API}/settings")
        assert "embedding_api_key" not in fetched.json()
        assert fetched.json()["embedding_api_key_configured"] is True
        assert marker not in fetched.text

    def test_put_e_get_settings_persistem_embedding_model(self, api_client):
        response = api_client.put(
            f"{API}/settings",
            json={"embedding_model": "models/gemini-embedding-custom"},
        )
        assert response.status_code == 200
        assert response.json()["embedding_model"] == "models/gemini-embedding-custom"

        # persistiu no banco, não só ecoou a request
        response = api_client.get(f"{API}/settings")
        assert response.json()["embedding_model"] == "models/gemini-embedding-custom"

    def test_rag_status_reflete_modelo_configurado(self, api_client, monkeypatch):
        async def fake_ensure(settings=None):
            return True

        monkeypatch.setattr(rag_service, "ensure_vector_store", fake_ensure)
        monkeypatch.setattr(rag_service, "_init_error", None)

        api_client.put(
            f"{API}/settings",
            json={"embedding_model": "models/gemini-embedding-custom"},
        )
        response = api_client.get(f"{API}/rag/status")
        assert response.status_code == 200
        assert response.json()["embedding_model"] == "models/gemini-embedding-custom"
