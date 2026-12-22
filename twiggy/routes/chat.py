"""Genie over server-sent events, plus speech-to-text for voice ordering."""

import json

import httpx
from fastapi import APIRouter, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from .. import db
from ..config import settings
from ..errors import TwiggyError
from ..genie import agent
from ..security import limit
from .deps import Token, User

router = APIRouter(prefix="/api")


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=600)
    conversation_id: str | None = Field(default=None, pattern=r"^[0-9a-f-]{36}$")
    models: str = Field(default="", max_length=200, description="Evals only: override the model chain, e.g. 'rules'")


async def _own_conversation(user_id: str, conversation_id: str | None) -> str:
    if conversation_id is None:
        return await agent.start_conversation(user_id)
    async with db.connect() as c:
        if not await c.fetchval("SELECT 1 FROM conversations WHERE id = $1::uuid AND user_id = $2::uuid", conversation_id, user_id):
            raise TwiggyError("CONVERSATION_NOT_FOUND", "No such conversation.", 404)
    return conversation_id


@router.post("/chat")
async def chat(body: ChatIn, user: User, token: Token) -> StreamingResponse:
    await limit(f"chat:{user.user_id}", 30, 60)
    conversation_id = await _own_conversation(user.user_id, body.conversation_id)
    # Only test users may pick a model; everyone else gets the configured chain.
    models = body.models if user.kind == "eval" else ""

    async def events():
        yield f"data: {json.dumps({'type': 'conversation', 'id': conversation_id})}\n\n"
        async for event in agent.run(user, token, conversation_id, body.message.strip(), models):
            yield f"data: {json.dumps(event, default=str, ensure_ascii=False)}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache, no-transform"})


@router.get("/chat/latest")
async def latest(user: User) -> dict:
    """Restore the last conversation after a page reload."""
    async with db.connect() as c:
        row = await c.fetchrow(
            "SELECT id::text FROM conversations WHERE user_id = $1::uuid AND updated_at > now() - interval '12 hours' "
            "ORDER BY updated_at DESC LIMIT 1",
            user.user_id,
        )
        messages = await c.fetch(
            "SELECT role, content, events FROM messages WHERE conversation_id = $1::uuid ORDER BY id", row["id"]
        ) if row else []  # fmt: skip
    return {"conversation_id": row["id"] if row else None, "messages": [dict(m) for m in messages]}


@router.post("/voice/transcribe")
async def transcribe(audio: UploadFile, user: User) -> dict:
    """Speech to text with open-weight Whisper on Groq. It handles Hinglish, which browsers mostly do not."""
    await limit(f"voice:{user.user_id}", 10, 60)
    if not settings().groq_api_key:
        raise TwiggyError("VOICE_UNAVAILABLE", "Voice input is not configured on this server.", 503)
    data = await audio.read(4_000_001)  # Vercel caps request bodies at 4.5 MB
    if len(data) > 4_000_000:
        raise TwiggyError("AUDIO_TOO_LONG", "That recording is too long. Keep it under a minute.", 413)
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            r = await client.post(
                "https://api.groq.com/openai/v1/audio/transcriptions",
                headers={"Authorization": f"Bearer {settings().groq_api_key}"},
                files={"file": (audio.filename or "speech.webm", data, audio.content_type or "audio/webm")},
                data={
                    "model": "whisper-large-v3-turbo", "temperature": "0",
                    "prompt": "Food order in English or Hinglish: paneer biryani, chole bhature, masala dosa, teekha, 300 ke andar.",
                },
            )  # fmt: skip
            r.raise_for_status()
            return {"text": r.json()["text"].strip()}
    except (httpx.HTTPError, KeyError, ValueError) as error:
        raise TwiggyError("VOICE_UNAVAILABLE", "I could not hear that. Please try again or type it.", 503) from error
