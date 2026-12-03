from __future__ import annotations

import argparse
import asyncio
import importlib
import json
import logging
from logging.handlers import RotatingFileHandler
import os
import re
import socket
import subprocess
import sys
import threading
from collections.abc import Sequence
from pathlib import Path

import uvicorn


SELF_CHECK_IMPORTS = (
    "aiosqlite",
    "langchain_google_genai",
    "google.genai",
    "langchain_openai",
    "langchain_anthropic",
    "tavily",
    "chromadb",
    "onnxruntime",
)


class _DesktopLogPrivacyFilter(logging.Filter):
    """Keep routing/severity metadata while dropping potentially private text."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = f"{record.name}.{record.funcName or '<module>'}"
        record.args = ()
        record.exc_info = None
        record.exc_text = None
        record.stack_info = None
        return True


def _configure_desktop_runtime_directories() -> None:
    if sys.platform == "win32":
        local_app_data = Path(
            os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")
        )
        cache_fallback = local_app_data / "TryMyPost" / "cache"
        log_fallback = local_app_data / "TryMyPost" / "logs"
    else:
        cache_fallback = Path(
            os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")
        ) / "TryMyPost" / "cache"
        log_fallback = Path(
            os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state")
        ) / "TryMyPost" / "logs"
    cache_directory = Path(
        os.environ.get("TRYMYPOST_CACHE_DIR", cache_fallback)
    ).expanduser()
    log_directory = Path(
        os.environ.get("TRYMYPOST_LOG_DIR", log_fallback)
    ).expanduser()
    cache_directory.mkdir(parents=True, exist_ok=True)
    log_directory.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("XDG_CACHE_HOME", str(cache_directory))
    os.environ.setdefault("HF_HOME", str(cache_directory / "huggingface"))
    handler = RotatingFileHandler(
        log_directory / "ai-engine.log",
        maxBytes=2 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    handler.addFilter(_DesktopLogPrivacyFilter())
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[handler],
        force=True,
    )


def _self_check(data_dir: Path) -> None:
    from trymypost_ai.application import prompts
    from trymypost_ai.infrastructure.rag.chroma import create_persistent_client

    data_root = data_dir.expanduser().resolve()
    data_root.mkdir(parents=True, exist_ok=True)
    if getattr(sys, "frozen", False):
        from trymypost_ai.infrastructure.video import executable
        from trymypost_ai.application.business.thumbnail import font_path
        from PIL import ImageFont
        for tool in ("ffmpeg", "ffprobe"):
            subprocess.run([executable(tool), "-version"], check=True, capture_output=True, timeout=15,
                           **({"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}))
        ImageFont.truetype(font_path(), 48)

    for module_name in SELF_CHECK_IMPORTS:
        importlib.import_module(module_name)

    if sys.platform == "win32":
        try:
            importlib.import_module("keyring.backends.Windows")
            from trymypost_ai.infrastructure.credentials import WindowsCredentialStore

            WindowsCredentialStore()
        except Exception:
            raise RuntimeError("Required Windows Credential Manager backend is unavailable.") from None

    prompts.load_prompts()
    if set(prompts.PROMPT_TEMPLATES) != set(prompts.PROMPT_FILES):
        raise RuntimeError("Not all packaged prompt resources were loaded.")

    client = create_persistent_client(data_root / "chroma")
    collection_name = "trymypost_ai_self_check"
    client.get_or_create_collection(
        name=collection_name,
        metadata={"hnsw:space": "cosine"},
    )
    client.delete_collection(name=collection_name)
    print("TryMyPost AI engine self-check passed.")


def _read_desktop_session_token(stream) -> str:
    line = stream.readline()
    if not line:
        raise RuntimeError("desktop bootstrap frame is missing")
    try:
        frame = json.loads(line)
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise RuntimeError("desktop bootstrap frame is invalid") from error
    if not isinstance(frame, dict) or set(frame) != {"event", "session_token"}:
        raise RuntimeError("desktop bootstrap frame is invalid")
    token = frame.get("session_token")
    if (
        frame.get("event") != "bootstrap"
        or not isinstance(token, str)
        or re.fullmatch(r"[0-9a-f]{64}", token) is None
    ):
        raise RuntimeError("desktop bootstrap frame is invalid")
    return token


def _watch_desktop_control(stream, server: uvicorn.Server) -> None:
    while True:
        line = stream.readline()
        if not line:
            server.should_exit = True
            return
        try:
            frame = json.loads(line)
        except (json.JSONDecodeError, UnicodeDecodeError):
            server.should_exit = True
            return
        if frame == {"event": "shutdown"}:
            server.should_exit = True
            return
        server.should_exit = True
        return


async def _serve_desktop_socket(listener: socket.socket, token: str) -> None:
    from trymypost_ai.transport.http.app import app

    app.state.desktop_session_token = token
    config = uvicorn.Config(
        app,
        host="127.0.0.1",
        port=int(listener.getsockname()[1]),
        log_config=None,
        access_log=False,
    )
    server = uvicorn.Server(config)
    control_reader = threading.Thread(
        target=_watch_desktop_control,
        args=(sys.stdin, server),
        name="desktop-sidecar-control",
        daemon=True,
    )
    control_reader.start()
    await server.serve(sockets=[listener])


def _run_desktop_sidecar() -> None:
    if os.environ.get("TRYMYPOST_DESKTOP") != "1":
        raise RuntimeError("desktop runtime mode is required")
    previous_sidecar_mode = os.environ.get("TRYMYPOST_SIDECAR_MODE")
    os.environ["TRYMYPOST_SIDECAR_MODE"] = "1"
    try:
        _configure_desktop_runtime_directories()

        if sys.platform == "win32":
            asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            listener.bind(("127.0.0.1", 0))
            listener.listen(socket.SOMAXCONN)
            listener.setblocking(False)
            port = int(listener.getsockname()[1])
            sys.stdout.write(json.dumps({"event": "bound", "port": port}) + "\n")
            sys.stdout.flush()

            token = _read_desktop_session_token(sys.stdin)
            if sys.platform == "win32":
                # Chroma imports NumPy's native modules. Loading them from
                # asyncio.to_thread on first RAG use can hold the GIL while
                # the event loop starts aiosqlite worker threads, stalling
                # unrelated HTTP requests. Preload before starting the loop.
                importlib.import_module("chromadb")
            asyncio.run(_serve_desktop_socket(listener, token))
        finally:
            listener.close()
    finally:
        if previous_sidecar_mode is None:
            os.environ.pop("TRYMYPOST_SIDECAR_MODE", None)
        else:
            os.environ["TRYMYPOST_SIDECAR_MODE"] = previous_sidecar_mode


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Run the local TryMyPost AI service.")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument(
        "--desktop-sidecar",
        action="store_true",
        help="start the authenticated desktop service using the stdin bootstrap protocol",
    )
    parser.add_argument(
        "--self-check",
        action="store_true",
        help="check packaged dependencies and prompt resources, then exit",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        help="disposable directory required by --self-check",
    )
    args = parser.parse_args(argv)

    if args.desktop_sidecar:
        if args.self_check or args.data_dir is not None:
            parser.error("--desktop-sidecar cannot be combined with --self-check or --data-dir")
        try:
            _run_desktop_sidecar()
        except Exception:
            sys.stderr.write("Desktop sidecar startup failed.\n")
            raise SystemExit(1)
        return

    if args.self_check:
        if args.data_dir is None:
            parser.error("--data-dir is required with --self-check")
        _self_check(args.data_dir)
        return
    if args.data_dir is not None:
        parser.error("--data-dir is only valid with --self-check")
    if os.environ.get("TRYMYPOST_DESKTOP") == "1":
        parser.error("--desktop-sidecar is required in desktop runtime mode")

    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

    uvicorn.run(
        "trymypost_ai.transport.http.app:app",
        host="127.0.0.1",
        port=args.port,
    )


if __name__ == "__main__":
    main()
