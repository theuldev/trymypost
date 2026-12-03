from __future__ import annotations

import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time
from typing import Any

import httpx
import pytest

from trymypost_ai import __main__ as sidecar_entrypoint


DEV_ORIGIN = "http://127.0.0.1:1420"
SESSION_HEADER = "X-TryMyPost-Session"
TEST_SESSION = "a" * 64


class SidecarProcess:
    def __init__(self, tmp_path: Path) -> None:
        self.log = (tmp_path / "sidecar.log").open("w+b")
        environment = os.environ.copy()
        for name in (
            "DATABASE_URL",
            "MEDIA_DIR",
            "VECTOR_STORE_PATH",
            "API_PREFIX",
            "GOOGLE_API_KEY",
            "TAVILY_API_KEY",
            "OPENAI_API_KEY",
            "ANTHROPIC_API_KEY",
            "GEMINI_API_KEY",
        ):
            environment.pop(name, None)
        environment["TRYMYPOST_DESKTOP"] = "1"
        environment["TRYMYPOST_DESKTOP_DEV"] = "1"
        environment["TRYMYPOST_DATA_DIR"] = str(tmp_path / "service-data")
        environment["TRYMYPOST_CACHE_DIR"] = str(tmp_path / "service-cache")
        environment["TRYMYPOST_LOG_DIR"] = str(tmp_path / "service-logs")
        self.process = subprocess.Popen(
            [sys.executable, "-m", "trymypost_ai", "--desktop-sidecar"],
            cwd=tmp_path,
            env=environment,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=self.log,
            text=True,
            bufsize=1,
        )
        self.lines: queue.Queue[str | None] = queue.Queue()
        self.port: int | None = None
        self.stdout_eof = False
        assert self.process.stdout is not None
        self.reader = threading.Thread(
            target=self._read_stdout,
            args=(self.process.stdout,),
            daemon=True,
        )
        self.reader.start()

    def _read_stdout(self, stream) -> None:
        for line in stream:
            self.lines.put(line)
        self.lines.put(None)

    def read_frame(self, timeout: float = 30.0) -> dict[str, Any]:
        if self.stdout_eof:
            raise RuntimeError(
                "sidecar exited without its bound frame: " + self.stderr()[-1000:]
            )
        try:
            line = self.lines.get(timeout=timeout)
        except queue.Empty as error:
            raise TimeoutError("sidecar did not emit its bound frame") from error
        if line is None:
            self.stdout_eof = True
            self.process.wait(timeout=2)
            raise RuntimeError(
                "sidecar exited without its bound frame: " + self.stderr()[-1000:]
            )
        frame = json.loads(line)
        assert isinstance(frame, dict)
        return frame

    def send_frame(self, frame: dict[str, str]) -> None:
        assert self.process.stdin is not None
        self.process.stdin.write(json.dumps(frame) + "\n")
        self.process.stdin.flush()

    def bootstrap(self, token: str = TEST_SESSION) -> int:
        if self.port is not None:
            return self.port
        frame = self.read_frame()
        assert frame.get("event") == "bound"
        port = frame.get("port")
        assert isinstance(port, int) and 1 <= port <= 65535
        self.send_frame({"event": "bootstrap", "session_token": token})
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            try:
                response = httpx.get(
                    f"http://127.0.0.1:{port}/api/v1/health",
                    headers={SESSION_HEADER: token},
                    timeout=0.5,
                )
                if response.status_code == 200:
                    self.port = port
                    return port
            except httpx.HTTPError:
                pass
            if self.process.poll() is not None:
                raise RuntimeError("sidecar exited before health became ready")
            time.sleep(0.1)
        raise TimeoutError("authenticated health did not become ready")

    def stderr(self) -> str:
        self.log.flush()
        self.log.seek(0)
        return self.log.read().decode("utf-8", errors="replace")

    def close(self) -> None:
        if self.process.poll() is None:
            if self.process.stdin is not None and not self.process.stdin.closed:
                self.process.stdin.close()
            try:
                self.process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=10)
        if self.process.stdout is not None:
            self.process.stdout.close()
        self.log.close()


@pytest.fixture(scope="module")
def desktop_sidecar(tmp_path_factory: pytest.TempPathFactory):
    sidecar = SidecarProcess(tmp_path_factory.mktemp("desktop-sidecar"))
    try:
        yield sidecar
    finally:
        sidecar.close()


