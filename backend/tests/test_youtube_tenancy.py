"""YouTube publishing is per account: each account has its own login, upload worker and upload jobs.

Below the routes (a hub with a fake Drive): a runtime or worker only ever works as its owner, workers take turns
at the same gate as the AI captions, loops start for connected accounts, and the public OAuth callback connects
the account that started the flow. Over HTTP (two real accounts): who can call what, and that nobody can publish,
retry or cancel an upload of someone else's post.
"""
from __future__ import annotations

import asyncio
import shutil
import sqlite3
from contextlib import closing
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from tests.fakes.drive_harness import CLIENT_ID, CLIENT_SECRET, schema_template  # noqa: F401
from tests.fakes.drive_world import World
from trymypost_ai.application.organizer import youtube_hub
from trymypost_ai.application.organizer.captions import CaptionRuntime
from trymypost_ai.application.organizer.youtube_engine import YoutubeEngine
from trymypost_ai.application.organizer.youtube_hub import YoutubeHub
from trymypost_ai.application.organizer.youtube_runtime import YoutubeRuntime
from trymypost_ai.infrastructure.db.models.organizer import YoutubeConnection
from trymypost_ai.infrastructure.db.tenancy import get_current_user_id, singleton_id, use_user
from trymypost_ai.integrations.google_oauth import AuthorizedAccount
from trymypost_ai.integrations.youtube_credentials import YOUTUBE_SCOPE

API = "/api/v1"
YT = f"{API}/integrations/youtube"
ORG = f"{API}/organizer"
REDIRECT = "https://api.example.test/api/v1/integrations/youtube/oauth/callback"

PROTECTED_ROUTES = [
    ("get", "/integrations/youtube"),
    ("delete", "/integrations/youtube"),
    ("get", "/integrations/youtube/oauth/redirect-uri"),
    ("post", "/integrations/youtube/oauth/start"),
    ("get", "/integrations/youtube/oauth/some-id"),
    ("post", "/integrations/youtube/oauth/some-id/cancel"),
    ("post", "/organizer/posts/some-id/channels/youtube_shorts/youtube/publish"),
    ("post", "/organizer/posts/some-id/channels/youtube_shorts/youtube/retry"),
    ("post", "/organizer/posts/some-id/channels/youtube_shorts/youtube/cancel"),
]


