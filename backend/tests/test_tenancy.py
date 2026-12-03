import asyncio
import uuid

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from trymypost_ai.infrastructure.db import models  # noqa: F401
from trymypost_ai.infrastructure.db.models.code_preset import CodeImagePreset
from trymypost_ai.infrastructure.db.models.user import User
from trymypost_ai.infrastructure.db.session import Base
from trymypost_ai.infrastructure.db.tenancy import (
    get_current_user_id,
    singleton_id,
    use_user,
)

API = "/api/v1"


def _preset(name: str, **extra) -> CodeImagePreset:
    return CodeImagePreset(
        id=str(uuid.uuid4()), name=name, theme="dark", language="python", font_family="mono",
        syntax_theme="vscode-dark", font_size="14", padding="16", window_style="mac", **extra,
    )


@pytest.fixture
def session_factory(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{(tmp_path / 'tenancy.db').as_posix()}")

    async def init():
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

    asyncio.run(init())
    yield async_sessionmaker(engine, expire_on_commit=False)
    asyncio.run(engine.dispose())


def _two_users(factory):
    async def run():
        async with factory() as db:
            db.add_all([
                User(id="user-a", email="a@example.com", password_hash="x"),
                User(id="user-b", email="b@example.com", password_hash="x"),
            ])
            await db.commit()

    asyncio.run(run())


def test_rows_are_stamped_and_filtered_by_the_active_user(session_factory):
    _two_users(session_factory)

    async def run():
        with use_user("user-a"):
            async with session_factory() as db:
                db.add(_preset("a-preset"))
                await db.commit()
        with use_user("user-b"):
            async with session_factory() as db:
                db.add(_preset("b-preset"))
                await db.commit()
        async with session_factory() as db:  # system context sees everything
            everyone = {p.name: p.user_id for p in (await db.scalars(select(CodeImagePreset))).all()}
        seen = {}
        for uid in ("user-a", "user-b"):
            with use_user(uid):
                async with session_factory() as db:
                    seen[uid] = [p.name for p in (await db.scalars(select(CodeImagePreset))).all()]
        return everyone, seen

    everyone, seen = asyncio.run(run())

    assert everyone == {"a-preset": "user-a", "b-preset": "user-b"}
    assert seen == {"user-a": ["a-preset"], "user-b": ["b-preset"]}


def test_get_update_and_delete_cannot_reach_another_users_rows(session_factory):
    _two_users(session_factory)
    victim = _preset("victim", user_id="user-a")

    async def seed():
        async with session_factory() as db:
            db.add(victim)
            await db.commit()

    asyncio.run(seed())

    async def attack():
        with use_user("user-b"):
            async with session_factory() as db:
                fetched = await db.get(CodeImagePreset, victim.id)
                updated = await db.execute(
                    update(CodeImagePreset).where(CodeImagePreset.id == victim.id).values(name="hacked")
                )
                from sqlalchemy import delete
                deleted = await db.execute(delete(CodeImagePreset).where(CodeImagePreset.id == victim.id))
                await db.commit()
                return fetched, updated.rowcount, deleted.rowcount

    fetched, updated, deleted = asyncio.run(attack())

    async def check():
        async with session_factory() as db:
            return (await db.get(CodeImagePreset, victim.id)).name

    assert (fetched, updated, deleted) == (None, 0, 0)
    assert asyncio.run(check()) == "victim"


def test_writing_a_row_owned_by_someone_else_is_rejected(session_factory):
    _two_users(session_factory)

    async def run():
        with use_user("user-b"):
            async with session_factory() as db:
                db.add(_preset("spoofed", user_id="user-a"))
                await db.commit()

    with pytest.raises(PermissionError):
        asyncio.run(run())


def test_context_is_restored_and_singleton_ids_follow_the_user():
    assert get_current_user_id() is None
    assert singleton_id() == "primary"
    with use_user("user-a"):
        assert singleton_id() == "user-a"
        with use_user("user-b"):
            assert get_current_user_id() == "user-b"
        assert get_current_user_id() == "user-a"
    assert get_current_user_id() is None


def test_api_data_is_isolated_between_accounts(make_user_client):
    alice, bob = make_user_client("alice@example.com"), make_user_client("bob@example.com")
    preset = {
        "name": "Alice theme", "theme": "dark", "language": "python", "font_family": "mono",
        "font_size": "14", "padding": "16", "window_style": "mac",
    }

    created = alice.post(f"{API}/code-presets", json=preset)
    assert created.status_code == 200
    preset_id = created.json()["id"]

    assert [p["name"] for p in alice.get(f"{API}/code-presets").json()] == ["Alice theme"]
    assert bob.get(f"{API}/code-presets").json() == []
    assert bob.delete(f"{API}/code-presets/{preset_id}").status_code == 404
    assert [p["id"] for p in alice.get(f"{API}/code-presets").json()] == [preset_id]


def test_singleton_resources_do_not_collide_between_accounts(make_user_client):
    alice, bob = make_user_client("alice@example.com"), make_user_client("bob@example.com")
    profile = {
        "name": "Alice Co", "presentation": "We build", "products_services": "Things",
        "audience": "Everyone", "tone": "Friendly", "default_cta": "Buy now",
    }

    assert alice.put(f"{API}/company-profile", json=profile).status_code == 200
    assert alice.get(f"{API}/company-profile").json()["name"] == "Alice Co"
    assert bob.get(f"{API}/company-profile").json() is None
    assert bob.put(f"{API}/company-profile", json={**profile, "name": "Bob Co"}).status_code == 200
    assert alice.get(f"{API}/company-profile").json()["name"] == "Alice Co"
    assert bob.get(f"{API}/company-profile").json()["name"] == "Bob Co"


def test_each_account_gets_its_own_settings(make_user_client):
    alice, bob = make_user_client("alice@example.com"), make_user_client("bob@example.com")

    assert alice.put(f"{API}/settings", json={"language": "en"}).status_code == 200

    assert alice.get(f"{API}/settings").json()["language"] == "en"
    assert bob.get(f"{API}/settings").json()["language"] != "en"


def test_provider_keys_are_not_reachable_by_other_accounts(make_user_client, tmp_path, monkeypatch):
    from trymypost_ai.infrastructure.config import get_settings
    from trymypost_ai.infrastructure.credentials import CredentialReference, get_credential_store, reset_credential_store

    monkeypatch.setenv("SECRETS_DIR", str(tmp_path / "vault"))
    get_settings.cache_clear()
    reset_credential_store()
    try:
        alice, bob = make_user_client("alice@example.com"), make_user_client("bob@example.com")

        saved = alice.put(f"{API}/settings", json={"api_key": "alice-provider-key"})
        assert saved.status_code == 200, saved.text
        reference = saved.json()["api_key_reference"]
        assert reference and "alice-provider-key" not in saved.text

        stolen = bob.put(f"{API}/settings/credentials/api_key/select", json={"reference": reference})
        deleted = bob.delete(f"{API}/settings/credentials/api_key/{reference}")

        assert stolen.status_code == 404
        assert deleted.status_code == 404
        assert bob.get(f"{API}/settings").json()["api_key_configured"] is False
        assert get_credential_store().get(CredentialReference.parse(reference)) == "alice-provider-key"
        assert alice.get(f"{API}/settings").json()["api_key_configured"] is True
    finally:
        monkeypatch.delenv("SECRETS_DIR")
        get_settings.cache_clear()
        reset_credential_store()


def test_an_account_cannot_queue_unlimited_tasks_and_others_are_unaffected(make_user_client, monkeypatch):
    from trymypost_ai.infrastructure.config import get_settings

    monkeypatch.setenv("MAX_ACTIVE_TASKS_PER_USER", "2")
    get_settings.cache_clear()
    try:
        alice, bob = make_user_client("alice@example.com"), make_user_client("bob@example.com")
        body = {"job_description": "x" * 60}

        assert alice.post(f"{API}/emails/generate", json=body).status_code == 200
        assert alice.post(f"{API}/emails/generate", json=body).status_code == 200
        blocked = alice.post(f"{API}/emails/generate", json=body)

        assert blocked.status_code == 429
        assert blocked.json() == {"detail": "too_many_active_tasks"}
        assert blocked.headers["retry-after"] == "30"
        assert bob.post(f"{API}/emails/generate", json=body).status_code == 200
    finally:
        monkeypatch.delenv("MAX_ACTIVE_TASKS_PER_USER")
        get_settings.cache_clear()


def test_a_limit_of_zero_disables_the_task_quota(make_user_client, monkeypatch):
    from trymypost_ai.infrastructure.config import get_settings

    monkeypatch.setenv("MAX_ACTIVE_TASKS_PER_USER", "0")
    get_settings.cache_clear()
    try:
        alice = make_user_client("alice@example.com")
        statuses = {alice.post(f"{API}/emails/generate", json={"job_description": "x" * 60}).status_code for _ in range(5)}
        assert statuses == {200}
    finally:
        monkeypatch.delenv("MAX_ACTIVE_TASKS_PER_USER")
        get_settings.cache_clear()
