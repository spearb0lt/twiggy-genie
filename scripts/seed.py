"""Create the schema and load the dataset:  python -m scripts.seed"""

import asyncio

import asyncpg

from twiggy import db
from twiggy.config import settings
from twiggy.services import users


async def main() -> None:
    connection = await asyncpg.connect(settings().database_url, statement_cache_size=0)
    print("seeded", await db.create_schema_and_seed(connection))
    await connection.close()
    await db.open_pool()
    print("demo login:", await users.ensure_demo_user())
    await db.close_pool()


if __name__ == "__main__":
    asyncio.run(main())