def youtube_google() -> httpx.MockTransport:
    """Google's token and userinfo endpoints, granting the upload permission."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/token":
            return httpx.Response(200, json={
                "access_token": "a", "refresh_token": "1//new-refresh", "expires_in": 3599,
                "scope": f"openid https://www.googleapis.com/auth/userinfo.email {YOUTUBE_SCOPE}",
            })
        return httpx.Response(200, json={"email": "channel@example.com", "email_verified": True})

    return httpx.MockTransport(handler)


class Rig:
    """A hub wired to one SQLite file, the in-memory credential store and a fake Drive."""

    def __init__(self, database, cache_dir, *, loops: bool = False) -> None:
        self.world = World(database, cache_dir, loops=loops)
        self.hub = YoutubeHub(
            self.world.runtime,
            session_factory=self.world.session_factory,
            loops=loops,
            transport=youtube_google(),
            credential_store=self.world.store,
            clock=self.world.clock,
        )

    async def connect_youtube(self, user_id: str, *, needs_reconnect: bool = False) -> None:
        with use_user(user_id):
            runtime = self.hub.runtime_for(user_id)
            await runtime.handle_authorized(
                AuthorizedAccount(
                    CLIENT_ID, CLIENT_SECRET, "synthetic-refresh", f"{user_id}@example.com", frozenset({YOUTUBE_SCOPE})
                )
            )
            if needs_reconnect:
                await runtime.flag_needs_reconnect()

    async def close(self) -> None:
        await self.hub.shutdown()
        await self.world.close()


# --------------------------------------------------------------------------- below the routes


@pytest.fixture
async def rig(tmp_path, schema_template):  # noqa: F811
    database = tmp_path / "youtube-tenancy.db"
    shutil.copyfile(schema_template, database)
    built = Rig(database, tmp_path / "cache", loops=True)
    try:
        yield built
    finally:
        await built.close()


async def test_each_account_has_its_own_login_and_worker(rig):
    alice, bob = rig.hub.engine_for("alice"), rig.hub.engine_for("bob")

    assert rig.hub.engine_for("alice") is alice and alice is not bob
    assert rig.hub.runtime_for("alice") is not rig.hub.runtime_for("bob")
    assert alice.runtime is rig.hub.runtime_for("alice") and alice.drive is rig.world.runtime.engine_for("alice")
    assert bob.runtime is rig.hub.runtime_for("bob") and bob.drive is rig.world.runtime.engine_for("bob")
    assert alice.work_root != bob.work_root  # uploads are staged under each account's own cache folder


async def test_a_worker_needs_its_own_accounts_drive_engine_and_login(rig):
    factory = rig.world.session_factory
    alice_drive, bob_drive = rig.world.runtime.engine_for("alice"), rig.world.runtime.engine_for("bob")
    alice_login, bob_login = rig.hub.runtime_for("alice"), rig.hub.runtime_for("bob")

    with pytest.raises(ValueError):
        YoutubeEngine("alice", factory, bob_drive, alice_login)
    with pytest.raises(ValueError):
        YoutubeEngine("alice", factory, alice_drive, bob_login)
    for user_id in ("", "../x", "a/b", "x" * 65):
        with pytest.raises(ValueError):
            rig.hub.runtime_for(user_id)


@pytest.mark.parametrize("active_user", [None, "bob"])
async def test_a_worker_and_a_login_refuse_to_work_outside_their_owners_context(rig, active_user):
    worker, login = rig.hub.engine_for("alice"), rig.hub.runtime_for("alice")

    with use_user(active_user):
        for call in (worker.run_cycle, worker.recover, login.get_client, login.disconnect, login.flag_needs_reconnect):
            with pytest.raises(RuntimeError):
                await call()


async def test_workers_share_the_gate_with_the_ai_captions(rig):
    captions = CaptionRuntime(rig.world.runtime, session_factory=rig.world.session_factory, loops=False)
    try:
        gate = rig.world.runtime.work_gate
        assert rig.hub.engine_for("alice")._gate is gate and rig.hub.engine_for("bob")._gate is gate
        assert captions.engine_for("alice")._gate is gate  # one heavy job at a time, whatever kind it is
    finally:
        await captions.shutdown()


async def test_a_worker_waits_for_its_turn_at_the_gate(rig):
    worker = rig.hub.engine_for("alice")

    async def cycle():
        with use_user("alice"):
            return await worker.run_cycle()

    async with rig.world.runtime.work_gate:  # somebody else's video is being worked on
        task = asyncio.create_task(cycle())
        await asyncio.sleep(0.05)
        assert not task.done()  # it did not start
    report = await asyncio.wait_for(task, timeout=2)
    assert report.processed == 0  # its turn came; nothing was queued


async def test_loops_start_only_for_accounts_with_a_usable_youtube_login(rig):
    await rig.connect_youtube("alice")
    await rig.connect_youtube("carol", needs_reconnect=True)  # Google rejected her login: nothing to upload with
    # "bob" never connected

    started = await rig.hub.start_loops()

    assert started == 1
    assert rig.hub.engine_for("alice")._loop_task is not None
    assert rig.hub.engine_for("carol")._loop_task is None
    assert rig.hub.engine_for("bob")._loop_task is None


async def test_no_loops_start_when_they_are_switched_off(tmp_path, schema_template):  # noqa: F811
    database = tmp_path / "off.db"
    shutil.copyfile(schema_template, database)
    off = Rig(database, tmp_path / "cache", loops=False)
    try:
        await off.connect_youtube("alice")
        assert await off.hub.start_loops() == 0
        assert off.hub.engine_for("alice")._loop_task is None
    finally:
        await off.close()


async def test_the_oauth_callback_connects_the_account_that_started_the_flow(rig):
    manager = rig.hub.oauth_manager
    alice_tx, alice_url = await manager.start("alice", CLIENT_ID, CLIENT_SECRET, REDIRECT)
    bob_tx, _ = await manager.start("bob", CLIENT_ID, CLIENT_SECRET, REDIRECT)
    state = parse_qs(urlparse(alice_url).query)["state"][0]

    assert get_current_user_id() is None  # the callback is public: no session, no user context
    transaction = await manager.complete(state, "auth-code", None)

    assert transaction is not None and transaction.status == "connected"
    with use_user("alice"):
        async with rig.world.session_factory() as db:
            connection = await db.get(YoutubeConnection, singleton_id())
            assert connection is not None and connection.account_email == "channel@example.com"
    with use_user("bob"):
        async with rig.world.session_factory() as db:
            assert await db.get(YoutubeConnection, singleton_id()) is None
    assert manager.status("alice", alice_tx)["status"] == "connected"
    assert manager.status("bob", bob_tx)["status"] == "pending"  # Bob's own attempt is untouched
    assert manager.status("bob", alice_tx)["status"] == "expired"  # and he cannot read Alice's
    assert rig.hub.engine_for("alice")._loop_task is not None and rig.hub.engine_for("bob")._loop_task is None
    assert len(rig.world.store.values) == 1


async def test_disconnecting_one_account_leaves_the_other_connected(rig):
    await rig.connect_youtube("alice")
    await rig.connect_youtube("bob")

    with use_user("alice"):
        assert await rig.hub.runtime_for("alice").disconnect() is True

    with use_user("bob"):
        async with rig.world.session_factory() as db:
            assert await db.get(YoutubeConnection, singleton_id()) is not None
        assert (await rig.hub.runtime_for("bob").get_client()) is not None
    assert len(rig.world.store.values) == 1  # only Alice's stored credentials were removed


async def test_shutdown_stops_every_worker_and_forgets_the_oauth_transactions(rig):
    await rig.connect_youtube("alice")
    await rig.connect_youtube("bob")
    await rig.hub.start_loops()
    engines = [rig.hub.engine_for("alice"), rig.hub.engine_for("bob")]
    manager = rig.hub.oauth_manager
    transaction_id, _ = await manager.start("alice", CLIENT_ID, CLIENT_SECRET, REDIRECT)
    assert all(engine._loop_task is not None for engine in engines)

    await rig.hub.shutdown()

    assert all(engine._loop_task is None for engine in engines)
    assert manager.status("alice", transaction_id)["status"] == "expired"


async def test_the_global_hub_gives_each_signed_in_account_its_own_login_and_worker(monkeypatch):
    from trymypost_ai.application.organizer.drive_engine import DriveRuntime
    from trymypost_ai.application.organizer.youtube_engine import get_youtube_engine
    from trymypost_ai.application.organizer.youtube_runtime import get_youtube_runtime

    monkeypatch.setattr(youtube_hub, "_hub", YoutubeHub(DriveRuntime(loops=False), loops=False))
    try:
        with use_user("alice"):
            runtime, worker = get_youtube_runtime(), get_youtube_engine()
            assert isinstance(runtime, YoutubeRuntime) and get_youtube_runtime() is runtime
            assert worker.runtime is runtime
        with use_user("bob"):
            assert get_youtube_runtime() is not runtime and get_youtube_engine() is not worker
        with pytest.raises(RuntimeError):
            get_youtube_runtime()  # no signed-in account: no login
    finally:
        await youtube_hub.shutdown_youtube_hub()
        await youtube_hub.shutdown_youtube_hub()  # nothing left to stop: fine


# --------------------------------------------------------------------------- over HTTP, real login


@pytest.fixture
def http_rig(test_db_path, tmp_path, api_app, monkeypatch):
    """Alice and Bob are real accounts; the hub sits on the same database as the app."""
    built = Rig(test_db_path, tmp_path / "cache")
    monkeypatch.setattr(youtube_hub, "_hub", built.hub)
    yield built
    asyncio.run(built.hub.shutdown())
    asyncio.run(built.world.db_engine.dispose())


def raw_insert(database, statement: str, parameters=()) -> None:
    with closing(sqlite3.connect(database)) as connection:
        connection.execute(statement, parameters)
        connection.commit()


def alices_video(client, database) -> str:
    """A Drive-linked short with a YouTube title and description, owned by ``client``'s account."""
    post_id = "drive-1"
    raw_insert(
        database,
        "INSERT INTO content_posts (id, format, status, drive_file_id, file_name, sync_state, notes, mime_type,"
        " duration_ms, size_bytes, created_at, updated_at, user_id) VALUES (?, 'short', 'new', 'file-1', 'drive.mp4',"
        " 'ok', '', 'video/mp4', 60000, 5000000, '2026-12-01 10:00:00.000000', '2026-12-01 10:00:00.000000', ?)",
        (post_id, client.user_id),
    )
    for platform in ("tiktok", "instagram_reels", "youtube_shorts"):
        raw_insert(
            database,
            "INSERT INTO content_post_channels (post_id, platform, description, hashtags, status, user_id)"
            " VALUES (?, ?, '', '[]', 'pending', ?)",
            (post_id, platform, client.user_id),
        )
    response = client.put(
        f"{ORG}/posts/{post_id}/channels/youtube_shorts",
        json={"title": "Titulo", "description": "Descricao", "hashtags": ["tag"]},
    )
    assert response.status_code == 200, response.text
    return post_id


