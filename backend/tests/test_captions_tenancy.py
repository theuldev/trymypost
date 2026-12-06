"""AI captions are per account: each account has its own worker, queue, Drive login and AI key.

Below the routes (a runtime with a fake Drive and injected AI steps): a worker only ever works as its owner,
workers take turns at one shared gate, and loops start for connected accounts. Over HTTP: the "generate"
endpoint, its status codes, and that nobody can queue captions for someone else's post.
"""
from __future__ import annotations

import asyncio
import shutil
from dataclasses import dataclass
from types import SimpleNamespace

import httpx
import pytest

from tests.fakes.drive_harness import CLIENT_ID, CLIENT_SECRET, schema_template  # noqa: F401
from tests.fakes.drive_world import World
from trymypost_ai.application.organizer import caption_errors, captions, drive_engine, service
from trymypost_ai.application.organizer.captions import CaptionEngine, CaptionRuntime
from trymypost_ai.infrastructure.db.tenancy import get_current_user_id, use_user

ORG = "/api/v1/organizer"


@dataclass(frozen=True)
class Text:
    description: str
    hashtags: list[str]


@dataclass(frozen=True)
class Result:
    title: str | None
    channels: dict[str, Text]


GOOD = Result(
    "Titulo da IA",
    {
        "tiktok": Text("legenda tiktok", ["#tiktok"]),
        "instagram_reels": Text("legenda reels", ["#reels"]),
        "youtube_shorts": Text("descricao shorts", ["#shorts"]),
    },
)


class Steps:
    """The three steps that would touch the network, the disk or a provider, recording who ran them."""

    def __init__(self) -> None:
        self.generated_for: list[str | None] = []  # the account active during each provider call
        self.fetched_files: list[str] = []
        self.active = 0
        self.peak = 0
        self.provider = SimpleNamespace(
            provider="GOOGLE", model_name="synthetic-model", api_key="synthetic-key", temperature=0.7,
            api_key_credential_ref=None, language="pt-BR",
        )

    async def load_settings(self, db):
        return self.provider

    async def fetch(self, client, file_id, destination, max_bytes, expected_size):
        self.fetched_files.append(file_id)
        self.active += 1
        self.peak = max(self.peak, self.active)
        try:
            await asyncio.sleep(0.02)  # long enough for another worker to try to start
            destination.write_bytes(b"synthetic video bytes")
            return destination.stat().st_size
        finally:
            self.active -= 1

    def probe(self, path):
        return {"duration": 30.0, "width": 1080, "height": 1920, "has_audio": True}

    async def generate(self, path, **options):
        self.generated_for.append(get_current_user_id())
        return GOOD, {}

    def options(self) -> dict:
        return {
            "fetch_video": self.fetch,
            "probe": self.probe,
            "generate": self.generate,
            "load_settings": self.load_settings,
        }


async def import_and_queue(world: World, user: str, name: str = "a.mp4") -> dict:
    """Connect ``user`` (once), sync one short video into their account and ask for captions."""
    video = world.fake.add_video(name, world.tree.short_new)
    with use_user(user):
        assert (await world.runtime.engine_for(user).run_sync()).ok
    [post] = [p for p in await world.posts_of(user) if p["drive_file_id"] == video.id]
    return post


async def queue(world: World, steps: Steps, user: str, post_id: str) -> None:
    with use_user(user):
        async with world.session_factory() as db:
            _, accepted = await captions.request_generation(db, post_id, load_settings=steps.load_settings)
            assert accepted


@pytest.fixture
async def rig(tmp_path, schema_template):  # noqa: F811
    database = tmp_path / "captions-tenancy.db"
    shutil.copyfile(schema_template, database)
    world = World(database, tmp_path / "cache", loops=True)
    steps = Steps()
    runtime = CaptionRuntime(
        world.runtime, session_factory=world.session_factory, loops=True,
        manifest_dir=tmp_path / "business" / "_cleanup", clock=world.clock, **steps.options(),
    )
    for user in ("alice", "bob"):
        await world.connect(user)
        await world.map_folders(user)
    try:
        yield SimpleNamespace(world=world, steps=steps, runtime=runtime)
    finally:
        await runtime.shutdown()
        await world.close()


