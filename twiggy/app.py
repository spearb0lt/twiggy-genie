"""The whole service in one ASGI app: REST, Genie, and the MCP server at /mcp."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse

from . import db
from .errors import TwiggyError
from .genie import llm
from .genie import tools as genie_tools
from .mcp_server import http_app, mcp
from .routes import accounts, chat, commerce, groups
from .services import users

log = logging.getLogger("twiggy")
mcp_app = http_app()  # also serves /.well-known/*, /authorize, /token, /register, /revoke


@asynccontextmanager
async def lifespan(_: FastAPI):
    await db.open_pool()
    if await db.seed_if_empty():
        await users.ensure_demo_user()
    genie_tools.use_app(app)
    try:
        await accounts.purge_expired()
    except Exception:
        log.exception("clean-up failed; carrying on")
    async with mcp.session_manager.run():
        yield
    await db.close_pool()


app = FastAPI(title="Twiggy Genie", version="1.0.0", lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json")
for module in (accounts, commerce, chat, groups):
    app.include_router(module.router)


@app.exception_handler(TwiggyError)
async def refusal(_: Request, error: TwiggyError) -> JSONResponse:
    return JSONResponse(error.as_dict(), error.status)


@app.exception_handler(RequestValidationError)
async def bad_request(_: Request, error: RequestValidationError) -> JSONResponse:
    first = error.errors()[0]
    where = ".".join(str(p) for p in first["loc"][1:])
    return JSONResponse({"error": {"code": "INVALID_REQUEST", "message": f"{where}: {first['msg']}"}}, 422)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")  # nobody may frame the consent page
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    return response


@app.get("/api/health")
async def health() -> dict:
    async with db.connect() as c:
        dishes = await c.fetchval("SELECT count(*) FROM dishes")
    return {"ok": True, "dishes": dishes, "models": [m.id for m in llm.chain()] + ["rules"]}


# Locally this process also serves the built web app; on Vercel the CDN does.
_DIST = db.ROOT / "web" / "dist"


@app.get("/", include_in_schema=False)
@app.get("/connect", include_in_schema=False)
@app.get("/g/{code}", include_in_schema=False)
@app.get("/assets/{name}", include_in_schema=False)
async def web(name: str = "index.html", code: str = ""):
    path = _DIST / "assets" / name if name != "index.html" else _DIST / name
    if not path.resolve().is_relative_to(_DIST.resolve()) or not path.is_file():
        return JSONResponse({"error": {"code": "NOT_FOUND", "message": "Run `npm run build` in web/ first."}}, 404)
    return FileResponse(path)


app.mount("/", mcp_app)
