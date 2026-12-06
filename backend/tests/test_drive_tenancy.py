"""The Drive integration is per account: each account has its own login, engine, cache and sync loop.

Two layers are checked. Over HTTP (real login, two accounts): who can call what and what each account
sees. Below the routes (a runtime with a fake Drive): that an engine only ever works as its owner, that the
public OAuth callback connects the account that started the flow, and that loops start per connected account.
"""
from __future__ import annotations

import asyncio
import shutil
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from tests.fakes.drive_fake import FakeDrive, InMemoryCredentialStore
from tests.fakes.drive_harness import (  # noqa: F401
    CLIENT_ID,
    CLIENT_SECRET,
    FakeClock,
    GoogleStub,
    StaticProvider,
    schema_template,
)
from trymypost_ai.application.organizer import drive_engine, service
from trymypost_ai.application.organizer.drive_engine import DriveRuntime
from trymypost_ai.infrastructure.credentials import CredentialReference
from trymypost_ai.infrastructure.db.models.organizer import ContentPost, DriveConnection
from trymypost_ai.infrastructure.db.tenancy import get_current_user_id, singleton_id, use_user
from trymypost_ai.integrations.drive import DRIVE_SCOPE, DriveClient
from trymypost_ai.integrations.drive_credentials import DriveCredentials, store_drive_credentials

API = "/api/v1"
DRIVE = f"{API}/integrations/drive"
ORG = f"{API}/organizer"

PROTECTED_ROUTES = [
    ("get", "/integrations/drive"),
    ("delete", "/integrations/drive"),
    ("get", "/integrations/drive/oauth/redirect-uri"),
    ("post", "/integrations/drive/oauth/start"),
    ("get", "/integrations/drive/oauth/some-id"),
    ("post", "/integrations/drive/oauth/some-id/cancel"),
    ("get", "/integrations/drive/folders"),
    ("get", "/integrations/drive/folders/shared"),
    ("post", "/integrations/drive/folders/resolve"),
    ("get", "/organizer/sync/status"),
    ("post", "/organizer/sync"),
    ("get", "/organizer/posts/some-id/thumbnail"),
    ("post", "/organizer/posts/some-id/drive/retry"),
]


class World:
    """A runtime wired to one SQLite file, one fake Drive and one in-memory credential store."""

    def __init__(self, database, cache_dir, *, loops: bool = False) -> None:
        self.fake = FakeDrive()
        self.tree = self.fake.build_organizer_tree()
        self.store = InMemoryCredentialStore()
        self.stub = GoogleStub()
        self.clock = FakeClock()
        self.http = httpx.AsyncClient(transport=httpx.MockTransport(self.fake.handle))
        self.db_engine = create_async_engine(f"sqlite+aiosqlite:///{database.as_posix()}", poolclass=NullPool)
        self.session_factory = async_sessionmaker(self.db_engine, expire_on_commit=False, autoflush=False)

        async def no_sleep(delay: float) -> None:
            return None

        def client_factory(reference: CredentialReference) -> DriveClient:
            return DriveClient(StaticProvider(), http=self.http, sleep=no_sleep, jitter=lambda: 0.0)

        self.runtime = DriveRuntime(
            self.session_factory,
            loops=loops,
            store=self.store,
            oauth_transport=self.stub.transport(),
            client_factory=client_factory,
            cache_dir=cache_dir,
            clock=self.clock,
        )

    async def connect(self, user_id: str, *, needs_reconnect: bool = False) -> None:
        with use_user(user_id):
            reference = await store_drive_credentials(
                DriveCredentials(CLIENT_ID, CLIENT_SECRET, "synthetic-refresh-token"), store=self.store
            )
            async with self.session_factory() as db:
                db.add(DriveConnection(
                    id=singleton_id(), account_email=f"{user_id}@example.com", credential_ref=str(reference),
                    scopes=[DRIVE_SCOPE], needs_reconnect=needs_reconnect,
                ))
                await db.commit()

    async def map_folders(self, user_id: str) -> None:
        folders = {
            "short_unposted": {"id": self.tree.short_new, "name": "Curtos / Nao postados"},
            "short_posted": {"id": self.tree.short_posted, "name": "Curtos / Postados"},
            "long_unposted": {"id": self.tree.long_new, "name": "Longos / Nao postados"},
            "long_posted": {"id": self.tree.long_posted, "name": "Longos / Postados"},
        }
        with use_user(user_id):
            async with self.session_factory() as db:
                current = await service.get_settings(db)
                await service.save_settings(db, {**current, "folders": folders})

    async def posts_of(self, user_id: str) -> list[dict]:
        with use_user(user_id):
            async with self.session_factory() as db:
                return (await service.list_posts(db, limit=1000))["items"]

    async def close(self) -> None:
        await self.runtime.shutdown()
        await self.http.aclose()
        await self.db_engine.dispose()


