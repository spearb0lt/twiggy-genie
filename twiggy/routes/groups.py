"""Group orders: friends open a link and add dishes to the host's cart. Only the host can order.

The host's guardrails apply to every dish, whoever adds it, and a friend's own diet and
allergies apply on top. The link gives access to this one cart and nothing else.
"""

import re
import secrets
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from .. import db
from ..config import settings
from ..domain.guardrails import DIETS, normalise_allergens, violations
from ..errors import TwiggyError
from ..mcp_models import Cart
from ..security import limit
from ..services import carts, catalog, users
from .deps import User, client_ip

router = APIRouter(prefix="/api/group")


class GuestItem(BaseModel):
    guest_name: str = Field(min_length=1, max_length=30)
    dish_id: str = Field(max_length=10)
    quantity: int = Field(default=1, ge=0, le=10)
    diet: str = "nonveg"
    allergens: list[str] = Field(default=[], max_length=10)


@router.post("", status_code=201)
async def open_group(user: User) -> dict:
    if not (await carts.view(user))["items"]:
        raise TwiggyError("CART_EMPTY", "Add one dish first, so your friends know which restaurant to pick from.")
    code = secrets.token_urlsafe(9)
    async with db.transaction() as c:
        await c.execute("DELETE FROM group_links WHERE user_id = $1::uuid", user.user_id)
        await c.execute("INSERT INTO group_links VALUES ($1, $2::uuid, $3)", code, user.user_id, datetime.now(UTC) + timedelta(hours=3))
    return {"code": code, "url": f"{settings().base_url}/g/{code}"}


async def _host(code: str) -> users.Profile:
    async with db.connect() as c:
        host = await c.fetchval("SELECT user_id FROM group_links WHERE code = $1 AND expires_at > now()", code)
    if host is None:
        raise TwiggyError("GROUP_CLOSED", "This group order has ended. Ask your friend for a new link.", 404)
    return await users.load(host)


@router.get("/{code}")
async def view_group(code: str) -> dict:
    host = await _host(code)
    cart = await carts.view(host)
    menu = await catalog.menu(host, cart["restaurant_id"], only_suitable=True) if cart["items"] else None
    items = [{k: i[k] for k in ("dish_id", "name", "quantity", "added_by", "unit_price")} for i in cart["items"]]
    # The host's address, budget and profile stay private; friends see the menu and the shared items.
    return {
        "host": "Your friend" if host.name == "Guest" else host.name, "restaurant": cart["restaurant"], "items": items, "total": cart["total"],
        "dishes": menu["dishes"] if menu else [],
    }  # fmt: skip


@router.post("/{code}/items")
async def guest_adds(code: str, body: GuestItem, request: Request) -> dict:
    await limit(f"group:{client_ip(request)}", 60, 300)
    host = await _host(code)
    name = re.sub(r"[^\w .'-]", "", body.guest_name).strip() or "Friend"
    if body.quantity:
        async with db.connect() as c:
            dish = await catalog.dish(c, host, body.dish_id)
        diet = body.diet if body.diet in DIETS else "veg"
        if reasons := violations(dish, diet, normalise_allergens(body.allergens)):
            raise TwiggyError("BLOCKED_BY_PROFILE", f"{dish['name']} is not right for you: {'; '.join(reasons)}.", 409)
    Cart(**await carts.add(host, body.dish_id, body.quantity, mode="set", added_by=name))
    return await view_group(code)