# --------------------------------------------------------------------------- below the routes


async def test_each_account_has_its_own_worker_and_work_folder(rig):
    alice, bob = rig.runtime.engine_for("alice"), rig.runtime.engine_for("bob")

    assert rig.runtime.engine_for("alice") is alice and alice is not bob
    assert alice.drive is rig.world.runtime.engine_for("alice")  # each reads videos with its own Drive login
    assert bob.drive is rig.world.runtime.engine_for("bob")
    assert alice.work_root != bob.work_root
    assert alice.work_root.parts[-4:] == ("alice", "organizer", "ai") or "alice" in alice.work_root.parts
    assert alice.speech_model_dir == bob.speech_model_dir  # the speech model holds no user data: shared


async def test_a_worker_needs_its_own_accounts_drive_engine(rig):
    alice_drive = rig.world.runtime.engine_for("alice")

    with pytest.raises(ValueError):
        CaptionEngine("bob", rig.world.session_factory, alice_drive)
    for user_id in ("", "../x", "a/b", "x" * 65):
        with pytest.raises(ValueError):
            CaptionEngine(user_id, rig.world.session_factory, alice_drive)


@pytest.mark.parametrize("active_user", [None, "bob"])
async def test_a_worker_refuses_to_work_outside_its_owners_context(rig, active_user):
    alice = rig.runtime.engine_for("alice")

    with use_user(active_user):
        with pytest.raises(RuntimeError):
            await alice.run_cycle()
        with pytest.raises(RuntimeError):
            await alice.recover()


async def test_a_worker_only_takes_its_owners_queue(rig):
    alice_post = await import_and_queue(rig.world, "alice")
    bob_post = await import_and_queue(rig.world, "bob", "b.mp4")
    await queue(rig.world, rig.steps, "alice", alice_post["id"])

    with use_user("bob"):
        bob_report = await rig.runtime.engine_for("bob").run_cycle()
    assert bob_report.processed == 0 and rig.steps.generated_for == []  # nothing of Alice's is his to do

    with use_user("alice"):
        alice_report = await rig.runtime.engine_for("alice").run_cycle()
    assert alice_report.done == 1 and rig.steps.generated_for == ["alice"]  # the provider call ran as her

    alice_after = next(p for p in await rig.world.posts_of("alice") if p["id"] == alice_post["id"])
    bob_after = next(p for p in await rig.world.posts_of("bob") if p["id"] == bob_post["id"])
    assert alice_after["ai"]["status"] == "done"
    tiktok = next(c for c in alice_after["channels"] if c["platform"] == "tiktok")
    assert tiktok["description"] == "legenda tiktok"
    assert bob_after["ai"]["status"] is None
    assert all(c["description"] == "" for c in bob_after["channels"])  # untouched


async def test_accounts_take_turns_so_only_one_video_is_worked_on_at_a_time(rig):
    posts = {
        "alice": await import_and_queue(rig.world, "alice", "a.mp4"),
        "bob": await import_and_queue(rig.world, "bob", "b.mp4"),
    }
    for user, post in posts.items():
        await queue(rig.world, rig.steps, user, post["id"])

    async def cycle(user: str):
        with use_user(user):
            return await rig.runtime.engine_for(user).run_cycle()

    reports = await asyncio.gather(cycle("alice"), cycle("bob"))

    assert [r.done for r in reports] == [1, 1]
    assert rig.steps.peak == 1  # the shared gate: never two downloads/generations at once
    assert sorted(rig.steps.generated_for) == ["alice", "bob"]


async def test_the_work_folder_of_one_account_is_not_the_others(rig):
    alice_post = await import_and_queue(rig.world, "alice")
    await queue(rig.world, rig.steps, "alice", alice_post["id"])
    seen: list = []
    alice = rig.runtime.engine_for("alice")
    bob = rig.runtime.engine_for("bob")
    original = rig.steps.fetch

    async def watching(client, file_id, destination, max_bytes, expected_size):
        seen.append(destination)
        return await original(client, file_id, destination, max_bytes, expected_size)

    alice._fetch_video = watching
    with use_user("alice"):
        await alice.run_cycle()

    [destination] = seen
    assert alice.work_root in destination.parents and bob.work_root not in destination.parents
    assert not destination.parent.exists()  # removed when the video was done


