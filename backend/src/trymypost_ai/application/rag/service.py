"""Local, persistent RAG store for the single-user desktop application.

Document records live in the app's SQLite database and chunk vectors live in a
Chroma PersistentClient directory. Embeddings continue to use the configured
Google model, so only the local vector database changed.
"""
import asyncio
import json
import logging
import re
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import trymypost_ai.domain.rag_metadata as rag_metadata
from trymypost_ai.infrastructure.config import get_settings
from trymypost_ai.infrastructure.db.session import AsyncSessionLocal
from trymypost_ai.infrastructure.db.tenancy import get_current_user_id
from trymypost_ai.infrastructure.db.models.app_settings import AppSettings
from trymypost_ai.infrastructure.db.models.rag_document import RagDocument
from trymypost_ai.infrastructure.rag.chroma import create_persistent_client
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

DEFAULT_VECTOR_DIM = 768
CHUNK_SIZE = 1200
CHUNK_OVERLAP = 200
COLLECTION_NAME = "trymypost_chunks"

_ready = False
_init_lock = asyncio.Lock()
_init_error: Optional[str] = None
_vector_dim = DEFAULT_VECTOR_DIM
_client = None
_collection = None


def _resolve_embedding_model(app_settings: Optional[AppSettings] = None) -> str:
    override = (getattr(app_settings, "embedding_model", None) or "").strip()
    return override or get_settings().google_embedding_model


def _resolve_embedding_api_key(app_settings: Optional[AppSettings] = None) -> str:
    dedicated_key = (getattr(app_settings, "embedding_api_key", None) or "").strip()
    if dedicated_key:
        return dedicated_key
    if app_settings and (app_settings.provider or "").upper() == "GOOGLE" and app_settings.api_key:
        return app_settings.api_key
    return get_settings().google_api_key


def _create_embeddings(app_settings: Optional[AppSettings] = None):
    from langchain_google_genai import GoogleGenerativeAIEmbeddings

    return GoogleGenerativeAIEmbeddings(
        model=_resolve_embedding_model(app_settings),
        google_api_key=_resolve_embedding_api_key(app_settings),
    )


def _validate_vector_dim(vector: Optional[List[float]], app_settings: Optional[AppSettings] = None) -> None:
    global _vector_dim
    if not vector:
        return
    # ensure_vector_store() loads the persisted dimension when opening Chroma.
    # Keep this in-memory value authoritative here so callers that already
    # loaded the collection do not repeatedly read Chroma metadata.
    if _collection and _collection.count() == 0:
        # Chroma locks a collection's vector size when its first item is added.
        # Keep an already known dimension, while allowing a fresh collection
        # to adopt the configured embedder's dimension on first use.
        if _vector_dim == DEFAULT_VECTOR_DIM:
            _vector_dim = len(vector)
        _collection.modify(metadata={key: value for key, value in (_collection.metadata or {}).items() if not key.startswith("hnsw:")} | {"vector_dim": _vector_dim})
    if len(vector) != _vector_dim:
        raise ValueError(
            f"O modelo de embedding '{_resolve_embedding_model(app_settings)}' gera "
            f"vetores de dimensão {len(vector)}, mas a base de conhecimento foi "
            f"criada com dimensão {_vector_dim}. Restaure o modelo original de embedding "
            "nas Configurações de RAG ou recrie a base vetorial."
        )


