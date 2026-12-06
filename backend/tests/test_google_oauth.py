"""Tests for the generic Google OAuth manager (web redirect flow) and token helpers (no network)."""

from __future__ import annotations

import asyncio
import base64
import hashlib
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from trymypost_ai.integrations.drive import DRIVE_SCOPE
from trymypost_ai.integrations.google_oauth import (
    AuthorizedAccount,
    GoogleOAuthError,
    GoogleOAuthManager,
    InvalidGrantError,
    TokenSet,
    build_authorization_url,
    create_pkce_pair,
    fetch_userinfo,
    refresh_access_token,
    revoke_token,
)


CLIENT_ID = "synthetic-client-id.apps.googleusercontent.com"
CLIENT_SECRET = "synthetic-client-secret"
GRANTED_SCOPE = f"openid https://www.googleapis.com/auth/userinfo.email {DRIVE_SCOPE}"
REDIRECT = "https://api.example.test/api/v1/integrations/drive/oauth/callback"
ALICE, BOB = "user-alice", "user-bob"


class GoogleStub:
    """Scriptable stand-in for Google's token, userinfo and revoke endpoints."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.token_status = 200
        self.token_body: dict | str = {
            "access_token": "access-1",
            "refresh_token": "refresh-1",
            "expires_in": 3599,
            "scope": GRANTED_SCOPE,
            "token_type": "Bearer",
        }
        self.userinfo: dict = {"email": "person@example.com", "email_verified": True}
        self.userinfo_status = 200
        self.revoke_status = 200
        self.revoke_body: dict = {}
        self.raise_on_token: Exception | None = None

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = str(request.url)
        if url == "https://oauth2.googleapis.com/token":
            if self.raise_on_token is not None:
                raise self.raise_on_token
            return httpx.Response(self.token_status, json=self.token_body) if isinstance(
                self.token_body, dict
            ) else httpx.Response(self.token_status, text=self.token_body)
        if url == "https://openidconnect.googleapis.com/v1/userinfo":
            return httpx.Response(self.userinfo_status, json=self.userinfo)
        if url == "https://oauth2.googleapis.com/revoke":
            return httpx.Response(self.revoke_status, json=self.revoke_body)
        raise AssertionError(f"unexpected request to {url}")

    def form(self, index: int = 0) -> dict[str, str]:
        token_calls = [r for r in self.requests if str(r.url).endswith("/token")]
        return {k: v[0] for k, v in parse_qs(token_calls[index].content.decode()).items()}

    @property
    def token_calls(self) -> int:
        return len([r for r in self.requests if str(r.url).endswith("/token")])


def make_manager(stub: GoogleStub, accounts: list[tuple[str, AuthorizedAccount]] | None = None, **kwargs):
    sink = accounts if accounts is not None else []

    async def on_authorized(user_id: str, account: AuthorizedAccount) -> None:
        sink.append((user_id, account))

    options = {"scopes": (DRIVE_SCOPE,), "required_scopes": (DRIVE_SCOPE,)}
    options.update(kwargs)
    return GoogleOAuthManager(on_authorized=on_authorized, transport=stub.transport(), **options)


async def start(
    manager: GoogleOAuthManager, user_id: str = ALICE
) -> tuple[str, str, dict[str, list[str]]]:
    transaction_id, url = await manager.start(user_id, CLIENT_ID, CLIENT_SECRET, REDIRECT)
    return transaction_id, url, parse_qs(urlparse(url).query)


# --------------------------------------------------------------------------- URL and PKCE


def test_pkce_challenge_is_s256_of_the_verifier():
    verifier, challenge = create_pkce_pair()
    expected = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()

    assert len(verifier) >= 43
    assert challenge == expected
    assert create_pkce_pair()[0] != verifier


@pytest.mark.parametrize(
    "redirect_uri", [REDIRECT, "http://localhost:8000/cb", "http://127.0.0.1:8000/cb", "https://localhost/cb"]
)
def test_authorization_url_is_google_offline_consent_pkce_with_requested_scopes(redirect_uri):
    url = build_authorization_url(
        client_id=CLIENT_ID,
        redirect_uri=redirect_uri,
        state="random-state",
        code_challenge="challenge",
        scopes=("openid", "email", DRIVE_SCOPE),
    )
    query = parse_qs(urlparse(url).query)

    assert url.startswith("https://accounts.google.com/o/oauth2/")
    assert query["access_type"] == ["offline"]
    assert query["prompt"] == ["consent"]
    assert query["response_type"] == ["code"]
    assert query["code_challenge_method"] == ["S256"]
    assert query["state"] == ["random-state"]
    assert query["redirect_uri"] == [redirect_uri]
    assert set(query["scope"][0].split()) == {"openid", "email", DRIVE_SCOPE}


@pytest.mark.parametrize(
    "kwargs",
    [
        {"client_id": " "},
        {"client_id": "abc\nINJECTED"},
        {"scopes": ()},
        {"scopes": ("openid email",)},
        {"redirect_uri": "http://evil.example.com/cb"},  # plain http is for localhost only
        {"redirect_uri": "ftp://x.example.test/cb"},
        {"redirect_uri": "javascript:alert(1)"},
        {"redirect_uri": "https://user:pw@x.example.test/cb"},
        {"redirect_uri": "https://x.example.test/cb#fragment"},
        {"redirect_uri": "https:///cb"},
    ],
)
def test_authorization_url_rejects_unsafe_inputs(kwargs):
    arguments = {
        "client_id": CLIENT_ID,
        "redirect_uri": REDIRECT,
        "state": "s",
        "code_challenge": "c",
        "scopes": ("openid",),
        **kwargs,
    }
    with pytest.raises(ValueError):
        build_authorization_url(**arguments)


# --------------------------------------------------------------------------- redirect flow


async def test_full_flow_exchanges_code_with_pkce_and_hands_the_account_to_the_callback():
    stub = GoogleStub()
    accounts: list[tuple[str, AuthorizedAccount]] = []
    manager = make_manager(stub, accounts)

    transaction_id, url, query = await start(manager)

    assert url.startswith("https://accounts.google.com/o/oauth2/")
    assert query["redirect_uri"] == [REDIRECT]
    assert set(query["scope"][0].split()) == {"openid", "email", DRIVE_SCOPE}
    assert manager.status(ALICE, transaction_id) == {"status": "pending", "email": None, "error": None}

    transaction = await manager.complete(query["state"][0], "auth-code-1", None)

    assert transaction is not None and transaction.status == "connected"
    assert manager.status(ALICE, transaction_id) == {
        "status": "connected", "email": "person@example.com", "error": None,
    }
    form = stub.form()
    assert form["grant_type"] == "authorization_code"
    assert form["code"] == "auth-code-1"
    assert form["client_id"] == CLIENT_ID and form["client_secret"] == CLIENT_SECRET
    assert form["redirect_uri"] == REDIRECT
    challenge = base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest()).rstrip(b"=").decode()
    assert challenge == query["code_challenge"][0]
    userinfo_call = [r for r in stub.requests if "userinfo" in str(r.url)][0]
    assert userinfo_call.headers["authorization"] == "Bearer access-1"
    [(owner, account)] = accounts
    assert owner == ALICE  # the callback has no session: it is the transaction that knows who asked
    assert (account.client_id, account.client_secret) == (CLIENT_ID, CLIENT_SECRET)
    assert account.refresh_token == "refresh-1" and account.email == "person@example.com"
    assert "refresh-1" not in repr(account) and CLIENT_SECRET not in repr(account)


async def test_a_wrong_or_missing_state_never_reaches_google():
    stub = GoogleStub()
    manager = make_manager(stub)
    transaction_id, _, query = await start(manager)

    assert await manager.complete("not-the-state", "auth-code", None) is None
    assert await manager.complete("", "auth-code", None) is None
    assert await manager.complete(query["state"][0][:-1], "auth-code", None) is None

    assert stub.requests == []
    assert manager.status(ALICE, transaction_id)["status"] == "pending"  # still waiting for the real one


async def test_a_code_can_only_be_redeemed_once():
    stub = GoogleStub()
    accounts: list[tuple[str, AuthorizedAccount]] = []
    manager = make_manager(stub, accounts)
    _, _, query = await start(manager)

    first = await manager.complete(query["state"][0], "auth-code", None)
    again = await manager.complete(query["state"][0], "another-code", None)

    assert first is again and again.status == "connected"
    assert stub.token_calls == 1 and len(accounts) == 1


async def test_two_callbacks_at_the_same_time_exchange_the_code_once():
    stub = GoogleStub()
    accounts: list[tuple[str, AuthorizedAccount]] = []
    manager = make_manager(stub, accounts)
    _, _, query = await start(manager)

    await asyncio.gather(*(manager.complete(query["state"][0], "auth-code", None) for _ in range(5)))

    assert stub.token_calls == 1 and len(accounts) == 1


async def test_consent_denied_with_a_valid_state_fails_without_calling_google():
    stub = GoogleStub()
    manager = make_manager(stub)
    transaction_id, _, query = await start(manager)

    transaction = await manager.complete(query["state"][0], "", "access_denied")

    assert transaction is not None and transaction.status == "failed"
    assert manager.status(ALICE, transaction_id) == {"status": "failed", "email": None, "error": "oauth_consent_denied"}
    assert stub.requests == []


async def test_oversized_code_is_rejected_without_calling_google():
    stub = GoogleStub()
    manager = make_manager(stub)
    transaction_id, _, query = await start(manager)

    await manager.complete(query["state"][0], "a" * 4097, None)

    assert manager.status(ALICE, transaction_id)["error"] == "oauth_code_invalid"
    assert stub.requests == []


async def test_transaction_expires_after_ten_minutes():
    stub = GoogleStub()
    now = [datetime(2026, 1, 1, tzinfo=timezone.utc)]
    manager = make_manager(stub, clock=lambda: now[0])
    transaction_id, _, query = await start(manager)
    assert manager.status(ALICE, transaction_id)["status"] == "pending"

    now[0] += timedelta(minutes=9, seconds=59)
    assert manager.status(ALICE, transaction_id)["status"] == "pending"

    now[0] += timedelta(seconds=2)
    await manager.complete(query["state"][0], "auth-code", None)

    assert manager.status(ALICE, transaction_id) == {
        "status": "expired", "email": None, "error": "oauth_transaction_expired",
    }
    assert stub.requests == []
    # An expired transaction no longer blocks a new one.
    second_id, _, _ = await start(manager)
    assert second_id != transaction_id


async def test_unknown_transaction_reports_expired():
    manager = make_manager(GoogleStub())
    assert manager.status(ALICE, "nope")["status"] == "expired"


async def test_one_pending_transaction_per_account_and_cancel_releases_it():
    stub = GoogleStub()
    manager = make_manager(stub)
    transaction_id, _, query = await start(manager)
    with pytest.raises(RuntimeError, match="oauth_already_pending"):
        await manager.start(ALICE, CLIENT_ID, CLIENT_SECRET, REDIRECT)
    await start(manager, BOB)  # another account is not blocked by Alice's

    await manager.cancel(ALICE, transaction_id)

    assert manager.status(ALICE, transaction_id)["error"] == "oauth_cancelled"
    assert await manager.complete(query["state"][0], "auth-code", None) is not None
    assert stub.requests == []  # a cancelled transaction is never exchanged
    await start(manager)


async def test_status_and_cancel_only_work_for_the_account_that_started_the_transaction():
    stub = GoogleStub()
    accounts: list[tuple[str, AuthorizedAccount]] = []
    manager = make_manager(stub, accounts)
    transaction_id, _, query = await start(manager, ALICE)

    assert manager.status(BOB, transaction_id) == {
        "status": "expired", "email": None, "error": "oauth_transaction_expired",
    }
    await manager.cancel(BOB, transaction_id)  # cannot cancel somebody else's
    assert manager.status(ALICE, transaction_id)["status"] == "pending"

    await manager.complete(query["state"][0], "auth-code", None)
    assert manager.status(BOB, transaction_id)["email"] is None  # nor read the connected address
    assert accounts[0][0] == ALICE


async def test_a_new_attempt_replaces_the_finished_one_of_the_same_account():
    stub = GoogleStub()
    manager = make_manager(stub)
    first_id, _, query = await start(manager)
    await manager.complete(query["state"][0], "auth-code", None)

    second_id, _, _ = await start(manager)

    assert manager.status(ALICE, first_id)["status"] == "expired"  # the old one is gone
    assert manager.status(ALICE, second_id)["status"] == "pending"


@pytest.mark.parametrize("client_id,client_secret", [("", "secret"), ("id", ""), ("  ", "secret"), ("id\nx", "secret")])
async def test_start_requires_a_configured_client(client_id, client_secret):
    manager = make_manager(GoogleStub())
    with pytest.raises(ValueError, match="oauth_client_not_configured"):
        await manager.start(ALICE, client_id, client_secret, REDIRECT)


async def test_start_refuses_an_unsafe_redirect_uri():
    manager = make_manager(GoogleStub())
    with pytest.raises(ValueError):
        await manager.start(ALICE, CLIENT_ID, CLIENT_SECRET, "http://evil.example.com/cb")


def test_manager_always_requests_identity_scopes_without_duplicates():
    manager = make_manager(GoogleStub(), scopes=("openid", DRIVE_SCOPE, DRIVE_SCOPE))
    assert manager.scopes == ("openid", "email", DRIVE_SCOPE)


@pytest.mark.parametrize(
    "configure,expected",
    [
        (lambda s: setattr(s, "token_body", {"access_token": "a", "scope": GRANTED_SCOPE}), "oauth_refresh_token_missing"),
        (lambda s: setattr(s, "token_body", {"refresh_token": "r"}), "oauth_token_response_invalid"),
        (lambda s: setattr(s, "token_body", {"access_token": "a", "refresh_token": "r", "scope": "openid email"}), "oauth_scope_missing"),
        (lambda s: setattr(s, "userinfo", {"email": "p@example.com", "email_verified": False}), "oauth_account_unverified"),
        (lambda s: setattr(s, "userinfo", {"email_verified": True}), "oauth_account_unverified"),
        (lambda s: (setattr(s, "token_status", 400), setattr(s, "token_body", {"error": "invalid_grant"})), "oauth_provider_rejected"),
        (lambda s: (setattr(s, "token_status", 401), setattr(s, "token_body", {"error": "invalid_client"})), "oauth_provider_rejected"),
        (lambda s: setattr(s, "token_status", 503), "oauth_provider_unavailable"),
        (lambda s: setattr(s, "token_status", 429), "oauth_provider_unavailable"),
        (lambda s: setattr(s, "raise_on_token", httpx.ReadTimeout("slow")), "oauth_provider_timeout"),
        (lambda s: setattr(s, "raise_on_token", httpx.ConnectError("down")), "oauth_connection_failed"),
        (lambda s: setattr(s, "userinfo_status", 500), "oauth_provider_unavailable"),
    ],
)
async def test_provider_failures_become_stable_error_codes_and_nothing_is_persisted(configure, expected):
    stub = GoogleStub()
    configure(stub)
    accounts: list[tuple[str, AuthorizedAccount]] = []
    manager = make_manager(stub, accounts)
    transaction_id, _, query = await start(manager)

    await manager.complete(query["state"][0], "auth-code", None)

    assert manager.status(ALICE, transaction_id) == {"status": "failed", "email": None, "error": expected}
    assert accounts == []


async def test_scope_check_is_skipped_when_google_does_not_echo_the_scopes():
    stub = GoogleStub()
    stub.token_body = {"access_token": "a", "refresh_token": "r"}  # Google did not echo scopes
    accounts: list[tuple[str, AuthorizedAccount]] = []
    manager = make_manager(stub, accounts)
    transaction_id, _, query = await start(manager)

    await manager.complete(query["state"][0], "c", None)

    assert manager.status(ALICE, transaction_id)["status"] == "connected"
    assert len(accounts) == 1


async def test_a_failing_persist_callback_reports_connection_failed():
    stub = GoogleStub()

    async def broken(user_id: str, account: AuthorizedAccount) -> None:
        raise RuntimeError("database is locked with secret refresh-1")

    manager = GoogleOAuthManager(scopes=(DRIVE_SCOPE,), on_authorized=broken, transport=stub.transport())
    transaction_id, _, query = await start(manager)

    await manager.complete(query["state"][0], "c", None)

    status = manager.status(ALICE, transaction_id)
    assert status == {"status": "failed", "email": None, "error": "oauth_connection_failed"}
    assert "refresh-1" not in repr(status)


async def test_closing_the_manager_forgets_every_transaction():
    manager = make_manager(GoogleStub())
    transaction_id, _, query = await start(manager)

    await manager.close()

    assert manager.status(ALICE, transaction_id)["status"] == "expired"
    assert await manager.complete(query["state"][0], "auth-code", None) is None


# --------------------------------------------------------------------------- refresh / revoke


async def test_refresh_access_token_posts_the_refresh_grant():
    stub = GoogleStub()
    stub.token_body = {"access_token": "fresh", "expires_in": 3599, "scope": GRANTED_SCOPE, "token_type": "Bearer"}

    tokens = await refresh_access_token(CLIENT_ID, CLIENT_SECRET, "refresh-1", transport=stub.transport())

    assert isinstance(tokens, TokenSet)
    assert (tokens.access_token, tokens.expires_in, tokens.refresh_token) == ("fresh", 3599, None)
    assert DRIVE_SCOPE in tokens.scopes
    assert stub.form() == {
        "client_id": CLIENT_ID,
        "client_secret": CLIENT_SECRET,
        "refresh_token": "refresh-1",
        "grant_type": "refresh_token",
    }
    assert "fresh" not in repr(tokens)


async def test_refresh_reuses_an_injected_http_client():
    stub = GoogleStub()
    async with httpx.AsyncClient(transport=stub.transport()) as http:
        await refresh_access_token(CLIENT_ID, CLIENT_SECRET, "r", http=http)
        await refresh_access_token(CLIENT_ID, CLIENT_SECRET, "r", http=http)
        assert not http.is_closed
    assert stub.token_calls == 2


async def test_refresh_invalid_grant_raises_the_typed_error_without_leaking_secrets():
    stub = GoogleStub()
    stub.token_status = 400
    stub.token_body = {"error": "invalid_grant", "error_description": "Token has been expired or revoked."}

    with pytest.raises(InvalidGrantError) as caught:
        await refresh_access_token(CLIENT_ID, CLIENT_SECRET, "refresh-secret", transport=stub.transport())

    assert isinstance(caught.value, GoogleOAuthError)
    assert caught.value.code == "invalid_grant" and caught.value.status_code == 400
    assert "refresh-secret" not in str(caught.value) and CLIENT_SECRET not in str(caught.value)


@pytest.mark.parametrize(
    "status,body,code",
    [
        (401, {"error": "invalid_client"}, "oauth_provider_rejected"),
        (400, {"error": "invalid_request"}, "oauth_provider_rejected"),
        (500, "<html>boom</html>", "oauth_provider_unavailable"),
        (429, {"error": "rate_limited"}, "oauth_provider_unavailable"),
        (200, "not json", "oauth_token_response_invalid"),
        (200, {"expires_in": 5}, "oauth_token_response_invalid"),
    ],
)
async def test_refresh_other_failures_are_google_oauth_errors_but_not_invalid_grant(status, body, code):
    stub = GoogleStub()
    stub.token_status, stub.token_body = status, body

    with pytest.raises(GoogleOAuthError) as caught:
        await refresh_access_token(CLIENT_ID, CLIENT_SECRET, "r", transport=stub.transport())

    assert not isinstance(caught.value, InvalidGrantError)
    assert caught.value.code == code


@pytest.mark.parametrize(
    "error,code",
    [(httpx.ReadTimeout("slow"), "oauth_provider_timeout"), (httpx.ConnectError("down"), "oauth_connection_failed")],
)
async def test_refresh_network_errors_are_sanitized(error, code):
    stub = GoogleStub()
    stub.raise_on_token = error
    with pytest.raises(GoogleOAuthError) as caught:
        await refresh_access_token(CLIENT_ID, CLIENT_SECRET, "r", transport=stub.transport())
    assert caught.value.code == code


async def test_refresh_defaults_expires_in_when_google_omits_or_garbles_it():
    stub = GoogleStub()
    stub.token_body = {"access_token": "a", "expires_in": "soon"}
    tokens = await refresh_access_token(CLIENT_ID, CLIENT_SECRET, "r", transport=stub.transport())
    assert tokens.expires_in == 3600


async def test_revoke_token_reports_success_and_is_idempotent():
    stub = GoogleStub()

    assert await revoke_token("refresh-1", transport=stub.transport()) is True
    request = stub.requests[0]
    assert str(request.url) == "https://oauth2.googleapis.com/revoke"
    assert parse_qs(request.content.decode()) == {"token": ["refresh-1"]}

    stub.revoke_status, stub.revoke_body = 400, {"error": "invalid_token"}
    assert await revoke_token("refresh-1", transport=stub.transport()) is True


async def test_revoke_token_never_raises():
    stub = GoogleStub()
    stub.revoke_status, stub.revoke_body = 500, {}
    assert await revoke_token("t", transport=stub.transport()) is False

    def offline(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    assert await revoke_token("t", transport=httpx.MockTransport(offline)) is False


async def test_fetch_userinfo_sends_the_bearer_token():
    stub = GoogleStub()
    info = await fetch_userinfo("access-9", transport=stub.transport())
    assert info["email"] == "person@example.com"
    assert stub.requests[0].headers["authorization"] == "Bearer access-9"