async def test_loops_start_only_for_accounts_with_a_usable_drive_connection(rig):
    await rig.world.connect("carol", needs_reconnect=True)  # her login was rejected: nothing to read from
    # "dave" never connected

    started = await rig.runtime.start_loops()

    assert started == 2  # alice and bob
    assert rig.runtime.engine_for("alice")._loop_task is not None
    assert rig.runtime.engine_for("bob")._loop_task is not None
    assert rig.runtime.engine_for("carol")._loop_task is None
    assert rig.runtime.engine_for("dave")._loop_task is None


async def test_no_workers_start_when_the_loops_are_switched_off(tmp_path, schema_template):  # noqa: F811
    database = tmp_path / "off.db"
    shutil.copyfile(schema_template, database)
    world = World(database, tmp_path / "cache", loops=False)
    runtime = CaptionRuntime(world.runtime, session_factory=world.session_factory, loops=False)
    try:
        await world.connect("alice")
        assert await runtime.start_loops() == 0
        assert runtime.engine_for("alice")._loop_task is None
    finally:
        await runtime.shutdown()
        await world.close()


async def test_the_loop_works_the_queue_as_its_owner(rig):
    post = await import_and_queue(rig.world, "alice")
    await queue(rig.world, rig.steps, "alice", post["id"])

    await rig.runtime.start_loops()
    rig.runtime.engine_for("alice").wake()  # do not wait out the startup delay
    for _ in range(200):
        await asyncio.sleep(0.02)
        mine = next(p for p in await rig.world.posts_of("alice") if p["id"] == post["id"])
        if mine["ai"]["status"] == "done":
            break

    assert mine["ai"]["status"] == "done"
    assert rig.steps.generated_for == ["alice"]


async def test_an_account_that_connects_drive_later_gets_its_worker(rig):
    await rig.runtime.start_loops()  # also registers for accounts that connect afterwards
    manager = rig.world.runtime.oauth_manager
    redirect = "https://api.example.test/api/v1/integrations/drive/oauth/callback"
    _, url = await manager.start("erin", CLIENT_ID, CLIENT_SECRET, redirect)
    from urllib.parse import parse_qs, urlparse

    assert "erin" not in rig.runtime._engines
    await manager.complete(parse_qs(urlparse(url).query)["state"][0], "auth-code", None)

    assert rig.runtime.engine_for("erin")._loop_task is not None


async def test_shutdown_stops_every_worker_and_forgets_the_drive_listener(rig):
    await rig.runtime.start_loops()
    engines = [rig.runtime.engine_for("alice"), rig.runtime.engine_for("bob")]
    assert all(engine._loop_task is not None for engine in engines)

    await rig.runtime.shutdown()

    assert all(engine._loop_task is None for engine in engines)
    assert rig.runtime._on_drive_connected not in rig.world.runtime._connected_listeners
    for engine in engines:
        assert engine.wake not in engine.drive._sync_listeners


async def test_the_global_runtime_gives_each_signed_in_account_its_own_worker(monkeypatch):
    runtime = CaptionRuntime(drive_engine.DriveRuntime(loops=False), loops=False)
    monkeypatch.setattr(captions, "_runtime", runtime)
    try:
        with use_user("alice"):
            first = captions.get_caption_engine()
            assert captions.get_caption_engine() is first
        with use_user("bob"):
            assert captions.get_caption_engine() is not first
        with pytest.raises(RuntimeError):
            captions.get_caption_engine()  # no signed-in account: no worker
    finally:
        await captions.shutdown_caption_runtime()
        await captions.shutdown_caption_runtime()  # nothing left to stop: fine


# --------------------------------------------------------------------------- the generate endpoint


@pytest.fixture
async def api(rig):
    """The app in-process as ``alice``, with her real Drive engine and caption worker."""
    from trymypost_ai.infrastructure.db.session import get_db
    from trymypost_ai.infrastructure.db.tenancy import set_current_user_id
    from trymypost_ai.transport.http.app import app
    from trymypost_ai.transport.http.auth_dependencies import require_user

    user = {"id": "alice"}

    async def override_get_db():
        async with rig.world.session_factory() as session:
            yield session

    async def signed_in() -> None:
        set_current_user_id(user["id"])

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[require_user] = signed_in
    app.dependency_overrides[drive_engine.get_drive_engine] = lambda: rig.world.runtime.engine_for(user["id"])
    app.dependency_overrides[captions.get_caption_engine] = lambda: rig.runtime.engine_for(user["id"])
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        try:
            client.sign_in_as = lambda name: user.update(id=name)
            yield client
        finally:
            app.dependency_overrides.clear()


