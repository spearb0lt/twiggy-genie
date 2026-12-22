"""Genie's MCP client. It speaks real Streamable HTTP to our own /mcp endpoint, with the user's
own bearer token, but over an in-process transport: same auth, schemas and guardrails as Claude
or Cursor get, without a second serverless invocation."""

import json
from contextlib import asynccontextmanager

import httpx2
from mcp.client import Client
from mcp.client.streamable_http import streamable_http_client

from ..config import settings

_asgi_app = None  # set by app.py at start-up
_schemas: list[dict] | None = None

HIDDEN_FROM_MODEL = {"place_order"}  # the user's own "yes" places orders, see agent.py


def use_app(app) -> None:
    global _asgi_app
    _asgi_app = app


@asynccontextmanager
async def session(token: str):
    transport = httpx2.ASGITransport(app=_asgi_app)
    async with (
        httpx2.AsyncClient(
            transport=transport, base_url=settings().base_url, headers={"Authorization": f"Bearer {token}"}, timeout=30
        ) as http,
        Client(streamable_http_client(f"{settings().base_url}/mcp", http_client=http), validate_tool_results=False) as client,
    ):
        yield client


async def call(client: Client, name: str, arguments: dict) -> tuple[bool, dict]:
    result = await client.call_tool(name, arguments)
    if isinstance(result.structured_content, dict):
        return not result.is_error, result.structured_content
    text = "".join(getattr(block, "text", "") for block in result.content)
    return False, {"error": {"code": "INVALID_ARGUMENTS", "message": text[:400]}}


async def model_tools(client: Client) -> list[dict]:
    """The MCP tool list in function-calling format, plus one Genie-only hint on add_to_cart."""
    global _schemas
    if _schemas is None:
        tools = []
        for tool in (await client.list_tools()).tools:
            if tool.name in HIDDEN_FROM_MODEL:
                continue
            schema = json.loads(json.dumps(tool.input_schema))
            schema.pop("title", None)
            for prop in schema.get("properties", {}).values():
                prop.pop("title", None)
            if tool.name == "add_to_cart":
                schema["properties"]["more_to_add"] = {
                    "type": "boolean", "description": "True if you will add another dish right after this one", "default": False,
                }  # fmt: skip
            tools.append(
                {"type": "function", "function": {"name": tool.name, "description": tool.description, "parameters": schema}}
            )
        _schemas = tools
    return _schemas
