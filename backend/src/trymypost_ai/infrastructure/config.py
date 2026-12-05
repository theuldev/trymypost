import os
from functools import lru_cache
from pathlib import Path
from typing import Mapping, Optional

from dotenv import load_dotenv
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings

SERVICE_ROOT = Path(__file__).resolve().parents[3]


def resolve_data_directory(environ: Optional[Mapping[str, str]] = None) -> Path:
    """Root for media, vectors and uploaded resumes. Mount a volume here in production."""
    values = environ if environ is not None else os.environ
    configured = values.get("TRYMYPOST_DATA_DIR")
    if not configured:
        return SERVICE_ROOT / ".data"
    path = Path(configured).expanduser()
    # A relative path is anchored to the backend folder, never to whatever the
    # current directory happens to be when the server is launched.
    return path if path.is_absolute() else SERVICE_ROOT / path


# `.env` is a development convenience; production passes real environment variables.
load_dotenv(SERVICE_ROOT / ".env")
load_dotenv(SERVICE_ROOT.parent / ".env")

APP_DATA_DIR = resolve_data_directory()
APP_CACHE_DIR = APP_DATA_DIR / "cache"


class Settings(BaseSettings):
    app_name: str = "TryMyPost API"
    debug: bool = False
    api_prefix: str = "/api/v1"

    # SQLite is the supported database: one file, no server, no cost.
    database_url: str = Field(
        default=f"sqlite+aiosqlite:///{(APP_DATA_DIR / 'trymypost.sqlite3').as_posix()}",
        env="DATABASE_URL",
    )
    media_dir: str = Field(default=str(APP_DATA_DIR / "media"), env="MEDIA_DIR")
    vector_store_path: str = Field(
        default=str(APP_DATA_DIR / "vector_store"), env="VECTOR_STORE_PATH"
    )
    google_embedding_model: str = Field(
        default="models/gemini-embedding-001", env="GOOGLE_EMBEDDING_MODEL"
    )
    google_api_key: str = Field(default="", env="GOOGLE_API_KEY")
    tavily_api_key: str = Field(default="", env="TAVILY_API_KEY")

    gemini_model: str = "gemini-2.5-flash"
    gemini_temperature: float = 0.9

    # Authentication. JWT_SECRET must be set in any shared deployment; when empty,
    # a random development secret is generated under TRYMYPOST_DATA_DIR.
    jwt_secret: str = Field(default="", env="JWT_SECRET")
    # Fernet key(s) for stored provider credentials, newest first, comma separated
    # (generate one with: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())").
    secrets_encryption_key: str = Field(default="", env="SECRETS_ENCRYPTION_KEY")
    secrets_dir: str = Field(default="", env="SECRETS_DIR")
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 60 * 24 * 7
    registration_open: bool = Field(default=True, env="REGISTRATION_OPEN")
    # Unfinished generation tasks one account may have at once (0 = unlimited).
    max_active_tasks_per_user: int = Field(default=3, env="MAX_ACTIVE_TASKS_PER_USER")

    # Public address of this API as the *browser* reaches it; used to build the
    # Gmail OAuth redirect URI that must be registered in the Google OAuth client.
    public_base_url: str = Field(default="http://localhost:8000", env="PUBLIC_BASE_URL")

    @field_validator("database_url")
    @classmethod
    def _sqlite_only(cls, value: str) -> str:
        if not value.startswith("sqlite+aiosqlite:"):
            raise ValueError("DATABASE_URL must use sqlite+aiosqlite:// (SQLite is the only supported database)")
        return value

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
