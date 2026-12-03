from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest


API = "/api/v1"


class MemoryCredentialStore:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}
        self.fail_write = False
        self.corrupt_readback = False

    def set(self, reference: Any, secret: str) -> None:
        if self.fail_write:
            raise RuntimeError("credential backend rejected secret-marker")
        self.values[str(reference)] = secret

    def get(self, reference: Any) -> str | None:
        value = self.values.get(str(reference))
        if self.corrupt_readback and value is not None:
            return "different-value"
        return value

    def replace(self, reference: Any, secret: str) -> None:
        self.set(reference, secret)

    def delete(self, reference: Any) -> None:
        self.values.pop(str(reference), None)


@pytest.fixture
def memory_credential_store(monkeypatch: pytest.MonkeyPatch) -> MemoryCredentialStore:
    from trymypost_ai.infrastructure.db.repositories import app_settings_repository
    from trymypost_ai.transport.http import routes

    store = MemoryCredentialStore()
    monkeypatch.setattr(app_settings_repository, "get_credential_store", lambda: store)
    monkeypatch.setattr(routes, "get_credential_store", lambda: store)
    return store


def test_settings_never_return_provider_secrets_and_put_is_write_only(
    api_client,
    test_db_path: Path,
    memory_credential_store: MemoryCredentialStore,
) -> None:
    marker = "api-secret-marker-must-not-return"
    response = api_client.put(f"{API}/settings", json={"api_key": marker})

    assert response.status_code == 200
    payload = response.json()
    assert marker not in response.text
    assert "api_key" not in payload
    assert payload["api_key_configured"] is True
    assert payload["api_key_reference"] in memory_credential_store.values
    assert memory_credential_store.values[payload["api_key_reference"]] == marker

    fetched = api_client.get(f"{API}/settings")
    assert fetched.status_code == 200
    assert marker not in fetched.text
    assert "api_key" not in fetched.json()
    assert fetched.json()["api_key_configured"] is True

    with sqlite3.connect(test_db_path) as connection:
        database_secret = connection.execute(
            "SELECT api_key FROM app_settings"
        ).fetchone()[0]
    assert database_secret is None

    async def load_runtime_settings() -> str | None:
        from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

        from trymypost_ai.infrastructure.db.repositories.app_settings_repository import (
            AppSettingsRepository,
        )

        engine = create_async_engine(f"sqlite+aiosqlite:///{test_db_path.as_posix()}")
        try:
            session_factory = async_sessionmaker(engine, expire_on_commit=False)
            async with session_factory() as session:
                runtime_settings = await AppSettingsRepository.get_for_use(session)
                assert runtime_settings is not None
                assert runtime_settings.api_key == marker
                await session.commit()
                return runtime_settings.api_key
        finally:
            await engine.dispose()

    assert asyncio.run(load_runtime_settings()) == marker


def test_put_replaces_a_secret_without_echoing_it(
    api_client,
    memory_credential_store: MemoryCredentialStore,
) -> None:
    first = api_client.put(f"{API}/settings", json={"api_key": "first-marker"})
    first_ref = first.json()["api_key_reference"]
    replacement = "replacement-marker-must-not-return"

    response = api_client.put(f"{API}/settings", json={"api_key": replacement})

    assert response.status_code == 200
    assert replacement not in response.text
    assert response.json()["api_key_reference"] != first_ref
    assert memory_credential_store.values[response.json()["api_key_reference"]] == replacement
    assert first_ref not in memory_credential_store.values


def test_delete_removes_vault_entry_and_clears_selected_reference(
    api_client,
    memory_credential_store: MemoryCredentialStore,
) -> None:
    saved = api_client.put(f"{API}/settings", json={"tavily_api_key": "tavily-marker"})
    reference = saved.json()["tavily_api_key_reference"]

    response = api_client.delete(
        f"{API}/settings/credentials/tavily_api_key/{reference}"
    )

    assert response.status_code == 200
    assert reference not in memory_credential_store.values
    fetched = api_client.get(f"{API}/settings")
    assert fetched.json()["tavily_api_key_configured"] is False
    assert fetched.json()["tavily_api_key_reference"] is None
    assert "tavily-marker" not in fetched.text


