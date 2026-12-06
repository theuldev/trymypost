"""Shared harness for the Drive sync, move and route tests.

Everything is in memory or on a temporary SQLite copy: ``FakeDrive`` behind
``httpx.MockTransport`` for Google Drive, a scripted ``GoogleStub`` for the OAuth endpoints,
the in-memory credential store instead of the Windows vault, an injectable clock, and a
``sleep`` that only records. Nothing touches the network and nothing really sleeps.

Import the fixtures into a test module::

    from tests.fakes.drive_harness import harness, schema_template  # noqa: F401
"""
from __future__ import annotations

import asyncio
import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

import httpx
import pytest

from tests.fakes.drive_fake import FakeDrive, InMemoryCredentialStore, OrganizerFolders
from trymypost_ai.application.organizer import service
from trymypost_ai.application.organizer.drive_engine import DriveSyncEngine
from trymypost_ai.application.organizer.drive_folders import video_folder_name
from trymypost_ai.infrastructure.credentials import CredentialReference
from trymypost_ai.infrastructure.db.tenancy import singleton_id
from trymypost_ai.infrastructure.db.models.organizer import (
    ContentPost,
    DriveConnection,
    DriveMoveJob,
    DriveSyncState,
)
from trymypost_ai.integrations.drive import DRIVE_SCOPE, DriveClient
from trymypost_ai.integrations.drive_credentials import (
    DriveCredentials,
    store_drive_credentials,
)

UTC = timezone.utc
CLIENT_ID = "synthetic-desktop-client-id.apps.googleusercontent.com"
CLIENT_SECRET = "synthetic-client-secret-value"
REFRESH_TOKEN = "synthetic-refresh-token-value"
ACCESS_TOKEN = "synthetic-access-token-value"
SECRETS = (CLIENT_SECRET, REFRESH_TOKEN, ACCESS_TOKEN)
GRANTED_SCOPE = f"openid https://www.googleapis.com/auth/userinfo.email {DRIVE_SCOPE}"


