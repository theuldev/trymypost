from pathlib import Path
import os
import subprocess
import sys

import pytest

from trymypost_ai.infrastructure.config import (
    resolve_auxiliary_directory,
    resolve_data_directory,
)


def test_resolve_data_directory_uses_override(tmp_path: Path) -> None:
    configured = tmp_path / "Dados da Ágata" / "TryMyPost Local"
    resolved = resolve_data_directory(
        {
            "TRYMYPOST_DATA_DIR": str(configured),
            "LOCALAPPDATA": str(tmp_path / "fallback"),
        },
        platform_name="win32",
    )
    assert resolved == configured


def test_resolve_data_directory_uses_windows_localappdata(tmp_path: Path) -> None:
    local_app_data = tmp_path / "AppData" / "Local"
    resolved = resolve_data_directory(
        {"LOCALAPPDATA": str(local_app_data)},
        platform_name="win32",
    )
    assert resolved == local_app_data / "TryMyPost"


def test_resolve_data_directory_uses_xdg_home(tmp_path: Path) -> None:
    xdg_data_home = tmp_path / ".local" / "share"
    resolved = resolve_data_directory(
        {"XDG_DATA_HOME": str(xdg_data_home)},
        platform_name="linux",
    )
    assert resolved == xdg_data_home / "TryMyPost"


def test_resolve_auxiliary_directories_honor_tauri_paths(tmp_path: Path) -> None:
    cache = tmp_path / "application-cache"
    logs = tmp_path / "application-logs"
    environment = {
        "TRYMYPOST_CACHE_DIR": str(cache),
        "TRYMYPOST_LOG_DIR": str(logs),
    }

    assert resolve_auxiliary_directory("TRYMYPOST_CACHE_DIR", "cache", environment) == cache
    assert resolve_auxiliary_directory("TRYMYPOST_LOG_DIR", "logs", environment) == logs


def test_resolve_auxiliary_directories_uses_os_cache_conventions(tmp_path: Path) -> None:
    local_app_data = tmp_path / "AppData" / "Local"
    cache = resolve_auxiliary_directory(
        "TRYMYPOST_CACHE_DIR",
        "cache",
        {"LOCALAPPDATA": str(local_app_data)},
        platform_name="win32",
    )
    xdg_cache = tmp_path / ".cache"
    linux_cache = resolve_auxiliary_directory(
        "TRYMYPOST_CACHE_DIR",
        "cache",
        {"XDG_CACHE_HOME": str(xdg_cache)},
        platform_name="linux",
    )
    assert cache == local_app_data / "TryMyPost" / "cache"
    assert linux_cache == xdg_cache / "TryMyPost" / "cache"


def test_desktop_configuration_does_not_create_unused_jwt_secret_file(tmp_path: Path) -> None:
    service_root = Path(__file__).resolve().parents[1]
    data_dir = tmp_path / "desktop-data"
    environment = os.environ.copy()
    environment["TRYMYPOST_DESKTOP"] = "1"
    environment["TRYMYPOST_DATA_DIR"] = str(data_dir)
    environment["PYTHONPATH"] = str(service_root / "src")
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from trymypost_ai.infrastructure.config import get_settings; "
            "assert not hasattr(get_settings(), 'jwt_secret')",
        ],
        cwd=service_root,
        env=environment,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert not (data_dir / "jwt.secret").exists()
