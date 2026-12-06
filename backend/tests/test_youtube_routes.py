"""HTTP and runtime tests for the YouTube connection (``/integrations/youtube``).

The router is mounted on a small FastAPI app of this file and exercised in-process through
``httpx.ASGITransport`` on the test's own event loop, as the harness' account (the login dependency is
tested in ``test_youtube_tenancy``). Google's OAuth endpoints are a scripted stub, the upload API is
``FakeYouTube``, credentials live in the in-memory store and the database is a temporary SQLite copy of
the full schema.
"""
from __future__ import annotations

import asyncio
import inspect
import json
import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select

from tests.fakes.drive_fake import InMemoryCredentialStore
from tests.fakes.drive_harness import (  # noqa: F401
    ACCESS_TOKEN,
    CLIENT_ID,
    CLIENT_SECRET,
    REFRESH_TOKEN,
    FakeClock,
    schema_template,
)
from tests.fakes.fake_youtube import FakeYouTube
from trymypost_ai.application.organizer import youtube_runtime
from trymypost_ai.application.organizer.youtube_hub import get_youtube_oauth_manager
from trymypost_ai.application.organizer.youtube_runtime import (
    YoutubeNotConnected,
    YoutubeReconnectRequired,
    YoutubeRuntime,
    get_youtube_runtime,
)
from trymypost_ai.infrastructure.credentials import CredentialReference, CredentialStoreError
from trymypost_ai.infrastructure.db.models.organizer import (
    ContentPost,
    DriveConnection,
    YoutubeConnection,
    YoutubeUploadJob,
)
from trymypost_ai.infrastructure.db.session import get_db
from trymypost_ai.infrastructure.db.tenancy import singleton_id, use_user
from trymypost_ai.integrations.drive import DRIVE_SCOPE
from trymypost_ai.integrations.google_oauth import AuthorizedAccount
from trymypost_ai.integrations.youtube import YoutubeAuthError, YoutubeClient
from trymypost_ai.integrations.youtube_credentials import (
    YOUTUBE_SCOPE,
    YoutubeTokenProvider,
    create_youtube_oauth_manager,
)
from trymypost_ai.transport.http.youtube_routes import public_router, router

YT = "/api/v1/integrations/youtube"
GRANTED = f"openid https://www.googleapis.com/auth/userinfo.email {YOUTUBE_SCOPE}"
SECRETS = (CLIENT_SECRET, REFRESH_TOKEN, ACCESS_TOKEN)
EMAIL = "channel@example.com"


