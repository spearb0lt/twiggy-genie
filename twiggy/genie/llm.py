"""Streaming chat completions over a chain of free, mostly open-weight models.

Every provider speaks the OpenAI wire format, so one small client covers them all. Free tiers
run out (Groq allows about 100 requests per model per day), so a refusal or a timeout moves on
to the next model, and the last link in the chain is the rule engine, which needs no network.
"""

import json
import logging
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

import httpx

from ..config import settings

log = logging.getLogger("genie.llm")


@dataclass(frozen=True)
class Model:
    provider: str
    name: str
    usd_in: float = 0.0  # list price per million tokens, used for the cost column of the evals
    usd_out: float = 0.0
    extra: tuple = ()  # provider-specific request fields

    @property
    def id(self) -> str:
        return f"{self.provider}:{self.name}"


_LOW = (("reasoning_effort", "low"),)
# We run on free tiers, so the actual bill is zero; prices are what the same traffic would cost.
# Groq's are the highest figures reported in December 2026 (its price page could not be read by script).
CHAIN = (
    Model("groq", "openai/gpt-oss-120b", 0.33, 0.71, _LOW),
    Model("groq", "qwen/qwen3.8-27b", 0.80, 4.00, (("reasoning_effort", "none"),)),
    Model("groq", "openai/gpt-oss-20b", 0.17, 0.36, _LOW),
    Model("cloudflare", "@cf/openai/gpt-oss-120b", 0.35, 0.75, _LOW),
    Model("google", "gemini-3.5-flash-lite", 0.30, 2.50),
    Model("google", "gemini-3.1-flash-lite", 0.25, 1.50),
    Model("openrouter", "nvidia/nemotron-3.5-lightning:free"),
)
RULES = Model("rules", "slot-filling")


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict
    signature: str = ""  # Gemini signs its calls and wants the signature back


@dataclass
class Reply:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    model: Model = RULES
    tokens_in: int = 0
    tokens_out: int = 0

    @property
    def cost_usd(self) -> float:
        return (self.tokens_in * self.model.usd_in + self.tokens_out * self.model.usd_out) / 1e6


class ModelUnavailable(Exception):
    pass


_client: httpx.AsyncClient | None = None
_resting: dict[str, float] = {}  # model id -> monotonic time until which we leave it alone


def _endpoint(provider: str) -> tuple[str, str]:
    s = settings()
    return {
        "groq": ("https://api.groq.com/openai/v1", s.groq_api_key),
        "cloudflare": (
            f"https://api.cloudflare.com/client/v4/accounts/{s.cloudflare_account_id}/ai/v1", s.cloudflare_api_token
        ),
        "google": ("https://generativelanguage.googleapis.com/v1beta/openai", s.google_api_key),
        "openrouter": ("https://openrouter.ai/api/v1", s.openrouter_api_key),
        "ollama": (f"{s.ollama_base_url.rstrip('/')}/v1", s.ollama_base_url and "ollama"),
    }[provider]  # fmt: skip


def chain(override: str = "") -> list[Model]:
    """Configured models that are not resting. The caller falls back to the rules when this is exhausted."""
    known = {m.id: m for m in CHAIN}
    wanted = override or settings().genie_models
    if wanted:
        ids = [w.strip() for w in wanted.split(",") if w.strip() and not w.strip().startswith("rules")]
        models = [known.get(i) or Model(*i.split(":", 1)) for i in ids]
    else:
        models = list(CHAIN)
    now = time.monotonic()
    return [m for m in models if _endpoint(m.provider)[1] and _resting.get(m.id, 0) <= now]


def _for_provider(messages: list[dict], provider: str) -> list[dict]:
    """The transcript may contain calls made by another model, or by code. Gemini insists on a
    signature for each; the documented placeholder covers calls it did not make itself."""
    out = []
    for message in messages:
        if calls := message.get("tool_calls"):
            calls = [dict(c) for c in calls]
            for c in calls:
                signature = c.pop("signature", "") or "skip_thought_signature_validator"
                if provider == "google":
                    c["extra_content"] = {"google": {"thought_signature": signature}}
            message = {**message, "tool_calls": calls}
        out.append(message)
    return out