# --------------------------------------------------------------------------- below the routes


@pytest.fixture
async def world(tmp_path, schema_template):  # noqa: F811
    database = tmp_path / "drive-tenancy.db"
    shutil.copyfile(schema_template, database)
    built = World(database, tmp_path / "cache", loops=True)
    try:
        yield built
    finally:
        await built.close()


async def test_each_account_has_its_own_engine_and_thumbnail_cache(world):
    runtime = world.runtime
    alice, bob = runtime.engine_for("alice"), runtime.engine_for("bob")

    assert runtime.engine_for("alice") is alice and alice is not bob
    assert alice.cache_dir != bob.cache_dir
    assert alice.cache_dir.name == "alice" and bob.cache_dir.name == "bob"
    assert alice.cache_dir.parent == bob.cache_dir.parent


@pytest.mark.parametrize("user_id", ["", "../other", "a/b", "a\\b", "..", "x" * 65, "a b", "a;b"])
async def test_an_engine_is_never_built_for_an_id_that_could_name_another_directory(world, user_id):
    with pytest.raises(ValueError):
        world.runtime.engine_for(user_id)


@pytest.mark.parametrize("active_user", [None, "bob"])
async def test_an_engine_refuses_to_work_outside_its_owners_context(world, active_user):
    alice = world.runtime.engine_for("alice")

    with use_user(active_user):
        with pytest.raises(RuntimeError):
            await alice.run_sync()
        with pytest.raises(RuntimeError):
            await alice.disconnect()
        with pytest.raises(RuntimeError):
            await alice.browse_folders("root", None)


async def test_a_sync_imports_into_the_owner_only(world):
    await world.connect("alice")
    await world.connect("bob")
    await world.map_folders("alice")
    await world.map_folders("bob")
    video = world.fake.add_video("a.mp4", world.tree.short_new)

    with use_user("alice"):
        outcome = await world.runtime.engine_for("alice").run_sync()

    assert outcome.ok and outcome.report.created == 1
    assert [post["drive_file_id"] for post in await world.posts_of("alice")] == [video.id]
    assert await world.posts_of("bob") == []  # Bob's engine never ran and Alice's import is not his


async def test_two_accounts_sync_the_same_drive_folders_independently(world):
    for user in ("alice", "bob"):
        await world.connect(user)
        await world.map_folders(user)
    video = world.fake.add_video("shared.mp4", world.tree.short_new)

    for user in ("alice", "bob"):
        with use_user(user):
            assert (await world.runtime.engine_for(user).run_sync()).ok

    # The same Drive file is a post in each account (unique per account, not globally).
    assert [p["drive_file_id"] for p in await world.posts_of("alice")] == [video.id]
    assert [p["drive_file_id"] for p in await world.posts_of("bob")] == [video.id]
    alice_post = (await world.posts_of("alice"))[0]["id"]
    bob_post = (await world.posts_of("bob"))[0]["id"]
    assert alice_post != bob_post
    # each account's thumbnails sit under its own directory: nothing is shared, nothing is overwritten
    alice_thumb = world.runtime.engine_for("alice").cache_dir / "organizer" / "thumbs" / f"{alice_post}.jpg"
    bob_thumb = world.runtime.engine_for("bob").cache_dir / "organizer" / "thumbs" / f"{bob_post}.jpg"
    assert alice_thumb.is_file() and bob_thumb.is_file() and alice_thumb != bob_thumb
    assert not (world.runtime.engine_for("bob").cache_dir / "organizer" / "thumbs" / f"{alice_post}.jpg").exists()
    with use_user("bob"):
        async with world.session_factory() as db:
            assert await db.get(ContentPost, alice_post) is None  # Bob cannot even load Alice's row


async def test_disconnecting_one_account_leaves_the_other_connected(world):
    await world.connect("alice")
    await world.connect("bob")

    with use_user("alice"):
        assert await world.runtime.engine_for("alice").disconnect() is True

    with use_user("bob"):
        async with world.session_factory() as db:
            assert await db.get(DriveConnection, singleton_id()) is not None
    assert len(world.store.values) == 1  # only Alice's stored credentials were removed