class FakeClock:
    """A settable ``now``; starts months after FakeDrive's files so none is 'fresh'."""

    def __init__(self, now: datetime | None = None) -> None:
        self.now = now or datetime(2026, 6, 1, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


class StaticProvider:
    """Access-token provider without any network (it has ``invalidate`` like the real one)."""

    def __init__(self) -> None:
        self.invalidations = 0

    async def __call__(self) -> str:
        return ACCESS_TOKEN

    def invalidate(self) -> None:
        self.invalidations += 1


class GoogleStub:
    """Scriptable stand-in for Google's token, userinfo and revoke endpoints."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.refresh_status = 200
        self.refresh_body: dict[str, Any] = {"access_token": ACCESS_TOKEN, "expires_in": 3599}
        self.revoke_status = 200

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = str(request.url)
        if url == "https://oauth2.googleapis.com/token":
            form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
            if form.get("grant_type") == "refresh_token":
                return httpx.Response(self.refresh_status, json=self.refresh_body)
            return httpx.Response(
                200,
                json={
                    "access_token": ACCESS_TOKEN,
                    "refresh_token": REFRESH_TOKEN,
                    "expires_in": 3599,
                    "scope": GRANTED_SCOPE,
                    "token_type": "Bearer",
                },
            )
        if url == "https://openidconnect.googleapis.com/v1/userinfo":
            return httpx.Response(200, json={"email": "owner@example.com", "email_verified": True})
        if url == "https://oauth2.googleapis.com/revoke":
            return httpx.Response(self.revoke_status, json={})
        raise AssertionError(f"unexpected request to {url}")

    def requests_to(self, suffix: str) -> list[httpx.Request]:
        return [r for r in self.requests if str(r.url).endswith(suffix)]


@dataclass
class Harness:
    fake: FakeDrive
    tree: OrganizerFolders
    engine: DriveSyncEngine
    session_factory: Any
    store: InMemoryCredentialStore
    clock: FakeClock
    stub: GoogleStub
    cache_dir: Path
    owner_id: str = ""
    sleeps: list[float] = field(default_factory=list)
    in_flight: int = 0
    max_in_flight: int = 0

    # ------------------------------------------------------------------ setup

    async def connect(self, email: str = "owner@example.com") -> None:
        reference = await store_drive_credentials(
            DriveCredentials(CLIENT_ID, CLIENT_SECRET, REFRESH_TOKEN), store=self.store
        )
        async with self.session_factory() as db:
            db.add(
                DriveConnection(
                    id=singleton_id(),
                    account_email=email,
                    credential_ref=str(reference),
                    scopes=[DRIVE_SCOPE],
                    needs_reconnect=False,
                )
            )
            await db.commit()

    def folders_setting(self, **overrides: Any) -> dict[str, Any]:
        tree = self.tree
        folders = {
            "short_unposted": {"id": tree.short_new, "name": "Curtos / Não postados"},
            "short_posted": {"id": tree.short_posted, "name": "Curtos / Postados"},
            "long_unposted": {"id": tree.long_new, "name": "Longos / Não postados"},
            "long_posted": {"id": tree.long_posted, "name": "Longos / Postados"},
        }
        folders.update(overrides)
        return folders

    async def configure(self, **overrides: Any) -> dict[str, Any]:
        """Map the four folders (and optionally change other settings)."""
        async with self.session_factory() as db:
            current = await service.get_settings(db)
            data = {**current, "folders": self.folders_setting(), **overrides}
            return await service.save_settings(db, data)

    # ------------------------------------------------------------------ actions

    async def sync(self):
        return await self.engine.run_sync()

    async def moves(self):
        return await self.engine.run_moves()

    async def set_status(self, post_id: str, status: str, **extra: Any) -> dict[str, Any]:
        async with self.session_factory() as db:
            return await service.set_status(db, post_id, status, **extra)

    async def set_channel_status(self, post_id: str, platform: str, status: str) -> dict[str, Any]:
        async with self.session_factory() as db:
            return await service.set_channel_status(db, post_id, platform, status, {})

    # ------------------------------------------------------------------ reads

    async def posts(self) -> list[dict[str, Any]]:
        async with self.session_factory() as db:
            return (await service.list_posts(db, limit=1000))["items"]

    async def post_for(self, file_id: str) -> dict[str, Any]:
        matches = [post for post in await self.posts() if post["drive_file_id"] == file_id]
        assert len(matches) == 1, f"expected one post for {file_id}, found {len(matches)}"
        return matches[0]

    async def post(self, post_id: str) -> dict[str, Any]:
        async with self.session_factory() as db:
            return await service.get_post(db, post_id)

    async def jobs(self, post_id: str | None = None) -> list[DriveMoveJob]:
        from sqlalchemy import select

        async with self.session_factory() as db:
            statement = select(DriveMoveJob).order_by(DriveMoveJob.created_at, DriveMoveJob.id)
            if post_id is not None:
                statement = statement.where(DriveMoveJob.post_id == post_id)
            return list((await db.scalars(statement)).all())

    async def sync_state(self) -> DriveSyncState | None:
        async with self.session_factory() as db:
            return await db.get(DriveSyncState, singleton_id())

    async def connection(self) -> DriveConnection | None:
        async with self.session_factory() as db:
            return await db.get(DriveConnection, singleton_id())

    async def raw_post(self, post_id: str) -> ContentPost:
        async with self.session_factory() as db:
            post = await db.get(ContentPost, post_id)
            assert post is not None
            return post

    async def update_job(self, job_id: str, **values: Any) -> None:
        async with self.session_factory() as db:
            job = await db.get(DriveMoveJob, job_id)
            for key, value in values.items():
                setattr(job, key, value)
            await db.commit()

    # ------------------------------------------------------------------ drive-side helpers

    def patches(self) -> list:
        return [r for r in self.fake.requests if r.method == "PATCH"]

    def writes(self) -> list:
        """Every request that is not a plain read."""
        return [r for r in self.fake.requests if r.method not in ("GET",)]

    def only_unposted(self, post: dict[str, Any]) -> bool:
        return post["status"] != "posted"


DATE_NAME = re.compile(r"^\d{2}_\d{2}_\d{4}$")  # dd_mm_yyyy
TIME_NAME = re.compile(r"^\d{2}_\d{2}$")  # HH_MM


def dated_folder_of_parent(h: Harness, root: str) -> str:
    """The video folder of the only video filed under ``root`` (a mapped "posted" folder): the only
    date folder, its only time folder, then its only video folder."""
    current = root
    for _ in range(3):
        [folder] = [f for f in h.fake.children(current) if f.is_folder]
        current = folder.id
    return current


def filed_path(h: Harness, folder_id: str) -> list[str]:
    """The names of the date, time and video folders ending at ``folder_id``, outermost first."""
    names: list[str] = []
    current = h.fake.get(folder_id)
    for _ in range(3):
        names.insert(0, current.name)
        [parent] = current.parents
        current = h.fake.get(parent)
    return names


def dated_folder_of(h: Harness, video, root: str) -> str:
    """The folder a posted video was filed into: ``<root>/dd_mm_yyyy/HH_MM/<video name>``. Returns the
    video folder's id. (Checked by shape, not by the minute, so a test that happens to cross a minute
    boundary does not flake; the exact names have their own tests.)"""
    [parent] = h.fake.get(video.id).parents
    video_folder = h.fake.get(parent)
    assert video_folder.is_folder and len(video_folder.parents) == 1, "the video is not in a folder of its own"
    time_folder = h.fake.get(video_folder.parents[0])
    [date_id] = time_folder.parents
    date_folder = h.fake.get(date_id)
    assert date_folder.parents == [root], "the video is not filed under the posted folder"
    assert DATE_NAME.match(date_folder.name), date_folder.name
    assert TIME_NAME.match(time_folder.name), time_folder.name
    assert video_folder.name == video_folder_name(h.fake.get(video.id).name), video_folder.name
    return video_folder.id


@pytest.fixture(scope="session")
def schema_template(tmp_path_factory) -> Path:
    """A SQLite file with the full schema, built once; each test starts from a copy."""
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import NullPool

    from trymypost_ai.infrastructure.db import models  # noqa: F401
    from trymypost_ai.infrastructure.db.session import Base

    template = tmp_path_factory.mktemp("drive-schema") / "template.db"

    async def create_schema() -> None:
        engine = create_async_engine(f"sqlite+aiosqlite:///{template.as_posix()}", poolclass=NullPool)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        await engine.dispose()

    asyncio.run(create_schema())
    return template


@pytest.fixture
async def harness(tmp_path, schema_template, owner_context):
    """The signed-in account's DriveSyncEngine over a temp database and a FakeDrive; nothing connected yet.

    Everything runs as ``owner_context`` (see conftest), like a request or a Drive loop of that account.
    """
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.pool import NullPool

    database = tmp_path / "organizer.db"
    shutil.copyfile(schema_template, database)
    db_engine = create_async_engine(f"sqlite+aiosqlite:///{database.as_posix()}", poolclass=NullPool)
    # Same options as the production AsyncSessionLocal (no autoflush, no expire on commit).
    session_factory = async_sessionmaker(db_engine, expire_on_commit=False, autoflush=False)

    fake = FakeDrive()
    tree = fake.build_organizer_tree()
    clock = FakeClock()
    stub = GoogleStub()
    store = InMemoryCredentialStore()
    sleeps: list[float] = []

    async def no_sleep(delay: float) -> None:
        sleeps.append(delay)

    state: dict[str, Harness] = {}

    async def observed(request: httpx.Request) -> httpx.Response:
        owner = state["harness"]
        owner.in_flight += 1
        owner.max_in_flight = max(owner.max_in_flight, owner.in_flight)
        try:
            await asyncio.sleep(0)  # let a concurrent run interleave if it were allowed to
            return fake.handle(request)
        finally:
            owner.in_flight -= 1

    http = httpx.AsyncClient(transport=httpx.MockTransport(observed))

    def client_factory(reference: CredentialReference) -> DriveClient:
        return DriveClient(StaticProvider(), http=http, sleep=no_sleep, jitter=lambda: 0.0)

    engine = DriveSyncEngine(
        owner_context,
        session_factory,
        store=store,
        oauth_transport=stub.transport(),
        client_factory=client_factory,
        cache_dir=tmp_path / "cache",
        clock=clock,
        sleep=no_sleep,
    )
    built = Harness(
        fake=fake,
        tree=tree,
        engine=engine,
        session_factory=session_factory,
        store=store,
        clock=clock,
        stub=stub,
        cache_dir=tmp_path / "cache",
        owner_id=owner_context,
        sleeps=sleeps,
    )
    state["harness"] = built
    try:
        yield built
    finally:
        await engine.stop()
        await http.aclose()
        await db_engine.dispose()


@pytest.fixture
async def ready(harness: Harness) -> Harness:
    """Connected, with the four folders mapped."""
    await harness.connect()
    await harness.configure()
    return harness