class GoogleStub:
    """Scriptable stand-in for Google's token, userinfo and revoke endpoints."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.granted_scope = GRANTED
        self.refresh_status = 200

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = str(request.url)
        if url == "https://oauth2.googleapis.com/token":
            form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
            if form.get("grant_type") == "refresh_token":
                return httpx.Response(
                    self.refresh_status, json={"access_token": ACCESS_TOKEN, "expires_in": 3599}
                )
            return httpx.Response(200, json={
                "access_token": ACCESS_TOKEN,
                "refresh_token": REFRESH_TOKEN,
                "expires_in": 3599,
                "scope": self.granted_scope,
                "token_type": "Bearer",
            })
        if url == "https://openidconnect.googleapis.com/v1/userinfo":
            return httpx.Response(200, json={"email": EMAIL, "email_verified": True})
        raise AssertionError(f"unexpected request to {url}")  # includes /revoke: it must never be called

    def requests_to(self, suffix: str) -> list[httpx.Request]:
        return [r for r in self.requests if str(r.url).endswith(suffix)]


class StaticProvider:
    async def __call__(self) -> str:
        return ACCESS_TOKEN

    def invalidate(self) -> None:
        pass


class TrackedClient(YoutubeClient):
    """A real client over the fake API that remembers whether it was closed."""

    def __init__(self, fake: FakeYouTube) -> None:
        super().__init__(StaticProvider(), http=fake.http_client())
        self.closed = False

    async def aclose(self) -> None:
        self.closed = True
        await super().aclose()


@dataclass
class Env:
    runtime: YoutubeRuntime
    session_factory: Any
    store: InMemoryCredentialStore
    clock: FakeClock
    stub: GoogleStub
    fake: FakeYouTube
    clients: list[TrackedClient] = field(default_factory=list)

    async def connect(self, email: str = EMAIL, *, needs_reconnect: bool = False) -> str:
        """Store a login the way ``handle_authorized`` would, and return its vault reference."""
        await self.runtime.handle_authorized(
            AuthorizedAccount(CLIENT_ID, CLIENT_SECRET, REFRESH_TOKEN, email, frozenset({YOUTUBE_SCOPE}))
        )
        if needs_reconnect:
            await self.runtime.flag_needs_reconnect()
        return (await self.connection()).credential_ref

    async def connection(self) -> YoutubeConnection | None:
        async with self.session_factory() as db:
            return await db.get(YoutubeConnection, singleton_id())


@pytest.fixture
async def env(tmp_path, schema_template, owner_context):
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.pool import NullPool

    database = tmp_path / "organizer.db"
    shutil.copyfile(schema_template, database)
    db_engine = create_async_engine(f"sqlite+aiosqlite:///{database.as_posix()}", poolclass=NullPool)
    session_factory = async_sessionmaker(db_engine, expire_on_commit=False, autoflush=False)
    fake, stub, store, clock = FakeYouTube(), GoogleStub(), InMemoryCredentialStore(), FakeClock()
    holder: dict[str, Env] = {}

    def client_factory(reference: CredentialReference) -> YoutubeClient:
        client = TrackedClient(fake)
        holder["env"].clients.append(client)
        return client

    runtime = YoutubeRuntime(
        owner_context,
        session_factory,
        transport=stub.transport(),
        credential_store=store,
        clock=clock,
        client_factory=client_factory,
    )
    built = Env(runtime, session_factory, store, clock, stub, fake)
    holder["env"] = built
    try:
        yield built
    finally:
        await runtime.close()
        await db_engine.dispose()


class Api:
    """The ASGI client plus a record of every response body (to prove no secret leaks)."""

    def __init__(self, client: httpx.AsyncClient) -> None:
        self.client = client
        self.bodies: list[str] = []

    async def request(self, method: str, url: str, **kwargs) -> httpx.Response:
        response = await self.client.request(method, url, **kwargs)
        self.bodies.append(response.text + " " + " ".join(f"{k}:{v}" for k, v in response.headers.items()))
        return response

    async def get(self, url: str, **kwargs):
        return await self.request("GET", url, **kwargs)

    async def post(self, url: str, **kwargs):
        return await self.request("POST", url, **kwargs)

    async def delete(self, url: str, **kwargs):
        return await self.request("DELETE", url, **kwargs)

    def assert_no_secrets(self) -> None:
        for body in self.bodies:
            for secret in SECRETS:
                assert secret not in body
            assert "upload_id" not in body and "uploadType" not in body


@pytest.fixture
async def api(env, owner_context):
    app = FastAPI()
    app.include_router(public_router, prefix="/api/v1")
    app.include_router(router, prefix="/api/v1")

    async def on_authorized(user_id: str, account: AuthorizedAccount) -> None:
        with use_user(user_id):  # the callback has no session: it runs as the account that started the flow
            await env.runtime.handle_authorized(account)

    manager = create_youtube_oauth_manager(on_authorized, transport=env.stub.transport())

    async def override_get_db():
        async with env.session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_youtube_runtime] = lambda: env.runtime
    app.dependency_overrides[get_youtube_oauth_manager] = lambda: manager
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        try:
            yield Api(client)
        finally:
            await manager.close()


async def callback(api: Api, query: str) -> httpx.Response:
    """What the browser does after Google's consent screen: GET the public callback."""
    return await api.get(f"{YT}/oauth/callback?{query}")


