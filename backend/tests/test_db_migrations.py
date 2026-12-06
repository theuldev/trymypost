from __future__ import annotations

import os
from pathlib import Path
import sqlite3
import subprocess
import sys


SERVICE_ROOT = Path(__file__).resolve().parents[1]
HEAD_REVISION = "0010_drive_posted_subfolders"


def test_alembic_resources_resolve_from_source_and_frozen_bundle_roots() -> None:
    from trymypost_ai.infrastructure.db.session import _resolve_alembic_service_root

    source_file = Path("C:/project/services/ai-engine/src/trymypost_ai/infrastructure/db/session.py")
    frozen_file = Path("C:/bundle/_internal/trymypost_ai/infrastructure/db/session.py")

    assert _resolve_alembic_service_root(source_file, frozen=False) == Path(
        "C:/project/services/ai-engine"
    )
    assert _resolve_alembic_service_root(frozen_file, frozen=True) == Path(
        "C:/bundle/_internal"
    )


def _run_service_code(data_dir: Path, code: str) -> None:
    environment = os.environ.copy()
    environment["TRYMYPOST_DATA_DIR"] = str(data_dir)
    environment["PYTHONPATH"] = str(SERVICE_ROOT / "src")
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=SERVICE_ROOT,
        env=environment,
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )
    assert result.returncode == 0, result.stderr or result.stdout


def _initialize_database(data_dir: Path) -> None:
    _run_service_code(
        data_dir,
        "import asyncio; "
        "from trymypost_ai.infrastructure.db.session import init_db; "
        "asyncio.run(init_db())",
    )


def _revision(database: Path) -> str | None:
    with sqlite3.connect(database) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        if "alembic_version" not in tables:
            return None
        row = connection.execute(
            "SELECT version_num FROM alembic_version"
        ).fetchone()
        return row[0] if row else None


def test_empty_database_records_baseline_and_second_startup_is_noop(tmp_path: Path) -> None:
    data_dir = tmp_path / "empty-app-data"
    database = data_dir / "trymypost.sqlite3"

    _initialize_database(data_dir)
    first_revision = _revision(database)
    _initialize_database(data_dir)

    assert first_revision == HEAD_REVISION
    assert _revision(database) == HEAD_REVISION
    with sqlite3.connect(database) as connection:
        columns = {row[1] for row in connection.execute('PRAGMA table_info(candidate_profiles)')}
    assert {'experiences', 'projects', 'skills'}.issubset(columns)


def test_current_p04_schema_keeps_existing_settings_during_baseline(tmp_path: Path) -> None:
    data_dir = tmp_path / "current-app-data"
    data_dir.mkdir(parents=True)
    database = data_dir / "trymypost.sqlite3"
    _run_service_code(
        data_dir,
        "import asyncio\n"
        "from trymypost_ai.infrastructure.db.session import Base, engine\n"
        "from trymypost_ai.infrastructure.db import models\n"
        "async def create_schema():\n"
        "    async with engine.begin() as connection:\n"
        "        await connection.run_sync(Base.metadata.create_all)\n"
        "    await engine.dispose()\n"
        "asyncio.run(create_schema())",
    )

    with sqlite3.connect(database) as connection:
        connection.execute(
            "INSERT INTO app_settings "
            "(id, provider, model_name, api_key, temperature, language, "
            "image_provider, image_model, guidelines, rag_chunk_size, "
            "rag_chunk_overlap, rag_top_k, rag_min_score, rag_rerank, embedding_model) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "settings-current",
                "GOOGLE",
                "gemini-current",
                "legacy-key-marker",
                0.7,
                "pt-BR",
                "NONE",
                "",
                "",
                1200,
                200,
                4,
                0.5,
                0,
                "",
            ),
        )

    _initialize_database(data_dir)

    with sqlite3.connect(database) as connection:
        row = connection.execute(
            "SELECT provider, model_name, api_key FROM app_settings WHERE id=?",
            ("settings-current",),
        ).fetchone()
    assert _revision(database) == HEAD_REVISION
    assert row == ("GOOGLE", "gemini-current", "legacy-key-marker")


def test_partially_migrated_schema_preserves_rows_and_adds_missing_columns(
    tmp_path: Path,
) -> None:
    data_dir = tmp_path / "partial-app-data"
    data_dir.mkdir(parents=True)
    database = data_dir / "trymypost.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.executescript(
            """
            CREATE TABLE app_settings (
                id INTEGER PRIMARY KEY,
                provider VARCHAR(50) NOT NULL,
                model_name VARCHAR(100) NOT NULL,
                api_key VARCHAR(255),
                tavily_api_key VARCHAR(255),
                temperature FLOAT NOT NULL,
                language VARCHAR(10) NOT NULL,
                updated_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL
            );
            INSERT INTO app_settings
                (id, provider, model_name, api_key, tavily_api_key, temperature, language)
            VALUES (7, 'OPENAI', 'gpt-legacy', 'legacy-key-marker', 'search-key-marker', 0.5, 'en');
            CREATE TABLE generation_tasks (
                id VARCHAR(36) PRIMARY KEY,
                status VARCHAR(20),
                current_step VARCHAR(100),
                progress INTEGER,
                result JSON,
                error TEXT,
                created_at DATETIME,
                updated_at DATETIME
            );
            INSERT INTO generation_tasks (id, status, current_step, progress)
            VALUES ('task-legacy', 'pending', 'queued', 0);
            """
        )

    _initialize_database(data_dir)

    with sqlite3.connect(database) as connection:
        settings_row = connection.execute(
            "SELECT id, provider, api_key, tavily_api_key FROM app_settings"
        ).fetchone()
        task_row = connection.execute(
            "SELECT id, status, current_step, task_type, input_data "
            "FROM generation_tasks WHERE id='task-legacy'"
        ).fetchone()
    assert _revision(database) == HEAD_REVISION
    assert settings_row == ("7", "OPENAI", "legacy-key-marker", "search-key-marker")
    assert task_row == ("task-legacy", "pending", "queued", "legacy", None)


def test_running_the_migrations_does_not_silence_the_loggers_that_already_exist(tmp_path: Path) -> None:
    # alembic's env.py loads logging from alembic.ini, which names only alembic and sqlalchemy. With the stdlib
    # default that disables every other existing logger: uvicorn then never printed "Application startup
    # complete" (or a single request line) and the API looked like it had not started.
    _run_service_code(
        tmp_path / "data",
        "import asyncio, logging; "
        "uvicorn_errors = logging.getLogger('uvicorn.error'); "
        "uvicorn_access = logging.getLogger('uvicorn.access'); "
        "application = logging.getLogger('trymypost_ai.transport.http.app'); "
        "from trymypost_ai.infrastructure.db.session import init_db; "
        "asyncio.run(init_db()); "
        "assert not uvicorn_errors.disabled, 'uvicorn.error was silenced'; "
        "assert not uvicorn_access.disabled, 'uvicorn.access was silenced'; "
        "assert not application.disabled, 'the application loggers were silenced'",
    )