async def complete(model: Model, messages: list[dict], tools: list[dict], on_text: Callable[[str], Awaitable[None]]) -> Reply:
    """One streamed completion. Raises ModelUnavailable if this model cannot serve us right now."""
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=httpx.Timeout(6, connect=3))
    base, key = _endpoint(model.provider)
    body = {
        "model": model.name, "messages": _for_provider(messages, model.provider), "stream": True, "temperature": 0.2, "max_tokens": 1500,
        "stream_options": {"include_usage": True}, **dict(model.extra),
    }  # fmt: skip
    if tools:
        body["tools"] = tools
    reply, partial, clean = Reply(model=model), {}, _ThoughtFilter()
    try:
        async with _client.stream("POST", f"{base}/chat/completions", json=body, headers={"Authorization": f"Bearer {key}"}) as r:
            if r.status_code != 200:
                detail = (await r.aread())[:300].decode(errors="replace")
                spent = "daily free allocation" in detail  # Cloudflare's quota for the day, sent without a retry-after
                _rest(model, r.status_code, "1800" if spent else r.headers.get("retry-after"))
                raise ModelUnavailable(f"{model.id}: HTTP {r.status_code} {detail}")
            async for line in r.aiter_lines():
                if not line.startswith("data:") or line.endswith("[DONE]"):
                    continue
                chunk = json.loads(line[5:])
                if usage := chunk.get("usage"):
                    reply.tokens_in, reply.tokens_out = usage.get("prompt_tokens") or 0, usage.get("completion_tokens") or 0
                delta = (chunk.get("choices") or [{}])[0].get("delta") or {}
                if text := clean.feed(delta.get("content") or ""):
                    reply.text += text
                    await on_text(text)
                for piece in delta.get("tool_calls") or []:
                    call = partial.setdefault(piece.get("index") or 0, {"id": "", "name": "", "arguments": "", "signature": ""})
                    call["id"] = piece.get("id") or call["id"]
                    extra = (piece.get("extra_content") or {}).get("google") or {}
                    call["signature"] = extra.get("thought_signature") or call["signature"]
                    function = piece.get("function") or {}
                    call["name"] += function.get("name") or ""
                    call["arguments"] += function.get("arguments") or ""
    except (httpx.HTTPError, json.JSONDecodeError) as error:
        _rest(model, 0, None)
        raise ModelUnavailable(f"{model.id}: {type(error).__name__}") from error
    for index, call in sorted(partial.items()):
        try:
            arguments = json.loads(call["arguments"] or "{}")
        except json.JSONDecodeError:
            arguments = {}
        if isinstance(arguments, dict):
            reply.tool_calls.append(ToolCall(call["id"] or f"call_{index}", call["name"], arguments, call["signature"]))
    if not reply.text.strip() and not reply.tool_calls:
        raise ModelUnavailable(f"{model.id}: empty reply")
    return reply


def _rest(model: Model, status: int, retry_after: str | None) -> None:
    """After a refusal, skip this model for a while instead of paying for another failed round trip."""
    if status == 400:  # e.g. a malformed tool call: our request or a fluke, not an outage
        return
    try:
        seconds = float(retry_after or 0)
    except ValueError:
        seconds = 0
    _resting[model.id] = time.monotonic() + min(max(seconds, 20), 1800)
    log.warning("%s unavailable (HTTP %s)", model.id, status)


class _ThoughtFilter:
    """Some open models write their reasoning inline as <think>...</think>. Keep it out of the chat."""

    def __init__(self):
        self.buffer, self.inside = "", False

    def feed(self, text: str) -> str:
        self.buffer += text
        out = ""
        while True:
            tag = re.search(r"</(?:think|thought)>" if self.inside else r"<(?:think|thought)>", self.buffer)
            if tag:
                out += "" if self.inside else self.buffer[: tag.start()]
                self.buffer, self.inside = self.buffer[tag.end() :], not self.inside
                continue
            # Hold back anything that might be the start of a tag.
            cut = self.buffer.rfind("<")
            keep = cut if cut != -1 and len(self.buffer) - cut < 11 else len(self.buffer)
            out += "" if self.inside else self.buffer[:keep]
            self.buffer = self.buffer[keep:]
            return out
