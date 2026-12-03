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
            "INSERT INTO stored_credentials (reference, credential_type, source, user_id) "
            "VALUES (?, 'api_key', 'legacy', ?)",
            (legacy_reference, api_client.user_id),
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
