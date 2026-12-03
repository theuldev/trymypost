from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from trymypost_ai.infrastructure.persistence import data_migration
from trymypost_ai.infrastructure.db.session import _upgrade_legacy_sqlite_database
from trymypost_ai.infrastructure.rag.chroma import create_persistent_client


class FakeVectorStore:
    def __init__(self, path: str | Path):
        self.path = Path(path).resolve()
        self.path.mkdir(parents=True, exist_ok=True)
        self.file = self.path / "vectors.json"
        self.rows = json.loads(self.file.read_text("utf-8")) if self.file.exists() else {}

    @property
    def count(self) -> int:
        return len(self.rows)

    @property
    def dimension(self) -> int | None:
        dimensions = {len(row["embedding"]) for row in self.rows.values()}
        assert len(dimensions) <= 1
        return next(iter(dimensions), None)

    def records(self, batch_size: int = 100):
        values = list(self.rows.items())
        for start in range(0, len(values), batch_size):
            yield dict(values[start : start + batch_size])

    def add_records(self, records: dict[str, dict]) -> None:
        self.path.mkdir(parents=True, exist_ok=True)
        for key, value in records.items():
            self.rows.setdefault(key, value)
        self.file.write_text(json.dumps(self.rows), "utf-8")


@pytest.fixture(autouse=True)
def clear_fake_vectors():
    yield


def _database(root: Path, rows: list[tuple[str, str]]) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    path = root / "trymypost.sqlite3"
    with closing(sqlite3.connect(path)) as db:
        db.execute("BEGIN")
        db.execute("CREATE TABLE notes (id TEXT PRIMARY KEY, body TEXT NOT NULL)")
        db.executemany("INSERT INTO notes VALUES (?, ?)", rows)
        db.commit()
    return path


def _rows(path: Path) -> dict[str, str]:
    with closing(sqlite3.connect(path)) as db:
        return dict(db.execute("SELECT id, body FROM notes"))


def _vector(embedding: list[float], document: str, marker: str) -> dict:
    return {
        "embedding": embedding,
        "document": document,
        "metadata": {"marker": marker},
    }


def test_reconcile_keeps_active_conflicts_and_imports_legacy_data(tmp_path: Path):
    active = tmp_path / "desktop-data"
    legacy = tmp_path / "TryMyPost"
    active_db = _database(active, [("same", "desktop version"), ("desktop", "keep")])
    legacy_db = _database(legacy, [("same", "legacy version"), ("legacy", "import")])
    (active / "media").mkdir()
    (legacy / "media").mkdir()
    (active / "media" / "resume.pdf").write_bytes(b"desktop file")
    (legacy / "media" / "resume.pdf").write_bytes(b"legacy file")
    (legacy / "media" / "cover.pdf").write_bytes(b"legacy only")

    FakeVectorStore(active / "vector_store").add_records(
        {"same-vector": _vector([1.0, 0.0], "desktop", "active")}
    )
    FakeVectorStore(legacy / "vector_store").add_records(
        {
            "same-vector": _vector([0.0, 1.0], "legacy", "legacy"),
            "legacy-vector": _vector([0.5, 0.5], "new", "legacy"),
        }
    )

    report = data_migration.reconcile_data_roots(
        active,
        legacy,
        vector_store_factory=FakeVectorStore,
    )

    assert _rows(active_db) == {
        "same": "desktop version",
        "desktop": "keep",
        "legacy": "import",
    }
    assert _rows(legacy_db) == {"same": "legacy version", "legacy": "import"}
    assert (active / "media" / "resume.pdf").read_bytes() == b"desktop file"
    assert (active / "media" / "cover.pdf").read_bytes() == b"legacy only"
    assert FakeVectorStore(active / "vector_store").rows == {
        "same-vector": _vector([1.0, 0.0], "desktop", "active"),
        "legacy-vector": _vector([0.5, 0.5], "new", "legacy"),
    }
    assert report.database_rows_imported == 1
    assert report.database_conflicts == 1
    assert report.vector_records_imported == 1
    assert report.vector_conflicts == 1
    assert report.media_files_copied == 1
    assert report.media_collisions == 1
    assert report.manifest_path.is_file()
    assert b"desktop version" not in report.manifest_path.read_bytes()
    assert hashlib.sha256((active / "media" / "cover.pdf").read_bytes()).hexdigest()


