"""Drive credentials in the encrypted credential store and the access-token provider for ``DriveClient``.

The store (``infrastructure/credentials``) holds one JSON blob
``{"client_id", "client_secret", "refresh_token"}`` per Drive connection; the
database keeps only the opaque ``CredentialReference`` UUID. Nothing here
touches the database, FastAPI or the real store unless the caller omits the
``store`` argument (then ``get_credential_store()`` is used lazily).
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

import httpx

from trymypost_ai.infrastructure.credentials import (
    CredentialReference,
    CredentialStore,
    get_credential_store,
)
from trymypost_ai.integrations.drive import (
    DRIVE_SCOPE,
    DriveAuthError,
    DriveTransientError,
)
from trymypost_ai.integrations.google_oauth import (
    AuthorizedAccount,
    AuthorizedCallback,
    GoogleOAuthError,
    GoogleOAuthManager,
    InvalidGrantError,
    refresh_access_token,
)


DRIVE_OAUTH_SCOPES = (DRIVE_SCOPE,)  # ``openid email`` are added by the manager
REFRESH_MARGIN_SECONDS = 60.0

_TRANSIENT_OAUTH_CODES = frozenset({
    "oauth_provider_timeout",
    "oauth_provider_unavailable",
    "oauth_connection_failed",
    "oauth_token_response_invalid",
})


class DriveCredentialsUnavailableError(DriveAuthError):
    """The vault has no usable blob for the reference: the user must reconnect."""


@dataclass(frozen=True)
class DriveCredentials:
    client_id: str
    client_secret: str = field(repr=False)
    refresh_token: str = field(repr=False)

    def __post_init__(self) -> None:
        for name in ("client_id", "client_secret", "refresh_token"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip() or "\n" in value or "\r" in value:
                raise ValueError(f"Drive credential field {name!r} is required")

    @classmethod
    def from_authorized_account(cls, account: AuthorizedAccount) -> DriveCredentials:
        return cls(account.client_id, account.client_secret, account.refresh_token)

    def to_json(self) -> str:
        return json.dumps(
            {
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "refresh_token": self.refresh_token,
            },
            separators=(",", ":"),
        )

    @classmethod
    def from_json(cls, raw: str) -> DriveCredentials:
        try:
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError
            return cls(data["client_id"], data["client_secret"], data["refresh_token"])
        except (ValueError, KeyError, TypeError):
            raise DriveCredentialsUnavailableError(
                "Stored Drive credentials are unreadable", reason="credentials_invalid"
            ) from None


# --------------------------------------------------------------------------- credential store access


def _store(store: CredentialStore | None) -> CredentialStore:
    return store if store is not None else get_credential_store()


async def store_drive_credentials(
    credentials: DriveCredentials, *, store: CredentialStore | None = None
) -> CredentialReference:
    """Write the blob under a fresh reference and return it (store it in the DB)."""
    reference = CredentialReference.new()
    await asyncio.to_thread(_store(store).set, reference, credentials.to_json())
    return reference


async def replace_drive_credentials(
    reference: CredentialReference,
    credentials: DriveCredentials,
    *,
    store: CredentialStore | None = None,
) -> None:
    await asyncio.to_thread(_store(store).replace, reference, credentials.to_json())


async def load_drive_credentials(
    reference: CredentialReference, *, store: CredentialStore | None = None
) -> DriveCredentials:
    """Read the blob. Raises ``DriveCredentialsUnavailableError`` (a ``DriveAuthError``)
    when it is missing or corrupt; ``CredentialStoreError`` if the credential store itself fails."""
    raw = await asyncio.to_thread(_store(store).get, reference)
    if raw is None:
        raise DriveCredentialsUnavailableError(
            "Drive credentials are missing from the credential store", reason="credentials_missing"
        )
    return DriveCredentials.from_json(raw)


async def delete_drive_credentials(
    reference: CredentialReference, *, store: CredentialStore | None = None
) -> None:
    await asyncio.to_thread(_store(store).delete, reference)


# --------------------------------------------------------------------------- token provider


class DriveTokenProvider:
    """Async callable returning a valid Drive access token.

    * Loads the credential blob once, on first use.
    * Caches the access token until ``refresh_margin`` seconds before it
      expires; concurrent callers share a single refresh.
    * ``invalidate()`` drops the cached token (``DriveClient`` calls it after a
      401) so the next call refreshes.
    * ``invalid_grant`` (and a rejected OAuth client) raise ``DriveAuthError``;
      timeouts, 429 and 5xx from Google raise ``DriveTransientError``. Failures
      are not remembered: the next call tries again.
    """

    def __init__(
        self,
        reference: CredentialReference,
        *,
        store: CredentialStore | None = None,
        http: httpx.AsyncClient | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
        refresh_margin: float = REFRESH_MARGIN_SECONDS,
    ) -> None:
        self._reference = reference
        self._store = store
        self._http = http
        self._transport = transport
        self._clock = clock
        self._margin = refresh_margin
        self._credentials: DriveCredentials | None = None
        self._access_token: str | None = None
        self._expires_at = 0.0
        self._lock = asyncio.Lock()

    async def __call__(self) -> str:
        token = self._cached()
        if token is not None:
            return token
        async with self._lock:
            token = self._cached()
            if token is not None:
                return token
            return await self._refresh()

    def invalidate(self) -> None:
        self._access_token = None
        self._expires_at = 0.0

    def _cached(self) -> str | None:
        if self._access_token is not None and self._clock() < self._expires_at - self._margin:
            return self._access_token
        return None

    async def _refresh(self) -> str:
        if self._credentials is None:
            self._credentials = await load_drive_credentials(self._reference, store=self._store)
        credentials = self._credentials
        try:
            tokens = await refresh_access_token(
                credentials.client_id,
                credentials.client_secret,
                credentials.refresh_token,
                http=self._http,
                transport=self._transport,
            )
        except InvalidGrantError:
            self.invalidate()
            raise DriveAuthError(
                "Google rejected the stored refresh token; Drive must be reconnected",
                reason="invalid_grant",
            ) from None
        except GoogleOAuthError as exc:
            self.invalidate()
            if exc.code in _TRANSIENT_OAUTH_CODES:
                raise DriveTransientError(
                    "Could not refresh the Drive access token", status_code=exc.status_code, reason=exc.code
                ) from None
            raise DriveAuthError(
                "Google rejected the Drive OAuth client", status_code=None, reason=exc.code
            ) from None
        self._access_token = tokens.access_token
        self._expires_at = self._clock() + tokens.expires_in
        return tokens.access_token


def make_token_provider(
    reference: CredentialReference,
    *,
    store: CredentialStore | None = None,
    http: httpx.AsyncClient | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    clock: Callable[[], float] = time.monotonic,
    refresh_margin: float = REFRESH_MARGIN_SECONDS,
) -> DriveTokenProvider:
    """Build the ``token_provider`` for ``DriveClient`` from a vault reference."""
    return DriveTokenProvider(
        reference,
        store=store,
        http=http,
        transport=transport,
        clock=clock,
        refresh_margin=refresh_margin,
    )


# --------------------------------------------------------------------------- OAuth wiring


def create_drive_oauth_manager(
    on_authorized: AuthorizedCallback,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> GoogleOAuthManager:
    """A ``GoogleOAuthManager`` for the Drive scope that fails the flow
    (``oauth_scope_missing``) if the user unticks the Drive permission.

    ``on_authorized(user_id, account)`` should call ``store_drive_credentials(
    DriveCredentials.from_authorized_account(account))`` and persist the
    returned reference plus ``account.email`` in the account's Drive connection row.
    """
    return GoogleOAuthManager(
        scopes=DRIVE_OAUTH_SCOPES,
        on_authorized=on_authorized,
        required_scopes=DRIVE_OAUTH_SCOPES,
        transport=transport,
    )
