"""Loopback OAuth transactions for the desktop Gmail integration."""

from __future__ import annotations

import asyncio
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import httpx
from sqlalchemy import select

from trymypost_ai.infrastructure.db.tenancy import singleton_id
from trymypost_ai.infrastructure.credentials import CredentialReference, get_credential_store
from trymypost_ai.infrastructure.db.models.gmail_connection import GmailConnection
from trymypost_ai.infrastructure.db.session import AsyncSessionLocal
from trymypost_ai.integrations.gmail import build_authorization_url, create_pkce_pair


@dataclass
class OAuthTransaction:
    client_id: str
    client_secret: str = field(repr=False)
    verifier: str = field(repr=False)
    state: str = field(repr=False)
    redirect_uri: str
    server: asyncio.AbstractServer
    status: str = "pending"
    email: str | None = None
    error: str | None = None
    expires_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc) + timedelta(minutes=5))


class GmailOAuthManager:
    def __init__(self) -> None:
        self._transactions: dict[str, OAuthTransaction] = {}

    async def start(self, client_id: str, client_secret: str) -> tuple[str, str]:
        client_id, client_secret = client_id.strip(), client_secret.strip()
        if not client_id or not client_secret or "\n" in client_id or "\n" in client_secret:
            raise ValueError("oauth_client_not_configured")
        self._expire_old()
        if any(tx.status == "pending" for tx in self._transactions.values()):
            raise RuntimeError("oauth_already_pending")

        transaction_id = secrets.token_urlsafe(24)
        state = secrets.token_urlsafe(32)
        verifier, challenge = create_pkce_pair()
        transaction: OAuthTransaction | None = None

        async def handle_callback(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            nonlocal transaction
            try:
                request_line = await asyncio.wait_for(reader.readline(), timeout=5)
                parts = request_line.decode("ascii", "replace").strip().split(" ")
                target = parts[1] if len(parts) == 3 and parts[0] == "GET" else "/"
                while await asyncio.wait_for(reader.readline(), timeout=5) not in (b"\r\n", b"\n", b""):
                    pass
                query = parse_qs(urlparse(target).query)
                if transaction is None or urlparse(target).path not in ("", "/"):
                    result = ("failed", "oauth_callback_invalid")
                elif transaction.expires_at <= datetime.now(timezone.utc):
                    result = ("failed", "oauth_transaction_expired")
                elif not secrets.compare_digest(query.get("state", [""])[0], transaction.state):
                    result = ("failed", "oauth_state_mismatch")
                elif query.get("error"):
                    result = ("failed", "oauth_consent_denied")
                else:
                    code = query.get("code", [""])[0]
                    result = await self._exchange_and_store(transaction, code)
                if transaction:
                    transaction.status, transaction.error = result
                    transaction.email = result[1] if result[0] == "connected" else None
                    if result[0] == "connected":
                        transaction.error = None
                body = (
                    "<html><meta charset='utf-8'><title>TryMyPost</title>"
                    "<body style='font:16px Segoe UI,sans-serif;padding:3rem;color:#25334b'>"
                    "<h2>Autorização concluída</h2><p>Você pode voltar ao TryMyPost Desktop.</p></body></html>"
                ).encode()
                writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\nConnection: close\r\nContent-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body)
                await writer.drain()
            except Exception:
                if transaction and transaction.status == "pending":
                    transaction.status, transaction.error = "failed", "oauth_callback_failed"
            finally:
                writer.close()
                try:
                    await writer.wait_closed()
                except Exception:
                    pass
                if transaction and transaction.server:
                    transaction.server.close()

        server = await asyncio.start_server(handle_callback, "127.0.0.1", 0, limit=8192)
        port = server.sockets[0].getsockname()[1]
        redirect_uri = f"http://127.0.0.1:{port}"
        transaction = OAuthTransaction(client_id, client_secret, verifier, state, redirect_uri, server)
        self._transactions[transaction_id] = transaction
        url = build_authorization_url(
            client_id=client_id,
            redirect_uri=redirect_uri,
            state=state,
            code_challenge=challenge,
        )
        return transaction_id, url

    def status(self, transaction_id: str) -> dict[str, str | None]:
        transaction = self._transactions.get(transaction_id)
        if transaction is None or transaction.expires_at <= datetime.now(timezone.utc):
            if transaction is not None:
                transaction.server.close()
                transaction.status = "expired"
                transaction.error = "oauth_transaction_expired"
            return {"status": "expired", "email": None, "error": "oauth_transaction_expired"}
        return {"status": transaction.status, "email": transaction.email, "error": transaction.error}

    async def cancel(self, transaction_id: str) -> None:
        transaction = self._transactions.get(transaction_id)
        if transaction is not None and transaction.status == "pending":
            transaction.status = "failed"
            transaction.error = "oauth_cancelled"
            transaction.server.close()
            await transaction.server.wait_closed()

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
            if transaction.expires_at <= now:
                transaction.server.close()
                del self._transactions[key]

    async def close(self) -> None:
        for transaction in self._transactions.values():
            transaction.server.close()
        await asyncio.gather(*(tx.server.wait_closed() for tx in self._transactions.values()), return_exceptions=True)
        self._transactions.clear()


gmail_oauth_manager = GmailOAuthManager()
