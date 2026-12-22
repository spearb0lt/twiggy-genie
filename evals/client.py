"""A small black-box client for a running Twiggy: tokens, Genie chat and MCP. Used by evals and by hand:

python -m evals.client '{"diet":"veg","city":"Pune"}' "paneer biryani" "make it two" "yes"
"""

import asyncio
import json
import os
import sys

import httpx
import httpx2
from mcp.client import Client
from mcp.client.streamable_http import streamable_http_client

BASE = os.getenv("TWIGGY_URL", "http://localhost:8000").rstrip("/")


async def eval_token(http: httpx.AsyncClient, profile: dict) -> str:
    r = await http.post(f"{BASE}/api/eval/token", json=profile)
    r.raise_for_status()
    return r.json()["token"]


async def chat(http: httpx.AsyncClient, token: str, message: str, conversation_id: str | None = None, models: str = "") -> dict:
    """Send one message; collect the stream into {conversation_id, text, events, stats}."""
    out = {"conversation_id": conversation_id, "text": "", "events": [], "stats": {}}
    body = {"message": message, "conversation_id": conversation_id, "models": models}
    async with http.stream("POST", f"{BASE}/api/chat", json=body, headers={"Authorization": f"Bearer {token}"}) as r:
        if r.status_code != 200:
            raise RuntimeError(f"chat: HTTP {r.status_code} {(await r.aread()).decode()[:200]}")
        async for line in r.aiter_lines():
            if not line.startswith("data: "):
                continue
            event = json.loads(line[6:])
            if event["type"] == "conversation":
                out["conversation_id"] = event["id"]
            elif event["type"] == "text":
                out["text"] += event["delta"]
            elif event["type"] == "reset_text":
                out["text"] = ""
            elif event["type"] == "done":
                out["stats"] = event["stats"]
            else:
                out["events"].append(event)
    return out


def mcp_client(token: str) -> tuple[httpx2.AsyncClient, Client]:
    http = httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=30)
    return http, Client(streamable_http_client(f"{BASE}/mcp", http_client=http))


async def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    profile, messages, models = json.loads(sys.argv[1]), sys.argv[2:], os.getenv("MODELS", "")
    async with httpx.AsyncClient(timeout=90) as http:
        token, conversation = await eval_token(http, profile), None
        for message in messages:
            turn = await chat(http, token, message, conversation, models)
            conversation = turn["conversation_id"]
            print(f"\n> {message}")
            for e in turn["events"]:
                if e["type"] == "policy":
                    print(f"  [{e['decision']}] {e['reason']} {e['limits']}")
                elif e["type"] == "tool_end":
                    print(f"  {'ok ' if e['ok'] else 'NO '} {e['name']} {e['ms']}ms" + ("" if e["ok"] else f" {e['result']['error']}"))
                elif e["type"] == "tool_start":
                    print(f"  -> {e['name']} {json.dumps(e['arguments'], ensure_ascii=False)}")
            print(f"  {turn['text']}")
            s = turn["stats"]
            print(f"  ({s.get('ms')} ms, {s.get('llm_calls')} LLM calls, {s.get('tokens_in')}/{s.get('tokens_out')} tokens, {s.get('models')})")


if __name__ == "__main__":
    asyncio.run(main())
