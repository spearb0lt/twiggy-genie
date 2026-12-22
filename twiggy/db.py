"""One asyncpg pool per process, plus a tiny schema/seed helper."""

import json
from contextlib import asynccontextmanager
from pathlib import Path

import asyncpg

from .config import settings

_pool: asyncpg.Pool | None = None
ROOT = Path(__file__).resolve().parent.parent


async def _prepare(connection: asyncpg.Connection) -> None:
    await connection.set_type_codec("jsonb", encoder=json.dumps, decoder=json.loads, schema="pg_catalog")


async def open_pool() -> None:
    global _pool
    _pool = await asyncpg.create_pool(
        settings().database_url,
        min_size=0,
        max_size=8,
        statement_cache_size=0,  # Neon's pooler (PgBouncer) does not keep prepared statements
        max_inactive_connection_lifetime=60,
        command_timeout=20,
        init=_prepare,
    )


async def close_pool() -> None:
    if _pool:
        await _pool.close()


@asynccontextmanager
async def connect():
    """A pooled connection. Serverless instances can sleep and wake with dead sockets, so check once."""
    assert _pool, "open_pool() has not run"
    connection = await _pool.acquire()
    try:
        try:
            await connection.execute("SELECT 1")
        except (asyncpg.PostgresConnectionError, asyncpg.InterfaceError, OSError):
            await _pool.release(connection)
            await _pool.expire_connections()
            connection = await _pool.acquire()
        yield connection
    finally:
        await _pool.release(connection)


@asynccontextmanager
async def transaction():
    async with connect() as connection, connection.transaction():
        yield connection


async def seed_if_empty() -> bool:
    """A new deployment only needs a database URL: the first instance to start fills it.

    The table checked is the newest one, so an older database gets the (idempotent) schema again too."""
    async with connect() as c:
        if await c.fetchval("SELECT to_regclass('device_locations')"):
            return False
        await create_schema_and_seed(c)
    return True


async def create_schema_and_seed(connection: asyncpg.Connection) -> dict[str, int]:
    """Create tables and load the dataset. Safe to repeat: catalogue rows are upserted by id."""
    counts = {}
    async with connection.transaction():
        await connection.execute("SELECT pg_advisory_xact_lock(7441)")  # one seeder at a time
        await connection.execute((ROOT / "twiggy" / "schema.sql").read_text(encoding="utf-8"))
        for table in ("restaurants", "dishes"):
            rows = json.loads((ROOT / "data" / f"{table}.json").read_text(encoding="utf-8"))
            columns = list(rows[0])
            updates = ", ".join(f"{c} = EXCLUDED.{c}" for c in columns if c != "id")
            await connection.executemany(
                f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({', '.join(f'${i + 1}' for i in range(len(columns)))}) "
                f"ON CONFLICT (id) DO UPDATE SET {updates}",
                [tuple(row[c] for c in columns) for row in rows],
            )
            counts[table] = len(rows)
    return counts
