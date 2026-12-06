"""Runtime of one account's YouTube connection: stored login, shared client.

One ``YoutubeRuntime`` exists per account (``YoutubeHub.runtime_for``). It owns that account's only
``YoutubeClient``, so the OAuth access token is refreshed once and not per upload, and it is the single place
that knows whether the account is connected. The upload worker (``youtube_engine``) and the organizer API
consume exactly this surface: ``get_client``, ``flag_needs_reconnect`` and ``connection_state``. Everything
runs as the owning account: ``_session`` refuses to open a database session in any other context.

Differences from the Drive engine, on purpose:

* There is no sync loop or queue here, only the connection (the OAuth flow itself is shared, in the hub).
* ``disconnect`` does NOT revoke the token at Google. With the same OAuth client and the same
  account as Drive, revoking a refresh token can invalidate the whole grant and take the Drive
  connection down with it. Only the local credentials and the row are removed (the person can
  revoke the app in their Google account).

Nothing here logs or returns tokens or client secrets; failures are reduced to short codes.
"""
from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Literal

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from trymypost_ai.infrastructure.credentials import (
    CredentialReference,
    CredentialStore,
)
from trymypost_ai.infrastructure.db.models.organizer import YoutubeConnection
from trymypost_ai.infrastructure.db.tenancy import get_current_user_id, require_current_user_id, singleton_id
from trymypost_ai.integrations.google_oauth import AuthorizedAccount
from trymypost_ai.integrations.youtube import YoutubeAuthError, YoutubeClient
from trymypost_ai.integrations.youtube_credentials import (
    YoutubeCredentials,
    delete_youtube_credentials,
    make_youtube_token_provider,
    store_youtube_credentials,
)

logger = logging.getLogger(__name__)

ConnectionState = Literal["connected", "needs_reconnect", "not_connected"]
ClientFactory = Callable[[CredentialReference], YoutubeClient]
_USER_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


class YoutubeNotConnected(Exception):
    """There is no YouTube login."""


class YoutubeReconnectRequired(Exception):
    """Google rejected the stored login; the person must connect again."""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


async def get_connection(db: AsyncSession) -> YoutubeConnection | None:
    return await db.get(YoutubeConnection, singleton_id())


