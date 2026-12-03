import asyncio
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from trymypost_ai.infrastructure.db.session import Base
from trymypost_ai.integrations import gmail_oauth

API = "/api/v1"
CALLBACK = f"{API}/integrations/gmail/oauth/callback"
CLIENT = {"client_id": "synthetic-client.apps.googleusercontent.com", "client_secret": "synthetic-secret"}


class MemoryStore:
    def __init__(self):
        self.values = {}

    def set(self, reference, secret):
        self.values[str(reference)] = secret

    def get(self, reference):
        return self.values.get(str(reference))

    def replace(self, reference, secret):
        self.set(reference, secret)

    def delete(self, reference):
        self.values.pop(str(reference), None)


@pytest.fixture
def google(monkeypatch, test_db_path):
    """Fake Google endpoints, the app database and an in-memory credential store."""
    calls = {"token": 0}
    mode = {"refresh_token": "refresh-1", "verified": True}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/token":
            calls["token"] += 1
            body = {"access_token": "access-1"}
            if mode["refresh_token"]:
                body["refresh_token"] = mode["refresh_token"]
            return httpx.Response(200, json=body)
        return httpx.Response(200, json={"email": "ana@gmail.example", "email_verified": mode["verified"]})

    real_client = httpx.AsyncClient

    class FakeClient(real_client):
        def __init__(self, **kwargs):
            super().__init__(transport=httpx.MockTransport(handler), **kwargs)

    engine = create_async_engine(f"sqlite+aiosqlite:///{test_db_path.as_posix()}")

    async def init():
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

    asyncio.run(init())
    store = MemoryStore()
    monkeypatch.setattr(gmail_oauth.httpx, "AsyncClient", FakeClient)
    monkeypatch.setattr(gmail_oauth, "AsyncSessionLocal", async_sessionmaker(engine, expire_on_commit=False))
    monkeypatch.setattr(gmail_oauth, "get_credential_store", lambda: store)
    monkeypatch.setattr(gmail_oauth, "gmail_oauth_manager", gmail_oauth.GmailOAuthManager())
    from trymypost_ai.transport.http import gmail_oauth_routes, routes

    monkeypatch.setattr(routes, "gmail_oauth_manager", gmail_oauth.gmail_oauth_manager)
    monkeypatch.setattr(gmail_oauth_routes, "gmail_oauth_manager", gmail_oauth.gmail_oauth_manager)
    yield SimpleNamespace(calls=calls, mode=mode, store=store)
    asyncio.run(engine.dispose())


def _start(client):
    response = client.post(f"{API}/integrations/gmail/oauth/start", json=CLIENT)
    assert response.status_code == 200, response.text
    url = response.json()["authorization_url"]
    return response.json()["transaction_id"], parse_qs(urlparse(url).query)


def test_authorization_redirects_back_to_the_api(make_user_client, google):
    client = make_user_client("ana@example.com")

    redirect = client.get(f"{API}/integrations/gmail/oauth/redirect-uri").json()["redirect_uri"]
    _, query = _start(client)

    assert redirect == f"http://localhost:8000{CALLBACK}"
    assert query["redirect_uri"] == [redirect]
    assert query["code_challenge_method"] == ["S256"]


def test_callback_connects_gmail_for_the_account_that_started_it(make_user_client, api_app, google):
    ana, bob = make_user_client("ana@example.com"), make_user_client("bob@example.com")
    transaction_id, query = _start(ana)

    browser = TestClient(api_app)  # Google's redirect carries no bearer token
    response = browser.get(CALLBACK, params={"state": query["state"][0], "code": "auth-code"})

    assert response.status_code == 200
    assert "Autorização concluída" in response.text
    assert response.headers["cache-control"] == "no-store"
    assert ana.get(f"{API}/integrations/gmail/oauth/{transaction_id}").json() == {
        "status": "connected", "email": "ana@gmail.example", "error": None,
    }
    assert ana.get(f"{API}/integrations/gmail").json()["connected"] is True
    assert bob.get(f"{API}/integrations/gmail").json()["connected"] is False
    assert len(google.store.values) == 2  # client secret + refresh token, stored encrypted-at-rest in production


def test_other_accounts_cannot_see_or_cancel_a_transaction(make_user_client, google):
    ana, bob = make_user_client("ana@example.com"), make_user_client("bob@example.com")
    transaction_id, _ = _start(ana)

    assert bob.get(f"{API}/integrations/gmail/oauth/{transaction_id}").json()["status"] == "expired"
    bob.post(f"{API}/integrations/gmail/oauth/{transaction_id}/cancel")
    assert ana.get(f"{API}/integrations/gmail/oauth/{transaction_id}").json()["status"] == "pending"


def test_wrong_state_never_reaches_the_token_endpoint(make_user_client, api_app, google):
    ana = make_user_client("ana@example.com")
    transaction_id, _ = _start(ana)

    response = TestClient(api_app).get(CALLBACK, params={"state": "attacker-state", "code": "auth-code"})

    assert response.status_code == 400
    assert google.calls["token"] == 0
    assert ana.get(f"{API}/integrations/gmail/oauth/{transaction_id}").json()["status"] == "pending"


def test_an_authorization_code_can_only_be_redeemed_once(make_user_client, api_app, google):
    ana = make_user_client("ana@example.com")
    _, query = _start(ana)
    browser = TestClient(api_app)

    browser.get(CALLBACK, params={"state": query["state"][0], "code": "auth-code"})
    browser.get(CALLBACK, params={"state": query["state"][0], "code": "auth-code"})

    assert google.calls["token"] == 1


@pytest.mark.parametrize(
    ("params", "mode", "error"),
    [
        ({"error": "access_denied"}, {}, "oauth_consent_denied"),
        ({"code": "auth-code"}, {"refresh_token": None}, "oauth_refresh_token_missing"),
        ({"code": "auth-code"}, {"verified": False}, "oauth_account_unverified"),
    ],
)
def test_failures_are_reported_to_the_account(make_user_client, api_app, google, params, mode, error):
    google.mode.update(mode)
    ana = make_user_client("ana@example.com")
    transaction_id, query = _start(ana)

    response = TestClient(api_app).get(CALLBACK, params={"state": query["state"][0], **params})

    assert response.status_code == 400
    status = ana.get(f"{API}/integrations/gmail/oauth/{transaction_id}").json()
    assert (status["status"], status["error"]) == ("failed", error)
    assert ana.get(f"{API}/integrations/gmail").json()["connected"] is False


def test_each_account_has_at_most_one_pending_authorization(make_user_client, google):
    ana, bob = make_user_client("ana@example.com"), make_user_client("bob@example.com")

    _start(ana)
    _start(bob)  # another account is not blocked

    assert ana.post(f"{API}/integrations/gmail/oauth/start", json=CLIENT).status_code == 409


def test_the_callback_is_public_but_other_gmail_routes_are_not(api_app):
    anonymous = TestClient(api_app)

    assert anonymous.get(CALLBACK, params={"state": "x"}).status_code == 400
    assert anonymous.post(f"{API}/integrations/gmail/oauth/start", json=CLIENT).status_code == 401
    assert anonymous.get(f"{API}/integrations/gmail/oauth/redirect-uri").status_code == 401
