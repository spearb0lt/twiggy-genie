"""Who is calling. The browser sends an httpOnly cookie, API clients a bearer header; both are the same kind of token."""

from typing import Annotated

from fastapi import Depends, Request

from ..config import settings
from ..errors import TwiggyError
from ..security import user_for_token
from ..services import users

COOKIE = "twiggy_session"


def client_ip(request: Request) -> str:
    # On Vercel this header is set by the platform and cannot be spoofed by the client.
    return request.headers.get("x-real-ip") or (request.client.host if request.client else "unknown")


async def token(request: Request) -> str:
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    if cookie := request.cookies.get(COOKIE):
        # CSRF: a cookie is only honoured for writes that come from our own pages.
        origin = request.headers.get("origin")
        if request.method != "GET" and origin and origin not in (settings().base_url, str(request.base_url).rstrip("/")):
            raise TwiggyError("BAD_ORIGIN", "Cross-site requests are not allowed.", 403)
        return cookie
    raise TwiggyError("NOT_SIGNED_IN", "Please sign in first.", 401)


Token = Annotated[str, Depends(token)]


async def user(value: Token) -> users.Profile:
    row = await user_for_token(value)
    if row is None:
        raise TwiggyError("NOT_SIGNED_IN", "Your session has expired. Please sign in again.", 401)
    return await users.load(row["user_id"])


User = Annotated[users.Profile, Depends(user)]