@pytest.mark.parametrize(("method", "path"), PROTECTED_ROUTES)
def test_every_youtube_route_requires_a_signed_in_account(api_app, http_rig, method, path):
    from fastapi.testclient import TestClient

    response = TestClient(api_app).request(method, f"{API}{path}", json={"mode": "now"})
    assert response.status_code == 401, (method, path, response.text)


def test_the_oauth_callback_is_public_and_refuses_an_unknown_state(api_app, http_rig):
    from fastapi.testclient import TestClient

    response = TestClient(api_app).get(f"{YT}/oauth/callback", params={"state": "forged", "code": "x"})

    assert response.status_code == 400 and "Link inválido" in response.text
    assert response.headers["cache-control"] == "no-store"


def test_each_account_sees_only_its_own_youtube_login(make_user_client, http_rig):
    alice, bob = make_user_client("alice@example.com"), make_user_client("bob@example.com")
    asyncio.run(http_rig.connect_youtube(alice.user_id))

    assert alice.get(YT).json() == {
        "connected": True, "email": f"{alice.user_id}@example.com", "needs_reconnect": False,
    }
    assert bob.get(YT).json() == {"connected": False, "email": None, "needs_reconnect": False}


def test_disconnect_only_affects_the_account_that_asked(make_user_client, http_rig):
    alice, bob = make_user_client("alice@example.com"), make_user_client("bob@example.com")
    asyncio.run(http_rig.connect_youtube(alice.user_id))

    assert bob.delete(YT).status_code == 204  # nothing to forget, and nothing of Alice's touched
    assert alice.get(YT).json()["connected"] is True
    assert alice.delete(YT).status_code == 204
    assert alice.get(YT).json()["connected"] is False
    assert http_rig.world.store.values == {}


