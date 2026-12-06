"""What a publishing integration shares between the accounts of this process.

* one login (the platform's runtime) and one worker per account, built on first use;
* the OAuth manager: the provider sends the browser back to a public callback that has no bearer token, so
  the transaction knows which account started it and the login is stored as that account;
* the loops: one per account that has a usable connection, started with the application and when an
  account connects. ``TRYMYPOST_DRIVE_SYNC=0`` switches every loop off.

The workers take turns at the same gate as the AI captions (``DriveRuntime.work_gate``).

A platform's hub sets ``connection_model`` (its one-row-per-account connection table, with ``user_id`` and
``needs_reconnect``) and builds its runtime, worker and OAuth manager.
"""
from __future__ import annotations

import asyncio
from typing import Any, ClassVar, Generic, TypeVar

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from trymypost_ai.application.organizer.drive_engine import DriveRuntime, get_drive_runtime, is_loop_enabled
from trymypost_ai.infrastructure.db.tenancy import use_user

RuntimeT = TypeVar("RuntimeT")
EngineT = TypeVar("EngineT")

# The options that belong to the login; every other option goes to the worker (the clock goes to both).
RUNTIME_OPTIONS = ("transport", "credential_store", "clock", "client_factory")


class PublishHub(Generic[RuntimeT, EngineT]):
    connection_model: ClassVar[Any]

    def __init__(
        self,
        drive_runtime: DriveRuntime | None = None,
        *,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
        loops: bool | None = None,
        **options: Any,
    ) -> None:
        self._drive_runtime = drive_runtime
        self._session_factory = session_factory
        self._loops = is_loop_enabled() if loops is None else loops
        self._runtime_options = {key: value for key, value in options.items() if key in RUNTIME_OPTIONS}
        self._engine_options = {key: value for key, value in options.items() if key not in RUNTIME_OPTIONS}
        if "clock" in options:
            self._engine_options["clock"] = options["clock"]
        self._runtimes: dict[str, RuntimeT] = {}
        self._engines: dict[str, EngineT] = {}
        self._oauth_manager: Any = None

    # ------------------------------------------------------------------ what a platform builds

    def _new_runtime(self, user_id: str) -> RuntimeT:
        raise NotImplementedError

    def _new_engine(self, user_id: str) -> EngineT:
        raise NotImplementedError

    def _new_oauth_manager(self) -> Any:
        raise NotImplementedError

    # ------------------------------------------------------------------ shared

    @property
    def drive_runtime(self) -> DriveRuntime:
        if self._drive_runtime is None:
            self._drive_runtime = get_drive_runtime()
        return self._drive_runtime

    def _factory(self) -> async_sessionmaker[AsyncSession]:
        if self._session_factory is None:
            from trymypost_ai.infrastructure.db.session import AsyncSessionLocal

            self._session_factory = AsyncSessionLocal
        return self._session_factory

    def runtime_for(self, user_id: str) -> RuntimeT:
        runtime = self._runtimes.get(user_id)
        if runtime is None:
            runtime = self._runtimes[user_id] = self._new_runtime(user_id)
        return runtime

    def engine_for(self, user_id: str) -> EngineT:
        engine = self._engines.get(user_id)
        if engine is None:
            engine = self._engines[user_id] = self._new_engine(user_id)
        return engine

    @property
    def oauth_manager(self) -> Any:
        if self._oauth_manager is None:
            self._oauth_manager = self._new_oauth_manager()
        return self._oauth_manager

    async def _authorized(self, user_id: str, account: Any) -> None:
        """Called by the OAuth callback (which has no session): persist as the account that asked."""
        with use_user(user_id):
            await self.runtime_for(user_id).handle_authorized(account)  # type: ignore[attr-defined]
        if self._loops:
            self.engine_for(user_id).start()  # type: ignore[attr-defined]

    async def connected_owners(self) -> list[str]:
        """The accounts whose login the platform has not rejected."""
        model = self.connection_model
        with use_user(None):  # system context: look across accounts, then act per account
            async with self._factory()() as db:
                rows = await db.execute(select(model.user_id).where(model.needs_reconnect.is_(False)))
                return [user_id for (user_id,) in rows.all() if user_id]

    async def start_loops(self) -> int:
        """Start the worker of every account that already has a usable login."""
        if not self._loops:
            return 0
        owners = await self.connected_owners()
        for user_id in owners:
            self.engine_for(user_id).start()  # type: ignore[attr-defined]
        return len(owners)

    async def shutdown(self) -> None:
        manager, self._oauth_manager = self._oauth_manager, None
        engines, self._engines = list(self._engines.values()), {}
        runtimes, self._runtimes = list(self._runtimes.values()), {}
        try:
            if manager is not None:
                await manager.close()
        finally:
            await asyncio.gather(*(engine.stop() for engine in engines), return_exceptions=True)  # type: ignore[attr-defined]
            await asyncio.gather(*(runtime.close() for runtime in runtimes), return_exceptions=True)  # type: ignore[attr-defined]
