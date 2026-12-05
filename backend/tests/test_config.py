from pathlib import Path

from trymypost_ai.infrastructure.config import Settings, resolve_data_directory


def test_resolve_data_directory_uses_override(tmp_path: Path) -> None:
    configured = tmp_path / "custom"

    assert resolve_data_directory({"TRYMYPOST_DATA_DIR": str(configured)}) == configured


def test_a_relative_data_directory_is_anchored_to_the_backend_folder_not_the_cwd(monkeypatch, tmp_path) -> None:
    from trymypost_ai.infrastructure.config import SERVICE_ROOT

    monkeypatch.chdir(tmp_path)

    resolved = resolve_data_directory({"TRYMYPOST_DATA_DIR": "./backend/.data"})

    assert resolved == SERVICE_ROOT / "backend" / ".data"
    assert tmp_path not in resolved.parents


def test_resolve_data_directory_defaults_inside_the_service_root() -> None:
    resolved = resolve_data_directory({})

    assert resolved.name == ".data"
    assert (resolved.parent / "pyproject.toml").is_file()


def test_database_url_and_cors_origins_come_from_the_environment(monkeypatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "sqlite+aiosqlite:////data/app.sqlite3")
    monkeypatch.setenv("CORS_ORIGINS", '["https://app.example.com"]')

    settings = Settings()

    assert settings.database_url == "sqlite+aiosqlite:////data/app.sqlite3"
    assert settings.cors_origins == ["https://app.example.com"]


def test_only_sqlite_database_urls_are_accepted(monkeypatch) -> None:
    import pytest
    from pydantic import ValidationError

    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@db:5432/app")

    with pytest.raises(ValidationError, match="SQLite is the only supported database"):
        Settings()
