import asyncio
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

from trymypost_ai import __main__ as entrypoint


def _http_app_module():
    from trymypost_ai.transport.http import app as module

    return module


def test_main_uses_all_interfaces_and_port_8000_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []
    monkeypatch.delenv("HOST", raising=False)
    monkeypatch.delenv("PORT", raising=False)
    monkeypatch.setattr(entrypoint.uvicorn, "run", lambda *args, **kwargs: calls.append((args, kwargs)))

    entrypoint.main([])

    assert calls == [
        (
            ("trymypost_ai.transport.http.app:app",),
            {"host": "0.0.0.0", "port": 8000, "reload": False},
        )
    ]


def test_main_accepts_explicit_host_and_port(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []
    monkeypatch.setattr(entrypoint.uvicorn, "run", lambda *args, **kwargs: calls.append((args, kwargs)))

    entrypoint.main(["--host", "127.0.0.1", "--port", "18123"])

    assert calls[0][1]["host"] == "127.0.0.1"
    assert calls[0][1]["port"] == 18123


def test_reload_follows_the_source_but_never_the_virtual_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    from pathlib import Path

    from uvicorn.config import Config
    from uvicorn.supervisors.watchfilesreload import FileFilter

    calls = []
    monkeypatch.setattr(entrypoint.uvicorn, "run", lambda *args, **kwargs: calls.append((args, kwargs)))

    entrypoint.main(["--reload"])

    (app,), options = calls[0]
    assert options["reload"] is True
    assert options["reload_excludes"] == [str(Path(sys.prefix).resolve())]
    # The filter uvicorn builds from these options: what restarts the server and what does not.
    restarts = FileFilter(Config(app, reload=True, reload_excludes=options["reload_excludes"]))
    assert restarts(Path(entrypoint.__file__).resolve())  # a change to the code
    assert not restarts(Path(sys.prefix).resolve() / "Lib" / "site-packages" / "openai" / "types" / "video_model.py")


def test_http_app_imports_with_a_clean_data_directory(tmp_path) -> None:
    environment = os.environ.copy()
    for name in ("DATABASE_URL", "MEDIA_DIR", "VECTOR_STORE_PATH", "API_PREFIX"):
        environment.pop(name, None)
    data_directory = tmp_path / "data"
    environment["TRYMYPOST_DATA_DIR"] = str(data_directory)

    result = subprocess.run(
        [sys.executable, "-c", "import trymypost_ai.transport.http.app"],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert (data_directory / "media").is_dir()


def test_lifespan_stops_runner_and_disposes_engine(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    http_app = _http_app_module()
    events: list[str] = []

    class FakeRunner:
        def __init__(self, _session_factory, _handlers):
            events.append("runner.construct")

        async def start(self) -> None:
            events.append("runner.start")

        async def stop(self) -> None:
            events.append("runner.stop")

    async def initialize_database() -> None:
        events.append("database.init")

    class FakeEngine:
        async def dispose(self) -> None:
            events.append("engine.dispose")

    monkeypatch.setattr(http_app, "init_db", initialize_database)
    monkeypatch.setattr(http_app, "LocalTaskRunner", FakeRunner)
    monkeypatch.setattr(http_app, "engine", FakeEngine())

    async def exercise_lifespan() -> None:
        async with http_app.lifespan(SimpleNamespace(state=SimpleNamespace())):
            events.append("application.serve")

    asyncio.run(exercise_lifespan())

    assert events == [
        "database.init",
        "runner.construct",
        "runner.start",
        "application.serve",
        "runner.stop",
        "engine.dispose",
    ]
import importlib
import logging


def _reload_http_app():
    from trymypost_ai.infrastructure import config

    config.get_settings.cache_clear()
    module = importlib.import_module("trymypost_ai.transport.http.app")
    return importlib.reload(module)


def _stub_lifecycle(monkeypatch, http_app) -> None:
    class FakeRunner:
        def __init__(self, _session_factory, _handlers):
            pass

        async def start(self) -> None:
            pass

        async def stop(self) -> None:
            pass

    class FakeEngine:
        async def dispose(self) -> None:
            pass

    async def initialize_database() -> None:
        pass

    monkeypatch.setattr(http_app, "init_db", initialize_database)
    monkeypatch.setattr(http_app, "LocalTaskRunner", FakeRunner)
    monkeypatch.setattr(http_app, "engine", FakeEngine())


def test_health_does_not_require_provider_credentials(monkeypatch) -> None:
    from fastapi.testclient import TestClient
    from trymypost_ai.infrastructure import config

    for key_name in (
        "GOOGLE_API_KEY",
        "TAVILY_API_KEY",
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "GEMINI_API_KEY",
    ):
        monkeypatch.delenv(key_name, raising=False)

    http_app = _reload_http_app()
    _stub_lifecycle(monkeypatch, http_app)
    try:
        with TestClient(http_app.app) as client:
            response = client.get("/api/v1/health")

        assert response.status_code == 200
        assert response.json() == {"status": "ok", "version": "1.0.0"}
    finally:
        config.get_settings.cache_clear()


def test_startup_logs_do_not_include_provider_key_values(
    monkeypatch,
    caplog,
) -> None:
    from fastapi.testclient import TestClient
    from trymypost_ai.infrastructure import config

    marker = "TRYMYPOST_SYNTHETIC_PROVIDER_KEY_MARKER"
    monkeypatch.setenv("GOOGLE_API_KEY", marker)
    http_app = _reload_http_app()
    _stub_lifecycle(monkeypatch, http_app)

    try:
        with caplog.at_level(logging.DEBUG):
            with TestClient(http_app.app) as client:
                assert client.get("/api/v1/health").status_code == 200

        assert http_app.settings.google_api_key == marker
        assert marker not in caplog.text
    finally:
        config.get_settings.cache_clear()
