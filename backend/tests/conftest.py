import os
import tempfile

import pytest

# Must be set before the settings are first read.
os.environ.setdefault("JWT_SECRET", "test-only-secret-not-for-production-use")
# Keep test runs out of the developer's real data directory and secrets.
os.environ.setdefault("TRYMYPOST_DATA_DIR", tempfile.mkdtemp(prefix="trymypost-tests-"))
# The Drive polling loops never run in tests (they would call Google).
os.environ.setdefault("TRYMYPOST_DRIVE_SYNC", "0")


@pytest.fixture
def owner_context():
    """Run the test as one signed-in account (what a request or an account's Drive loop does).

    Sync on purpose: tasks created afterwards inherit the active user, so async fixtures and the test
    itself all see it.
    """
    from trymypost_ai.infrastructure.db.tenancy import reset_current_user_id, set_current_user_id

    token = set_current_user_id("drive-owner")
    try:
        yield "drive-owner"
    finally:
        reset_current_user_id(token)


@pytest.fixture
def sample_curriculum() -> str:
    """Currículo sintético (pessoas/empresas fictícias) para exercitar a
    estruturação por seções. Não descreve experiências reais."""
    return """# Candidato Exemplo

RESUMO
Profissional de desenvolvimento de software backend com foco em C#, ASP.NET Core e arquitetura de microsserviços.

## EXPERIÊNCIA PROFISSIONAL

Desenvolvedor .NET Sênior | Empresa Alfa (2021 - Presente)
- Desenvolvimento de APIs REST com ASP.NET Core e C#
- Mensageria com RabbitMQ e cache com Redis
- Deploy com Docker em ambiente de microsserviços

Desenvolvedor .NET Pleno | Empresa Beta (2018 - 2021)
- Manutenção de sistemas legados em .NET Framework
- Integrações com WCF e SQL Server

## FORMAÇÃO ACADÊMICA

Bacharelado em Ciência da Computação — Universidade Exemplo (2014 - 2018)

## CURSOS

Curso de ASP.NET Core e microsserviços — Plataforma Exemplo (2023)
Docker na prática — Escola Exemplo (2022)

## CERTIFICAÇÕES

- AZ-204 Azure Developer Associate — Microsoft (2023)

## PROJETOS

Sistema de pedidos | Projeto pessoal (2022)
- Microsserviços em ASP.NET Core com RabbitMQ, PostgreSQL e Docker

## HABILIDADES

C#, .NET, ASP.NET Core, RabbitMQ, Docker, PostgreSQL, Redis, Git, xUnit
"""


@pytest.fixture
def test_db_path(tmp_path):
    """Temporary SQLite file shared by one workflow test."""
    return tmp_path / "test_api.db"


@pytest.fixture
def api_app(test_db_path):
    """The FastAPI app wired to a per-test SQLite database and no lifespan."""
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from trymypost_ai.infrastructure.db import models  # noqa: F401
    from trymypost_ai.infrastructure.db.session import Base, get_db
    from trymypost_ai.transport.http import auth_routes
    from trymypost_ai.transport.http.app import app

    db_url = f"sqlite+aiosqlite:///{test_db_path.as_posix()}"

    async def override_get_db():
        engine = create_async_engine(db_url)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        session_factory = async_sessionmaker(engine, expire_on_commit=False)
        async with session_factory() as session:
            yield session
        await engine.dispose()

    auth_routes._login_limiter._hits.clear()
    auth_routes._register_limiter._hits.clear()
    app.dependency_overrides[get_db] = override_get_db
    try:
        yield app
    finally:
        app.dependency_overrides.clear()


@pytest.fixture
def make_user_client(api_app):
    """Factory: register a new account and return a TestClient authenticated as it."""
    from fastapi.testclient import TestClient

    counter = {"n": 0}

    def factory(email: str | None = None) -> TestClient:
        counter["n"] += 1
        address = email or f"user{counter['n']}@example.com"
        client = TestClient(api_app)
        response = client.post(
            "/api/v1/auth/register",
            json={"email": address, "password": "correct-horse-battery"},
        )
        assert response.status_code == 201, response.text
        client.headers["Authorization"] = f"Bearer {response.json()['access_token']}"
        client.user_id = response.json()["user"]["id"]
        return client

    return factory


@pytest.fixture
def api_client(make_user_client):
    """TestClient authenticated as a fresh user, with a per-test SQLite database."""
    return make_user_client("owner@example.com")
