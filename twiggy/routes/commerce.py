"""The Commerce API: the same services as the MCP tools, over plain REST."""

import asyncio
import json
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from .. import db
from ..mcp_models import Cart, Menu, Order, Placement, Preview, SearchResult
from ..services import carts, catalog, orders, suggestions
from .deps import User

router = APIRouter(prefix="/api")


class CartChange(BaseModel):
    dish_id: str = Field(max_length=10)
    quantity: int = Field(default=1, ge=0, le=50)
    mode: Literal["add", "set"] = "add"
    start_new_cart: bool = False


class Confirmation(BaseModel):
    confirmation_id: str = Field(max_length=80)
    accept_over_budget: bool = False


@router.get("/restaurants")
async def search(
    user: User, query: str = Query("", max_length=200), cuisine: str | None = None, veg_only: bool = False,
    max_price: int | None = Query(None, ge=1), min_rating: float | None = Query(None, ge=0, le=5),
    max_eta_minutes: int | None = Query(None, ge=1), min_spice: int | None = Query(None, ge=0, le=5),
    max_spice: int | None = Query(None, ge=0, le=5), sort_by: Literal["best", "price", "eta", "rating"] = "best",
    limit: int = Query(12, ge=1, le=20),
) -> SearchResult:  # fmt: skip
    return SearchResult(**await catalog.search(
        user, query=query, cuisine=cuisine, veg_only=veg_only, max_price=max_price, min_rating=min_rating,
        max_eta_minutes=max_eta_minutes, min_spice=min_spice, max_spice=max_spice, sort_by=sort_by, limit=limit,
    ))  # fmt: skip


@router.get("/restaurants/{restaurant_id}/menu")
async def menu(restaurant_id: str, user: User) -> Menu:
    return Menu(**await catalog.menu(user, restaurant_id))


@router.get("/cart")
async def view_cart(user: User) -> Cart:
    return Cart(**await carts.view(user))


@router.post("/cart/items")
async def change_cart(body: CartChange, user: User) -> Cart:
    return Cart(**await carts.add(user, body.dish_id, body.quantity, mode=body.mode, start_new_cart=body.start_new_cart))


@router.delete("/cart")
async def empty_cart(user: User) -> Cart:
    async with db.transaction() as c:
        await carts.clear(c, user.user_id)
    return Cart(**await carts.view(user))


@router.post("/orders/preview")
async def preview(user: User) -> Preview:
    return Preview(**await orders.preview(user))


@router.post("/orders")
async def place(body: Confirmation, user: User) -> Placement:
    return Placement(**await orders.place(user, body.confirmation_id, body.accept_over_budget))


@router.get("/orders")
async def history(user: User) -> list[Order]:
    return [Order(**o) for o in await orders.history(user)]


@router.get("/orders/{order_id}")
async def track(order_id: str, user: User) -> Order:
    return Order(**await orders.track(user, order_id))


@router.post("/orders/{order_id}/cancel")
async def cancel(order_id: str, user: User) -> Order:
    return Order(**await orders.cancel(user, order_id))


@router.get("/orders/{order_id}/live")
async def live(order_id: str, user: User, request: Request) -> StreamingResponse:
    """Server-sent events: the order now, then again at every status change until it ends.

    The timeline is known in advance, so this sleeps until the next milestone. It wakes at least
    every 8 seconds to notice a cancellation, and stops before the platform's 300 second limit;
    EventSource reconnects by itself.
    """
    order = await orders.track(user, order_id)  # raises 404 before the stream starts

    async def events():
        current, last_status, started = order, None, datetime.now(UTC)
        while True:
            if current["status"] != last_status:
                last_status = current["status"]
                yield f"event: order\ndata: {Order(**current).model_dump_json()}\n\n"
            if last_status in ("DELIVERED", "CANCELLED"):
                yield "event: end\ndata: {}\n\n"
                return
            if await request.is_disconnected() or (datetime.now(UTC) - started).total_seconds() > 270:
                return
            upcoming = min(m["at"] for m in current["timeline"] if m["at"] > datetime.now(UTC)) if not current["cancelled_at"] else None
            wait = (upcoming - datetime.now(UTC)).total_seconds() + 0.05 if upcoming else 1
            await asyncio.sleep(max(0.05, min(wait, 8)))
            yield ": still here\n\n"
            current = await orders.track(user, order_id)

    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache, no-transform"})


@router.get("/usuals")
async def usuals(user: User) -> list[dict]:
    return json.loads(json.dumps(await orders.usuals(user), default=str))


@router.get("/suggestions")
async def suggest(user: User) -> dict:
    return await suggestions.for_user(user)
