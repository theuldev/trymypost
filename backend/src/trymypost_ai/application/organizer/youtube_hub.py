"""Everything of the YouTube integration that is shared by the accounts of this process.

* one ``YoutubeRuntime`` (the login) and one ``YoutubeEngine`` (the upload worker) per account;
* the OAuth manager: Google sends the browser back to a public callback that has no bearer token, so the
  transaction knows which account started it and the credentials are stored as that account;
* the polling loops: one per account that has a usable YouTube connection, started with the application and
  when an account connects. ``TRYMYPOST_DRIVE_SYNC=0`` switches every loop off.

The workers take turns at the same gate as the AI captions (``DriveRuntime.work_gate``): one video is
downloaded and uploaded or captioned at a time on the whole server.
"""
from __future__ import annotations

import asyncio
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from trymypost_ai.application.organizer.drive_engine import DriveRuntime, get_drive_runtime, is_loop_enabled
from trymypost_ai.application.organizer.youtube_engine import YoutubeEngine
from trymypost_ai.application.organizer.youtube_runtime import YoutubeRuntime
from trymypost_ai.infrastructure.db.models.organizer import YoutubeConnection
from trymypost_ai.infrastructure.db.tenancy import use_user
from trymypost_ai.integrations.google_oauth import AuthorizedAccount, GoogleOAuthManager
from trymypost_ai.integrations.youtube_credentials import create_youtube_oauth_manager

RUNTIME_OPTIONS = ("transport", "credential_store", "clock", "client_factory")


class YoutubeHub:
    def __init__(
        self,
        drive_runtime: DriveRuntime | None = None,
        *,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
        loops: bool | None = None,
        **options: Any,
    ) -> None:
        """``options`` are split between the login (``transport``, ``credential_store``, ``clock``,
        ``client_factory``) and the worker (``fetch_video``, ``probe``, ``disk_free``, ``chunk_size``,
        ``sleep``); the clock goes to both."""
        self._drive_runtime = drive_runtime
        self._session_factory = session_factory
        self._loops = is_loop_enabled() if loops is None else loops
        self._runtime_options = {key: value for key, value in options.items() if key in RUNTIME_OPTIONS}
        self._engine_options = {key: value for key, value in options.items() if key not in RUNTIME_OPTIONS}
        if "clock" in options:
            self._engine_options["clock"] = options["clock"]
        self._runtimes: dict[str, YoutubeRuntime] = {}
        self._engines: dict[str, YoutubeEngine] = {}
        self._oauth_manager: GoogleOAuthManager | None = None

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

    def runtime_for(self, user_id: str) -> YoutubeRuntime:
        runtime = self._runtimes.get(user_id)
        if runtime is None:
            runtime = self._runtimes[user_id] = YoutubeRuntime(user_id, self._factory(), **self._runtime_options)
        return runtime

    def engine_for(self, user_id: str) -> YoutubeEngine:
        engine = self._engines.get(user_id)
        if engine is None:
            engine = self._engines[user_id] = YoutubeEngine(
                user_id,
                self._factory(),
                self.drive_runtime.engine_for(user_id),
                self.runtime_for(user_id),
                gate=self.drive_runtime.work_gate,
                **self._engine_options,
            )
        return engine

    @property
    def oauth_manager(self) -> GoogleOAuthManager:
        if self._oauth_manager is None:
            self._oauth_manager = create_youtube_oauth_manager(
                self._authorized, transport=self._runtime_options.get("transport")
            )
        return self._oauth_manager

    async def _authorized(self, user_id: str, account: AuthorizedAccount) -> None:
        """Called by the OAuth callback (which has no session): persist as the account that asked."""
        with use_user(user_id):
            await self.runtime_for(user_id).handle_authorized(account)
        if self._loops:
            self.engine_for(user_id).start()

    async def connected_owners(self) -> list[str]:
        """The accounts whose YouTube login Google has not rejected."""
        with use_user(None):  # system context: look across accounts, then act per account
            async with self._factory()() as db:
                rows = await db.execute(
                    select(YoutubeConnection.user_id).where(YoutubeConnection.needs_reconnect.is_(False))
                )
                return [user_id for (user_id,) in rows.all() if user_id]

    async def start_loops(self) -> int:
        """Start the upload worker of every account that already has a usable YouTube login."""
        if not self._loops:
            return 0
        owners = await self.connected_owners()
        for user_id in owners:
            self.engine_for(user_id).start()
        return len(owners)

    async def shutdown(self) -> None:
        manager, self._oauth_manager = self._oauth_manager, None
        engines, self._engines = list(self._engines.values()), {}
        runtimes, self._runtimes = list(self._runtimes.values()), {}
        try:
            if manager is not None:
                await manager.close()
        finally:
            await asyncio.gather(*(engine.stop() for engine in engines), return_exceptions=True)
            await asyncio.gather(*(runtime.close() for runtime in runtimes), return_exceptions=True)


_hub: YoutubeHub | None = None


def get_youtube_hub() -> YoutubeHub:
    global _hub
    if _hub is None:
        _hub = YoutubeHub()
    return _hub


def get_youtube_oauth_manager() -> GoogleOAuthManager:
    """The process-wide YouTube OAuth manager (also a FastAPI dependency)."""
    return get_youtube_hub().oauth_manager


async def shutdown_youtube_hub() -> None:
    """Stop every worker and forget the OAuth transactions; safe to call when nothing was started."""
    global _hub
    hub, _hub = _hub, None
    if hub is not None:
        await hub.shutdown()

