import os
import sys
from functools import lru_cache
from pathlib import Path
from typing import Mapping, Optional

from dotenv import load_dotenv
from pydantic import Field
from pydantic_settings import BaseSettings

SERVICE_ROOT = Path(__file__).resolve().parents[3]


def resolve_data_directory(
    environ: Optional[Mapping[str, str]] = None,
    platform_name: Optional[str] = None,
) -> Path:
    values = environ if environ is not None else os.environ
    platform_name = platform_name or sys.platform
    configured = values.get("TRYMYPOST_DATA_DIR")
    if configured:
        return Path(configured)

    if platform_name == "win32":
        base = values.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    else:
        base = values.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "TryMyPost"


def resolve_auxiliary_directory(
    environment_name: str,
    leaf_name: str,
    environ: Optional[Mapping[str, str]] = None,
    platform_name: Optional[str] = None,
) -> Path:
    values = environ if environ is not None else os.environ
    configured = values.get(environment_name)
    if configured:
        return Path(configured)
    platform_name = platform_name or sys.platform
    if platform_name == "win32":
        base = values.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    else:
        if environment_name == "TRYMYPOST_LOG_DIR":
            base = values.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
        else:
            base = values.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "TryMyPost" / leaf_name


# `.env` remains a development convenience. The desktop sidecar receives its
# provider keys through the app settings UI instead of reading repo files.
_is_desktop = os.environ.get("TRYMYPOST_DESKTOP") == "1"
if not _is_desktop:
    load_dotenv(SERVICE_ROOT / ".env")
else:
    # A packaged app always uses its local stores and credentials persisted in
    # Settings, even if the launching shell has development variables set.
    for _name in (
        "DATABASE_URL", "MEDIA_DIR", "VECTOR_STORE_PATH", "API_PREFIX",
        "GOOGLE_API_KEY", "TAVILY_API_KEY", "JWT_SECRET",
    ):
        os.environ.pop(_name, None)

APP_DATA_DIR = resolve_data_directory()
APP_CACHE_DIR = resolve_auxiliary_directory("TRYMYPOST_CACHE_DIR", "cache")
APP_LOG_DIR = resolve_auxiliary_directory("TRYMYPOST_LOG_DIR", "logs")
APP_BACKUP_DIR = APP_DATA_DIR / "backups"


class Settings(BaseSettings):
    app_name: str = "TryMyPost API"
    debug: bool = False
    api_prefix: str = "/api/v1"

    database_url: str = Field(
        default=f"sqlite+aiosqlite:///{(APP_DATA_DIR / 'trymypost.sqlite3').as_posix()}",
        env="DATABASE_URL",
    )
    media_dir: str = Field(default=str(APP_DATA_DIR / "media"), env="MEDIA_DIR")
    vector_store_path: str = Field(
        default=str(APP_DATA_DIR / "vector_store"), env="VECTOR_STORE_PATH"
    )
    cache_dir: str = Field(default=str(APP_CACHE_DIR), env="TRYMYPOST_CACHE_DIR")
    log_dir: str = Field(default=str(APP_LOG_DIR), env="TRYMYPOST_LOG_DIR")
    backup_dir: str = str(APP_BACKUP_DIR)
    google_embedding_model: str = Field(
        default="models/gemini-embedding-001", env="GOOGLE_EMBEDDING_MODEL"
    )
    google_api_key: str = Field(default="", env="GOOGLE_API_KEY")
    tavily_api_key: str = Field(default="", env="TAVILY_API_KEY")

    gemini_model: str = "gemini-2.5-flash"
    gemini_temperature: float = 0.9

    cors_origins: list[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:5150",
        "http://127.0.0.1:5150",
    ]

    class Config:
        env_file = None
        case_sensitive = False
        extra = "ignore"


@lru_cache
def get_settings() -> Settings:
    return Settings()