def test_an_oauth_attempt_is_visible_and_cancellable_only_by_its_owner(make_user_client, http_rig):
    alice, bob = make_user_client("alice@example.com"), make_user_client("bob@example.com")
    body = {"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET}
    started = alice.post(f"{YT}/oauth/start", json=body)
    assert started.status_code == 200, started.text
    transaction_id = started.json()["transaction_id"]

    assert bob.get(f"{YT}/oauth/{transaction_id}").json()["status"] == "expired"
    assert bob.post(f"{YT}/oauth/{transaction_id}/cancel").status_code == 200  # a no-op for him
    assert alice.get(f"{YT}/oauth/{transaction_id}").json()["status"] == "pending"
    assert bob.post(f"{YT}/oauth/start", json=body).status_code == 200  # his own attempt is allowed
    assert alice.post(f"{YT}/oauth/start", json=body).status_code == 409  # but not a second of hers


def test_nobody_can_publish_retry_or_cancel_an_upload_of_someone_elses_post(make_user_client, http_rig, test_db_path):
    alice, bob = make_user_client("alice@example.com"), make_user_client("bob@example.com")
    asyncio.run(http_rig.connect_youtube(alice.user_id))
    asyncio.run(http_rig.connect_youtube(bob.user_id))  # Bob has a login too: that is not what protects the post
    post_id = alices_video(alice, test_db_path)

    for response in (
        bob.post(f"{ORG}/posts/{post_id}/channels/youtube_shorts/youtube/publish", json={"mode": "now"}),
        bob.post(f"{ORG}/posts/{post_id}/channels/youtube_shorts/youtube/retry"),
        bob.post(f"{ORG}/posts/{post_id}/channels/youtube_shorts/youtube/cancel"),
    ):
        assert response.status_code == 404 and response.json() == {"detail": "post_not_found"}
    assert bob.get(f"{ORG}/posts").json() == {"items": [], "total": 0}

    queued = alice.post(f"{ORG}/posts/{post_id}/channels/youtube_shorts/youtube/publish", json={"mode": "now"})
    assert queued.status_code == 202, queued.text
    assert queued.json()["youtube"]["status"] == "queued"
    with closing(sqlite3.connect(test_db_path)) as connection:
        owners = connection.execute("SELECT user_id FROM youtube_upload_jobs").fetchall()
    assert owners == [(alice.user_id,)]  # the job belongs to her
    assert bob.post(f"{ORG}/posts/{post_id}/channels/youtube_shorts/youtube/cancel").status_code == 404
    assert alice.get(f"{ORG}/posts/{post_id}").json()["youtube"]["status"] == "queued"  # still there


def test_the_youtube_block_reports_each_accounts_own_login(make_user_client, http_rig, test_db_path):
    alice, bob = make_user_client("alice@example.com"), make_user_client("bob@example.com")
    asyncio.run(http_rig.connect_youtube(alice.user_id))
    alices_post = alices_video(alice, test_db_path)
    bobs_post = bob.post(f"{ORG}/posts", json={"format": "short", "file_name": "b.mp4"}).json()

    assert alice.get(f"{ORG}/posts/{alices_post}").json()["youtube"]["connection"] == "connected"
    assert bob.get(f"{ORG}/posts/{bobs_post['id']}").json()["youtube"]["connection"] == "not_connected"
    refused = bob.post(
        f"{ORG}/posts/{bobs_post['id']}/channels/youtube_shorts/youtube/publish", json={"mode": "now"}
    )
    assert refused.status_code == 409 and refused.json() == {"detail": "youtube_not_connected"}
