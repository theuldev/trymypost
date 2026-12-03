"""Web OAuth transactions for the Gmail integration.

The browser is sent to Google's consent page with a redirect back to the API
(``.../integrations/gmail/oauth/callback``). That callback is called by the
browser without our bearer token, so a transaction remembers which account
started it (``user_id``) and the exchange runs as that account.
"""

from __future__ import annotations

import asyncio
import hmac
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import httpx

from trymypost_ai.infrastructure.credentials import CredentialReference, get_credential_store
from trymypost_ai.infrastructure.db.models.gmail_connection import GmailConnection
from trymypost_ai.infrastructure.db.session import AsyncSessionLocal
from trymypost_ai.infrastructure.db.tenancy import singleton_id, use_user
from trymypost_ai.integrations.gmail import build_authorization_url, create_pkce_pair

TRANSACTION_MINUTES = 10


@dataclass
class OAuthTransaction:
    user_id: str
    client_id: str
    client_secret: str = field(repr=False)
    verifier: str = field(repr=False)
    state: str = field(repr=False)
    redirect_uri: str
    status: str = "pending"
    email: str | None = None
    error: str | None = None
    expires_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc) + timedelta(minutes=TRANSACTION_MINUTES)
    )


class GmailOAuthManager:
    def __init__(self) -> None:
        self._transactions: dict[str, OAuthTransaction] = {}

    async def start(
        self, user_id: str, client_id: str, client_secret: str, redirect_uri: str
    ) -> tuple[str, str]:
        client_id, client_secret = client_id.strip(), client_secret.strip()
        if not client_id or not client_secret or "\n" in client_id or "\n" in client_secret:
            raise ValueError("oauth_client_not_configured")
        self._expire_old()
        if any(tx.status == "pending" and tx.user_id == user_id for tx in self._transactions.values()):
            raise RuntimeError("oauth_already_pending")

        transaction_id = secrets.token_urlsafe(24)
        state = secrets.token_urlsafe(32)
        verifier, challenge = create_pkce_pair()
        self._transactions[transaction_id] = OAuthTransaction(
            user_id, client_id, client_secret, verifier, state, redirect_uri
        )
        url = build_authorization_url(
            client_id=client_id,
            redirect_uri=redirect_uri,
            state=state,
            code_challenge=challenge,
        )
        return transaction_id, url

    async def complete(self, state: str, code: str, error: str | None) -> OAuthTransaction | None:
        """Finish the transaction identified by ``state`` (called from the public callback)."""
        transaction = self._find_by_state(state)
        if transaction is None:
            return None
        if transaction.status != "pending":
            return transaction  # a code can only be redeemed once
        if transaction.expires_at <= datetime.now(timezone.utc):
            result: tuple[str, str | None] = ("failed", "oauth_transaction_expired")
        elif error:
            result = ("failed", "oauth_consent_denied")
        else:
            with use_user(transaction.user_id):
                result = await self._exchange_and_store(transaction, code)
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
        if transaction.status == "pending" and transaction.expires_at <= datetime.now(timezone.utc):
            transaction.status = "expired"
            transaction.error = "oauth_transaction_expired"
        if transaction.status == "expired":
            return {"status": "expired", "email": None, "error": "oauth_transaction_expired"}
        return {"status": transaction.status, "email": transaction.email, "error": transaction.error}

    async def cancel(self, user_id: str, transaction_id: str) -> None:
        transaction = self._transactions.get(transaction_id)
        if transaction is not None and transaction.user_id == user_id and transaction.status == "pending":
            transaction.status = "failed"
            transaction.error = "oauth_cancelled"

    def _find_by_state(self, state: str) -> OAuthTransaction | None:
        if not state:
            return None
        for transaction in self._transactions.values():
            if hmac.compare_digest(transaction.state.encode(), state.encode()):
                return transaction
        return None

    async def _exchange_and_store(self, transaction: OAuthTransaction, code: str) -> tuple[str, str | None]:
        if not code or len(code) > 4096:
            return "failed", "oauth_code_invalid"
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                token_response = await client.post(
                    "https://oauth2.googleapis.com/token",
                    data={
                        "code": code,
                        "client_id": transaction.client_id,
                        "client_secret": transaction.client_secret,
                        "code_verifier": transaction.verifier,
                        "redirect_uri": transaction.redirect_uri,
                        "grant_type": "authorization_code",
                    },
                )
                token_response.raise_for_status()
                tokens = token_response.json()
                access_token = tokens.get("access_token")
                refresh_token = tokens.get("refresh_token")
                if not access_token or not refresh_token:
                    return "failed", "oauth_refresh_token_missing"
                profile_response = await client.get(
                    "https://openidconnect.googleapis.com/v1/userinfo",
                    headers={"Authorization": f"Bearer {access_token}"},
                )
                profile_response.raise_for_status()
                profile = profile_response.json()
                email = profile.get("email")
                if not profile.get("email_verified") or not isinstance(email, str) or "@" not in email:
                    return "failed", "oauth_account_unverified"

            store = get_credential_store()
            client_secret_ref, refresh_ref = CredentialReference.new(), CredentialReference.new()
            try:
                await asyncio.to_thread(store.set, client_secret_ref, transaction.client_secret)
                await asyncio.to_thread(store.set, refresh_ref, refresh_token)
                async with AsyncSessionLocal() as db:
                    existing = await db.get(GmailConnection, singleton_id())
                    old_refs = []
                    if existing:
                        old_refs = [existing.client_secret_credential_ref, existing.refresh_token_credential_ref]
                        existing.email = email
                        existing.client_id = transaction.client_id
                        existing.client_secret_credential_ref = str(client_secret_ref)
                        existing.refresh_token_credential_ref = str(refresh_ref)
                        existing.connected_at = datetime.now(timezone.utc)
                    else:
                        db.add(GmailConnection(
                            id=singleton_id(), email=email, client_id=transaction.client_id,
                            client_secret_credential_ref=str(client_secret_ref),
                            refresh_token_credential_ref=str(refresh_ref),
                        ))
                    await db.commit()
            except Exception:
                for reference in (client_secret_ref, refresh_ref):
                    try:
                        await asyncio.to_thread(store.delete, reference)
                    except Exception:
                        pass
                raise
            for old_ref in old_refs:
                try:
                    await asyncio.to_thread(store.delete, CredentialReference.parse(old_ref))
                except Exception:
                    pass
            return "connected", email
        except httpx.TimeoutException:
            return "failed", "oauth_provider_timeout"
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            return "failed", "oauth_provider_rejected" if status < 500 else "oauth_provider_unavailable"
        except Exception:
            return "failed", "oauth_connection_failed"

    def _expire_old(self) -> None:
        now = datetime.now(timezone.utc)
        for key, transaction in list(self._transactions.items()):
            if transaction.expires_at <= now - timedelta(minutes=TRANSACTION_MINUTES):
                del self._transactions[key]

    async def close(self) -> None:
        self._transactions.clear()


gmail_oauth_manager = GmailOAuthManager()
