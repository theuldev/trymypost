from types import SimpleNamespace

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from trymypost_ai.application.rag import service as rag_service
from trymypost_ai.infrastructure.db.session import Base
from trymypost_ai.infrastructure.db.tenancy import use_user


class FakeEmbeddings:
    async def aembed_query(self, _query):
        return [1.0, 0.0]

    async def aembed_documents(self, documents):
        return [[1.0, 0.0] for _ in documents]


@pytest.fixture
async def shared_rag(monkeypatch, tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{(tmp_path / 'rag.db').as_posix()}")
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


def test_scope_where_composes_with_existing_filters():
    assert rag_service._scope_where({"document_id": "d"}) == {"document_id": "d"}
    with use_user("user-a"):
        assert rag_service._scope_where() == {"user_id": "user-a"}
        assert rag_service._scope_where({"document_id": "d"}) == {
            "$and": [{"document_id": "d"}, {"user_id": "user-a"}]
        }


@pytest.mark.asyncio
async def test_search_listing_and_deletion_never_cross_accounts(shared_rag):
    with use_user("user-a"):
        a_doc = await rag_service.add_document(
            "Alice CV", "EXPERIÊNCIA PROFISSIONAL\nAlice trabalha com Python e FastAPI no backend."
        )
    with use_user("user-b"):
        b_doc = await rag_service.add_document(
            "Bob CV", "EXPERIÊNCIA PROFISSIONAL\nBob trabalha com Java e Spring no backend."
        )

    with use_user("user-a"):
        a_matches = await rag_service.search("backend", k=5)
        a_documents = await rag_service.list_documents()
        a_chunks = await rag_service.all_chunks()
        a_cannot_delete_bob = await rag_service.delete_document(b_doc["id"])
    with use_user("user-b"):
        b_matches = await rag_service.search("backend", k=5)
        b_documents = await rag_service.list_documents()

    assert a_matches and all("Alice" in m["content"] for m in a_matches)
    assert b_matches and all("Bob" in m["content"] for m in b_matches)
    assert [d["id"] for d in a_documents] == [a_doc["id"]]
    assert [d["id"] for d in b_documents] == [b_doc["id"]]
    assert a_chunks and all(c["title"] == "Alice CV" for c in a_chunks)
    assert a_cannot_delete_bob is False

    with use_user("user-b"):
        assert await rag_service.search("backend", k=5)  # Bob's data survived Alice's attempt