def _ready(sidecar: SidecarProcess) -> int:
    try:
        return sidecar.bootstrap()
    except (RuntimeError, TimeoutError) as error:
        pytest.fail(f"desktop sidecar failed before readiness: {error}")


def _get(port: int, path: str, headers: dict[str, str] | None = None) -> httpx.Response:
    return httpx.get(
        f"http://127.0.0.1:{port}{path}",
        headers=headers,
        timeout=3,
    )


def _desktop_api_get(port: int, path: str) -> httpx.Response:
    return httpx.get(
        f"http://127.0.0.1:{port}/api/v1{path}",
        headers={SESSION_HEADER: TEST_SESSION, "Origin": DEV_ORIGIN},
        timeout=20,
    )


def test_desktop_bootstrap_binds_ephemeral_loopback_and_accepts_token(
    desktop_sidecar,
) -> None:
    sidecar = desktop_sidecar
    port = _ready(sidecar)

    assert _get(port, "/api/v1/health").status_code == 401
    assert _get(port, "/api/v1/health", {SESSION_HEADER: TEST_SESSION}).json() == {
        "status": "ok",
        "version": "1.0.0",
    }


def test_sidecar_fails_without_publishing_readiness_when_loopback_bind_is_unavailable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    class UnavailablePortSocket:
        closed = False

        def bind(self, address: tuple[str, int]) -> None:
            assert address == ("127.0.0.1", 0)
            raise OSError("address already in use: private-test-detail")

        def close(self) -> None:
            self.closed = True

    listener = UnavailablePortSocket()
    monkeypatch.setattr(sidecar_entrypoint.socket, "socket", lambda *_args: listener)
    monkeypatch.delenv("TRYMYPOST_SIDECAR_MODE", raising=False)
    monkeypatch.setenv("TRYMYPOST_DESKTOP", "1")
    monkeypatch.setenv("TRYMYPOST_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("TRYMYPOST_LOG_DIR", str(tmp_path / "logs"))

    with pytest.raises(SystemExit) as exit_result:
        sidecar_entrypoint.main(["--desktop-sidecar"])

    captured = capsys.readouterr()
    assert exit_result.value.code == 1
    assert captured.out == ""
    assert "Desktop sidecar startup failed." in captured.err
    assert "private-test-detail" not in captured.err
    assert listener.closed
    assert "TRYMYPOST_SIDECAR_MODE" not in os.environ


@pytest.mark.parametrize(
    "frame",
    [
        "not-json",
        json.dumps({"event": "bootstrap", "session_token": "too-short"}),
    ],
    ids=["malformed-json", "invalid-session-token"],
)
def test_desktop_bootstrap_rejects_malformed_frame_and_invalid_token(
    tmp_path: Path,
    frame: str,
) -> None:
    sidecar = SidecarProcess(tmp_path)
    try:
        bound = sidecar.read_frame()
        assert bound.get("event") == "bound"
        port = bound["port"]
        assert isinstance(port, int) and 1 <= port <= 65535
        assert sidecar.process.stdin is not None
        sidecar.process.stdin.write(frame + "\n")
        sidecar.process.stdin.flush()

        assert sidecar.process.wait(timeout=10) != 0
        assert "too-short" not in sidecar.stderr()
        with pytest.raises(httpx.ConnectError):
            _get(port, "/api/v1/health")
    finally:
        sidecar.close()


def test_desktop_http_rejects_missing_and_incorrect_session(desktop_sidecar) -> None:
    port = _ready(desktop_sidecar)

    assert _get(port, "/api/v1/health").status_code == 401
    assert _get(port, "/api/v1/health", {SESSION_HEADER: "b" * 64}).status_code == 401


def test_desktop_http_accepts_correct_session_for_health_api_and_media(
    desktop_sidecar,
) -> None:
    port = _ready(desktop_sidecar)
    headers = {SESSION_HEADER: TEST_SESSION}

    assert _get(port, "/api/v1/health", headers).status_code == 200
    assert _get(port, "/", headers).status_code == 200
    assert _get(port, "/media/missing.png", headers).status_code == 404


def test_first_rag_initialization_does_not_block_settings_or_history(desktop_sidecar) -> None:
    port = _ready(desktop_sidecar)
    with ThreadPoolExecutor(max_workers=3) as executor:
        settings = executor.submit(_desktop_api_get, port, "/settings")
        history = executor.submit(_desktop_api_get, port, "/history")
        rag_status = executor.submit(_desktop_api_get, port, "/rag/status")

        settings_response = settings.result(timeout=25)
        history_response = history.result(timeout=25)
        rag_response = rag_status.result(timeout=25)

    assert settings_response.status_code == 200
    assert history_response.status_code == 200
    assert history_response.json()["items"] == []
    assert rag_response.status_code == 200
    assert isinstance(rag_response.json()["available"], bool)


def test_settings_survive_sidecar_restart_in_the_same_disposable_profile(tmp_path: Path) -> None:
    value = "Synthetic desktop persistence validation guideline."
    first = SidecarProcess(tmp_path)
    try:
        port = _ready(first)
        response = httpx.put(
            f"http://127.0.0.1:{port}/api/v1/settings",
            headers={SESSION_HEADER: TEST_SESSION, "Origin": DEV_ORIGIN},
            json={"guidelines": value},
            timeout=10,
        )
        assert response.status_code == 200
        assert response.json()["guidelines"] == value
    finally:
        first.close()

    second = SidecarProcess(tmp_path)
    try:
        port = _ready(second)
        response = _desktop_api_get(port, "/settings")
        assert response.status_code == 200
        assert response.json()["guidelines"] == value
        history = _desktop_api_get(port, "/history")
        assert history.status_code == 200
        assert history.json()["items"] == []
    finally:
        second.close()


def test_desktop_http_protects_root_and_disables_openapi(desktop_sidecar) -> None:
    port = _ready(desktop_sidecar)

    assert _get(port, "/").status_code == 401
    assert _get(port, "/openapi.json", {SESSION_HEADER: TEST_SESSION}).status_code == 404
    assert _get(port, "/docs", {SESSION_HEADER: TEST_SESSION}).status_code == 404


def test_desktop_http_does_not_mount_chroma_server_api(desktop_sidecar) -> None:
    port = _ready(desktop_sidecar)
    base_url = f"http://127.0.0.1:{port}"
    collection_path = "/api/v2/tenants/default_tenant/databases/default_database/collections"

    unauthenticated = httpx.post(
        f"{base_url}{collection_path}",
        json={"name": "should-not-be-created"},
        timeout=3,
    )
    authenticated = httpx.post(
        f"{base_url}{collection_path}",
        headers={SESSION_HEADER: TEST_SESSION},
        json={"name": "should-not-be-created"},
        timeout=3,
    )

    assert unauthenticated.status_code == 401
    assert authenticated.status_code == 404


def test_desktop_http_rejects_untrusted_host_and_origin(desktop_sidecar) -> None:
    port = _ready(desktop_sidecar)
    headers = {SESSION_HEADER: TEST_SESSION, "Host": "attacker.example"}
    assert _get(port, "/api/v1/health", headers).status_code == 400

    headers = {
        SESSION_HEADER: TEST_SESSION,
        "Origin": "https://attacker.example",
    }
    assert _get(port, "/api/v1/health", headers).status_code == 403

    allowed = {
        SESSION_HEADER: TEST_SESSION,
        "Origin": DEV_ORIGIN,
    }
    response = _get(port, "/api/v1/health", allowed)
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == DEV_ORIGIN
    assert "access-control-allow-credentials" not in response.headers


def test_desktop_shutdown_frame_and_stdin_eof_stop_uvicorn(
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    shutdown_sidecar = SidecarProcess(tmp_path_factory.mktemp("desktop-shutdown"))
    shutdown_port = _ready(shutdown_sidecar)
    shutdown_sidecar.send_frame({"event": "shutdown"})
    assert shutdown_sidecar.process.wait(timeout=15) == 0
    with pytest.raises(httpx.ConnectError):
        _get(shutdown_port, "/api/v1/health")
    shutdown_sidecar.close()

    eof_sidecar = SidecarProcess(tmp_path_factory.mktemp("desktop-eof"))
    eof_port = _ready(eof_sidecar)
    assert eof_sidecar.process.stdin is not None
    eof_sidecar.process.stdin.close()
    assert eof_sidecar.process.wait(timeout=15) == 0
    with pytest.raises(httpx.ConnectError):
        _get(eof_port, "/api/v1/health")
    eof_sidecar.close()