async def test_loops_start_only_for_accounts_with_a_usable_connection(world):
    await world.connect("alice")
    await world.connect("carol", needs_reconnect=True)  # Google rejected her login: nothing to poll
    # "bob" never connected

    started = await world.runtime.start_loops()

    assert started == 1
    assert world.runtime.engine_for("alice")._loop_task is not None
    assert world.runtime.engine_for("carol")._loop_task is None
    assert world.runtime.engine_for("bob")._loop_task is None


async def test_no_loops_start_when_they_are_switched_off(tmp_path, schema_template):  # noqa: F811
    database = tmp_path / "off.db"
    shutil.copyfile(schema_template, database)
    off = World(database, tmp_path / "cache", loops=False)
    try:
        await off.connect("alice")
        assert await off.runtime.start_loops() == 0
        assert off.runtime.engine_for("alice")._loop_task is None
    finally:
        await off.close()


async def test_the_loop_runs_as_its_owner(world):
    await world.connect("alice")
    await world.map_folders("alice")
    video = world.fake.add_video("loop.mp4", world.tree.short_new)

    await world.runtime.start_loops()
    for _ in range(100):  # the first pass of the loop imports the file
        await asyncio.sleep(0.02)
        if await world.posts_of("alice"):
            break

    assert [p["drive_file_id"] for p in await world.posts_of("alice")] == [video.id]


async def test_disconnecting_stops_that_accounts_loop(world):
    await world.connect("alice")
    await world.runtime.start_loops()
    engine = world.runtime.engine_for("alice")
    assert engine._loop_task is not None

    with use_user("alice"):
        await engine.disconnect()

    assert engine._loop_task is None


async def test_the_oauth_callback_connects_the_account_that_started_the_flow(world):
    runtime, manager = world.runtime, world.runtime.oauth_manager
    redirect = "https://api.example.test/api/v1/integrations/drive/oauth/callback"
    alice_tx, alice_url = await manager.start("alice", CLIENT_ID, CLIENT_SECRET, redirect)
    bob_tx, _ = await manager.start("bob", CLIENT_ID, CLIENT_SECRET, redirect)
    state = parse_qs(urlparse(alice_url).query)["state"][0]

    # the callback is public: no session, no user context
    assert get_current_user_id() is None
    transaction = await manager.complete(state, "auth-code", None)

    assert transaction is not None and transaction.status == "connected"
    with use_user("alice"):
        async with world.session_factory() as db:
            connection = await db.get(DriveConnection, singleton_id())
            assert connection is not None and connection.account_email == "owner@example.com"
    with use_user("bob"):
        async with world.session_factory() as db:
            assert await db.get(DriveConnection, singleton_id()) is None
    assert manager.status("alice", alice_tx)["status"] == "connected"
    assert manager.status("bob", bob_tx)["status"] == "pending"  # Bob's own attempt is untouched
    assert manager.status("bob", alice_tx)["status"] == "expired"  # and he cannot read Alice's
    assert len(world.store.values) == 1
    # the started loop (if any) belongs to Alice
    assert world.runtime.engine_for("alice")._loop_task is not None
    assert world.runtime.engine_for("bob")._loop_task is None


async def test_shutdown_stops_every_accounts_engine(world):
    await world.connect("alice")
    await world.connect("bob")
    await world.runtime.start_loops()
    engines = [world.runtime.engine_for("alice"), world.runtime.engine_for("bob")]
    assert all(engine._loop_task is not None for engine in engines)

    await world.runtime.shutdown()

    assert all(engine._loop_task is None for engine in engines)


# --------------------------------------------------------------------------- over HTTP, real login


@pytest.fixture
def http_world(test_db_path, tmp_path, api_app, monkeypatch):
    """Alice and Bob are real accounts; the Drive runtime sits on the same database as the app."""
    built = World(test_db_path, tmp_path / "cache")
    monkeypatch.setattr(drive_engine, "_runtime", built.runtime)
    yield built
    asyncio.run(built.db_engine.dispose())


def _connect_alice(client, world) -> None:
    asyncio.run(world.connect(client.user_id))  # the schema exists: registering the account created it


@pytest.mark.parametrize(("method", "path"), PROTECTED_ROUTES)
def test_every_drive_route_requires_a_signed_in_account(api_app, http_world, method, path):
    from fastapi.testclient import TestClient

    response = TestClient(api_app).request(method, f"{API}{path}", json={})
    assert response.status_code == 401, (method, path, response.text)


