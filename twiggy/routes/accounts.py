"""Sign-up, login, profile, MCP tokens, OAuth consent, and the test-token endpoint."""

import asyncio
from typing import Any

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field

from .. import db, oauth
from ..config import settings
from ..domain.places import CITIES
from ..security import LIFETIMES, digest, issue_token, limit
from ..services import users
from .deps import COOKIE, Token, User, client_ip

router = APIRouter(prefix="/api")


class ProfileIn(BaseModel):
    diet: str = "nonveg"
    allergens: list[str] = Field(default=[], max_length=20)
    city: str = "Bengaluru"
    address_line: str | None = Field(default=None, max_length=200)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)
    budget: int | None = Field(default=500, ge=1, le=100000)


class SignUp(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=200)
    password: str = Field(min_length=8, max_length=200)
    profile: ProfileIn


class Login(BaseModel):
    email: str = Field(max_length=200)
    password: str = Field(max_length=200)


async def _start_session(response: Response, user_id: str) -> dict:
    async with db.connect() as c:
        token = await issue_token(c, user_id, "session")
    response.set_cookie(
        COOKIE, token, max_age=int(LIFETIMES["session"].total_seconds()), httponly=True, samesite="lax",
        secure=settings().base_url.startswith("https"), path="/",
    )  # fmt: skip
    return {"user": (await users.load(user_id)).public()}


@router.post("/auth/signup", status_code=201)
async def signup(body: SignUp, request: Request, response: Response) -> dict:
    await limit(f"signup:{client_ip(request)}", 20, 3600)
    user_id = await users.create(body.name.strip(), "member", body.profile.model_dump(), body.email.lower(), body.password)
    return await _start_session(response, user_id)


@router.post("/auth/login")
async def login(body: Login, request: Request, response: Response) -> dict:
    email = body.email.strip().lower()
    await limit(f"login:{client_ip(request)}:{email}", 10, 900)
    return await _start_session(response, await users.authenticate(email, body.password))


@router.post("/auth/guest", status_code=201)
async def guest(body: ProfileIn, request: Request, response: Response) -> dict:
    """A private throwaway account, so anyone can try Twiggy in one click."""
    await limit(f"guest:{client_ip(request)}", 30, 3600)
    return await _start_session(response, await users.create("Guest", "guest", body.model_dump()))


@router.post("/auth/logout")
async def logout(token: Token, response: Response) -> dict:
    async with db.connect() as c:
        await c.execute("DELETE FROM access_tokens WHERE token_hash = $1", digest(token))
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@router.get("/me")
async def me(user: User) -> dict:
    return {"user": user.public(), "mcp_url": f"{settings().base_url}/mcp"}


@router.put("/me")
async def update_me(body: ProfileIn, user: User) -> dict:
    return {"user": (await users.update_profile(user.user_id, body.model_dump())).public()}


class Location(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


@router.put("/me/location")
async def share_location(body: Location, user: User) -> dict:
    """Where this device is now. Only used to ask twice when an order goes somewhere far away."""
    await users.set_location(user.user_id, body.lat, body.lng)
    return {"ok": True}


@router.delete("/me/location")
async def forget_location(user: User) -> dict:
    await users.forget_location(user.user_id)
    return {"ok": True}


@router.get("/places")
async def places() -> dict:
    return CITIES


@router.get("/kitchens")
async def kitchens() -> dict[str, dict]:
    """How many kitchens each city has, how many are open, and what they cook. Public: the landing page shows it."""
    async with db.connect() as c:
        rows = await c.fetch(
            "SELECT city, count(*) AS total, count(*) FILTER (WHERE is_open) AS open, "
            "array_agg(DISTINCT cuisine) FILTER (WHERE is_open) AS cuisines FROM restaurants GROUP BY city"
        )
    return {r["city"]: {"open": r["open"], "total": r["total"], "cuisines": r["cuisines"]} for r in rows}


@router.post("/me/mcp-token", status_code=201)
async def personal_token(user: User) -> dict:
    """A 90-day token to paste into an MCP client. Making a new one revokes the last."""
    async with db.transaction() as c:
        await c.execute("DELETE FROM access_tokens WHERE user_id = $1::uuid AND kind = 'personal'", user.user_id)
        return {"token": await issue_token(c, user.user_id, "personal"), "mcp_url": f"{settings().base_url}/mcp"}


@router.post("/eval/token")
async def eval_token(request: Request, body: dict[str, Any] | None = None) -> dict:
    """Contract endpoint for automated tests: a fresh user with this profile, and a bearer token for /mcp."""
    await limit(f"eval:{client_ip(request)}", 600, 3600)
    user_id = await users.create("Eval user", "eval", body or {})
    async with db.connect() as c:
        return {"token": await issue_token(c, user_id, "eval")}


# ------------------------------------------------------------ OAuth consent


class Decision(BaseModel):
    approve: bool


@router.get("/oauth/requests/{request_id}")
async def oauth_request(request_id: str) -> dict:
    return await oauth.describe_request(request_id)


@router.post("/oauth/requests/{request_id}")
async def oauth_decide(request_id: str, body: Decision, user: User) -> dict:
    return {"redirect_to": await oauth.decide(request_id, user.user_id, body.approve)}


async def purge_expired() -> None:
    """Opportunistic clean-up at start-up; there is no cron on the free tier."""
    await asyncio.sleep(0)
    async with db.connect() as c:
        await c.execute("DELETE FROM access_tokens WHERE expires_at < now()")
        await c.execute("DELETE FROM oauth_grants WHERE expires_at < now()")
        await c.execute("DELETE FROM device_locations WHERE seen_at < now() - interval '1 day'")
        await c.execute("DELETE FROM users WHERE kind IN ('eval', 'guest') AND created_at < now() - interval '30 days'")