@pytest.mark.parametrize("has_legacy_rows", [False, True])
def test_reconcile_handles_incompatible_legacy_table(tmp_path: Path, has_legacy_rows: bool):
    active = tmp_path / "active"
    legacy = tmp_path / "legacy"
    active_db = _database(active, [("active", "keep")])
    legacy_db = _database(legacy, [("legacy", "import")])
    with closing(sqlite3.connect(active_db)) as db:
        db.execute("CREATE TABLE video_kits (id TEXT PRIMARY KEY, video_id TEXT NOT NULL)")
        db.execute("INSERT INTO video_kits VALUES ('active-kit', 'active-video')")
        db.commit()
    with closing(sqlite3.connect(legacy_db)) as db:
        db.execute("CREATE TABLE video_kits (id TEXT PRIMARY KEY, filename TEXT NOT NULL)")
        if has_legacy_rows:
            db.execute("INSERT INTO video_kits VALUES ('legacy-kit', 'legacy.mp4')")
        db.commit()

    if has_legacy_rows:
        with pytest.raises(data_migration.DataMigrationError, match="schema is incompatible"):
            data_migration.reconcile_data_roots(active, legacy, vector_store_factory=FakeVectorStore)
    else:
        report = data_migration.reconcile_data_roots(active, legacy, vector_store_factory=FakeVectorStore)
        assert report.database_rows_imported == 1
        assert _rows(active_db) == {"active": "keep", "legacy": "import"}
    with closing(sqlite3.connect(active_db)) as db:
        assert db.execute("SELECT id, video_id FROM video_kits").fetchall() == [
            ("active-kit", "active-video")
        ]


def test_reconcile_keeps_app_settings_singleton_when_ids_differ(tmp_path: Path):
    active = tmp_path / "desktop-data"
    legacy = tmp_path / "legacy-data"
    active_db = _database(active, [("desktop", "keep")])
    legacy_db = _database(legacy, [("legacy", "import")])
    with closing(sqlite3.connect(active_db)) as db:
        db.execute(
            "CREATE TABLE app_settings (id TEXT PRIMARY KEY, provider TEXT NOT NULL)"
        )
        db.execute("INSERT INTO app_settings VALUES ('desktop-settings', 'OPENAI')")
        db.commit()
    with closing(sqlite3.connect(legacy_db)) as db:
        db.execute(
            "CREATE TABLE app_settings (id TEXT PRIMARY KEY, provider TEXT NOT NULL)"
        )
        db.execute("INSERT INTO app_settings VALUES ('legacy-settings', 'GOOGLE')")
        db.commit()

    report = data_migration.reconcile_data_roots(
        active, legacy, vector_store_factory=FakeVectorStore
    )

    with closing(sqlite3.connect(active_db)) as db:
        settings = db.execute("SELECT id, provider FROM app_settings").fetchall()
    assert settings == [("desktop-settings", "OPENAI")]
    assert report.database_conflicts == 1


def test_reconcile_is_idempotent_and_retains_source_root(tmp_path: Path):
    active = tmp_path / "active"
    legacy = tmp_path / "legacy"
    _database(active, [("active", "first")])
    legacy_db = _database(legacy, [("legacy", "second")])
    FakeVectorStore(legacy / "vector_store").add_records(
        {"legacy-vector": _vector([1.0, 0.0], "doc", "source")}
    )

    first = data_migration.reconcile_data_roots(
        active, legacy, vector_store_factory=FakeVectorStore
    )
    second = data_migration.reconcile_data_roots(
        active, legacy, vector_store_factory=FakeVectorStore
    )

    assert first.database_rows_imported == 1
    assert second.database_rows_imported == 0
    assert second.vector_records_imported == 0
    assert _rows(active / "trymypost.sqlite3") == {
        "active": "first",
        "legacy": "second",
    }
    assert legacy_db.is_file()
    assert _rows(legacy_db) == {"legacy": "second"}