def _chunk_text(content: str, chunk_size: int = CHUNK_SIZE, chunk_overlap: int = CHUNK_OVERLAP) -> List[str]:
    """Split text into paragraph-aligned chunks with configurable overlap."""
    chunk_size = max(200, int(chunk_size or CHUNK_SIZE))
    chunk_overlap = max(0, min(int(chunk_overlap or CHUNK_OVERLAP), chunk_size // 2))
    paragraphs = [part.strip() for part in re.split(r"\n\s*\n", content) if part.strip()]
    chunks: List[str] = []
    current = ""
    for paragraph in paragraphs:
        if len(current) + len(paragraph) + 2 > chunk_size and current:
            chunks.append(current)
            current = current[-chunk_overlap:] + "\n\n" + paragraph
        else:
            current = paragraph if not current else current + "\n\n" + paragraph
    if current:
        chunks.append(current)
    final: List[str] = []
    for chunk in chunks:
        while len(chunk) > chunk_size * 2:
            final.append(chunk[: chunk_size * 2])
            chunk = chunk[chunk_size * 2 - chunk_overlap :]
        final.append(chunk)
    return [chunk for chunk in final if chunk.strip()]


def _get_chroma_client():
    return create_persistent_client(get_settings().vector_store_path)


async def ensure_vector_store(app_settings: Optional[AppSettings] = None) -> bool:
    """Open the persistent local collection; it is safe to call repeatedly."""
    global _ready, _init_error, _client, _collection, _vector_dim
    if _ready:
        return True
    async with _init_lock:
        if _ready:
            return True
        try:
            _client = await asyncio.to_thread(_get_chroma_client)
            _collection = await asyncio.to_thread(
                _client.get_or_create_collection,
                name=COLLECTION_NAME,
                metadata={"hnsw:space": "cosine"},
            )
            stored_dim = (_collection.metadata or {}).get("vector_dim")
            if stored_dim:
                _vector_dim = int(stored_dim)
            elif await asyncio.to_thread(_collection.count):
                # Older local Chroma collections may predate vector_dim
                # metadata. Infer it once from an existing vector and persist.
                existing = await asyncio.to_thread(
                    _collection.get, include=["embeddings"], limit=1
                )
                embeddings = existing.get("embeddings")
                if embeddings is not None and len(embeddings):
                    _vector_dim = len(embeddings[0])
                    metadata = {
                        key: value for key, value in (_collection.metadata or {}).items()
                        if not key.startswith("hnsw:")
                    }
                    await asyncio.to_thread(
                        _collection.modify,
                        metadata={**metadata, "vector_dim": _vector_dim},
                    )
            _ready = True
            _init_error = None
        except Exception as exc:
            _init_error = "local_storage_unavailable"
            logger.warning("Armazenamento vetorial local indisponível")
            return False
    return True


def store_status(app_settings: Optional[AppSettings] = None) -> Dict[str, Any]:
    settings = get_settings()
    return {
        "available": _ready,
        "error": None if _ready else _init_error,
        "database_url": str(settings.vector_store_path),
        "embedding_model": _resolve_embedding_model(app_settings),
        "vector_dim": _vector_dim,
    }


def _scope_where(where: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """Restrict a Chroma filter to the active user's chunks (no-op for system code)."""
    user_id = get_current_user_id()
    if user_id is None:
        return where
    owner = {"user_id": user_id}
    return owner if where is None else {"$and": [where, owner]}


def _safe_chroma_metadata(document_id: str, title: str, source: str, chunk_index: int, metadata: Dict[str, Any]) -> Dict[str, Any]:
    # Chroma metadata only accepts scalar values. Encode optional structures
    # as JSON and restore them when returning the public API shape.
    result: Dict[str, Any] = {
        "document_id": document_id,
        "title": title,
        "source": source,
        "chunk_index": chunk_index,
    }
    user_id = get_current_user_id()
    if user_id is not None:
        result["user_id"] = user_id
    for key, value in metadata.items():
        if value is None:
            continue
        result[key] = json.dumps(value, ensure_ascii=False) if isinstance(value, (list, dict)) else value
    return result


def _public_metadata(metadata: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    result = dict(metadata or {})
    for key in ("technologies",):
        value = result.get(key)
        if isinstance(value, str):
            try:
                result[key] = json.loads(value)
            except (ValueError, TypeError):
                pass
    return result


def build_chunks_with_metadata(content: str, chunk_size: Optional[int] = None, chunk_overlap: Optional[int] = None) -> List[Tuple[str, Dict[str, Any]]]:
    sections = rag_metadata.split_into_sections(content)
    indexed: List[Tuple[str, Dict[str, Any]]] = []
    for block in sections:
        section_chunks = _chunk_text(block.text, chunk_size=chunk_size or CHUNK_SIZE, chunk_overlap=chunk_overlap or CHUNK_OVERLAP)
        for index, chunk in enumerate(section_chunks):
            indexed.append((chunk, rag_metadata.build_chunk_metadata(block, chunk, index)))
    stripped = content.strip()
    if not indexed and stripped:
        indexed.append((stripped, {"type": "other", "section": None}))
    return indexed


async def _get_document(document_id: str) -> Optional[RagDocument]:
    async with AsyncSessionLocal() as db:
        return await db.get(RagDocument, document_id)


async def get_document_content(document_id: str, db: AsyncSession) -> Optional[Dict[str, str]]:
    """Read one locally stored source document for an explicit extraction action."""
    record = await db.get(RagDocument, document_id)
    if record is None:
        return None
    return {"id": record.id, "title": record.title, "content": record.content or ""}


async def add_document(title: str, content: str, app_settings: Optional[AppSettings] = None, source: Optional[str] = None, original_file: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    if not await ensure_vector_store(app_settings):
        raise RuntimeError("local_storage_unavailable")
    content = content.strip()
    if len(content) < 20:
        raise ValueError("O conteúdo do documento é muito curto.")
    indexed = build_chunks_with_metadata(
        content,
        chunk_size=getattr(app_settings, "rag_chunk_size", None) or CHUNK_SIZE,
        chunk_overlap=getattr(app_settings, "rag_chunk_overlap", None) or CHUNK_OVERLAP,
    )
    chunks = [chunk for chunk, _ in indexed]
    metadata = [item for _, item in indexed]
    vectors = await _create_embeddings(app_settings).aembed_documents(chunks)
    _validate_vector_dim(vectors[0] if vectors else None, app_settings)
    resolved_model = _resolve_embedding_model(app_settings)
    doc_id = str(uuid.uuid4())
    title = title.strip()[:300]
    resolved_source = (source or "").strip() or rag_metadata.infer_document_source(title)
    record = RagDocument(
        id=doc_id, title=title, content=content, chunk_count=len(chunks),
        embedding_model=resolved_model, vector_dim=len(vectors[0]) if vectors else _vector_dim,
        source=resolved_source[:100],
        original_file=original_file,
    )
    async with AsyncSessionLocal() as db:
        db.add(record)
        await db.commit()
    try:
        await asyncio.to_thread(
            _collection.add,
            ids=[str(uuid.uuid4()) for _ in chunks],
            embeddings=vectors,
            documents=chunks,
            metadatas=[_safe_chroma_metadata(doc_id, title, resolved_source[:100], i, item) for i, item in enumerate(metadata)],
        )
    except Exception:
        async with AsyncSessionLocal() as db:
            await db.delete(await db.get(RagDocument, doc_id))
            await db.commit()
        raise
    logger.info("Documento RAG '%s' indexado com %d chunks (dim %d, source '%s')", title, len(chunks), _vector_dim, resolved_source)
    return {"id": doc_id, "title": title, "chunk_count": len(chunks), "source": resolved_source}


async def list_documents(
    app_settings: Optional[AppSettings] = None,
    db: Optional[AsyncSession] = None,
) -> List[Dict[str, Any]]:
    if not await ensure_vector_store(app_settings):
        return []
    if db is not None:
        rows = (await db.scalars(select(RagDocument).order_by(RagDocument.created_at.desc()))).all()
    else:
        async with AsyncSessionLocal() as local_db:
            rows = (await local_db.scalars(
                select(RagDocument).order_by(RagDocument.created_at.desc())
            )).all()
    return [{
        "id": row.id, "title": row.title, "chunk_count": row.chunk_count,
        "embedding_model": row.embedding_model, "source": row.source,
        "created_at": row.created_at, "preview": (row.content or "")[:300],
    } for row in rows]


async def delete_document(document_id: str, app_settings: Optional[AppSettings] = None) -> bool:
    if not await ensure_vector_store(app_settings):
        return False
    existing = await _get_document(document_id)
    if existing is None:
        return False
    await asyncio.to_thread(_collection.delete, where=_scope_where({"document_id": document_id}))
    async with AsyncSessionLocal() as db:
        record = await db.get(RagDocument, document_id)
        if record is None:
            return False
        await db.delete(record)
        await db.commit()
    from trymypost_ai.infrastructure.candidate_resume import remove_resume
    await asyncio.to_thread(remove_resume, existing.original_file)
    return True


async def all_chunks(app_settings: Optional[AppSettings] = None) -> List[Dict[str, Any]]:
    """Return every chunk for deterministic evidence scans in job matching."""
    if not await ensure_vector_store(app_settings):
        return []
    data = await asyncio.to_thread(_collection.get, where=_scope_where(), include=["documents", "metadatas"])
    rows = []
    ids = data.get("ids") or []
    documents = data.get("documents") or []
    metadatas = data.get("metadatas") or []
    for item_id, content, raw_meta in zip(ids, documents, metadatas):
        meta = raw_meta or {}
        rows.append({
            "id": item_id, "content": content or "", "metadata": _public_metadata(meta),
            "title": meta.get("title", ""), "source": meta.get("source", "document"),
        })
    rows.sort(key=lambda row: (row["title"], row["metadata"].get("chunk_index", 0)))
    return rows


async def reindex_document(document_id: str, app_settings: Optional[AppSettings] = None) -> Optional[Dict[str, Any]]:
    if not await ensure_vector_store(app_settings):
        raise RuntimeError("local_storage_unavailable")
    record = await _get_document(document_id)
    if not record:
        return None
    title = record.title
    content = (record.content or "").strip()
    source = record.source or rag_metadata.infer_document_source(title)
    indexed = build_chunks_with_metadata(
        content,
        chunk_size=getattr(app_settings, "rag_chunk_size", None) or CHUNK_SIZE,
        chunk_overlap=getattr(app_settings, "rag_chunk_overlap", None) or CHUNK_OVERLAP,
    )
    chunks = [chunk for chunk, _ in indexed]
    vectors = await _create_embeddings(app_settings).aembed_documents(chunks)
    _validate_vector_dim(vectors[0] if vectors else None, app_settings)
    await asyncio.to_thread(_collection.delete, where=_scope_where({"document_id": document_id}))
    await asyncio.to_thread(
        _collection.add,
        ids=[str(uuid.uuid4()) for _ in chunks], embeddings=vectors, documents=chunks,
        metadatas=[_safe_chroma_metadata(document_id, title, source, i, item) for i, (_, item) in enumerate(indexed)],
    )
    async with AsyncSessionLocal() as db:
        current = await db.get(RagDocument, document_id)
        current.chunk_count = len(chunks)
        current.source = source[:100]
        current.embedding_model = _resolve_embedding_model(app_settings)
        current.vector_dim = len(vectors[0]) if vectors else _vector_dim
        await db.commit()
    logger.info("Documento RAG '%s' reindexado com %d chunks e metadata estrutural", title, len(chunks))
    return {"id": document_id, "title": title, "chunk_count": len(chunks), "source": source}


async def _llm_rerank(query: str, matches: List[Dict[str, Any]], llm) -> List[Dict[str, Any]]:
    blocks = "\n\n".join(f"[{i}] {match['content'][:600]}" for i, match in enumerate(matches))
    prompt = (
        "Given the user query below, rate each candidate chunk from 0 (irrelevant) to 10 "
        "(directly answers the query). Answer ONLY with a JSON array of numbers, one per chunk, "
        f"in order. No explanations.\n\nQUERY: {query}\n\nCANDIDATES:\n{blocks}"
    )
    response = await llm.ainvoke(prompt)
    content = response.content
    raw = "".join(part.get("text", "") if isinstance(part, dict) else str(part) for part in content) if isinstance(content, list) else str(content)
    try:
        scores = json.loads(raw[raw.index("[") : raw.rindex("]") + 1])
    except Exception:
        return matches
    reranked = []
    for index, match in enumerate(matches):
        score = scores[index] if index < len(scores) and isinstance(scores[index], (int, float)) else 0
        reranked.append({**match, "rerank_score": float(score)})
    return sorted(reranked, key=lambda item: item["rerank_score"], reverse=True)


async def search(query: str, app_settings: Optional[AppSettings] = None, k: int = 4, llm=None) -> List[Dict[str, Any]]:
    if not (query or "").strip() or not await ensure_vector_store(app_settings):
        return []
    rerank_enabled = bool(getattr(app_settings, "rag_rerank", False)) and llm is not None
    fetch_k = max(1, k * 3 if rerank_enabled else k)
    vector = await _create_embeddings(app_settings).aembed_query(query)
    _validate_vector_dim(vector, app_settings)
    if _collection.count() == 0:
        return []
    result = await asyncio.to_thread(
        _collection.query, query_embeddings=[vector], n_results=min(fetch_k, _collection.count()),
        where=_scope_where(),
        include=["documents", "metadatas", "distances"],
    )
    matches = []
    ids = (result.get("ids") or [[]])[0]
    docs = (result.get("documents") or [[]])[0]
    metadatas = (result.get("metadatas") or [[]])[0]
    distances = (result.get("distances") or [[]])[0]
    for item_id, content, raw_meta, distance in zip(ids, docs, metadatas, distances):
        meta = raw_meta or {}
        matches.append({
            "id": item_id, "content": content or "", "metadata": _public_metadata(meta),
            "title": meta.get("title", ""), "source": meta.get("source", "document"),
            "score": 1.0 - float(distance),
        })
    if rerank_enabled and matches:
        try:
            matches = await _llm_rerank(query, matches, llm)
        except Exception as exc:
            logger.warning("Rerank LLM falhou, usando ordem vetorial: %s", exc)
    return matches[:k]


async def get_rag_context(query: str, app_settings: Optional[AppSettings] = None, k: Optional[int] = None, min_score: Optional[float] = None, llm=None) -> str:
    k = k or getattr(app_settings, "rag_top_k", None) or 4
    min_score = min_score if min_score is not None else getattr(app_settings, "rag_min_score", None) or 0.5
    try:
        matches = await search(query, app_settings=app_settings, k=k, llm=llm)
    except Exception as exc:
        logger.warning("Busca RAG falhou: %s", exc)
        return ""
    relevant = [match for match in matches if (match.get("score") or 0) >= min_score]
    if not relevant:
        return ""
    logger.info("RAG: %d chunk(s) usados | scores=%s", len(relevant), [round(match["score"], 3) for match in relevant])
    return "\n\n".join(f"- (fonte: {match['title']}) {match['content']}" for match in relevant)