def test_legacy_vault_entry_can_be_selected_without_returning_its_value(
    api_client,
    test_db_path: Path,
    memory_credential_store: MemoryCredentialStore,
) -> None:
    api_client.put(f"{API}/settings", json={"api_key": "active-marker"})
    legacy_reference = str(uuid4())
    legacy_marker = "legacy-marker-must-not-return"
    memory_credential_store.values[legacy_reference] = legacy_marker
    with sqlite3.connect(test_db_path) as connection:
        connection.execute(
            "INSERT INTO stored_credentials (reference, credential_type, source) "
            "VALUES (?, 'api_key', 'legacy')",
            (legacy_reference,),
        )

    response = api_client.put(
        f"{API}/settings/credentials/api_key/select",
        json={"reference": legacy_reference},
    )

    assert response.status_code == 200
    assert response.json()["api_key_reference"] == legacy_reference
    assert response.json()["api_key_configured"] is True
    assert legacy_marker not in response.text


def test_credential_failure_is_generic_and_does_not_log_secret(
    api_client,
    memory_credential_store: MemoryCredentialStore,
    caplog: pytest.LogCaptureFixture,
) -> None:
    memory_credential_store.fail_write = True
    marker = "secret-marker-must-not-log"

    response = api_client.put(f"{API}/settings", json={"api_key": marker})

    assert response.status_code == 503
    assert marker not in response.text
    assert marker not in caplog.text