def test_reconcile_rejects_embedding_dimension_mismatch_without_activation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    active = tmp_path / "active"
    legacy = tmp_path / "legacy"
    active_db = _database(active, [("active", "stable")])
    _database(legacy, [("legacy", "source")])
    FakeVectorStore(active / "vector_store").add_records(
        {"active-vector": _vector([1.0, 0.0], "active", "active")}
    )
    FakeVectorStore(legacy / "vector_store").add_records(
        {"legacy-vector": _vector([0.0, 1.0, 0.0], "legacy", "legacy")}
    )

    with pytest.raises(data_migration.DataMigrationError, match="dimension"):
        data_migration.reconcile_data_roots(
            active, legacy, vector_store_factory=FakeVectorStore
        )

    assert _rows(active_db) == {"active": "stable"}
    assert not (active / "trymypost.sqlite3").with_suffix(".sqlite3.tmp").exists()


def test_reconcile_does_not_activate_staging_after_activation_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    active = tmp_path / "active"
    legacy = tmp_path / "legacy"
    active_db = _database(active, [("active", "stable")])
    _database(legacy, [("legacy", "source")])

    def fail_activation(*_args, **_kwargs):
        raise OSError("injected activation failure")

    monkeypatch.setattr(data_migration, "_activate_staged_root", fail_activation)
    with pytest.raises(data_migration.DataMigrationError, match="activation"):
        data_migration.reconcile_data_roots(active, legacy, vector_store_factory=FakeVectorStore)

    assert _rows(active_db) == {"active": "stable"}
    assert _rows(legacy / "trymypost.sqlite3") == {"legacy": "source"}


def test_reconcile_refuses_unsanitized_provider_credentials(tmp_path: Path):
    active = tmp_path / "active"
    legacy = tmp_path / "legacy"
    _database(active, [("active", "stable")])
    secret_db = _database(legacy, [("legacy", "source")])
    with closing(sqlite3.connect(secret_db)) as db:
        db.execute("ALTER TABLE notes ADD COLUMN api_key TEXT")
        db.execute("UPDATE notes SET api_key = ?", ("never-copy-this",))
        db.commit()

    with pytest.raises(data_migration.DataMigrationError, match="credential migration"):
        data_migration.reconcile_data_roots(active, legacy, vector_store_factory=FakeVectorStore)

    assert _rows(active / "trymypost.sqlite3") == {"active": "stable"}
    assert _rows(secret_db) == {"legacy": "source"}


@pytest.mark.asyncio
async def test_legacy_schema_is_upgraded_before_database_merge(tmp_path: Path):
    legacy_root = tmp_path / "legacy"
    legacy_root.mkdir()
    path = legacy_root / "trymypost.sqlite3"
    with closing(sqlite3.connect(path)) as db:
        db.execute(
            "CREATE TABLE app_settings ("
            "id INTEGER PRIMARY KEY, provider VARCHAR(50) NOT NULL, "
            "model_name VARCHAR(100) NOT NULL, api_key VARCHAR(255), "
            "tavily_api_key VARCHAR(255), temperature FLOAT NOT NULL, "
            "language VARCHAR(10) NOT NULL, updated_at DATETIME NOT NULL)"
        )
        db.execute(
            "INSERT INTO app_settings VALUES (1, 'GOOGLE', 'gemini-test', "
            "NULL, NULL, 0.4, 'pt-BR', CURRENT_TIMESTAMP)"
        )
        db.commit()

    await _upgrade_legacy_sqlite_database(path)

    with closing(sqlite3.connect(path)) as db:
        revision = db.execute("SELECT version_num FROM alembic_version").fetchone()[0]
        columns = {row[1] for row in db.execute("PRAGMA table_info(app_settings)")}
        settings = db.execute(
            "SELECT id, provider, model_name, language FROM app_settings"
        ).fetchone()
    assert revision == "0007_rag_original_resume"
    assert "api_key_credential_ref" in columns
    assert settings == ("1", "GOOGLE", "gemini-test", "pt-BR")


