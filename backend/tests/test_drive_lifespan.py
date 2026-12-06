"""Wiring of the Drive integration into the application: routes and lifespan."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest


def _http_app_module():
    from trymypost_ai.transport.http import app as module

    return module


def _stub_lifecycle(monkeypatch, http_app, events: list[str]) -> None:
    class FakeRunner:
        def __init__(self, _session_factory, _handlers):
            pass

        async def start(self) -> None:
            events.append("runner.start")

        async def stop(self) -> None:
            events.append("runner.stop")

    class FakeEngine:
        async def dispose(self) -> None:
            events.append("engine.dispose")

    async def initialize_database() -> None:
        events.append("database.init")

    monkeypatch.setattr(http_app, "init_db", initialize_database)
    monkeypatch.setattr(http_app, "LocalTaskRunner", FakeRunner)
    monkeypatch.setattr(http_app, "engine", FakeEngine())


async def _run_lifespan(http_app, events: list[str]) -> None:
    async with http_app.lifespan(SimpleNamespace(state=SimpleNamespace())):
        events.append("application.serve")


def test_lifespan_starts_every_loop_and_always_shuts_them_down(monkeypatch: pytest.MonkeyPatch) -> None:
    http_app = _http_app_module()
    events: list[str] = []
    _stub_lifecycle(monkeypatch, http_app, events)

    def runtime(name: str):
        class StubRuntime:
            async def start_loops(self) -> int:
                events.append(f"{name}.start_loops")
                return 0

        return StubRuntime()

    async def shutdown_drive() -> None:
        events.append("drive.shutdown")

    async def shutdown_captions() -> None:
        events.append("captions.shutdown")

    async def shutdown_youtube() -> None:
        events.append("youtube.shutdown")

    monkeypatch.setattr(http_app, "get_drive_runtime", lambda: runtime("drive"))
    monkeypatch.setattr(http_app, "get_caption_runtime", lambda: runtime("captions"))
    monkeypatch.setattr(http_app, "get_youtube_hub", lambda: runtime("youtube"))
    monkeypatch.setattr(http_app, "shutdown_drive_runtime", shutdown_drive)
    monkeypatch.setattr(http_app, "shutdown_caption_runtime", shutdown_captions)
    monkeypatch.setattr(http_app, "shutdown_youtube_hub", shutdown_youtube)

    asyncio.run(_run_lifespan(http_app, events))

    assert events == [
        "database.init",
        "runner.start",
        "drive.start_loops",
        "captions.start_loops",  # after Drive: the workers read their videos from it
        "youtube.start_loops",
        "application.serve",
        "runner.stop",
        "youtube.shutdown",  # the workers go first, the Drive engines they read from last
        "captions.shutdown",
        "drive.shutdown",  # before the database goes away
        "engine.dispose",
    ]


def test_a_failing_shutdown_of_the_caption_runtime_does_not_skip_the_rest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    http_app = _http_app_module()
    events: list[str] = []
    _stub_lifecycle(monkeypatch, http_app, events)

    async def shutdown() -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(http_app, "shutdown_caption_runtime", shutdown)

    with pytest.raises(RuntimeError):
        asyncio.run(_run_lifespan(http_app, events))

    assert events[-2:] == ["runner.stop", "engine.dispose"]


def test_the_drive_loops_are_switched_off_in_the_test_process() -> None:
    from trymypost_ai.application.organizer.drive_engine import is_loop_enabled

    assert is_loop_enabled() is False  # conftest sets TRYMYPOST_DRIVE_SYNC=0: tests never poll Google


def test_the_drive_routes_are_registered_under_the_api_prefix() -> None:
    http_app = _http_app_module()
    # FastAPI keeps included routers lazy, so read the generated OpenAPI document instead.
    registered = {
        (method.upper(), path)
        for path, operations in http_app.app.openapi()["paths"].items()
        for method in operations
    }

    for expected in (
        ("GET", "/api/v1/integrations/drive"),
        ("DELETE", "/api/v1/integrations/drive"),
        ("POST", "/api/v1/integrations/drive/oauth/start"),
        ("GET", "/api/v1/integrations/drive/oauth/redirect-uri"),
        ("GET", "/api/v1/integrations/drive/oauth/{transaction_id}"),
        ("POST", "/api/v1/integrations/drive/oauth/{transaction_id}/cancel"),
        ("GET", "/api/v1/integrations/drive/folders"),
        ("GET", "/api/v1/organizer/sync/status"),
        ("POST", "/api/v1/organizer/sync"),
        ("POST", "/api/v1/organizer/posts/{post_id}/drive/retry"),
        ("POST", "/api/v1/organizer/posts/{post_id}/captions/generate"),
        ("POST", "/api/v1/organizer/posts/{post_id}/channels/{platform}/youtube/publish"),
        ("POST", "/api/v1/organizer/posts/{post_id}/channels/{platform}/youtube/retry"),
        ("POST", "/api/v1/organizer/posts/{post_id}/channels/{platform}/youtube/cancel"),
        ("GET", "/api/v1/integrations/youtube"),
        ("POST", "/api/v1/integrations/youtube/oauth/start"),
        ("GET", "/api/v1/organizer/posts/{post_id}/thumbnail"),
    ):
        assert expected in registered
