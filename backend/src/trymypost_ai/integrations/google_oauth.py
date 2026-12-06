"""Generic Google OAuth for the web API: PKCE, redirect flow and token calls.

This module is the shared, dependency-light core used by the Google Drive integration. It has no database
or FastAPI dependency: what to do with a successfully authorized account is delegated to an injected
``on_authorized`` coroutine, and every network call goes through an injectable ``httpx`` client or transport
so tests never touch the network.

Security properties:

* The browser is sent to Google's consent page and returned to the API's public callback, which has no
  bearer token. A transaction therefore remembers which account started it, and the exchange runs for that
  account only; ``status`` / ``cancel`` only answer for the account that owns the transaction.
* PKCE (S256) and a random ``state`` are mandatory; ``state`` is compared in constant time before the
  authorization code is ever exchanged.
* A transaction lives ten minutes, is single use (a code is redeemed once even if the callback is hit twice)
  and can be cancelled.
* ``access_type=offline`` + ``prompt=consent`` guarantee a refresh token.
* Secrets (client secret, tokens) are excluded from ``repr`` and never put in exception messages.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode, urlparse

import httpx


AUTHORIZATION_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
REVOKE_ENDPOINT = "https://oauth2.googleapis.com/revoke"
USERINFO_ENDPOINT = "https://openidconnect.googleapis.com/v1/userinfo"
IDENTITY_SCOPES = ("openid", "email")
TRANSACTION_TTL = timedelta(minutes=10)
REQUEST_TIMEOUT_SECONDS = 15.0
DEFAULT_EXPIRES_IN_SECONDS = 3600


# --------------------------------------------------------------------------- errors


class GoogleOAuthError(Exception):
    """A sanitized failure talking to Google's OAuth endpoints.

    ``code`` is a stable machine-readable string (the same vocabulary the
    OAuth transactions expose to the frontend), never provider text.
    """

    def __init__(self, code: str, *, status_code: int | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.status_code = status_code


class InvalidGrantError(GoogleOAuthError):
    """Google answered ``invalid_grant``: the code or refresh token is dead.

    For refresh tokens this means the user revoked access, the token expired
    (test-mode consent screens: 7 days) or the password/scopes changed. The
    only recovery is a new consent flow.
    """

    def __init__(self, status_code: int | None = 400) -> None:
        super().__init__("invalid_grant", status_code=status_code)


# --------------------------------------------------------------------------- PKCE / URL


def create_pkce_pair() -> tuple[str, str]:
    """Return ``(code_verifier, S256 code_challenge)``."""
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
    return verifier, challenge.rstrip(b"=").decode("ascii")


def build_authorization_url(
    *,
    client_id: str,
    redirect_uri: str,
    state: str,
    code_challenge: str,
    scopes: Sequence[str],
) -> str:
    """Build the Google consent URL for the redirect + PKCE web flow."""
    if not client_id.strip() or "\r" in client_id or "\n" in client_id:
        raise ValueError("A valid OAuth client ID is required")
    if not scopes or any(not scope or " " in scope for scope in scopes):
        raise ValueError("At least one valid OAuth scope is required")
    parsed = urlparse(redirect_uri)
    local = parsed.hostname in ("localhost", "127.0.0.1")
    if parsed.scheme != "https" and not (parsed.scheme == "http" and local):
        raise ValueError("The redirect URI must be https (http is only allowed for localhost)")
    if not parsed.hostname or parsed.fragment or parsed.username or parsed.password:
        raise ValueError("The redirect URI is not valid")
    query = urlencode({
        "client_id": client_id.strip(),
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(scopes),
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
    })
    return f"{AUTHORIZATION_ENDPOINT}?{query}"


# --------------------------------------------------------------------------- token calls


@dataclass(frozen=True)
class TokenSet:
    """A parsed token endpoint response. Secrets are excluded from ``repr``."""

    access_token: str = field(repr=False)
    expires_in: int = DEFAULT_EXPIRES_IN_SECONDS
    refresh_token: str | None = field(default=None, repr=False)
    scopes: frozenset[str] = frozenset()
    token_type: str = "Bearer"


@asynccontextmanager
async def _client(
    http: httpx.AsyncClient | None, transport: httpx.AsyncBaseTransport | None
) -> AsyncIterator[httpx.AsyncClient]:
    if http is not None:
        yield http
        return
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT_SECONDS, transport=transport) as client:
        yield client


async def _send(
    client: httpx.AsyncClient, method: str, url: str, **kwargs: Any
) -> httpx.Response:
    try:
        return await client.request(method, url, **kwargs)
    except httpx.TimeoutException:
        raise GoogleOAuthError("oauth_provider_timeout") from None
    except httpx.HTTPError:
        raise GoogleOAuthError("oauth_connection_failed") from None


def _json_object(response: httpx.Response) -> dict[str, Any]:
    try:
        body = response.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def _raise_for_token_error(response: httpx.Response) -> None:
    if response.is_success:
        return
    status = response.status_code
    if str(_json_object(response).get("error", "")) == "invalid_grant":
        raise InvalidGrantError(status)
    if status == 429 or status >= 500:
        raise GoogleOAuthError("oauth_provider_unavailable", status_code=status)
    raise GoogleOAuthError("oauth_provider_rejected", status_code=status)


def _parse_token_response(response: httpx.Response) -> TokenSet:
    body = _json_object(response)
    access_token = body.get("access_token")
    if not isinstance(access_token, str) or not access_token:
        raise GoogleOAuthError("oauth_token_response_invalid", status_code=response.status_code)
    refresh_token = body.get("refresh_token")
    try:
        expires_in = int(body.get("expires_in", DEFAULT_EXPIRES_IN_SECONDS))
    except (TypeError, ValueError):
        expires_in = DEFAULT_EXPIRES_IN_SECONDS
    scope = body.get("scope")
    return TokenSet(
        access_token=access_token,
        expires_in=max(expires_in, 0),
        refresh_token=refresh_token if isinstance(refresh_token, str) and refresh_token else None,
        scopes=frozenset(scope.split()) if isinstance(scope, str) else frozenset(),
        token_type=str(body.get("token_type") or "Bearer"),
    )


async def exchange_authorization_code(
    *,
    client_id: str,
    client_secret: str,
    code: str,
    code_verifier: str,
    redirect_uri: str,
    http: httpx.AsyncClient | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> TokenSet:
    """Exchange an authorization code (+ PKCE verifier) for tokens."""
    async with _client(http, transport) as client:
        response = await _send(
            client,
            "POST",
            TOKEN_ENDPOINT,
            data={
                "code": code,
                "client_id": client_id,
                "client_secret": client_secret,
                "code_verifier": code_verifier,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
            },
        )
        _raise_for_token_error(response)
        return _parse_token_response(response)


async def refresh_access_token(
    client_id: str,
    client_secret: str,
    refresh_token: str,
    *,
    http: httpx.AsyncClient | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> TokenSet:
    """Trade a refresh token for a new access token.

    Raises ``InvalidGrantError`` when Google answers ``invalid_grant`` and
    ``GoogleOAuthError`` (``oauth_provider_timeout``, ``..._unavailable``,
    ``..._rejected``, ``oauth_connection_failed``) for everything else. The
    returned ``TokenSet.refresh_token`` is ``None`` unless Google rotated it.
    """
    async with _client(http, transport) as client:
        response = await _send(
            client,
            "POST",
            TOKEN_ENDPOINT,
            data={
                "client_id": client_id,
                "client_secret": client_secret,
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            },
        )
        _raise_for_token_error(response)
        return _parse_token_response(response)


async def revoke_token(
    token: str,
    *,
    http: httpx.AsyncClient | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> bool:
    """Best-effort revocation of a refresh or access token.

    Returns ``True`` when Google revoked it or reports it was already invalid
    (HTTP 400 ``invalid_token``), ``False`` for any other outcome including
    network failures. It never raises: disconnecting must not depend on
    Google being reachable.
    """
    try:
        async with _client(http, transport) as client:
            response = await _send(client, "POST", REVOKE_ENDPOINT, data={"token": token})
    except GoogleOAuthError:
        return False
    if response.is_success:
        return True
    return response.status_code == 400 and _json_object(response).get("error") == "invalid_token"


async def fetch_userinfo(
    access_token: str,
    *,
    http: httpx.AsyncClient | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Return the OpenID userinfo document (needs the ``email`` scope)."""
    async with _client(http, transport) as client:
        response = await _send(
            client,
            "GET",
            USERINFO_ENDPOINT,
            headers={"Authorization": f"Bearer {access_token}"},
        )
        _raise_for_token_error(response)
        return _json_object(response)


