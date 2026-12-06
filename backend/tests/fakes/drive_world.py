"""A DriveRuntime wired to one SQLite file, one fake Drive and one in-memory credential store.

Shared by the tenancy tests of the Drive integration and of the AI captions (two layers that both need
several accounts living in one process)."""
from __future__ import annotations

import httpx
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from tests.fakes.drive_fake import FakeDrive, InMemoryCredentialStore
from tests.fakes.drive_harness import (
    CLIENT_ID,
    CLIENT_SECRET,
    FakeClock,
    GoogleStub,
    StaticProvider,
)
from trymypost_ai.application.organizer import service
from trymypost_ai.application.organizer.drive_engine import DriveRuntime
from trymypost_ai.infrastructure.credentials import CredentialReference
from trymypost_ai.infrastructure.db.models.organizer import DriveConnection
from trymypost_ai.infrastructure.db.tenancy import singleton_id, use_user
from trymypost_ai.integrations.drive import DRIVE_SCOPE, DriveClient
from trymypost_ai.integrations.drive_credentials import DriveCredentials, store_drive_credentials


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
