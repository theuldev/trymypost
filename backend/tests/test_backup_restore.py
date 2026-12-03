from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from trymypost_ai.infrastructure.persistence import backup_restore
from trymypost_ai.infrastructure.persistence import data_migration


class FakeVectorStore:
    def __init__(self, path: str | Path):
        self.path = Path(path)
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
        for key, value in records.items():
            self.rows.setdefault(key, value)
        self.file.write_text(json.dumps(self.rows), "utf-8")


@pytest.fixture(autouse=True)
def clear_data_migration_adapter(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(data_migration, "create_vector_store", lambda path: FakeVectorStore(path), raising=False)


def _active_root(root: Path, text: str = "before") -> None:
    root.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(root / "trymypost.sqlite3")) as db:
        db.execute("BEGIN")
        db.execute("CREATE TABLE notes (id TEXT PRIMARY KEY, body TEXT NOT NULL)")
        db.execute("INSERT INTO notes VALUES ('one', ?)", (text,))
        db.commit()
    (root / "media").mkdir(exist_ok=True)
    (root / "media" / "resume.txt").write_text(text, "utf-8")
    FakeVectorStore(root / "vector_store").add_records(
        {"chunk-1": {"embedding": [0.2, 0.8], "document": text, "metadata": {"n": 1}}}
    )


def _db_body(path: Path) -> str:
    with closing(sqlite3.connect(path)) as db:
        return db.execute("SELECT body FROM notes WHERE id='one'").fetchone()[0]


def test_backup_is_consistent_verified_and_restore_keeps_recovery(tmp_path: Path):
    active = tmp_path / "active"
    _active_root(active)
    backup_root = active / "backups"
    private_video = active / "business" / "kit" / "original.mp4"
    private_video.parent.mkdir(parents=True)
    private_video.write_bytes(b"private-video")

    backup = backup_restore.create_backup(
        active,
        backup_root=backup_root,
        vector_store_factory=FakeVectorStore,
    )
    manifest = json.loads((backup / "manifest.json").read_text("utf-8"))
    assert manifest["database_integrity"] == "ok"
    assert manifest["vector_count"] == 1
    assert manifest["vector_dimension"] == 2
    assert "trymypost.sqlite3" in manifest["files"]
    assert manifest["files"]["media/resume.txt"]["sha256"]
    assert manifest["files"]["business/kit/original.mp4"]["sha256"]

    with closing(sqlite3.connect(active / "trymypost.sqlite3")) as db:
        db.execute("UPDATE notes SET body='after'")
        db.commit()
    (active / "media" / "resume.txt").write_text("after", "utf-8")
    FakeVectorStore(active / "vector_store").add_records(
        {"chunk-2": {"embedding": [0.1, 0.9], "document": "after", "metadata": {}}}
    )

    restored = backup_restore.restore_backup(
        backup,
        active,
        backup_root=backup_root,
        vector_store_factory=FakeVectorStore,
    )

    assert _db_body(active / "trymypost.sqlite3") == "before"
    assert (active / "media" / "resume.txt").read_text("utf-8") == "before"
    assert (active / "business" / "kit" / "original.mp4").read_bytes() == b"private-video"
    assert FakeVectorStore(active / "vector_store").count == 1
    assert restored.recovery_root.is_dir()
    assert backup.is_dir()


def test_restore_rejects_tampered_backup_before_changing_active_root(tmp_path: Path):
    active = tmp_path / "active"
    _active_root(active)
    backup_root = active / "backups"
    backup = backup_restore.create_backup(
        active, backup_root=backup_root, vector_store_factory=FakeVectorStore
    )
    (backup / "media" / "resume.txt").write_text("tampered", "utf-8")

    with pytest.raises(backup_restore.BackupRestoreError, match="checksum"):
        backup_restore.restore_backup(
            backup, active, backup_root=backup_root, vector_store_factory=FakeVectorStore
        )

    assert _db_body(active / "trymypost.sqlite3") == "before"
    assert (active / "media" / "resume.txt").read_text("utf-8") == "before"


def test_incomplete_backup_is_not_published(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    active = tmp_path / "active"
    _active_root(active)
    backup_root = active / "backups"

    def fail_manifest(*_args, **_kwargs):
        raise OSError("injected interruption")

    monkeypatch.setattr(backup_restore, "_write_manifest", fail_manifest)
    with pytest.raises(backup_restore.BackupRestoreError, match="backup"):
        backup_restore.create_backup(
            active, backup_root=backup_root, vector_store_factory=FakeVectorStore
        )

    assert not list(backup_root.glob("backup-*"))


def test_restore_activation_failure_leaves_active_store_usable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    active = tmp_path / "active"
    _active_root(active)
    backup_root = active / "backups"
    backup = backup_restore.create_backup(
        active, backup_root=backup_root, vector_store_factory=FakeVectorStore
    )
    with closing(sqlite3.connect(active / "trymypost.sqlite3")) as db:
        db.execute("UPDATE notes SET body='current'")
        db.commit()

    def fail_activation(*_args, **_kwargs):
        raise OSError("injected activation failure")

    monkeypatch.setattr(backup_restore, "_activate_staged_root", fail_activation)
    with pytest.raises(backup_restore.BackupRestoreError, match="activation"):
        backup_restore.restore_backup(
            backup, active, backup_root=backup_root, vector_store_factory=FakeVectorStore
        )

    assert _db_body(active / "trymypost.sqlite3") == "current"


def test_retention_only_removes_verified_app_backups(tmp_path: Path):
    active = tmp_path / "active"
    _active_root(active)
    backup_root = active / "backups"
    old = backup_restore.create_backup(
        active,
        backup_root=backup_root,
        vector_store_factory=FakeVectorStore,
        backup_name="backup-2026-01-01T000000Z",
    )
    new = backup_restore.create_backup(
        active,
        backup_root=backup_root,
        vector_store_factory=FakeVectorStore,
        backup_name="backup-2026-01-02T000000Z",
    )
    unrelated = backup_root / "manual-copy"
    unrelated.mkdir()
    (unrelated / "note.txt").write_text("keep", "utf-8")

    removed = backup_restore.prune_backups(
        backup_root, keep=1, vector_store_factory=FakeVectorStore
    )

    assert removed == 1
    assert not old.exists()
    assert new.is_dir()
    assert unrelated.is_dir()