# --------------------------------------------------------------------------- web manager


@dataclass(frozen=True)
class AuthorizedAccount:
    """What a completed consent flow hands to ``on_authorized`` for persisting."""

    client_id: str
    client_secret: str = field(repr=False)
    refresh_token: str = field(repr=False)
    email: str
    scopes: frozenset[str] = frozenset()


AuthorizedCallback = Callable[[str, AuthorizedAccount], Awaitable[None]]


@dataclass
class OAuthTransaction:
    user_id: str
    client_id: str
    client_secret: str = field(repr=False)
    verifier: str = field(repr=False)
    state: str = field(repr=False)
    redirect_uri: str
    expires_at: datetime
    status: str = "pending"
    redeemed: bool = False
    email: str | None = None
    error: str | None = None


def _transaction_error(exc: GoogleOAuthError) -> str:
    # An exchange that hits invalid_grant means the code was already used or is
    # stale; the frontend only knows the generic "rejected" vocabulary.
    return "oauth_provider_rejected" if isinstance(exc, InvalidGrantError) else exc.code


class GoogleOAuthManager:
    """Redirect-flow OAuth transactions for one set of scopes, one pending transaction per account.

    ``scopes`` are extra scopes on top of ``openid email`` (always requested so the account email can be
    read). ``required_scopes`` must appear in the granted scopes reported by Google (users can untick scopes
    on the consent screen); leave empty to skip that check. ``on_authorized(user_id, account)`` persists the
    result and raises on failure (reported as ``oauth_connection_failed``).
    """

    def __init__(
        self,
        *,
        scopes: Sequence[str],
        on_authorized: AuthorizedCallback,
        required_scopes: Sequence[str] = (),
        transport: httpx.AsyncBaseTransport | None = None,
        clock: Callable[[], datetime] | None = None,
        ttl: timedelta = TRANSACTION_TTL,
    ) -> None:
        self._scopes = tuple(dict.fromkeys((*IDENTITY_SCOPES, *scopes)))
        self._required_scopes = frozenset(required_scopes)
        self._on_authorized = on_authorized
        self._transport = transport
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._ttl = ttl
        self._transactions: dict[str, OAuthTransaction] = {}

    @property
    def scopes(self) -> tuple[str, ...]:
        return self._scopes

    async def start(
        self, user_id: str, client_id: str, client_secret: str, redirect_uri: str
    ) -> tuple[str, str]:
        client_id, client_secret = client_id.strip(), client_secret.strip()
        if not client_id or not client_secret or "\n" in client_id or "\n" in client_secret:
            raise ValueError("oauth_client_not_configured")
        self._expire_old()
        if any(tx.status == "pending" and tx.user_id == user_id for tx in self._transactions.values()):
            raise RuntimeError("oauth_already_pending")
        for key, finished in list(self._transactions.items()):  # only the latest attempt is ever polled
            if finished.user_id == user_id:
                del self._transactions[key]

        transaction_id = secrets.token_urlsafe(24)
        state = secrets.token_urlsafe(32)
        verifier, challenge = create_pkce_pair()
        url = build_authorization_url(
            client_id=client_id,
            redirect_uri=redirect_uri,
            state=state,
            code_challenge=challenge,
            scopes=self._scopes,
        )
        self._transactions[transaction_id] = OAuthTransaction(
            user_id=user_id,
            client_id=client_id,
            client_secret=client_secret,
            verifier=verifier,
            state=state,
            redirect_uri=redirect_uri,
            expires_at=self._clock() + self._ttl,
        )
        return transaction_id, url

    async def complete(self, state: str, code: str, error: str | None) -> OAuthTransaction | None:
        """Finish the transaction identified by ``state`` (called from the public callback)."""
        transaction = self._find_by_state(state)
        if transaction is None:
            return None
        if transaction.redeemed or transaction.status != "pending":
            return transaction  # a code can only be redeemed once
        transaction.redeemed = True  # before the first await: a second hit never exchanges again
        if transaction.expires_at <= self._clock():
            result: tuple[str, str | None] = ("expired", "oauth_transaction_expired")
        elif error:
            result = ("failed", "oauth_consent_denied")
        else:
            result = await self._exchange_and_persist(transaction, code)
        transaction.status = result[0]
        if result[0] == "connected":
            transaction.email, transaction.error = result[1], None
        else:
            transaction.email, transaction.error = None, result[1]
        return transaction

    def status(self, user_id: str, transaction_id: str) -> dict[str, str | None]:
        transaction = self._transactions.get(transaction_id)
        if transaction is None or transaction.user_id != user_id:
            return {"status": "expired", "email": None, "error": "oauth_transaction_expired"}
        if transaction.status == "pending" and transaction.expires_at <= self._clock():
            transaction.status = "expired"
            transaction.error = "oauth_transaction_expired"
        if transaction.status == "expired":
            return {"status": "expired", "email": None, "error": "oauth_transaction_expired"}
        return {"status": transaction.status, "email": transaction.email, "error": transaction.error}

    async def cancel(self, user_id: str, transaction_id: str) -> None:
        transaction = self._transactions.get(transaction_id)
        if (
            transaction is not None
            and transaction.user_id == user_id
            and transaction.status == "pending"
            and not transaction.redeemed
        ):
            transaction.status = "failed"
            transaction.error = "oauth_cancelled"

    async def close(self) -> None:
        self._transactions.clear()

    def _find_by_state(self, state: str) -> OAuthTransaction | None:
        if not state:
            return None
        for transaction in self._transactions.values():
            if hmac.compare_digest(transaction.state.encode(), state.encode()):
                return transaction
        return None

    async def _exchange_and_persist(
        self, transaction: OAuthTransaction, code: str
    ) -> tuple[str, str | None]:
        if not code or len(code) > 4096:
            return "failed", "oauth_code_invalid"
        try:
            async with _client(None, self._transport) as client:
                tokens = await exchange_authorization_code(
                    client_id=transaction.client_id,
                    client_secret=transaction.client_secret,
                    code=code,
                    code_verifier=transaction.verifier,
                    redirect_uri=transaction.redirect_uri,
                    http=client,
                )
                if not tokens.refresh_token:
                    return "failed", "oauth_refresh_token_missing"
                if self._required_scopes and tokens.scopes and not self._required_scopes <= tokens.scopes:
                    return "failed", "oauth_scope_missing"
                profile = await fetch_userinfo(tokens.access_token, http=client)
            email = profile.get("email")
            if not profile.get("email_verified") or not isinstance(email, str) or "@" not in email:
                return "failed", "oauth_account_unverified"
            await self._on_authorized(
                transaction.user_id,
                AuthorizedAccount(
                    client_id=transaction.client_id,
                    client_secret=transaction.client_secret,
                    refresh_token=tokens.refresh_token,
                    email=email,
                    scopes=tokens.scopes,
                ),
            )
            return "connected", email
        except GoogleOAuthError as exc:
            return "failed", _transaction_error(exc)
        except Exception:
            return "failed", "oauth_connection_failed"

    def _expire_old(self) -> None:
        now = self._clock()
        for key, transaction in list(self._transactions.items()):
            if transaction.expires_at + self._ttl <= now:
                del self._transactions[key]
