from __future__ import annotations

from dataclasses import dataclass
import sys
from typing import Protocol, runtime_checkable
from uuid import UUID, uuid4


SERVICE_NAME = "com.trymypost.desktop.provider-credentials"


class CredentialStoreError(RuntimeError):
    """A sanitized error raised when secure credential storage is unavailable."""


@dataclass(frozen=True)
class CredentialReference:
    """Opaque stable identifier used to address a credential in the OS vault."""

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


class _KeyringBackend(Protocol):
    def set_password(self, service: str, username: str, password: str) -> None: ...

    def get_password(self, service: str, username: str) -> str | None: ...

    def delete_password(self, service: str, username: str) -> None: ...


def _load_default_backend() -> tuple[object, type[object]]:
    if sys.platform != "win32":
        raise CredentialStoreError("Windows Credential Manager is unavailable")
    try:
        import keyring
        from keyring.backends.Windows import WinVaultKeyring

        return keyring.get_keyring(), WinVaultKeyring
    except Exception:
        raise CredentialStoreError("Windows Credential Manager is unavailable") from None


class WindowsCredentialStore:
    """Keyring adapter restricted to the Windows Credential Locker backend."""

    def __init__(
        self,
        backend: _KeyringBackend | None = None,
        *,
        expected_backend_type: type[object] | None = None,
    ) -> None:
        if backend is None:
            backend, expected_backend_type = _load_default_backend()
        elif expected_backend_type is None:
            raise ValueError("Injected keyring backends require an explicit expected type")

        if expected_backend_type is None or type(backend) is not expected_backend_type:
            raise CredentialStoreError("Required Windows Credential Manager backend is unavailable")
        self._backend = backend

    def set(self, reference: CredentialReference, secret: str) -> None:
        if not isinstance(reference, CredentialReference):
            raise ValueError("A valid credential reference is required")
        if not isinstance(secret, str) or not secret:
            raise ValueError("Credential values must not be empty")
        try:
            self._backend.set_password(SERVICE_NAME, str(reference), secret)
        except Exception:
            raise CredentialStoreError("Could not store the credential in Windows Credential Manager") from None

    def get(self, reference: CredentialReference) -> str | None:
        if not isinstance(reference, CredentialReference):
            raise ValueError("A valid credential reference is required")
        try:
            value = self._backend.get_password(SERVICE_NAME, str(reference))
        except Exception:
            raise CredentialStoreError("Could not read the credential from Windows Credential Manager") from None
        if value is not None and not isinstance(value, str):
            raise CredentialStoreError("Windows Credential Manager returned an invalid credential")
        return value

    def replace(self, reference: CredentialReference, secret: str) -> None:
        self.set(reference, secret)

    def delete(self, reference: CredentialReference) -> None:
        if not isinstance(reference, CredentialReference):
            raise ValueError("A valid credential reference is required")
        if self.get(reference) is None:
            return
        try:
            self._backend.delete_password(SERVICE_NAME, str(reference))
        except Exception:
            raise CredentialStoreError("Could not delete the credential from Windows Credential Manager") from None


_default_store: CredentialStore | None = None


def get_credential_store() -> CredentialStore:
    global _default_store
    if _default_store is None:
        _default_store = WindowsCredentialStore()
    return _default_store
