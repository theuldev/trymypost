"""Idempotently copy an existing PostgreSQL installation into local app data.

Source URLs are read from environment variables or arguments and are never
printed. Existing destination rows and media files are left untouched.
"""
import argparse
import asyncio
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
os.environ.setdefault("TRYMYPOST_DESKTOP", "1")

from sqlalchemy import MetaData, Table, make_url, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import create_async_engine
from dotenv import dotenv_values

from trymypost_ai.infrastructure.config import get_settings
from trymypost_ai.infrastructure.db.session import Base
from trymypost_ai.infrastructure.db import models  # noqa: F401 - registers every ORM table on Base
from trymypost_ai.infrastructure.db.models.rag_document import RagDocument


def _safe_metadata(document_id: str, title: str, source: str, chunk_index: int, extra: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = {
        "document_id": document_id,
        "title": title,
        "source": source or "document",
        "chunk_index": int(chunk_index or 0),
    }
    for key, value in extra.items():
        if value is None or key in {"id", "document_id", "title", "source", "chunk_index"}:
            continue
        result[key] = json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else value
    return result


def _add_rag_vectors_without_overwriting(
    collection,
    *,
    ids: list[str],
    embeddings: list[list[float]],
    documents: list[str],
    metadatas: list[dict[str, Any]],
) -> int:
    """Add only legacy vectors that are absent from the local collection."""
    if not ids:
        return 0

    existing_ids = set(collection.get(ids=ids, include=["metadatas"])["ids"])
    missing = [index for index, vector_id in enumerate(ids) if vector_id not in existing_ids]
    if not missing:
        return 0

    collection.add(
        ids=[ids[index] for index in missing],
        embeddings=[embeddings[index] for index in missing],
        documents=[documents[index] for index in missing],
        metadatas=[metadatas[index] for index in missing],
    )
    return len(missing)


async def _copy_relational_tables(source_url: str, target_url: str) -> dict[str, int]:
    source_engine = create_async_engine(source_url, pool_pre_ping=True)
    target_engine = create_async_engine(target_url)
    counts: dict[str, int] = {}
    try:
        async with source_engine.connect() as source, target_engine.begin() as target:
            await target.run_sync(Base.metadata.create_all)
            source_tables: set[str] = await source.run_sync(
                lambda connection: set(__import__("sqlalchemy").inspect(connection).get_table_names())
            )
            for target_table in Base.metadata.sorted_tables:
                table_name = target_table.name
                if table_name == "rag_documents" or table_name not in source_tables:
                    continue
                source_table = await source.run_sync(
                    lambda connection, name=table_name: Table(name, MetaData(), autoload_with=connection)
                )
                result = await source.stream(select(source_table))
                copied = 0
                primary_keys = [column.name for column in target_table.primary_key.columns]
                while batch := await result.fetchmany(250):
                    mappings = []
                    for row in batch:
                        values = dict(row._mapping)
                        mappings.append({key: value for key, value in values.items() if key in target_table.c})
                    if not mappings:
                        continue
                    statement = sqlite_insert(target_table).values(mappings)
                    if primary_keys:
                        statement = statement.on_conflict_do_nothing(index_elements=primary_keys)
                    await target.execute(statement)
                    copied += len(mappings)
                counts[table_name] = copied
        return counts
    finally:
        await source_engine.dispose()
        await target_engine.dispose()


async def _copy_rag_vectors(source_url: str, target_url: str, target_path: Path) -> int:
    import chromadb
    from sqlalchemy import text

    source_engine = create_async_engine(source_url, pool_pre_ping=True)
    target_engine = create_async_engine(target_url)
    client = chromadb.PersistentClient(path=str(target_path))
    collection = client.get_or_create_collection(
        "trymypost_chunks", metadata={"hnsw:space": "cosine"}
    )
    imported = 0
    docs_query = text(
        "SELECT id, title, content, chunk_count, embedding_model, vector_dim, source, created_at "
        "FROM rag_documents ORDER BY created_at"
    )
    query = text(
        "SELECT c.id, c.document_id, c.chunk_index, c.content, "
        "c.embedding::text AS embedding, c.metadata::text AS metadata, "
        "d.title, d.source FROM rag_chunks c "
        "JOIN rag_documents d ON d.id = c.document_id "
        "WHERE c.embedding IS NOT NULL ORDER BY d.created_at, c.chunk_index"
    )
    try:
        async with source_engine.connect() as connection, target_engine.begin() as target:
            await target.run_sync(Base.metadata.create_all)
            document_rows = await connection.execute(docs_query)
            for row in document_rows.mappings().all():
                values = dict(row)
                statement = sqlite_insert(RagDocument.__table__).values(values).on_conflict_do_nothing(
                    index_elements=["id"]
                )
                await target.execute(statement)
            result = await connection.stream(query)
            while batch := await result.fetchmany(100):
                ids, vectors, documents, metadatas = [], [], [], []
                for row in batch:
                    item = row._mapping
                    embedding = item["embedding"]
                    if isinstance(embedding, str):
                        vector = json.loads(embedding)
                    else:
                        vector = list(embedding)
                    raw_metadata = item["metadata"]
                    if isinstance(raw_metadata, str):
                        raw_metadata = json.loads(raw_metadata) if raw_metadata else {}
                    ids.append(str(item["id"]))
                    vectors.append([float(value) for value in vector])
                    documents.append(item["content"] or "")
                    metadatas.append(_safe_metadata(
                        str(item["document_id"]), item["title"] or "",
                        item["source"] or "document", item["chunk_index"], raw_metadata or {},
                    ))
                if ids:
                    imported += await asyncio.to_thread(
                        _add_rag_vectors_without_overwriting,
                        collection,
                        ids=ids,
                        embeddings=vectors,
                        documents=documents,
                        metadatas=metadatas,
                    )
        if imported:
            dimension = len(collection.get(include=["embeddings"], limit=1)["embeddings"][0])
            collection.modify(metadata={"vector_dim": dimension})
        return imported
    finally:
        await source_engine.dispose()
        await target_engine.dispose()


def _copy_media_without_overwriting(source: Path, destination: Path) -> int:
    copied = 0
    if not source.exists():
        return copied
    for item in source.rglob("*"):
        if not item.is_file():
            continue
        target = destination / item.relative_to(source)
        if target.exists():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(item, target)
        copied += 1
    return copied


async def migrate(source_database_url: str, source_vector_database_url: str, source_media_dir: Path | None) -> None:
    settings = get_settings()
    target_url = settings.database_url
    source_database_url = make_url(source_database_url)
    source_vector_database_url = make_url(source_vector_database_url)
    if source_database_url.get_backend_name() != "postgresql":
        raise RuntimeError("A origem principal precisa ser PostgreSQL.")
    if source_vector_database_url.get_backend_name() != "postgresql":
        raise RuntimeError("A origem do RAG precisa ser PostgreSQL com pgvector.")
    source_database_url = source_database_url.set(drivername="postgresql+asyncpg")
    source_vector_database_url = source_vector_database_url.set(drivername="postgresql+asyncpg")
    if not target_url.startswith("sqlite"):
        raise RuntimeError("O destino precisa ser SQLite local. Configure TRYMYPOST_DATA_DIR para escolher a pasta.")
    target_db_path = Path(target_url.split("///", 1)[-1])
    target_db_path.parent.mkdir(parents=True, exist_ok=True)
    Path(settings.media_dir).mkdir(parents=True, exist_ok=True)
    vector_path = Path(settings.vector_store_path)
    vector_path.mkdir(parents=True, exist_ok=True)

    counts = await _copy_relational_tables(source_database_url, target_url)
    vector_count = await _copy_rag_vectors(source_vector_database_url, target_url, vector_path)
    media_count = _copy_media_without_overwriting(source_media_dir, Path(settings.media_dir)) if source_media_dir else 0
    print("Migração concluída. Registros lidos por tabela:")
    for table, count in sorted(counts.items()):
        print(f"  {table}: {count}")
    print(f"  chunks RAG: {vector_count}")
    print(f"  arquivos de mídia copiados: {media_count}")
    print(f"  dados locais: {target_db_path.parent}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Migra TryMyPost de PostgreSQL/pgvector para dados locais.")
    parser.add_argument("--source-database-url")
    parser.add_argument("--source-vector-database-url")
    parser.add_argument("--source-media-dir", type=Path)
    parser.add_argument(
        "--legacy-env-file", type=Path,
        default=Path(__file__).resolve().parents[2] / ".env",
        help="arquivo .env antigo; os valores não são exibidos nem gravados no relatório",
    )
    args = parser.parse_args()
    old_env = dotenv_values(args.legacy_env_file) if args.legacy_env_file.is_file() else {}
    source_database_url = (
        args.source_database_url or os.getenv("TRYMYPOST_LEGACY_DATABASE_URL")
        or old_env.get("DATABASE_URL")
    )
    source_vector_url = (
        args.source_vector_database_url or os.getenv("TRYMYPOST_LEGACY_VECTOR_DATABASE_URL")
        or old_env.get("VECTOR_DATABASE_URL")
    )
    source_media_dir = (
        args.source_media_dir or os.getenv("TRYMYPOST_LEGACY_MEDIA_DIR")
        or old_env.get("MEDIA_DIR")
    )
    if not source_database_url or not source_vector_url:
        parser.error("Informe --source-database-url e --source-vector-database-url (ou suas variáveis TRYMYPOST_LEGACY_*).")
    asyncio.run(migrate(
        source_database_url, source_vector_url,
        Path(source_media_dir).expanduser() if source_media_dir else None,
    ))


if __name__ == "__main__":
    main()
