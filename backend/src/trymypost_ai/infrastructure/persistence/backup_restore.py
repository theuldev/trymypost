"""Verified local snapshots and staged restoration for desktop user data."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import tempfile
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from trymypost_ai.infrastructure.persistence.data_migration import (
    DATABASE_NAME,
    DataMigrationError,
    VectorStore,
    _activate_staged_root as _default_activate_staged_root,
    _backup_database,
    _copy_tree,
    _database_is_sanitized,
    create_vector_store,
)

_FORMAT_REVISION = 1
_APP_ID = "com.trymypost.desktop"
_BACKUP_NAME = re.compile(r"backup-\d{4}-\d{2}-\d{2}T\d{6}Z(?:-\d{3})?\Z")


class BackupRestoreError(RuntimeError):
    """A local backup could not be verified or safely activated."""


@dataclass(frozen=True)
class RestoreResult:
    active_root: Path
    recovery_root: Path | None


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _manifest_files(root: Path) -> dict[str, dict[str, int | str]]:
    files: dict[str, dict[str, int | str]] = {}
    for current, directories, filenames in os.walk(root, followlinks=False):
        current_path = Path(current)
        if any((current_path / name).is_symlink() for name in directories + filenames):
            raise BackupRestoreError("Symbolic links are not accepted in backups.")
        for filename in filenames:
            path = current_path / filename
            relative = path.relative_to(root).as_posix()
            files[relative] = {"size": path.stat().st_size, "sha256": _sha256(path)}
    return files


def _write_manifest(
    backup_root: Path,
    *,
    database_integrity: str,
    vector_count: int,
    vector_dimension: int | None,
) -> None:
    manifest = {
        "app_id": _APP_ID,
        "format_revision": _FORMAT_REVISION,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "database_integrity": database_integrity,
        "vector_count": vector_count,
        "vector_dimension": vector_dimension,
        "files": _manifest_files(backup_root),
    }
    temporary = backup_root / ".manifest.tmp"
    temporary.write_text(json.dumps(manifest, indent=2, sort_keys=True), "utf-8")
    os.replace(temporary, backup_root / "manifest.json")


def _safe_backup_name(name: str | None) -> str:
    if name is None:
        return "backup-" + datetime.now(timezone.utc).strftime("%Y-%m-%dT%H%M%SZ")
    if not _BACKUP_NAME.fullmatch(name):
        raise BackupRestoreError("Backup name is invalid.")
    return name


def _validate_database(path: Path) -> None:
    if not path.is_file() or not _database_is_sanitized(path):
        raise BackupRestoreError("Backup database contains credentials or is missing.")
    try:
        with closing(sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)) as db:
            result = db.execute("PRAGMA integrity_check").fetchone()
    except sqlite3.Error as exc:
        raise BackupRestoreError("Backup database could not be validated.") from exc
    if not result or result[0] != "ok":
        raise BackupRestoreError("Backup database integrity check failed.")


def _vector_snapshot(path: Path, factory: Callable[[str | Path], VectorStore]) -> tuple[int, int | None]:
    if not path.is_dir():
        return 0, None
    store = None
    try:
        store = factory(path)
        return store.count, store.dimension
    except Exception as exc:
        raise BackupRestoreError("Vector store could not be validated.") from exc
    finally:
        close = getattr(store, "close", None)
        if callable(close):
            close()


def create_backup(
    active_root: str | Path,
    *,
    backup_root: str | Path | None = None,
    vector_store_factory: Callable[[str | Path], VectorStore] = create_vector_store,
    backup_name: str | None = None,
) -> Path:
    """Create a consistent SQLite/vector/media snapshot then publish atomically."""
    active = Path(active_root).expanduser().resolve()
    backups = Path(backup_root).expanduser().resolve() if backup_root else active / "backups"
    if backups == active or active not in backups.parents:
        raise BackupRestoreError("Backups must be stored below the application data root.")
    if not active.is_dir():
        raise BackupRestoreError("Application data directory is unavailable.")
    name = _safe_backup_name(backup_name)
    backups.mkdir(parents=True, exist_ok=True)
    destination = backups / name
    if destination.exists():
        if backup_name is not None:
            raise BackupRestoreError("A backup with this name already exists.")
        sequence = 1
        while destination.exists() and sequence <= 999:
            destination = backups / f"{name}-{sequence:03d}"
            sequence += 1
        if destination.exists():
            raise BackupRestoreError("Could not allocate a unique backup name.")
    stage = Path(tempfile.mkdtemp(prefix=".backup-staging-", dir=backups))
    try:
        _backup_database(active / DATABASE_NAME, stage / DATABASE_NAME)
        _validate_database(stage / DATABASE_NAME)
        _copy_tree(active / "media", stage / "media")
        _copy_tree(active / "business", stage / "business")
        _copy_tree(active / "vector_store", stage / "vector_store")
        vector_count, vector_dimension = _vector_snapshot(
            stage / "vector_store", vector_store_factory
        )
        _write_manifest(
            stage,
            database_integrity="ok",
            vector_count=vector_count,
            vector_dimension=vector_dimension,
        )
        os.rename(stage, destination)
        return destination
    except BackupRestoreError:
        raise
    except (DataMigrationError, OSError, sqlite3.Error) as exc:
        raise BackupRestoreError("Local backup could not be created safely.") from exc
    finally:
        if stage.exists() and stage.parent == backups and stage.name.startswith(".backup-staging-"):
            shutil.rmtree(stage, ignore_errors=True)


def _verified_manifest(
    backup: Path,
    vector_store_factory: Callable[[str | Path], VectorStore],
) -> dict:
    manifest_path = backup / "manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text("utf-8"))
    except (OSError, ValueError) as exc:
        raise BackupRestoreError("Backup manifest is missing or invalid.") from exc
    if (
        manifest.get("app_id") != _APP_ID
        or manifest.get("format_revision") != _FORMAT_REVISION
        or manifest.get("database_integrity") != "ok"
        or not isinstance(manifest.get("files"), dict)
    ):
        raise BackupRestoreError("Backup manifest is unsupported.")
    expected = manifest["files"]
    actual = _manifest_files(backup)
    actual.pop("manifest.json", None)
    if set(expected) != set(actual):
        raise BackupRestoreError("Backup checksum file list does not match.")
    for relative, details in expected.items():
        if (
            not isinstance(details, dict)
            or details.get("sha256") != actual[relative]["sha256"]
            or details.get("size") != actual[relative]["size"]
        ):
            raise BackupRestoreError("Backup checksum validation failed.")
    _validate_database(backup / DATABASE_NAME)
    vector_count, vector_dimension = _vector_snapshot(
        backup / "vector_store", vector_store_factory
    )
    if vector_count != manifest.get("vector_count") or vector_dimension != manifest.get(
        "vector_dimension"
    ):
        raise BackupRestoreError("Backup vector metadata does not match.")
    return manifest


def _activate_staged_root(staged_root: Path, active_root: Path) -> Path | None:
    return _default_activate_staged_root(staged_root, active_root)


def restore_backup(
    backup_path: str | Path,
    active_root: str | Path,
    *,
    backup_root: str | Path | None = None,
    vector_store_factory: Callable[[str | Path], VectorStore] = create_vector_store,
) -> RestoreResult:
    """Verify a backup, stage it beside the active root, and retain recovery data."""
    active = Path(active_root).expanduser().resolve()
    backups = Path(backup_root).expanduser().resolve() if backup_root else active / "backups"
    candidate = Path(backup_path).expanduser()
    if candidate.is_symlink():
        raise BackupRestoreError("Backup must be a direct child of the app backup directory.")
    backup = candidate.resolve()
    if backup.parent != backups or not _BACKUP_NAME.fullmatch(backup.name):
        raise BackupRestoreError("Backup must be a direct child of the app backup directory.")
    manifest = _verified_manifest(backup, vector_store_factory)
    active.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=f".{active.name}.restore-", dir=active.parent))
    try:
        _backup_database(backup / DATABASE_NAME, stage / DATABASE_NAME)
        _copy_tree(backup / "media", stage / "media")
        _copy_tree(backup / "business", stage / "business")
        _copy_tree(backup / "vector_store", stage / "vector_store")
        # Backups live in the data root, so retain the catalog across restore.
        current_backups = active / "backups"
        if current_backups.is_dir():
            _copy_tree(current_backups, stage / "backups")
        _validate_database(stage / DATABASE_NAME)
        vector_count, vector_dimension = _vector_snapshot(
            stage / "vector_store", vector_store_factory
        )
        if vector_count != manifest["vector_count"] or vector_dimension != manifest[
            "vector_dimension"
        ]:
            raise BackupRestoreError("Staged vector data failed validation.")
        try:
            recovery = _activate_staged_root(stage, active)
        except OSError as exc:
            raise BackupRestoreError("Restore activation failed; current data was retained.") from exc
        return RestoreResult(active_root=active, recovery_root=recovery)
    except BackupRestoreError:
        raise
    except (DataMigrationError, OSError, sqlite3.Error) as exc:
        raise BackupRestoreError("Backup could not be restored safely.") from exc
    finally:
        if stage.exists() and stage.parent == active.parent and stage.name.startswith(
            f".{active.name}.restore-"
        ):
            shutil.rmtree(stage, ignore_errors=True)


def _is_app_backup(
    path: Path,
    vector_store_factory: Callable[[str | Path], VectorStore],
) -> bool:
    if not path.is_dir() or path.is_symlink() or not _BACKUP_NAME.fullmatch(path.name):
        return False
    try:
        _verified_manifest(path, vector_store_factory)
    except (BackupRestoreError, OSError, ValueError):
        return False
    return True


def prune_backups(
    backup_root: str | Path,
    *,
    keep: int = 10,
    vector_store_factory: Callable[[str | Path], VectorStore] = create_vector_store,
) -> int:
    """Remove only verified TryMyPost snapshots beyond the requested retention."""
    if keep < 1:
        raise BackupRestoreError("At least one backup must be retained.")
    root = Path(backup_root).expanduser().resolve()
    if root.name != "backups" or not root.is_dir() or root.is_symlink():
        return 0
    owned = sorted(
        (
            item
            for item in root.iterdir()
            if _is_app_backup(item, vector_store_factory)
        ),
        key=lambda p: p.name,
    )
    removed = 0
    for path in owned[:-keep]:
        if path.resolve().parent != root:
            continue
        shutil.rmtree(path)
        removed += 1
    return removed
