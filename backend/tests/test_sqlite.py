import asyncio

from sqlalchemy import event
from sqlalchemy.ext.asyncio import create_async_engine

from trymypost_ai.infrastructure.db.session import configure_sqlite


def test_sqlite_connections_use_wal_and_wait_for_locks(tmp_path):
    async def run():
        engine = create_async_engine(f"sqlite+aiosqlite:///{(tmp_path / 'wal.sqlite3').as_posix()}")
        event.listen(engine.sync_engine, "connect", configure_sqlite)
        try:
            async with engine.connect() as connection:
                mode = (await connection.exec_driver_sql("PRAGMA journal_mode")).scalar()
                timeout = (await connection.exec_driver_sql("PRAGMA busy_timeout")).scalar()
                synchronous = (await connection.exec_driver_sql("PRAGMA synchronous")).scalar()
            return mode, timeout, synchronous
        finally:
            await engine.dispose()

    mode, timeout, synchronous = asyncio.run(run())

    assert mode == "wal"
    assert timeout == 5000
    assert synchronous == 1  # NORMAL


def test_concurrent_writers_do_not_fail_with_database_is_locked(tmp_path):
    async def run():
        engine = create_async_engine(f"sqlite+aiosqlite:///{(tmp_path / 'busy.sqlite3').as_posix()}")
        event.listen(engine.sync_engine, "connect", configure_sqlite)
        async with engine.begin() as connection:
            await connection.exec_driver_sql("CREATE TABLE counter (id INTEGER PRIMARY KEY, value INTEGER)")

        async def write(index: int):
            async with engine.begin() as connection:
                await connection.exec_driver_sql("INSERT INTO counter (value) VALUES (?)", (index,))
                await asyncio.sleep(0.01)

        try:
            await asyncio.gather(*(write(i) for i in range(25)))
            async with engine.connect() as connection:
                return (await connection.exec_driver_sql("SELECT COUNT(*) FROM counter")).scalar()
        finally:
            await engine.dispose()

    assert asyncio.run(run()) == 25
