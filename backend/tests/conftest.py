import pytest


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
def api_client(test_db_path):
    """TestClient with a per-test SQLite database and no app lifespan."""
    from fastapi.testclient import TestClient
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from trymypost_ai.infrastructure.db import models  # noqa: F401
    from trymypost_ai.infrastructure.db.session import Base, get_db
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

    app.dependency_overrides[get_db] = override_get_db
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()