def _create_legacy_settings_db(path: Path, *, api_key: str, tavily_key: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as connection:
        connection.execute(
            "CREATE TABLE app_settings ("
            "id VARCHAR(36) PRIMARY KEY, api_key VARCHAR(255), "
            "embedding_api_key VARCHAR(255), tavily_api_key VARCHAR(255), "
            "image_api_key VARCHAR(255))"
        )
        connection.execute(
            "INSERT INTO app_settings (id, api_key, tavily_api_key) VALUES (?, ?, ?)",
            ("settings", api_key, tavily_key),
        )


def _secrets(path: Path) -> tuple[str | None, str | None]:
    with sqlite3.connect(path) as connection:
        return connection.execute(
            "SELECT api_key, tavily_api_key FROM app_settings"
        ).fetchone()


def test_credential_migration_preserves_both_roots_and_creates_sanitized_backup(
    tmp_path: Path,
) -> None:
    from trymypost_ai.infrastructure.credentials import CredentialReference
    from trymypost_ai.infrastructure.persistence.credential_migration import (
        migrate_credential_databases,
    )

    active = tmp_path / "desktop" / "trymypost.sqlite3"
    legacy = tmp_path / "TryMyPost" / "trymypost.sqlite3"
    _create_legacy_settings_db(active, api_key="active-key-marker", tavily_key="active-search-marker")
    _create_legacy_settings_db(legacy, api_key="legacy-key-marker", tavily_key="legacy-search-marker")
    (active.parent / "jwt.secret").write_text("unused-active-marker", encoding="utf-8")
    (legacy.parent / "jwt.secret").write_text("unused-legacy-marker", encoding="utf-8")
    store = MemoryCredentialStore()

    result = migrate_credential_databases(active, legacy, store)

    assert result.migrated_credentials == 4
    assert _secrets(active) == (None, None)
    assert _secrets(legacy) == (None, None)
    assert not (active.parent / "jwt.secret").exists()
    assert not (legacy.parent / "jwt.secret").exists()
    assert {"active-key-marker", "active-search-marker", "legacy-key-marker", "legacy-search-marker"} == set(store.values.values())
    assert result.backups
    for backup in result.backups:
        assert _secrets(backup) == (None, None)
        with sqlite3.connect(backup) as connection:
            assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"

    with sqlite3.connect(active) as connection:
        selected_ref = connection.execute(
            "SELECT api_key_credential_ref FROM app_settings"
        ).fetchone()[0]
        active_options = connection.execute(
            "SELECT credential_type, source FROM stored_credentials ORDER BY source"
        ).fetchall()
    assert store.get(CredentialReference.parse(selected_ref)) == "active-key-marker"
    assert ("api_key", "legacy") in active_options
    assert ("api_key", "desktop") in active_options


def test_credential_migration_does_not_clear_either_database_when_vault_write_fails(
    tmp_path: Path,
) -> None:
    from trymypost_ai.infrastructure.persistence.credential_migration import (
        CredentialMigrationError,
        migrate_credential_databases,
    )

    active = tmp_path / "desktop.sqlite3"
    legacy = tmp_path / "legacy.sqlite3"
    _create_legacy_settings_db(active, api_key="active-secret-marker", tavily_key="")
    _create_legacy_settings_db(legacy, api_key="legacy-secret-marker", tavily_key="")
    store = MemoryCredentialStore()
    store.fail_write = True
    (active.parent / "jwt.secret").write_text("unused-active-marker", encoding="utf-8")
    (legacy.parent / "jwt.secret").write_text("unused-legacy-marker", encoding="utf-8")

    with pytest.raises(CredentialMigrationError):
        migrate_credential_databases(active, legacy, store)

    assert _secrets(active) == ("active-secret-marker", "")
    assert _secrets(legacy) == ("legacy-secret-marker", "")
    assert (active.parent / "jwt.secret").exists()
    assert (legacy.parent / "jwt.secret").exists()


def test_credential_migration_retries_idempotently_after_vault_is_available(
    tmp_path: Path,
) -> None:
    from trymypost_ai.infrastructure.persistence.credential_migration import (
        CredentialMigrationError,
        migrate_credential_databases,
    )

    active = tmp_path / "desktop.sqlite3"
    legacy = tmp_path / "legacy.sqlite3"
    _create_legacy_settings_db(active, api_key="active-secret-marker", tavily_key="")
    _create_legacy_settings_db(legacy, api_key="legacy-secret-marker", tavily_key="")
    store = MemoryCredentialStore()
    store.corrupt_readback = True

    with pytest.raises(CredentialMigrationError):
        migrate_credential_databases(active, legacy, store)
    assert _secrets(active)[0] == "active-secret-marker"
    assert _secrets(legacy)[0] == "legacy-secret-marker"

    store.corrupt_readback = False
    result = migrate_credential_databases(active, legacy, store)
    assert result.migrated_credentials == 2
    assert _secrets(active) == (None, None)
    assert _secrets(legacy) == (None, None)


def test_credential_migration_recovers_after_one_database_was_sanitized(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from trymypost_ai.infrastructure.persistence import credential_migration

    active = tmp_path / "desktop.sqlite3"
    legacy = tmp_path / "legacy.sqlite3"
    _create_legacy_settings_db(active, api_key="active-secret-marker", tavily_key="")
    _create_legacy_settings_db(legacy, api_key="legacy-secret-marker", tavily_key="")
    store = MemoryCredentialStore()
    original_sanitize = credential_migration._sanitize_database

    def fail_on_legacy(path: Path) -> bool:
        if path == legacy.resolve():
            raise credential_migration.CredentialMigrationError(
                "injected sanitize failure"
            )
        return original_sanitize(path)

    monkeypatch.setattr(credential_migration, "_sanitize_database", fail_on_legacy)
    with pytest.raises(credential_migration.CredentialMigrationError):
        credential_migration.migrate_credential_databases(active, legacy, store)

    assert _secrets(active) == (None, None)
    assert _secrets(legacy) == ("legacy-secret-marker", "")

    monkeypatch.setattr(credential_migration, "_sanitize_database", original_sanitize)
    result = credential_migration.migrate_credential_databases(active, legacy, store)

    assert result.migrated_credentials == 1
    assert _secrets(active) == (None, None)
    assert _secrets(legacy) == (None, None)
