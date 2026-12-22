"""Tests run the real app in process, against a real Postgres (see README), with no LLM keys."""

import os

os.environ.setdefault("DATABASE_URL", "postgresql://postgres:twiggy@127.0.0.1:5433/twiggy")
os.environ["PUBLIC_BASE_URL"] = "https://test"
for key in ("GROQ_API_KEY", "GOOGLE_API_KEY", "CLOUDFLARE_API_TOKEN", "OPENROUTER_API_KEY", "OLLAMA_BASE_URL"):
    os.environ[key] = ""  # Genie falls back to its rule engine, so tests are free and repeatable

import asyncpg  # noqa: E402
import httpx  # noqa: E402
import httpx2  # noqa: E402
import pytest  # noqa: E402
from mcp.client import Client  # noqa: E402
from mcp.client.streamable_http import streamable_http_client  # noqa: E402

from twiggy import db  # noqa: E402
from twiggy.app import app, lifespan  # noqa: E402
from twiggy.config import settings  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
async def running_app():
    connection = await asyncpg.connect(settings().database_url)
    await db.create_schema_and_seed(connection)
    await connection.execute("DELETE FROM rate_limits WHERE bucket LIKE '%:127.0.0.1%'")  # repeated runs must not lock us out
    await connection.close()
    # The MCP session manager must be entered and left in the same task, so drive the lifespan from one.
    import asyncio

    ready, stop = asyncio.Event(), asyncio.Event()

    async def serve():
        async with lifespan(app):
            ready.set()
            await stop.wait()

    task = asyncio.create_task(serve())
    await ready.wait()
    yield
    stop.set()
    await task


@pytest.fixture
async def api():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://test", timeout=30) as client:
        yield client


class User:
    """A fresh eval user with helpers for REST and MCP."""

    def __init__(self, api: httpx.AsyncClient, token: str):
        self.api, self.token, self.headers = api, token, {"Authorization": f"Bearer {token}"}

    async def mcp(self, tool: str, **arguments) -> dict:
        async with (
            httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url="https://test", headers=self.headers) as http,
            Client(streamable_http_client("https://test/mcp", http_client=http)) as client,
        ):
            result = await client.call_tool(tool, arguments)
            return result.structured_content or {"error": {"code": "INVALID_ARGUMENTS", "message": result.content[0].text}}


@pytest.fixture
def new_user(api):
    async def make(diet="nonveg", allergens=(), city="Bengaluru", **more) -> User:
        r = await api.post("/api/eval/token", json={"diet": diet, "allergens": list(allergens), "city": city, **more})
        assert r.status_code == 200, r.text
        return User(api, r.json()["token"])

    return make