async def start_oauth(api: Api) -> tuple[str, dict[str, list[str]]]:
    response = await api.post(
        f"{YT}/oauth/start", json={"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"transaction_id", "authorization_url"}
    return body["transaction_id"], parse_qs(urlparse(body["authorization_url"]).query)


async def finish_oauth(api: Api, query: dict[str, list[str]]) -> None:
    response = await callback(api, f"code=auth-code&state={query['state'][0]}")
    assert response.status_code in (200, 400), response.text


# --------------------------------------------------------------------------- connection


async def test_connection_status_when_nothing_is_connected(api):
    response = await api.get(YT)

    assert response.status_code == 200
    assert response.json() == {"connected": False, "email": None, "needs_reconnect": False}


async def test_oauth_flow_stores_secrets_in_the_vault_and_only_a_reference_in_the_database(api, env):
    transaction_id, query = await start_oauth(api)
    assert set(query["scope"][0].split()) == {"openid", "email", YOUTUBE_SCOPE}
    assert DRIVE_SCOPE not in query["scope"][0].split()
    assert query["code_challenge_method"] == ["S256"] and query["access_type"] == ["offline"]
    assert CLIENT_SECRET not in json.dumps(query)

    pending = await api.get(f"{YT}/oauth/{transaction_id}")
    assert pending.json() == {"status": "pending", "email": None, "error": None}

    await finish_oauth(api, query)

    done = await api.get(f"{YT}/oauth/{transaction_id}")
    assert done.json() == {"status": "connected", "email": EMAIL, "error": None}
    assert (await api.get(YT)).json() == {"connected": True, "email": EMAIL, "needs_reconnect": False}

    connection = await env.connection()
    assert connection.account_email == EMAIL
    assert YOUTUBE_SCOPE in connection.scopes and DRIVE_SCOPE not in connection.scopes
    assert connection.needs_reconnect is False and connection.connected_at is not None
    # the database keeps an opaque reference; the secrets live in the vault
    assert re.fullmatch(r"[0-9a-f-]{36}", connection.credential_ref)
    assert list(env.store.values) == [connection.credential_ref]
    stored = json.loads(env.store.values[connection.credential_ref])
    assert stored == {"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET, "refresh_token": REFRESH_TOKEN}
    for column in (connection.account_email, connection.credential_ref, str(connection.scopes)):
        assert CLIENT_SECRET not in column and REFRESH_TOKEN not in column
    api.assert_no_secrets()


async def test_reconnecting_clears_the_flag_and_replaces_the_credentials(api, env):
    old_reference = await env.connect(needs_reconnect=True)
    assert (await api.get(YT)).json() == {"connected": True, "email": EMAIL, "needs_reconnect": True}

    transaction_id, query = await start_oauth(api)
    await finish_oauth(api, query)

    assert (await api.get(f"{YT}/oauth/{transaction_id}")).json()["status"] == "connected"
    connection = await env.connection()
    assert connection.needs_reconnect is False
    assert connection.credential_ref != old_reference
    assert list(env.store.values) == [connection.credential_ref]  # the old vault entry is gone
    assert (await api.get(YT)).json() == {"connected": True, "email": EMAIL, "needs_reconnect": False}
    api.assert_no_secrets()


async def test_oauth_start_validates_and_rejects_a_second_pending_flow(api):
    short = await api.post(f"{YT}/oauth/start", json={"client_id": "x", "client_secret": "y"})
    assert short.status_code == 422

    blank = await api.post(f"{YT}/oauth/start", json={"client_id": " " * 12, "client_secret": CLIENT_SECRET})
    assert blank.status_code == 422 and blank.json() == {"detail": "oauth_client_not_configured"}

    await start_oauth(api)
    second = await api.post(f"{YT}/oauth/start", json={"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET})
    assert second.status_code == 409 and second.json() == {"detail": "oauth_already_pending"}


async def test_oauth_can_be_cancelled_and_unknown_transactions_expire(api):
    transaction_id, _ = await start_oauth(api)

    cancelled = await api.post(f"{YT}/oauth/{transaction_id}/cancel")

    assert cancelled.status_code == 200 and cancelled.json() == {"status": "cancelled"}
    status = (await api.get(f"{YT}/oauth/{transaction_id}")).json()
    assert status == {"status": "failed", "email": None, "error": "oauth_cancelled"}
    unknown = (await api.get(f"{YT}/oauth/does-not-exist")).json()
    assert unknown["status"] == "expired" and unknown["email"] is None
    again = await api.post(f"{YT}/oauth/does-not-exist/cancel")
    assert again.status_code == 200


async def test_a_bad_state_never_connects(api, env):
    transaction_id, query = await start_oauth(api)

    forged = await callback(api, "code=auth-code&state=forged")

    assert forged.status_code == 400 and "Link inválido" in forged.text
    # a stranger cannot fail (or finish) somebody else's attempt: it keeps waiting for the real callback
    assert (await api.get(f"{YT}/oauth/{transaction_id}")).json()["status"] == "pending"
    assert (await api.get(YT)).json()["connected"] is False
    assert env.store.values == {} and env.stub.requests == []


async def test_unticking_the_upload_permission_connects_nothing(api, env):
    env.stub.granted_scope = "openid https://www.googleapis.com/auth/userinfo.email"
    transaction_id, query = await start_oauth(api)

    await finish_oauth(api, query)

    assert (await api.get(f"{YT}/oauth/{transaction_id}")).json() == {
        "status": "failed", "email": None, "error": "oauth_scope_missing",
    }
    assert (await api.get(YT)).json() == {"connected": False, "email": None, "needs_reconnect": False}
    assert env.store.values == {} and await env.connection() is None


async def test_a_drive_only_grant_connects_nothing(api, env):
    env.stub.granted_scope = f"openid https://www.googleapis.com/auth/userinfo.email {DRIVE_SCOPE}"
    transaction_id, query = await start_oauth(api)

    await finish_oauth(api, query)

    assert (await api.get(f"{YT}/oauth/{transaction_id}")).json()["error"] == "oauth_scope_missing"
    assert env.store.values == {} and await env.connection() is None


# --------------------------------------------------------------------------- disconnect


async def test_disconnect_forgets_the_login_without_revoking_anything_at_google(api, env):
    reference = await env.connect()
    assert reference in env.store.values
    env.stub.requests.clear()

    response = await api.delete(YT)

    assert response.status_code == 204 and response.content == b""
    assert await env.connection() is None
    assert env.store.values == {}
    assert env.stub.requests == []  # no /revoke, and no call to Google at all
    assert (await api.get(YT)).json() == {"connected": False, "email": None, "needs_reconnect": False}
    api.assert_no_secrets()


async def test_disconnect_keeps_posts_jobs_and_the_drive_login(api, env):
    youtube_reference = await env.connect()  # the YouTube login, removed below
    drive_ref = CredentialReference.new()
    env.store.set(drive_ref, json.dumps({"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET, "refresh_token": REFRESH_TOKEN}))
    async with env.session_factory() as db:
        db.add(DriveConnection(id=singleton_id(), account_email=EMAIL, credential_ref=str(drive_ref), scopes=[DRIVE_SCOPE]))
        db.add(ContentPost(id="post-1", format="short", file_name="a.mp4"))
        await db.flush()
        db.add(YoutubeUploadJob(id="job-1", post_id="post-1", platform="youtube_shorts", state="published", video_id="abc123"))
        await db.commit()

    assert (await api.delete(YT)).status_code == 204

    assert await env.connection() is None and youtube_reference not in env.store.values
    assert str(drive_ref) in env.store.values  # the Drive grant is untouched
    async with env.session_factory() as db:
        assert await db.get(DriveConnection, singleton_id()) is not None
        assert await db.get(ContentPost, "post-1") is not None
        job = await db.get(YoutubeUploadJob, "job-1")
        assert (job.state, job.video_id) == ("published", "abc123")


async def test_disconnect_is_idempotent(api, env):
    await env.connect()

    first = await api.delete(YT)
    second = await api.delete(YT)

    assert first.status_code == 204 and second.status_code == 204
    assert await env.connection() is None and env.store.values == {}


async def test_disconnect_works_when_the_vault_entry_is_already_gone(api, env):
    await env.connect()
    env.store.values.clear()

    assert (await api.delete(YT)).status_code == 204
    assert await env.connection() is None


async def test_a_failing_vault_does_not_block_a_disconnect(api, env):
    await env.connect()

    def broken(reference):
        raise CredentialStoreError("Could not delete the credential from Windows Credential Manager")

    env.store.delete = broken  # type: ignore[method-assign]

    assert (await api.delete(YT)).status_code == 204
    assert await env.connection() is None


async def test_the_routes_live_under_the_integration_prefix_and_nowhere_else(api):
    assert (await api.get("/api/v1/integrations/youtube")).status_code == 200
    assert (await api.get("/integrations/youtube")).status_code == 404
    assert (await api.post(YT)).status_code == 405
    paths = {(m, route.path) for route in router.routes for m in route.methods}
    assert paths == {
        ("GET", "/integrations/youtube"),
        ("DELETE", "/integrations/youtube"),
        ("GET", "/integrations/youtube/oauth/redirect-uri"),
        ("POST", "/integrations/youtube/oauth/start"),
        ("GET", "/integrations/youtube/oauth/{transaction_id}"),
        ("POST", "/integrations/youtube/oauth/{transaction_id}/cancel"),
    }


# --------------------------------------------------------------------------- runtime: get_client


async def test_get_client_raises_when_there_is_no_login(env):
    with pytest.raises(YoutubeNotConnected):
        await env.runtime.get_client()
    assert env.clients == []


async def test_get_client_raises_when_the_login_needs_reconnecting(env):
    await env.connect(needs_reconnect=True)

    with pytest.raises(YoutubeReconnectRequired):
        await env.runtime.get_client()
    assert env.clients == []


async def test_get_client_builds_one_client_and_reuses_it(env):
    await env.connect()

    first = await env.runtime.get_client()
    second = await env.runtime.get_client()
    third = await asyncio.gather(*(env.runtime.get_client() for _ in range(8)))

    assert first is second and set(map(id, third)) == {id(first)} and len(env.clients) == 1


async def test_a_new_login_drops_the_cached_client(env):
    await env.connect()
    old = await env.runtime.get_client()

    await env.connect()  # reconnect: a new credential reference
    new = await env.runtime.get_client()

    assert new is not old and old.closed is True and new.closed is False
    assert len(env.clients) == 2


async def test_get_client_after_a_flag_refuses_and_a_reconnect_serves_again(env):
    await env.connect()
    await env.runtime.get_client()

    await env.runtime.flag_needs_reconnect()
    with pytest.raises(YoutubeReconnectRequired):
        await env.runtime.get_client()

    await env.connect()
    assert isinstance(await env.runtime.get_client(), YoutubeClient)


async def test_an_unusable_stored_reference_is_an_auth_error(env):
    async with env.session_factory() as db:
        db.add(YoutubeConnection(id=singleton_id(), account_email=EMAIL, credential_ref="not-a-uuid", scopes=[]))
        await db.commit()

    with pytest.raises(YoutubeAuthError) as caught:
        await env.runtime.get_client()

    assert caught.value.reason == "credentials_invalid"


async def test_the_default_client_refreshes_its_token_through_the_stored_login(env):
    runtime = YoutubeRuntime(
        env.runtime.user_id, env.session_factory, transport=env.stub.transport(),
        credential_store=env.store, clock=env.clock,
    )
    reference = await Env(runtime, env.session_factory, env.store, env.clock, env.stub, env.fake).connect()
    try:
        client = await runtime.get_client()

        assert isinstance(client, YoutubeClient)
        provider = client._token_provider
        assert isinstance(provider, YoutubeTokenProvider)
        assert await provider() == ACCESS_TOKEN
        [refresh] = env.stub.requests_to("/token")
        form = {k: v[0] for k, v in parse_qs(refresh.content.decode()).items()}
        assert form["grant_type"] == "refresh_token" and form["refresh_token"] == REFRESH_TOKEN
        assert reference in env.store.values
    finally:
        await runtime.close()


# --------------------------------------------------------------------------- runtime: state


async def test_connection_state_has_three_values(env):
    async with env.session_factory() as db:
        assert await env.runtime.connection_state(db) == "not_connected"
    await env.connect()
    async with env.session_factory() as db:
        assert await env.runtime.connection_state(db) == "connected"
    await env.runtime.flag_needs_reconnect()
    async with env.session_factory() as db:
        assert await env.runtime.connection_state(db) == "needs_reconnect"
        assert await env.runtime.status(db) == {"connected": True, "email": EMAIL, "needs_reconnect": True}
    await env.runtime.disconnect()
    async with env.session_factory() as db:
        assert await env.runtime.connection_state(db) == "not_connected"


async def test_flag_needs_reconnect_keeps_the_row_and_the_credentials(env):
    reference = await env.connect()

    await env.runtime.flag_needs_reconnect()
    await env.runtime.flag_needs_reconnect()  # idempotent

    connection = await env.connection()
    assert connection.needs_reconnect is True and connection.credential_ref == reference
    assert reference in env.store.values and connection.account_email == EMAIL


async def test_flag_needs_reconnect_without_a_connection_creates_nothing(env):
    await env.runtime.flag_needs_reconnect()

    assert await env.connection() is None


# --------------------------------------------------------------------------- runtime: handle_authorized / disconnect


async def test_handle_authorized_creates_the_row_and_replaces_a_previous_login(env):
    first = await env.connect("a@example.com")
    second = await env.connect("b@example.com")

    connection = await env.connection()
    assert connection.account_email == "b@example.com" and connection.credential_ref == second != first
    assert list(env.store.values) == [second]  # exactly one vault entry
    async with env.session_factory() as db:
        rows = (await db.scalars(select(YoutubeConnection))).all()
    assert len(rows) == 1 and rows[0].id == singleton_id()


async def test_a_failed_database_write_leaves_no_credential_in_the_vault(env):
    def broken():
        raise RuntimeError("database is down")

    runtime = YoutubeRuntime("drive-owner", broken, credential_store=env.store)  # type: ignore[arg-type]

    with pytest.raises(RuntimeError):
        await runtime.handle_authorized(
            AuthorizedAccount(CLIENT_ID, CLIENT_SECRET, REFRESH_TOKEN, EMAIL, frozenset({YOUTUBE_SCOPE}))
        )

    assert env.store.values == {}


async def test_disconnect_returns_whether_a_login_existed_and_never_calls_google(env):
    assert await env.runtime.disconnect() is False
    reference = await env.connect()
    client = await env.runtime.get_client()
    env.stub.requests.clear()

    assert await env.runtime.disconnect() is True

    assert env.stub.requests == []  # no revoke
    assert reference not in env.store.values and await env.connection() is None
    assert client.closed is True
    with pytest.raises(YoutubeNotConnected):
        await env.runtime.get_client()


def test_the_runtime_has_no_way_to_revoke_a_token():
    assert "revoke_token" not in inspect.getsource(youtube_runtime)
    assert not hasattr(youtube_runtime, "revoke_token")


def test_the_oauth_manager_asks_for_the_upload_scope_only():
    manager = create_youtube_oauth_manager(lambda user_id, account: None)  # type: ignore[arg-type]

    assert set(manager.scopes) == {"openid", "email", YOUTUBE_SCOPE}


async def test_close_drops_the_cached_client(env):
    await env.connect()
    client = await env.runtime.get_client()

    await env.runtime.close()
    await env.runtime.close()  # safe to repeat

    assert client.closed is True


async def test_the_runtime_refuses_to_work_outside_its_owners_context(env):
    with use_user("someone-else"):
        with pytest.raises(RuntimeError):
            await env.runtime.get_client()
        with pytest.raises(RuntimeError):
            await env.runtime.disconnect()
        with pytest.raises(RuntimeError):
            await env.runtime.flag_needs_reconnect()


def test_the_clock_default_is_utc_aware():
    runtime = YoutubeRuntime("drive-owner", lambda: None)  # type: ignore[arg-type]
    now = runtime._clock()
    assert isinstance(now, datetime) and now.tzinfo == timezone.utc
