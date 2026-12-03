"""Safe, restartable reconciliation of the pre-desktop and desktop data roots.

The coordinator is called during sidecar startup, before the HTTP server begins
serving requests. The desktop root always wins conflicts; the legacy root is
retained as a recovery copy.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
import time
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Protocol

from trymypost_ai.application.rag.service import COLLECTION_NAME
from trymypost_ai.infrastructure.rag.chroma import create_persistent_client

DATABASE_NAME = "trymypost.sqlite3"
_SECRET_COLUMNS = {
    "api_key",
    "embedding_api_key",
    "tavily_api_key",
    "image_api_key",
    "jwt_secret",
}
_MARKER_NAME = ".trymypost-legacy-migration.json"
_REVISION = 1


class DataMigrationError(RuntimeError):
    """A local data migration could not be completed safely."""


@dataclass(frozen=True)
class MigrationReport:
    database_rows_imported: int
    database_conflicts: int
    vector_records_imported: int
    vector_conflicts: int
    media_files_copied: int
    media_collisions: int
    manifest_path: Path
    recovery_root: Path | None = None


class VectorStore(Protocol):
    @property
    def count(self) -> int: ...

    @property
    def dimension(self) -> int | None: ...

    def records(self, batch_size: int = 500): ...

    def add_records(self, records: dict[str, dict]) -> None: ...

    def close(self) -> None: ...


class ChromaVectorStore:
    """Small adapter around the existing Chroma collection contract."""

    def __init__(self, path: str | Path):
        self.client = create_persistent_client(path)
        names = {
            item if isinstance(item, str) else item.name
            for item in self.client.list_collections()
        }
        self.collection = (
            self.client.get_collection(name=COLLECTION_NAME)
            if COLLECTION_NAME in names
            else None
        )

    @property
    def count(self) -> int:
        return int(self.collection.count()) if self.collection is not None else 0

    @property
    def dimension(self) -> int | None:
        if self.collection is None or not self.count:
            return (self.collection.metadata or {}).get("vector_dim") if self.collection else None
        stored = (self.collection.metadata or {}).get("vector_dim")
        if stored:
            return int(stored)
        first = self.collection.get(include=["embeddings"], limit=1)
        embeddings = first.get("embeddings")
        return len(embeddings[0]) if embeddings is not None and len(embeddings) else None

    def records(self, batch_size: int = 500):
        if self.collection is None:
            return
        total = self.count
        for offset in range(0, total, batch_size):
            page = self.collection.get(
                include=["embeddings", "documents", "metadatas"],
                limit=batch_size,
                offset=offset,
            )
            ids = page.get("ids") or []
            vectors = page.get("embeddings")
            documents = page.get("documents") or []
            metadatas = page.get("metadatas") or []
            if vectors is None:
                raise DataMigrationError("Vector store embeddings are unavailable.")
            yield {
                item_id: {
                    "embedding": vector.tolist() if hasattr(vector, "tolist") else list(vector),
                    "document": documents[index],
                    "metadata": metadatas[index] or {},
                }
                for index, (item_id, vector) in enumerate(zip(ids, vectors))
            }

    def add_records(self, records: dict[str, dict]) -> None:
        if not records:
            return
        if self.collection is None:
            self.collection = self.client.get_or_create_collection(
                name=COLLECTION_NAME,
                metadata={"hnsw:space": "cosine"},
            )
        rows = list(records.items())
        self.collection.add(
            ids=[item_id for item_id, _ in rows],
            embeddings=[row["embedding"] for _, row in rows],
            documents=[row["document"] for _, row in rows],
            metadatas=[row["metadata"] for _, row in rows],
        )
        dimension = len(rows[0][1]["embedding"])
        metadata = {
            key: value
            for key, value in (self.collection.metadata or {}).items()
            if not key.startswith("hnsw:")
        }
        self.collection.modify(metadata={**metadata, "vector_dim": dimension})

    def close(self) -> None:
        close = getattr(self.client, "close", None)
        if callable(close):
            close()


def create_vector_store(path: str | Path) -> VectorStore:
    return ChromaVectorStore(path)


def _database_is_sanitized(path: Path) -> bool:
    if not path.is_file():
        return True
    try:
        with closing(sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)) as db:
            tables = [
                row[0]
                for row in db.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                )
            ]
            for table in tables:
                safe_table = table.replace('"', '""')
                columns = {
                    row[1].lower()
                    for row in db.execute(f'PRAGMA table_info("{safe_table}")')
                }
                for column in columns & _SECRET_COLUMNS:
                    safe_column = column.replace('"', '""')
                    found = db.execute(
                        f'SELECT 1 FROM "{safe_table}" WHERE "{safe_column}" IS NOT NULL '
                        f'AND TRIM(CAST("{safe_column}" AS TEXT)) != \'\' LIMIT 1'
                    ).fetchone()
                    if found:
                        return False
    except sqlite3.Error as exc:
        raise DataMigrationError("A data database could not be inspected.") from exc
    return True


def _backup_database(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if not source.is_file():
        with closing(sqlite3.connect(destination)) as db:
            db.execute("PRAGMA journal_mode=DELETE")
        return
    if not _database_is_sanitized(source):
        raise DataMigrationError("Complete credential migration before copying data.")
    try:
        with closing(sqlite3.connect(source)) as source_db, closing(
            sqlite3.connect(destination)
        ) as destination_db:
            source_db.backup(destination_db)
            destination_db.execute("PRAGMA journal_mode=DELETE")
            result = destination_db.execute("PRAGMA integrity_check").fetchone()
            if not result or result[0] != "ok":
                raise DataMigrationError("A SQLite backup failed its integrity check.")
    except sqlite3.Error as exc:
        raise DataMigrationError("A SQLite database could not be copied safely.") from exc


def _merge_databases(source_path: Path, destination_path: Path) -> tuple[int, int]:
    if not source_path.is_file():
        return 0, 0
    if not _database_is_sanitized(source_path):
        raise DataMigrationError("Complete credential migration before copying data.")
    imported = conflicts = 0
    try:
        with closing(sqlite3.connect(source_path)) as source, closing(
            sqlite3.connect(destination_path)
        ) as destination:
            source_tables = [
                row for row in source.execute(
                    "SELECT name, sql FROM sqlite_master WHERE type='table' "
                    "AND name NOT LIKE 'sqlite_%' ORDER BY name"
                )
            ]
            for table, create_sql in source_tables:
                safe_table = table.replace('"', '""')
                total = source.execute(f'SELECT COUNT(*) FROM "{safe_table}"').fetchone()[0]
                # Empty legacy tables have no records to reconcile, even when
                # an earlier version used a different schema for the table.
                if total == 0:
                    continue
                target_exists = destination.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
                ).fetchone()
                if not target_exists:
                    if not create_sql:
                        continue
                    destination.execute(create_sql)
                elif table == "app_settings":
                    # Settings are consumed as a singleton by the desktop app.
                    # A legacy row with a different primary key must not create
                    # a second active configuration during root reconciliation.
                    active_settings = destination.execute(
                        'SELECT COUNT(*) FROM "app_settings"'
                    ).fetchone()[0]
                    if active_settings:
                        legacy_settings = source.execute(
                            'SELECT COUNT(*) FROM "app_settings"'
                        ).fetchone()[0]
                        conflicts += legacy_settings
                        continue
                source_columns = [
                    row for row in source.execute(f'PRAGMA table_info("{safe_table}")')
                ]
                target_columns = list(
                    destination.execute(f'PRAGMA table_info("{safe_table}")')
                )
                source_names = {row[1] for row in source_columns}
                target_names = {row[1] for row in target_columns}
                common = [row[1] for row in source_columns if row[1] in target_names]
                if not common:
                    continue
                for row in target_columns:
                    column_name = row[1]
                    if column_name not in source_names and (
                        row[5] or (row[3] and row[4] is None)
                    ):
                        raise DataMigrationError(
                            "Legacy database schema is incompatible with the current store."
                        )
                quoted_columns = ", ".join(f'"{column.replace(chr(34), chr(34) * 2)}"' for column in common)
                placeholders = ", ".join("?" for _ in common)
                statement = (
                    f'INSERT OR IGNORE INTO "{safe_table}" ({quoted_columns}) '
                    f'VALUES ({placeholders})'
                )
                cursor = source.execute(f'SELECT {quoted_columns} FROM "{safe_table}"')
                before = destination.total_changes
                while rows := cursor.fetchmany(500):
                    destination.executemany(statement, rows)
                inserted = destination.total_changes - before
                imported += inserted
                conflicts += max(0, total - inserted)
                indexes = source.execute(
                    "SELECT sql FROM sqlite_master WHERE type='index' AND tbl_name=? "
                    "AND sql IS NOT NULL",
                    (table,),
                ).fetchall()
                for (index_sql,) in indexes:
                    index_sql = index_sql.replace("CREATE UNIQUE INDEX ", "CREATE UNIQUE INDEX IF NOT EXISTS ", 1)
                    index_sql = index_sql.replace("CREATE INDEX ", "CREATE INDEX IF NOT EXISTS ", 1)
                    destination.execute(index_sql)
            result = destination.execute("PRAGMA integrity_check").fetchone()
            if not result or result[0] != "ok":
                raise DataMigrationError("Merged SQLite data failed its integrity check.")
            destination.commit()
    except DataMigrationError:
        raise
    except sqlite3.Error as exc:
        raise DataMigrationError("SQLite data could not be reconciled safely.") from exc
    if not _database_is_sanitized(destination_path):
        raise DataMigrationError("Credential values remain in the reconciled database.")
    return imported, conflicts


def _copy_tree(source: Path, destination: Path, *, ignore_database: bool = False) -> None:
    if not source.is_dir():
        return
    destination.mkdir(parents=True, exist_ok=True)
    for item in source.iterdir():
        if ignore_database and item.name in {
            DATABASE_NAME,
            f"{DATABASE_NAME}-wal",
            f"{DATABASE_NAME}-shm",
        }:
            continue
        target = destination / item.name
        if item.is_symlink():
            raise DataMigrationError("Symbolic links are not accepted in application data.")
        if item.is_dir():
            _copy_tree(item, target)
        elif item.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            if not target.exists():
                shutil.copy2(item, target)


def _merge_media(source_root: Path, destination_root: Path) -> tuple[int, int]:
    source = source_root / "media"
    destination = destination_root / "media"
    if not source.is_dir():
        return 0, 0
    destination.mkdir(parents=True, exist_ok=True)
    copied = collisions = 0
    for current, directories, files in os.walk(source, followlinks=False):
        current_path = Path(current)
        if any((current_path / name).is_symlink() for name in directories + files):
            raise DataMigrationError("Symbolic links are not accepted in media storage.")
        relative = current_path.relative_to(source)
        target_dir = destination / relative
        target_dir.mkdir(parents=True, exist_ok=True)
        for filename in files:
            source_file = current_path / filename
            target_file = target_dir / filename
            if target_file.exists():
                collisions += 1
                continue
            shutil.copy2(source_file, target_file)
            copied += 1
    return copied, collisions


def _migrate_vectors(
    source_path: Path,
    destination_path: Path,
    vector_store_factory: Callable[[str | Path], VectorStore],
) -> tuple[int, int]:
    if not source_path.is_dir():
        return 0, 0
    source = vector_store_factory(source_path)
    destination = None
    try:
        if source.count == 0:
            return 0, 0
        destination = vector_store_factory(destination_path)
        source_dimension = source.dimension
        destination_dimension = destination.dimension
        if (
            source_dimension is not None
            and destination_dimension is not None
            and source_dimension != destination_dimension
        ):
            raise DataMigrationError("Vector store embedding dimension mismatch.")
        existing_ids = {
            vector_id
            for page in destination.records()
            for vector_id in page
        }
        imported = conflicts = 0
        for page in source.records():
            missing = {
                vector_id: row
                for vector_id, row in page.items()
                if vector_id not in existing_ids
            }
            conflicts += len(page) - len(missing)
            if missing:
                destination.add_records(missing)
                imported += len(missing)
                existing_ids.update(missing)
        if destination.count != len(existing_ids):
            raise DataMigrationError("Vector store record count validation failed.")
        if source_dimension is not None and destination.dimension != source_dimension:
            raise DataMigrationError("Vector store embedding dimension validation failed.")
        return imported, conflicts
    finally:
        for store in (source, destination):
            close = getattr(store, "close", None)
            if callable(close):
                close()


def _activate_staged_root(staged_root: Path, active_root: Path) -> Path | None:
    recovery_root = None
    if active_root.exists():
        recovery_root = active_root.with_name(
            f"{active_root.name}.recovery-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')}"
        )
        os.rename(active_root, recovery_root)
    try:
        for attempt in range(5):
            try:
                os.rename(staged_root, active_root)
                break
            except PermissionError:
                if active_root.exists() or attempt == 4:
                    raise
                time.sleep(0.05 * (2**attempt))
    except OSError:
        if recovery_root is not None and recovery_root.exists() and not active_root.exists():
            os.rename(recovery_root, active_root)
        raise
    return recovery_root


def _source_fingerprint(source_root: Path) -> str:
    return hashlib.sha256(os.path.normcase(str(source_root.resolve())).encode("utf-8")).hexdigest()


def reconcile_data_roots(
    active_root: str | Path,
    legacy_root: str | Path,
    *,
    vector_store_factory: Callable[[str | Path], VectorStore] = create_vector_store,
) -> MigrationReport:
    """Import legacy rows/files into the current data root without deleting source."""
    active = Path(active_root).expanduser().resolve()
    legacy = Path(legacy_root).expanduser().resolve()
    empty_manifest = active / "data-migrations" / "legacy-migration" / "manifest.json"
    if active == legacy or not legacy.exists():
        return MigrationReport(0, 0, 0, 0, 0, 0, empty_manifest)
    marker = active / _MARKER_NAME
    fingerprint = _source_fingerprint(legacy)
    if marker.is_file():
        try:
            if json.loads(marker.read_text("utf-8")).get("source_fingerprint") == fingerprint:
                summary_path = active / "data-migrations" / "legacy-migration" / "manifest.json"
                return MigrationReport(
                    database_rows_imported=0,
                    database_conflicts=0,
                    vector_records_imported=0,
                    vector_conflicts=0,
                    media_files_copied=0,
                    media_collisions=0,
                    manifest_path=summary_path,
                )
        except (OSError, ValueError, KeyError, TypeError):
            pass

    active.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=f".{active.name}.migration-", dir=active.parent))
    try:
        _copy_tree(active, stage, ignore_database=True)
        active_database = active / DATABASE_NAME
        legacy_database = legacy / DATABASE_NAME
        if active_database.is_file():
            _backup_database(active_database, stage / DATABASE_NAME)
            database_imported, database_conflicts = _merge_databases(
                legacy_database, stage / DATABASE_NAME
            )
        else:
            _backup_database(legacy_database, stage / DATABASE_NAME)
            database_imported = database_conflicts = 0

        media_copied, media_collisions = _merge_media(legacy, stage)
        vector_imported, vector_conflicts = _migrate_vectors(
            legacy / "vector_store",
            stage / "vector_store",
            vector_store_factory,
        )
        counts = {
            "database_rows_imported": database_imported,
            "database_conflicts": database_conflicts,
            "vector_records_imported": vector_imported,
            "vector_conflicts": vector_conflicts,
            "media_files_copied": media_copied,
            "media_collisions": media_collisions,
        }
        migration_dir = stage / "data-migrations" / "legacy-migration"
        migration_dir.mkdir(parents=True, exist_ok=True)
        manifest_path = migration_dir / "manifest.json"
        manifest_path.write_text(
            json.dumps(
                {
                    "revision": _REVISION,
                    "source_fingerprint": fingerprint,
                    "completed_at": datetime.now(timezone.utc).isoformat(),
                    **counts,
                },
                indent=2,
            ),
            "utf-8",
        )
        (stage / _MARKER_NAME).write_text(
            json.dumps({"revision": _REVISION, "source_fingerprint": fingerprint}),
            "utf-8",
        )
        try:
            recovery = _activate_staged_root(stage, active)
        except OSError as exc:
            raise DataMigrationError("Data migration activation failed; current data was retained.") from exc
        return MigrationReport(**counts, manifest_path=active / manifest_path.relative_to(stage), recovery_root=recovery)
    except DataMigrationError:
        raise
    except Exception as exc:
        raise DataMigrationError("Local data roots could not be reconciled safely.") from exc
    finally:
        if stage.exists() and stage.parent == active.parent and stage.name.startswith(f".{active.name}.migration-"):
            shutil.rmtree(stage, ignore_errors=True)
