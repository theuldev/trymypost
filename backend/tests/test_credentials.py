from __future__ import annotations

import logging
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from cryptography.fernet import Fernet

from trymypost_ai.infrastructure.config import get_settings
from trymypost_ai.infrastructure.credentials import (
    CredentialReference,
    CredentialStoreError,
    EncryptedFileCredentialStore,
    get_credential_store,
    reset_credential_store,
)
from trymypost_ai.infrastructure.credentials import store as store_module

KEY = Fernet.generate_key().decode()


def _store(tmp_path: Path, *keys: str) -> EncryptedFileCredentialStore:
    return EncryptedFileCredentialStore(tmp_path / "secrets", list(keys) or [KEY])


def test_set_get_replace_and_delete_uses_opaque_reference(tmp_path: Path) -> None:
    store = _store(tmp_path)
    reference = CredentialReference.new()

    assert isinstance(reference.value, UUID)
    store.set(reference, "first-secret")
    assert store.get(reference) == "first-secret"
    store.replace(reference, "second-secret")
    assert store.get(reference) == "second-secret"
    store.delete(reference)
    assert store.get(reference) is None


def test_missing_entry_is_none_and_delete_is_idempotent(tmp_path: Path) -> None:
    store = _store(tmp_path)
    reference = CredentialReference.new()

    assert store.get(reference) is None
    store.delete(reference)
    store.delete(reference)


def test_secrets_are_encrypted_at_rest(tmp_path: Path) -> None:
    store = _store(tmp_path)
    reference = CredentialReference.new()

    store.set(reference, "plaintext-marker-value")

    files = list((tmp_path / "secrets").iterdir())
    assert [file.name for file in files] == [f"{reference}.enc"]
    assert b"plaintext-marker-value" not in files[0].read_bytes()


def test_a_different_key_cannot_read_the_secret_and_errors_are_sanitized(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    reference = CredentialReference.new()
    _store(tmp_path).set(reference, "plaintext-marker-value")

    with caplog.at_level(logging.DEBUG):
        with pytest.raises(CredentialStoreError) as error:
            _store(tmp_path, Fernet.generate_key().decode()).get(reference)

    assert "plaintext-marker-value" not in str(error.value) + caplog.text


def test_key_rotation_reads_old_secrets_and_writes_with_the_new_key(tmp_path: Path) -> None:
    old_key, new_key = Fernet.generate_key().decode(), Fernet.generate_key().decode()
    reference = CredentialReference.new()
    _store(tmp_path, old_key).set(reference, "rotating-secret")

    rotated = _store(tmp_path, new_key, old_key)
    assert rotated.get(reference) == "rotating-secret"
    rotated.replace(reference, "rotating-secret")

    assert _store(tmp_path, new_key).get(reference) == "rotating-secret"


def test_corrupted_files_raise_a_sanitized_error(tmp_path: Path) -> None:
    store = _store(tmp_path)
    reference = CredentialReference.new()
    store.set(reference, "secret")
    (tmp_path / "secrets" / f"{reference}.enc").write_bytes(b"not a fernet token")

    with pytest.raises(CredentialStoreError):
        store.get(reference)


def test_rejects_invalid_reference_empty_secret_and_bad_keys(tmp_path: Path) -> None:
    store = _store(tmp_path)

    with pytest.raises(ValueError):
        CredentialReference.parse("../../etc/passwd")
    with pytest.raises(ValueError):
        store.set("not-a-reference", "secret")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        store.set(CredentialReference.new(), "")
    with pytest.raises(CredentialStoreError):
        EncryptedFileCredentialStore(tmp_path, ["not-a-valid-key"])
    with pytest.raises(CredentialStoreError):
        EncryptedFileCredentialStore(tmp_path, [])


def test_default_store_uses_the_configured_key_and_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SECRETS_ENCRYPTION_KEY", KEY)
    monkeypatch.setenv("SECRETS_DIR", str(tmp_path / "vault"))
    get_settings.cache_clear()
    reset_credential_store()
    try:
        reference = CredentialReference.new()
        get_credential_store().set(reference, "configured-secret")

        assert (tmp_path / "vault" / f"{reference}.enc").is_file()
        assert EncryptedFileCredentialStore(tmp_path / "vault", [KEY]).get(reference) == "configured-secret"
    finally:
        monkeypatch.delenv("SECRETS_ENCRYPTION_KEY")
        monkeypatch.delenv("SECRETS_DIR")
        get_settings.cache_clear()
        reset_credential_store()


def test_a_development_key_is_generated_once_when_none_is_configured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("SECRETS_ENCRYPTION_KEY", raising=False)
    get_settings.cache_clear()
    try:
        first = store_module._load_keys(get_settings(), tmp_path)
        second = store_module._load_keys(get_settings(), tmp_path)

        assert first == second and len(first) == 1
        assert (tmp_path / "secrets.key").read_text(encoding="utf-8").strip() == first[0]
        Fernet(first[0])  # a valid key
    finally:
        get_settings.cache_clear()


def test_an_unrelated_reference_is_not_readable(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.set(CredentialReference.new(), "someone-elses-secret")

    assert store.get(CredentialReference(uuid4())) is None
