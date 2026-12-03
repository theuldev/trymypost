from __future__ import annotations

import logging
import os
import sys
from uuid import UUID, uuid4

import pytest

from trymypost_ai.infrastructure.credentials import store as credential_store_module
from trymypost_ai.infrastructure.credentials import (
    CredentialReference,
    CredentialStoreError,
    WindowsCredentialStore,
)


class FakeWindowsVault:
    def __init__(self) -> None:
        self.values: dict[tuple[str, str], str] = {}
        self.error: Exception | None = None

    def set_password(self, service: str, account: str, password: str) -> None:
        if self.error:
            raise self.error
        self.values[(service, account)] = password

    def get_password(self, service: str, account: str) -> str | None:
        if self.error:
            raise self.error
        return self.values.get((service, account))

    def delete_password(self, service: str, account: str) -> None:
        if self.error:
            raise self.error
        self.values.pop((service, account), None)


class InsecureBackend:
    def set_password(self, service: str, account: str, password: str) -> None:
        pass

    def get_password(self, service: str, account: str) -> str | None:
        return None

    def delete_password(self, service: str, account: str) -> None:
        pass


def _store(backend: FakeWindowsVault | None = None) -> tuple[WindowsCredentialStore, FakeWindowsVault]:
    selected_backend = backend or FakeWindowsVault()
    return (
        WindowsCredentialStore(
            selected_backend,
            expected_backend_type=FakeWindowsVault,
        ),
        selected_backend,
    )


def test_set_get_replace_and_delete_uses_opaque_reference() -> None:
    store, backend = _store()
    reference = CredentialReference.new()
    assert UUID(str(reference))

    store.set(reference, "first-secret")
    assert store.get(reference) == "first-secret"
    store.replace(reference, "replacement-secret")
    assert store.get(reference) == "replacement-secret"
    store.delete(reference)
    assert store.get(reference) is None
    assert backend.values == {}


def test_missing_entry_is_none_and_delete_is_idempotent() -> None:
    store, _ = _store()
    reference = CredentialReference.new()

    assert store.get(reference) is None
    store.delete(reference)
    store.delete(reference)


@pytest.mark.parametrize("operation", ["set", "get", "delete"])
def test_backend_errors_are_sanitized_and_never_logged(
    caplog: pytest.LogCaptureFixture,
    operation: str,
) -> None:
    store, backend = _store()
    reference = CredentialReference.new()
    backend.error = RuntimeError("backend echoed secret-marker-do-not-log")

    with caplog.at_level(logging.DEBUG):
        with pytest.raises(CredentialStoreError) as error:
            if operation == "set":
                store.set(reference, "secret-marker-do-not-log")
            elif operation == "get":
                store.get(reference)
            else:
                store.delete(reference)

    assert "secret-marker-do-not-log" not in str(error.value)
    assert "secret-marker-do-not-log" not in caplog.text
    assert error.value.__cause__ is None


def test_rejects_missing_default_keyring_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        credential_store_module,
        "_load_default_backend",
        lambda: (None, FakeWindowsVault),
    )
    with pytest.raises(CredentialStoreError):
        WindowsCredentialStore()


def test_rejects_unrecognized_keyring_backend() -> None:
    with pytest.raises(CredentialStoreError):
        WindowsCredentialStore(
            InsecureBackend(),
            expected_backend_type=FakeWindowsVault,
        )


def test_rejects_invalid_reference_and_empty_secret() -> None:
    store, _ = _store()
    with pytest.raises(ValueError):
        CredentialReference.parse("provider-name-is-not-an-opaque-id")
    with pytest.raises(ValueError):
        store.set(CredentialReference(uuid4()), "")


@pytest.mark.skipif(
    sys.platform != "win32"
    or os.environ.get("TRYMYPOST_RUN_WINDOWS_CREDENTIAL_TEST") != "1",
    reason="requires an explicit disposable Windows Credential Manager integration run",
)
def test_windows_credential_manager_round_trip_and_cleanup() -> None:
    import keyring
    from keyring.backends.Windows import WinVaultKeyring

    assert type(keyring.get_keyring()) is WinVaultKeyring
    store = WindowsCredentialStore()
    reference = CredentialReference.new()
    first_value = f"temporary-integration-value-{uuid4()}"
    replacement_value = f"temporary-integration-replacement-{uuid4()}"

    try:
        store.set(reference, first_value)
        assert store.get(reference) == first_value
        store.replace(reference, replacement_value)
        assert store.get(reference) == replacement_value
    finally:
        store.delete(reference)

    assert store.get(reference) is None