def test_reconcile_moves_real_chroma_embeddings_and_keeps_active_ids(tmp_path: Path):
    active = tmp_path / "desktop-data"
    legacy = tmp_path / "TryMyPost"
    _database(active, [("desktop", "current")])
    _database(legacy, [("legacy", "import")])
    active_client = create_persistent_client(active / "vector_store")
    active_collection = active_client.get_or_create_collection(
        name="trymypost_chunks",
        metadata={"hnsw:space": "cosine", "vector_dim": 2},
    )
    active_collection.add(
        ids=["shared-vector"],
        embeddings=[[1.0, 0.0]],
        documents=["desktop chunk"],
        metadatas=[{"source": "desktop"}],
    )
    active_client.close()
    legacy_client = create_persistent_client(legacy / "vector_store")
    legacy_collection = legacy_client.get_or_create_collection(
        name="trymypost_chunks",
        metadata={"hnsw:space": "cosine", "vector_dim": 2},
    )
    legacy_collection.add(
        ids=["shared-vector", "legacy-vector"],
        embeddings=[[0.0, 1.0], [0.7, 0.3]],
        documents=["legacy conflict", "legacy chunk"],
        metadatas=[{"source": "legacy-conflict"}, {"source": "legacy"}],
    )
    legacy_client.close()

    report = data_migration.reconcile_data_roots(active, legacy)

    migrated_client = create_persistent_client(active / "vector_store")
    try:
        collection = migrated_client.get_collection(name="trymypost_chunks")
        rows = collection.get(include=["embeddings", "documents", "metadatas"])
    finally:
        migrated_client.close()
    by_id = dict(zip(rows["ids"], zip(rows["documents"], rows["metadatas"])))
    assert report.vector_records_imported == 1
    assert report.vector_conflicts == 1
    assert set(by_id) == {"shared-vector", "legacy-vector"}
    assert by_id["shared-vector"] == ("desktop chunk", {"source": "desktop"})
    assert by_id["legacy-vector"] == ("legacy chunk", {"source": "legacy"})


def test_real_chroma_query_survives_persistent_client_restart(tmp_path: Path):
    """Exercise local vector insertion, nearest-neighbor query and disk reopen.

    These fixed vectors are storage fixtures, not evidence of provider-backed
    text embedding quality or end-to-end RAG ingestion.
    """
    vector_path = tmp_path / "rag-vectors"
    client = create_persistent_client(vector_path)
    collection = client.get_or_create_collection(
        name="trymypost_chunks",
        metadata={"hnsw:space": "cosine", "vector_dim": 2},
    )
    collection.add(
        ids=["preferred", "other"],
        embeddings=[[1.0, 0.0], [0.0, 1.0]],
        documents=["synthetic target chunk", "unrelated synthetic chunk"],
        metadatas=[{"source": "synthetic"}, {"source": "synthetic"}],
    )
    client.close()

    reopened = create_persistent_client(vector_path)
    try:
        persisted = reopened.get_collection(name="trymypost_chunks")
        result = persisted.query(
            query_embeddings=[[0.95, 0.05]],
            n_results=1,
            include=["documents", "metadatas", "distances"],
        )
    finally:
        reopened.close()

    assert result["ids"] == [["preferred"]]
    assert result["documents"] == [["synthetic target chunk"]]
    assert result["metadatas"] == [[{"source": "synthetic"}]]
    assert result["distances"][0][0] < 0.01
