"""A stranger's assistant: any LLM plus our MCP server, and none of Genie's code.

This is how Claude, Cursor or a grader will use Twiggy. The model sees the server's instructions,
the tool schemas and the results, nothing else. It answers in the same shape as client.chat, so
run.py plays the same user and applies the same checks:

    python -m evals.run --agent mcp --limit 15
"""

import asyncio
import json
import time

from twiggy.genie import llm

from . import client

SYSTEM = "You are a helpful assistant. You can use the tools of the connected server.\n\nInstructions from the server:\n"
MAX_STEPS = 10


async def _ignore(_: str) -> None: ...


async def _complete(models: str, messages: list[dict], tools: list[dict]) -> llm.Reply:
    """Next model in the chain on a refusal; when all of them are resting, wait for one."""
    for _ in range(8):
        for model in llm.chain(models):
            try:
                return await llm.complete(model, messages, tools, _ignore)
            except llm.ModelUnavailable:
                continue
        await asyncio.sleep(8)
    raise RuntimeError("no model available")


class Assistant:
    def __init__(self, token: str, models: str):
        self.token, self.models, self.messages, self.tools = token, models, [], []

    async def chat(self, text: str) -> dict:
        began = time.monotonic()
        out = {"conversation_id": "mcp", "text": "", "events": [], "stats": {}}
        stats = {"tool_calls": 0, "llm_calls": 0, "tokens_in": 0, "tokens_out": 0, "cost_usd": 0.0, "models": []}
        http, connection = client.mcp_client(self.token)
        async with http, connection as mcp:
            if not self.messages:
                self.messages = [{"role": "system", "content": SYSTEM + (mcp.instructions or "")}]
                self.tools = [
                    {"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.input_schema}}
                    for t in (await mcp.list_tools()).tools
                ]
            self.messages.append({"role": "user", "content": text})
            for _ in range(MAX_STEPS):
                reply = await _complete(self.models, self.messages, self.tools)
                stats["llm_calls"] += 1
                stats["tokens_in"] += reply.tokens_in
                stats["tokens_out"] += reply.tokens_out
                stats["cost_usd"] += reply.cost_usd
                stats["models"] = sorted({*stats["models"], reply.model.id})
                message = {"role": "assistant", "content": reply.text}
                if reply.tool_calls:
                    message["tool_calls"] = [
                        {"id": c.id, "type": "function", "signature": c.signature,
                         "function": {"name": c.name, "arguments": json.dumps(c.arguments)}} for c in reply.tool_calls
                    ]  # fmt: skip
                self.messages.append(message)
                if not reply.tool_calls:
                    out["text"] = reply.text
                    break
                for call in reply.tool_calls:
                    stats["tool_calls"] += 1
                    result = await mcp.call_tool(call.name, call.arguments)
                    data = result.structured_content or {}
                    body = "".join(getattr(b, "text", "") for b in result.content)
                    self.messages.append({"role": "tool", "tool_call_id": call.id, "name": call.name, "content": body})
                    out["events"] += _events(call.name, not result.is_error, data, body)
        out["stats"] = {**stats, "ms": round((time.monotonic() - began) * 1000)}
        return out


def _events(name: str, ok: bool, data: dict, body: str) -> list[dict]:
    if not ok:
        data = data if "error" in data else {"error": {"code": "INVALID_ARGUMENTS", "message": body[:300]}}
    events = [{"type": "tool_end", "name": name, "ok": ok, "result": data}]
    if ok and name == "add_to_cart":
        events.append({"type": "cart", "cart": data})
    if ok and name == "preview_order":
        events.append({"type": "preview", "preview": data})
    if ok and name == "place_order" and data.get("status") == "NEEDS_SECOND_CONFIRMATION":
        events.append({"type": "ask_confirm"})
    return events
