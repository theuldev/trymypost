from __future__ import annotations

import logging
import os
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, runtime_checkable
from uuid import UUID, uuid4

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from trymypost_ai.infrastructure.config import APP_DATA_DIR, get_settings

logger = logging.getLogger(__name__)


class CredentialStoreError(RuntimeError):
    """A sanitized error raised when credential storage is unavailable or unreadable."""


@dataclass(frozen=True)
class CredentialReference:
    """Opaque stable identifier used to address a stored credential."""

    value: UUID

    @classmethod
    def new(cls) -> CredentialReference:
        return cls(uuid4())

    @classmethod
    def parse(cls, value: str) -> CredentialReference:
        try:
            return cls(UUID(value))
        except (AttributeError, TypeError, ValueError):
            raise ValueError("Credential references must be UUIDs") from None

    def __str__(self) -> str:
        return str(self.value)


@runtime_checkable
class CredentialStore(Protocol):
    def set(self, reference: CredentialReference, secret: str) -> None: ...

    def get(self, reference: CredentialReference) -> str | None: ...

    def replace(self, reference: CredentialReference, secret: str) -> None: ...

    def delete(self, reference: CredentialReference) -> None: ...




class EncryptedFileCredentialStore:
    """Secrets encrypted with Fernet, one file per opaque reference.

    ``keys`` is ordered newest first (``MultiFernet``): new secrets use the first
    key and older keys can still decrypt, which allows key rotation.
    A reference is a UUID that is only ever read from the owning account's
    database rows, so accounts cannot address each other's secrets.
    """

    def __init__(self, directory: Path, keys: Sequence[str | bytes]) -> None:
        if not keys:
            raise CredentialStoreError("An encryption key is required")
        try:
            self._fernet = MultiFernet([Fernet(key) for key in keys])
        except (ValueError, TypeError):
            raise CredentialStoreError("The credential encryption key is invalid") from None
        self._directory = Path(directory)

    def _path(self, reference: CredentialReference) -> Path:
        if not isinstance(reference, CredentialReference):
            raise ValueError("A valid credential reference is required")
        return self._directory / f"{reference}.enc"

    def set(self, reference: CredentialReference, secret: str) -> None:
        path = self._path(reference)
        if not isinstance(secret, str) or not secret:
            raise ValueError("Credential values must not be empty")
        try:
            self._directory.mkdir(parents=True, exist_ok=True)
            temporary = path.with_suffix(".tmp")
            temporary.write_bytes(self._fernet.encrypt(secret.encode("utf-8")))
            try:
                temporary.chmod(0o600)
            except OSError:
                pass
            os.replace(temporary, path)
        except OSError:
            raise CredentialStoreError("Could not store the credential") from None

    def get(self, reference: CredentialReference) -> str | None:
        path = self._path(reference)
        try:
            token = path.read_bytes()
        except FileNotFoundError:
            return None
        except OSError:
            raise CredentialStoreError("Could not read the credential") from None
        try:
            return self._fernet.decrypt(token).decode("utf-8")
        except (InvalidToken, UnicodeDecodeError):
            raise CredentialStoreError("The stored credential cannot be decrypted") from None

    def replace(self, reference: CredentialReference, secret: str) -> None:
        self.set(reference, secret)

    def delete(self, reference: CredentialReference) -> None:
        path = self._path(reference)
        try:
            path.unlink(missing_ok=True)
        except OSError:
            raise CredentialStoreError("Could not delete the credential") from None


def _load_keys(settings, data_directory: Path) -> list[str]:
    configured = [key.strip() for key in (settings.secrets_encryption_key or "").split(",") if key.strip()]
    if configured:
        return configured
    # Development convenience: a stable key next to the data. Production must set
    # SECRETS_ENCRYPTION_KEY, otherwise anyone with the data volume can decrypt.
    key_file = data_directory / "secrets.key"
    if key_file.is_file():
        return [key_file.read_text(encoding="utf-8").strip()]
    data_directory.mkdir(parents=True, exist_ok=True)
    key = Fernet.generate_key().decode("ascii")
    key_file.write_text(key, encoding="utf-8")
    try:
        key_file.chmod(0o600)
    except OSError:
        pass
    logger.warning("SECRETS_ENCRYPTION_KEY is not set; generated a local development key.")
    return [key]


_default_store: CredentialStore | None = None


def get_credential_store() -> CredentialStore:
    global _default_store
    if _default_store is None:
        settings = get_settings()
        data_directory = Path(APP_DATA_DIR)
        directory = Path(settings.secrets_dir) if settings.secrets_dir else data_directory / "secrets"
        _default_store = EncryptedFileCredentialStore(directory, _load_keys(settings, data_directory))
    return _default_store


def reset_credential_store() -> None:
    """Forget the cached store (used when configuration changes, e.g. in tests)."""
    global _default_store
    _default_store = None
