from __future__ import annotations

from dataclasses import dataclass
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from typing import Iterable
from uuid import uuid4

from trymypost_ai.infrastructure.credentials import CredentialReference, CredentialStore


SECRET_FIELDS = {
    "api_key": ("api_key_credential_ref", "api_key"),
    "embedding_api_key": ("embedding_api_key_credential_ref", "embedding_api_key"),
    "tavily_api_key": ("tavily_api_key_credential_ref", "tavily_api_key"),
    "image_api_key": ("image_api_key_credential_ref", "image_api_key"),
}
SECRET_COLUMNS = tuple(SECRET_FIELDS)


class CredentialMigrationError(RuntimeError):
    """Sanitized and retryable credential migration failure."""


@dataclass(frozen=True)
class CredentialMigrationResult:
    migrated_credentials: int
    backups: tuple[Path, ...]


@dataclass(frozen=True)
class _PendingCredential:
    reference: str
    credential_type: str
    source: str
    secret: str


@dataclass(frozen=True)
class _DatabaseState:
    path: Path
    source: str
    catalog: tuple[tuple[str, str, str], ...]
    pending: tuple[_PendingCredential, ...]
    has_secrets: bool


def _connect(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA busy_timeout=10000")
    return connection


def _prepare_database(path: Path, source: str) -> _DatabaseState | None:
    if not path.is_file():
        return None
    try:
        with closing(_connect(path)) as connection:
            tables = {
                row[0]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            if "app_settings" not in tables:
                return None

            columns = {
                row[1]
                for row in connection.execute("PRAGMA table_info(app_settings)")
            }
            for reference_column, _ in SECRET_FIELDS.values():
                if reference_column not in columns:
                    connection.execute(
                        f"ALTER TABLE app_settings ADD COLUMN {reference_column} VARCHAR(36)"
                    )
                    columns.add(reference_column)
            for secret_column in SECRET_COLUMNS:
                if secret_column not in columns:
                    connection.execute(
                        f"ALTER TABLE app_settings ADD COLUMN {secret_column} VARCHAR(255)"
                    )
                    columns.add(secret_column)

            connection.execute(
                "CREATE TABLE IF NOT EXISTS stored_credentials ("
                "reference VARCHAR(36) PRIMARY KEY, "
                "credential_type VARCHAR(40) NOT NULL, "
                "source VARCHAR(20) NOT NULL DEFAULT 'desktop', "
                "created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP)"
            )
            connection.commit()

            rows = connection.execute(
                "SELECT rowid AS _migration_rowid, * FROM app_settings"
            ).fetchall()
            pending: dict[str, _PendingCredential] = {}
            has_secrets = False
            for row in rows:
                for secret_column, (reference_column, credential_type) in SECRET_FIELDS.items():
                    secret = row[secret_column]
                    reference = row[reference_column]
                    if secret is not None:
                        has_secrets = True
                    if not secret:
                        continue
                    if not reference:
                        reference = str(uuid4())
                        connection.execute(
                            f"UPDATE app_settings SET {reference_column}=? WHERE rowid=?",
                            (reference, row["_migration_rowid"]),
                        )
                    entry = _PendingCredential(
                        reference=str(CredentialReference.parse(reference)),
                        credential_type=credential_type,
                        source=source,
                        secret=str(secret),
                    )
                    previous = pending.get(entry.reference)
                    if previous is not None and previous.secret != entry.secret:
                        raise CredentialMigrationError(
                            "Conflicting credentials share one vault reference"
                        )
                    pending[entry.reference] = entry
                    connection.execute(
                        "INSERT INTO stored_credentials (reference, credential_type, source) "
                        "VALUES (?, ?, ?) ON CONFLICT(reference) DO UPDATE SET "
                        "credential_type=excluded.credential_type, "
                        "source=excluded.source",
                        (entry.reference, credential_type, source),
                    )
                for _, (reference_column, credential_type) in SECRET_FIELDS.items():
                    reference = row[reference_column]
                    if reference:
                        normalized_reference = str(CredentialReference.parse(reference))
                        connection.execute(
                            "INSERT OR IGNORE INTO stored_credentials "
                            "(reference, credential_type, source) VALUES (?, ?, ?)",
                            (normalized_reference, credential_type, source),
                        )
            connection.commit()
            catalog_rows = connection.execute(
                "SELECT reference, credential_type, source FROM stored_credentials"
            ).fetchall()
            catalog = tuple(
                (row["reference"], row["credential_type"], row["source"])
                for row in catalog_rows
            )
            return _DatabaseState(
                path=path,
                source=source,
                catalog=catalog,
                pending=tuple(pending.values()),
                has_secrets=has_secrets,
            )
    except CredentialMigrationError:
        raise
    except Exception:
        raise CredentialMigrationError("Could not prepare a local database for credential migration") from None


def _copy_legacy_catalog(active_path: Path, states: Iterable[_DatabaseState]) -> None:
    legacy_entries = [
        entry
        for state in states
        if state.source == "legacy"
        for entry in state.catalog
    ]
    if not legacy_entries:
        return
    try:
        with closing(_connect(active_path)) as connection:
            for reference, credential_type, _source in legacy_entries:
                connection.execute(
                    "INSERT OR IGNORE INTO stored_credentials "
                    "(reference, credential_type, source) VALUES (?, ?, 'legacy')",
                    (reference, credential_type),
                )
            connection.commit()
    except Exception:
        raise CredentialMigrationError("Could not preserve legacy credential choices") from None


def _sanitize_database(path: Path) -> bool:
    try:
        with closing(_connect(path)) as connection:
            tables = {
                row[0]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            if "app_settings" not in tables:
                return False
            columns = {
                row[1]
                for row in connection.execute("PRAGMA table_info(app_settings)")
            }
            secret_columns = [column for column in SECRET_COLUMNS if column in columns]
            if not secret_columns:
                return False
            set_clause = ", ".join(f"{column}=NULL" for column in secret_columns)
            cursor = connection.execute(f"UPDATE app_settings SET {set_clause}")
            changed = cursor.rowcount > 0
            connection.commit()
            if not changed:
                return False
            checkpoint = connection.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            if checkpoint and checkpoint[0] != 0:
                raise CredentialMigrationError("Local database WAL checkpoint is busy")
            connection.execute("VACUUM")
            remaining = connection.execute(
                "SELECT 1 FROM app_settings WHERE "
                + " OR ".join(f"{column} IS NOT NULL" for column in secret_columns)
                + " LIMIT 1"
            ).fetchone()
            integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
            if remaining or integrity != "ok":
                raise CredentialMigrationError("Local database sanitization validation failed")
            return True
    except CredentialMigrationError:
        raise
    except Exception:
        raise CredentialMigrationError("Could not sanitize a local database") from None


def _create_sanitized_backup(database_path: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        with closing(_connect(database_path)) as source, closing(sqlite3.connect(destination)) as backup:
            source.backup(backup)
            integrity = backup.execute("PRAGMA integrity_check").fetchone()[0]
            if integrity != "ok":
                raise CredentialMigrationError("Sanitized recovery snapshot validation failed")
            if "app_settings" in {
                row[0]
                for row in backup.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }:
                columns = {row[1] for row in backup.execute("PRAGMA table_info(app_settings)")}
                present = [column for column in SECRET_COLUMNS if column in columns]
                if present and backup.execute(
                    "SELECT 1 FROM app_settings WHERE "
                    + " OR ".join(f"{column} IS NOT NULL" for column in present)
                    + " LIMIT 1"
                ).fetchone():
                    raise CredentialMigrationError("Recovery snapshot contains a credential")
    except CredentialMigrationError:
        raise
    except Exception:
        raise CredentialMigrationError("Could not create a sanitized recovery snapshot") from None


def migrate_credential_databases(
    active_database_path: Path,
    legacy_database_path: Path | None,
    credential_store: CredentialStore | None = None,
) -> CredentialMigrationResult:
    """Move existing SQLite secrets to the OS vault before clearing either DB.

    References and catalog rows commit before vault writes so a retry uses the
    same vault accounts. No secret column is cleared until every write has been
    read back successfully from the vault.
    """
    active_path = Path(active_database_path).expanduser().resolve()
    paths: list[tuple[Path, str]] = [(active_path, "desktop")]
    if legacy_database_path:
        legacy_path = Path(legacy_database_path).expanduser().resolve()
        if legacy_path != active_path:
            paths.append((legacy_path, "legacy"))

    states = tuple(
        state
        for path, source in paths
        if (state := _prepare_database(path, source)) is not None
    )
    pending: dict[str, _PendingCredential] = {}
    for state in states:
        for entry in state.pending:
            previous = pending.get(entry.reference)
            if previous is not None and previous.secret != entry.secret:
                raise CredentialMigrationError("Conflicting credentials share one vault reference")
            pending[entry.reference] = entry

    if pending:
        if credential_store is None:
            try:
                from trymypost_ai.infrastructure.credentials import get_credential_store

                credential_store = get_credential_store()
            except Exception:
                raise CredentialMigrationError("Secure credential storage is unavailable") from None
        for entry in pending.values():
            try:
                reference = CredentialReference.parse(entry.reference)
                credential_store.set(reference, entry.secret)
                if credential_store.get(reference) != entry.secret:
                    raise CredentialMigrationError("Vault readback validation failed")
            except CredentialMigrationError:
                raise
            except Exception:
                raise CredentialMigrationError("Could not move a credential to the OS vault") from None

    if active_path.exists():
        _copy_legacy_catalog(active_path, states)

    changed_paths: list[Path] = []
    for state in states:
        if state.has_secrets and _sanitize_database(state.path):
            changed_paths.append(state.path)

    backup_paths: list[Path] = []
    if changed_paths:
        backup_directory = active_path.parent / "backups" / "credential-migration"
        suffix = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ") + "-" + uuid4().hex[:8]
        for index, path in enumerate(changed_paths):
            label = "desktop" if path == active_path else "legacy"
            destination = backup_directory / f"{label}-{path.stem}-{suffix}-{index}.sqlite3"
            _create_sanitized_backup(path, destination)
            backup_paths.append(destination)

    for data_root in {path.parent for path, _source in paths}:
        jwt_secret_file = data_root / "jwt.secret"
        try:
            jwt_secret_file.unlink(missing_ok=True)
        except OSError:
            raise CredentialMigrationError("Could not remove an unused legacy authentication file") from None

    return CredentialMigrationResult(
        migrated_credentials=len(pending),
        backups=tuple(backup_paths),
    )
