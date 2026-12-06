"""Everything of the YouTube integration that is shared by the accounts of this process.

* one ``YoutubeRuntime`` (the login) and one ``YoutubeEngine`` (the upload worker) per account;
* the OAuth manager: Google sends the browser back to a public callback that has no bearer token, so the
  transaction knows which account started it and the credentials are stored as that account;
* the polling loops: one per account that has a usable YouTube connection, started with the application and
  when an account connects. ``TRYMYPOST_DRIVE_SYNC=0`` switches every loop off.

The workers take turns at the same gate as the AI captions (``DriveRuntime.work_gate``): one video is
downloaded and uploaded or captioned at a time on the whole server. The bookkeeping is the shared
``PublishHub``; this module only says how the YouTube pieces are built.
"""
from __future__ import annotations

from trymypost_ai.application.organizer.publishing.hub import PublishHub
from trymypost_ai.application.organizer.youtube_engine import YoutubeEngine
from trymypost_ai.application.organizer.youtube_runtime import YoutubeRuntime
from trymypost_ai.infrastructure.db.models.organizer import YoutubeConnection
from trymypost_ai.integrations.google_oauth import GoogleOAuthManager
from trymypost_ai.integrations.youtube_credentials import create_youtube_oauth_manager


class YoutubeHub(PublishHub[YoutubeRuntime, YoutubeEngine]):
    """``options`` are split between the login (``transport``, ``credential_store``, ``clock``,
    ``client_factory``) and the worker (``fetch_video``, ``probe``, ``disk_free``, ``chunk_size``,
    ``sleep``); the clock goes to both."""

    connection_model = YoutubeConnection

    def _new_runtime(self, user_id: str) -> YoutubeRuntime:
        return YoutubeRuntime(user_id, self._factory(), **self._runtime_options)

    def _new_engine(self, user_id: str) -> YoutubeEngine:
        return YoutubeEngine(
            user_id,
            self._factory(),
            self.drive_runtime.engine_for(user_id),
            self.runtime_for(user_id),
            gate=self.drive_runtime.work_gate,
            **self._engine_options,
        )

    def _new_oauth_manager(self) -> GoogleOAuthManager:
        return create_youtube_oauth_manager(self._authorized, transport=self._runtime_options.get("transport"))

    @property
    def oauth_manager(self) -> GoogleOAuthManager:
        return super().oauth_manager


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