class YoutubeRuntime:
    def __init__(
        self,
        user_id: str,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        credential_store: CredentialStore | None = None,
        clock: Callable[[], datetime] | None = None,
        client_factory: ClientFactory | None = None,
    ) -> None:
        """``transport`` carries Google's OAuth endpoints (token refresh), like the Drive engine's
        ``oauth_transport``; the YouTube upload API goes through the client, which tests replace with
        ``client_factory``."""
        if not _USER_ID.fullmatch(user_id):
            raise ValueError("invalid user id")
        self.user_id = user_id
        self._session_factory = session_factory
        self._transport = transport
        self._store = credential_store
        self._clock = clock or _utc_now
        self._client_factory = client_factory
        self._lock = asyncio.Lock()  # connect / disconnect / flag: one writer at a time
        self._client_lock = asyncio.Lock()
        self._client: YoutubeClient | None = None
        self._client_ref: str | None = None

    def _session(self) -> AsyncSession:
        """A database session, only inside the owner's context (fails closed)."""
        if get_current_user_id() != self.user_id:
            raise RuntimeError("YouTube runtime used outside its owner's context")
        return self._session_factory()

    # ------------------------------------------------------------------ client

    async def get_client(self) -> YoutubeClient:
        """The shared client, built from the stored login on first use.

        Raises ``YoutubeNotConnected`` or ``YoutubeReconnectRequired`` when there is no usable
        login, and ``YoutubeAuthError`` when the stored reference is unusable.
        """
        async with self._session() as db:
            connection = await get_connection(db)
        if connection is None:
            raise YoutubeNotConnected()
        if connection.needs_reconnect:
            raise YoutubeReconnectRequired()
        async with self._client_lock:
            if self._client is not None and self._client_ref == connection.credential_ref:
                return self._client
            await self._drop_client_unlocked()
            try:
                reference = CredentialReference.parse(connection.credential_ref)
            except ValueError:
                raise YoutubeAuthError("credentials_invalid") from None
            if self._client_factory is not None:
                client = self._client_factory(reference)
            else:
                client = YoutubeClient(
                    make_youtube_token_provider(reference, store=self._store, transport=self._transport)
                )
            self._client, self._client_ref = client, connection.credential_ref
            return client

    async def drop_client(self) -> None:
        async with self._client_lock:
            await self._drop_client_unlocked()

    async def _drop_client_unlocked(self) -> None:
        client, self._client, self._client_ref = self._client, None, None
        if client is not None:
            await client.aclose()

    # ------------------------------------------------------------------ state

    async def flag_needs_reconnect(self) -> None:
        """Google rejected our login: pause uploads until the person connects again. Every
        local row is kept."""
        async with self._lock:
            async with self._session() as db:
                connection = await get_connection(db)
                if connection is None or connection.needs_reconnect:
                    return
                connection.needs_reconnect = True
                await db.commit()
        logger.warning("YouTube login was rejected; reconnect required")

    async def connection_state(self, db: AsyncSession) -> ConnectionState:
        connection = await get_connection(db)
        if connection is None:
            return "not_connected"
        return "needs_reconnect" if connection.needs_reconnect else "connected"

    async def status(self, db: AsyncSession) -> dict[str, object]:
        """The body of ``GET /integrations/youtube``."""
        connection = await get_connection(db)
        return {
            "connected": connection is not None,
            "email": connection.account_email if connection else None,
            "needs_reconnect": bool(connection and connection.needs_reconnect),
        }

    # ------------------------------------------------------------------ connect / disconnect

    async def handle_authorized(self, account: AuthorizedAccount) -> None:
        """Persist a freshly authorized account (the hub's OAuth ``on_authorized``).

        Secrets go to the credential store; the database keeps only the opaque reference and the
        e-mail. The previous stored entry (a reconnect) is removed, the reconnect flag cleared and
        the cached client dropped, so the next upload uses the new login.
        """
        credentials = YoutubeCredentials.from_authorized_account(account)
        reference = await store_youtube_credentials(credentials, store=self._store)
        previous: str | None = None
        try:
            async with self._lock:
                async with self._session() as db:
                    connection = await get_connection(db)
                    now = self._clock()
                    scopes = sorted(account.scopes)
                    if connection is None:
                        db.add(
                            YoutubeConnection(
                                id=singleton_id(),
                                account_email=account.email,
                                credential_ref=str(reference),
                                scopes=scopes,
                                connected_at=now,
                                needs_reconnect=False,
                            )
                        )
                    else:
                        previous = connection.credential_ref
                        connection.account_email = account.email
                        connection.credential_ref = str(reference)
                        connection.scopes = scopes
                        connection.connected_at = now
                        connection.needs_reconnect = False
                    await db.commit()
        except Exception:
            await self._forget_credential(str(reference))
            raise
        if previous and previous != str(reference):
            await self._forget_credential(previous)
        await self.drop_client()

    async def disconnect(self) -> bool:
        """Forget the login: delete the row and the stored credentials. NO revoke at Google (see the
        module docstring). Posts, jobs and settings are kept. Returns whether a connection
        existed."""
        async with self._lock:
            async with self._session() as db:
                connection = await get_connection(db)
                if connection is None:
                    return False
                reference = connection.credential_ref
                await db.delete(connection)
                await db.commit()
        await self._forget_credential(reference)
        await self.drop_client()
        return True

    async def _forget_credential(self, reference: str) -> None:
        try:
            await delete_youtube_credentials(CredentialReference.parse(reference), store=self._store)
        except Exception:  # the store being unavailable must not block a disconnect
            logger.info("could not remove a YouTube credential from the credential store")

    async def close(self) -> None:
        """Drop the cached client; safe to call twice."""
        await self.drop_client()


# --------------------------------------------------------------------------- the signed-in account's runtime


def get_youtube_runtime() -> YoutubeRuntime:
    """The signed-in account's runtime (also a FastAPI dependency; needs an authenticated request)."""
    from trymypost_ai.application.organizer.youtube_hub import get_youtube_hub

    return get_youtube_hub().runtime_for(require_current_user_id())