async def test_generate_queues_the_post_and_wakes_the_worker(rig, api):
    post = await import_and_queue(rig.world, "alice")
    worker = rig.runtime.engine_for("alice")
    worker._wake.clear()

    response = await api.post(f"{ORG}/posts/{post['id']}/captions/generate")

    assert response.status_code == 202, response.text
    body = response.json()
    assert body["ai"]["status"] == "queued" and body["ai"]["provider"] == "GOOGLE"
    assert worker._wake.is_set()


async def test_generating_twice_is_harmless(rig, api):
    post = await import_and_queue(rig.world, "alice")
    first = await api.post(f"{ORG}/posts/{post['id']}/captions/generate")
    second = await api.post(f"{ORG}/posts/{post['id']}/captions/generate")

    assert (first.status_code, second.status_code) == (202, 200)  # a double click changes nothing
    assert second.json()["ai"]["status"] == "queued"


async def test_generate_needs_an_ai_provider(rig, api):
    post = await import_and_queue(rig.world, "alice")
    rig.steps.provider = SimpleNamespace(provider="MISTRAL", model_name="m", api_key="k", temperature=0.7)

    response = await api.post(f"{ORG}/posts/{post['id']}/captions/generate")

    assert response.status_code == 409 and response.json() == {"detail": caption_errors.NOT_CONFIGURED}
    listed = (await api.get(f"{ORG}/posts")).json()["items"][0]
    assert listed["ai"]["provider"] is None  # AI is not usable: the UI must not promise it


async def test_generate_refuses_posts_that_cannot_take_captions(rig, api):
    post = await import_and_queue(rig.world, "alice")
    with use_user("alice"):
        async with rig.world.session_factory() as db:
            await service.set_status(db, post["id"], "posted")

    posted = await api.post(f"{ORG}/posts/{post['id']}/captions/generate")
    missing = await api.post(f"{ORG}/posts/00000000-0000-0000-0000-000000000000/captions/generate")

    assert posted.status_code == 422 and posted.json() == {"detail": caption_errors.ALREADY_POSTED}
    assert missing.status_code == 404 and missing.json() == {"detail": "post_not_found"}


async def test_nobody_can_queue_captions_for_another_accounts_post(rig, api):
    alices = await import_and_queue(rig.world, "alice")
    api.sign_in_as("bob")

    response = await api.post(f"{ORG}/posts/{alices['id']}/captions/generate")

    assert response.status_code == 404 and response.json() == {"detail": "post_not_found"}
    api.sign_in_as("alice")
    mine = (await api.get(f"{ORG}/posts/{alices['id']}")).json()
    assert mine["ai"]["status"] is None  # nothing was queued


async def test_the_provider_shows_on_every_post_view(rig, api):
    post = await import_and_queue(rig.world, "alice")

    page = (await api.get(f"{ORG}/posts")).json()
    single = (await api.get(f"{ORG}/posts/{post['id']}")).json()

    assert page["items"][0]["ai"]["provider"] == "GOOGLE" and single["ai"]["provider"] == "GOOGLE"
    # a view that is not about AI still tells the UI where a video would go
    edited = await api.patch(f"{ORG}/posts/{post['id']}", json={"notes": "n"})
    assert edited.json()["ai"]["provider"] == "GOOGLE"


async def test_turning_the_automatic_mode_on_wakes_the_worker(rig, api):
    worker = rig.runtime.engine_for("alice")
    current = (await api.get(f"{ORG}/settings")).json()
    worker._wake.clear()

    off = await api.put(f"{ORG}/settings", json={**current, "ai_auto_generate": False})
    assert off.status_code == 200 and not worker._wake.is_set()

    on = await api.put(f"{ORG}/settings", json={**current, "ai_auto_generate": True})
    assert on.status_code == 200 and worker._wake.is_set()