def test_the_oauth_callback_is_public_and_refuses_an_unknown_state(api_app, http_world):
    from fastapi.testclient import TestClient

    response = TestClient(api_app).get(f"{DRIVE}/oauth/callback", params={"state": "forged", "code": "x"})

    assert response.status_code == 400 and "Link inválido" in response.text
    assert response.headers["cache-control"] == "no-store"


def test_each_account_sees_only_its_own_drive_connection(make_user_client, http_world):
    alice, bob = make_user_client("alice@example.com"), make_user_client("bob@example.com")
    _connect_alice(alice, http_world)

    assert alice.get(DRIVE).json() == {
        "connected": True, "email": f"{alice.user_id}@example.com", "needs_reconnect": False,
    }
    assert bob.get(DRIVE).json() == {"connected": False, "email": None, "needs_reconnect": False}
    assert alice.get(f"{ORG}/sync/status").json()["state"] != "disconnected"
    assert bob.get(f"{ORG}/sync/status").json()["state"] == "disconnected"


def test_one_account_cannot_use_another_accounts_drive_login(make_user_client, http_world):
    alice, bob = make_user_client("alice@example.com"), make_user_client("bob@example.com")
    _connect_alice(alice, http_world)
    http_world.fake.add_folder("Pasta da Alice", "root")

    listing = alice.get(f"{DRIVE}/folders")
    assert listing.status_code == 200
    assert "Pasta da Alice" in [folder["name"] for folder in listing.json()["items"]]
    for path in ("/folders", "/folders/shared"):
        denied = bob.get(f"{DRIVE}{path}")
        assert denied.status_code == 409 and denied.json() == {"detail": "drive_not_connected"}, path
    resolved = bob.post(f"{DRIVE}/folders/resolve", json={"reference": "a" * 12})
    assert resolved.status_code == 409 and resolved.json() == {"detail": "drive_not_connected"}
    assert bob.post(f"{ORG}/sync").json() == {"detail": "drive_not_connected"}


def test_disconnect_only_affects_the_account_that_asked(make_user_client, http_world):
    alice, bob = make_user_client("alice@example.com"), make_user_client("bob@example.com")
    _connect_alice(alice, http_world)

    assert bob.delete(DRIVE).status_code == 204  # nothing to forget, and nothing of Alice's touched
    assert alice.get(DRIVE).json()["connected"] is True
    assert alice.delete(DRIVE).status_code == 204
    assert alice.get(DRIVE).json()["connected"] is False
    assert http_world.store.values == {}


def test_an_oauth_attempt_is_visible_and_cancellable_only_by_its_owner(make_user_client, http_world):
    alice, bob = make_user_client("alice@example.com"), make_user_client("bob@example.com")
    client_body = {"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET}
    started = alice.post(f"{DRIVE}/oauth/start", json=client_body)
    assert started.status_code == 200, started.text
    transaction_id = started.json()["transaction_id"]

    assert bob.get(f"{DRIVE}/oauth/{transaction_id}").json()["status"] == "expired"
    assert bob.post(f"{DRIVE}/oauth/{transaction_id}/cancel").status_code == 200  # a no-op for him
    assert alice.get(f"{DRIVE}/oauth/{transaction_id}").json()["status"] == "pending"
    assert bob.post(f"{DRIVE}/oauth/start", json=client_body).status_code == 200  # his own attempt is allowed
    assert alice.post(f"{DRIVE}/oauth/start", json=client_body).status_code == 409  # but not a second of hers


def test_thumbnails_and_retries_only_exist_for_the_owner_of_the_post(make_user_client, http_world):
    alice, bob = make_user_client("alice@example.com"), make_user_client("bob@example.com")
    _connect_alice(alice, http_world)
    asyncio.run(http_world.map_folders(alice.user_id))
    http_world.fake.add_video("a.mp4", http_world.tree.short_new)
    assert asyncio.run(_run_sync(http_world, alice.user_id))
    [post] = alice.get(f"{ORG}/posts").json()["items"]

    for response in (
        bob.get(f"{ORG}/posts/{post['id']}/thumbnail"),
        bob.post(f"{ORG}/posts/{post['id']}/drive/retry"),
    ):
        assert response.status_code == 404 and response.json() == {"detail": "post_not_found"}
    assert alice.get(f"{ORG}/posts/{post['id']}/thumbnail").status_code == 200
    assert bob.get(f"{ORG}/posts").json() == {"items": [], "total": 0}


async def _run_sync(world: World, user_id: str) -> bool:
    with use_user(user_id):
        return (await world.runtime.engine_for(user_id).run_sync()).ok
