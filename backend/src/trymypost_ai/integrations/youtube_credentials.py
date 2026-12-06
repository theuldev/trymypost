"""YouTube credentials in the OS vault and the access-token provider for ``YoutubeClient``.

The credential store (``infrastructure/credentials``) holds one JSON blob
``{"client_id", "client_secret", "refresh_token"}`` per YouTube connection; the database keeps
only the opaque ``CredentialReference`` UUID. The YouTube channel can belong to another Google
account than the Drive folders, so this connection has its own client, grant and vault entry (the
code mirrors ``drive_credentials`` on purpose and shares nothing with it but the OAuth core).
Nothing here touches the database, FastAPI or the real keyring unless the caller omits the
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
from trymypost_ai.integrations.google_oauth import (
    AuthorizedAccount,
    AuthorizedCallback,
    GoogleOAuthError,
    GoogleOAuthManager,
    InvalidGrantError,
    refresh_access_token,
)
from trymypost_ai.integrations.youtube import YoutubeAuthError, YoutubeTransientError


# Upload only: it cannot read, edit or delete anything on the channel.
YOUTUBE_SCOPE = "https://www.googleapis.com/auth/youtube.upload"
YOUTUBE_OAUTH_SCOPES = (YOUTUBE_SCOPE,)  # ``openid email`` are added by the manager
REFRESH_MARGIN_SECONDS = 60.0

_TRANSIENT_OAUTH_CODES = frozenset({
    "oauth_provider_timeout",
    "oauth_provider_unavailable",
    "oauth_connection_failed",
    "oauth_token_response_invalid",
})


class YoutubeCredentialsUnavailableError(YoutubeAuthError):
    """The credential store has no usable blob for the reference: the person must reconnect."""


@dataclass(frozen=True)
class YoutubeCredentials:
    client_id: str
    client_secret: str = field(repr=False)
    refresh_token: str = field(repr=False)

    def __post_init__(self) -> None:
        for name in ("client_id", "client_secret", "refresh_token"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip() or "\n" in value or "\r" in value:
                raise ValueError(f"YouTube credential field {name!r} is required")

    @classmethod
    def from_authorized_account(cls, account: AuthorizedAccount) -> YoutubeCredentials:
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
    def from_json(cls, raw: str) -> YoutubeCredentials:
        try:
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError
            return cls(data["client_id"], data["client_secret"], data["refresh_token"])
        except (ValueError, KeyError, TypeError):
            raise YoutubeCredentialsUnavailableError("credentials_invalid") from None


# --------------------------------------------------------------------------- vault access


def _store(store: CredentialStore | None) -> CredentialStore:
    return store if store is not None else get_credential_store()


async def store_youtube_credentials(
    credentials: YoutubeCredentials, *, store: CredentialStore | None = None
) -> CredentialReference:
    """Write the blob under a fresh reference and return it (store it in the DB)."""
    reference = CredentialReference.new()
    await asyncio.to_thread(_store(store).set, reference, credentials.to_json())
    return reference


async def replace_youtube_credentials(
    reference: CredentialReference,
    credentials: YoutubeCredentials,
    *,
    store: CredentialStore | None = None,
) -> None:
    await asyncio.to_thread(_store(store).replace, reference, credentials.to_json())


async def load_youtube_credentials(
    reference: CredentialReference, *, store: CredentialStore | None = None
) -> YoutubeCredentials:
    """Read the blob. Raises ``YoutubeCredentialsUnavailableError`` (a ``YoutubeAuthError``)
    when it is missing or corrupt; ``CredentialStoreError`` if the credential store itself fails."""
    raw = await asyncio.to_thread(_store(store).get, reference)
    if raw is None:
        raise YoutubeCredentialsUnavailableError("credentials_missing")
    return YoutubeCredentials.from_json(raw)


async def delete_youtube_credentials(
    reference: CredentialReference, *, store: CredentialStore | None = None
) -> None:
    await asyncio.to_thread(_store(store).delete, reference)


# --------------------------------------------------------------------------- token provider


class YoutubeTokenProvider:
    """Async callable returning a valid YouTube access token.

    * Loads the credential blob once, on first use.
    * Caches the access token until ``refresh_margin`` seconds before it expires; concurrent
      callers share a single refresh.
    * ``invalidate()`` drops the cached token (``YoutubeClient`` calls it after a 401) so the
      next call refreshes.
    * ``invalid_grant`` (and a rejected OAuth client) raise ``YoutubeAuthError``; timeouts, 429
      and 5xx from Google raise ``YoutubeTransientError``. Failures are not remembered: the next
      call tries again.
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
        self._credentials: YoutubeCredentials | None = None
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
            self._credentials = await load_youtube_credentials(self._reference, store=self._store)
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
            raise YoutubeAuthError("invalid_grant") from None
        except GoogleOAuthError as exc:
            self.invalidate()
            if exc.code in _TRANSIENT_OAUTH_CODES:
                raise YoutubeTransientError(exc.code, status=exc.status_code) from None
            raise YoutubeAuthError(exc.code) from None
        self._access_token = tokens.access_token
        self._expires_at = self._clock() + tokens.expires_in
        return tokens.access_token


def make_youtube_token_provider(
    reference: CredentialReference,
    *,
    store: CredentialStore | None = None,
    http: httpx.AsyncClient | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    clock: Callable[[], float] = time.monotonic,
    refresh_margin: float = REFRESH_MARGIN_SECONDS,
) -> YoutubeTokenProvider:
    """Build the ``token_provider`` for ``YoutubeClient`` from a vault reference."""
    return YoutubeTokenProvider(
        reference,
        store=store,
        http=http,
        transport=transport,
        clock=clock,
        refresh_margin=refresh_margin,
    )


# --------------------------------------------------------------------------- OAuth wiring


def create_youtube_oauth_manager(
    on_authorized: AuthorizedCallback,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> GoogleOAuthManager:
    """A ``GoogleOAuthManager`` for the YouTube upload scope that fails the flow
    (``oauth_scope_missing``) and stores nothing if the person unticks the permission.

    ``on_authorized(user_id, account)`` should call ``store_youtube_credentials(
    YoutubeCredentials.from_authorized_account(account))`` and persist the returned reference
    plus ``account.email`` in that account's YouTube connection row (``YoutubeRuntime.handle_authorized``).
    """
    return GoogleOAuthManager(
        scopes=YOUTUBE_OAUTH_SCOPES,
        on_authorized=on_authorized,
        required_scopes=YOUTUBE_OAUTH_SCOPES,
        transport=transport,
    )
