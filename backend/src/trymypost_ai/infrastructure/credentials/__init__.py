"""Operating-system credential storage adapters."""

from .store import (
    CredentialReference,
    CredentialStore,
    CredentialStoreError,
    WindowsCredentialStore,
    get_credential_store,
)

__all__ = [
    "CredentialReference",
    "CredentialStore",
    "CredentialStoreError",
    "WindowsCredentialStore",
    "get_credential_store",
]
