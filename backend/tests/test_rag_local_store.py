from types import SimpleNamespace

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from trymypost_ai.infrastructure.db.session import Base
from trymypost_ai.infrastructure.db.models.rag_document import RagDocument
from trymypost_ai.application.rag import service as rag_service


class FakeEmbeddings:
    async def aembed_query(self, _query):
        return [1.0, 0.0]

    async def aembed_documents(self, documents):
        return [[1.0, 0.0] if "backend" in text.lower() else [0.0, 1.0] for text in documents]


@pytest.fixture
async def local_rag(monkeypatch, tmp_path):
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{(tmp_path / 'rag.db').as_posix()}"
    )
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    monkeypatch.setattr(rag_service, "AsyncSessionLocal", factory)
    monkeypatch.setattr(
        rag_service,
        "get_settings",
        lambda: SimpleNamespace(
            vector_store_path=str(tmp_path / "vectors"),
            google_embedding_model="test-embedding",
        ),
    )
    monkeypatch.setattr(rag_service, "_create_embeddings", lambda _settings=None: FakeEmbeddings())
    monkeypatch.setattr(rag_service, "_ready", False)
    monkeypatch.setattr(rag_service, "_init_error", None)
    monkeypatch.setattr(rag_service, "_vector_dim", 768)
    monkeypatch.setattr(rag_service, "_client", None)
    monkeypatch.setattr(rag_service, "_collection", None)

    try:
        yield factory
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_rag_documents_and_vectors_persist_locally_with_metadata(local_rag):
    document = await rag_service.add_document(
        "Backend CV",
        "EXPERIÊNCIA PROFISSIONAL\nDesenvolvimento backend com Python e FastAPI.",
    )

    matches = await rag_service.search("backend Python", k=2)
    chunks = await rag_service.all_chunks()
    async with local_rag() as db:
        stored = await db.scalar(select(RagDocument).where(RagDocument.id == document["id"]))

    assert stored is not None and stored.title == "Backend CV"
    assert document["chunk_count"] == 1
    assert matches and matches[0]["title"] == "Backend CV"
    assert matches[0]["score"] > 0.9
    assert chunks[0]["metadata"]["type"] == "experience"


@pytest.mark.asyncio
async def test_rag_index_survives_client_restart_and_delete_removes_document(local_rag):
    document = await rag_service.add_document("Backend CV", "Experiência backend com Python.")
    rag_service._client = None
    rag_service._collection = None
    rag_service._ready = False

    assert await rag_service.search("backend Python", k=1)
    assert await rag_service.delete_document(document["id"])
    assert await rag_service.list_documents() == []
