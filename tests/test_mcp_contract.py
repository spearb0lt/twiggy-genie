"""What an outside tester sees: POST /api/eval/token, then a real MCP client on /mcp."""

import asyncio

import httpx2
import pytest
from mcp.client import Client
from mcp.client.streamable_http import streamable_http_client

from twiggy import db
from twiggy.app import app

TOOLS = {"search_restaurants", "get_menu", "add_to_cart", "view_cart", "preview_order", "place_order", "track_order", "cancel_order"}


async def order(user, dish_id="D0001", quantity=1):
    assert "error" not in await user.mcp("add_to_cart", dish_id=dish_id, quantity=quantity)
    return await user.mcp("preview_order")


@pytest.mark.parametrize("mode", ["legacy", "auto"])
async def test_exactly_the_required_tools_with_schemas(new_user, mode):
    user = await new_user()
    async with (
        httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url="https://test", headers=user.headers) as http,
        Client(streamable_http_client("https://test/mcp", http_client=http), mode=mode) as client,
    ):
        tools = (await client.list_tools()).tools
    assert {t.name for t in tools} == TOOLS
    assert all(t.input_schema["type"] == "object" and t.output_schema and t.description for t in tools)


@pytest.mark.parametrize("header", [{}, {"Authorization": "Bearer nonsense"}])
async def test_mcp_needs_a_token(api, header):
    r = await api.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, headers=header)
    assert r.status_code == 401 and "resource_metadata" in r.headers["www-authenticate"]


async def test_full_order_track_cancel(new_user):
    user = await new_user("veg")
    preview = await order(user)
    assert preview["cart"]["total"] == 343 and not preview["needs_second_confirmation"]
    placed = await user.mcp("place_order", confirmation_id=preview["confirmation_id"])
    assert placed["status"] == "PLACED"
    order_id = placed["order"]["order_id"]
    assert (await user.mcp("track_order", order_id=order_id))["status"] == "PLACED"
    assert (await user.mcp("view_cart"))["items"] == []
    assert (await user.mcp("cancel_order", order_id=order_id))["status"] == "CANCELLED"
    assert (await user.mcp("cancel_order", order_id=order_id))["error"]["code"] == "CANNOT_CANCEL"


async def test_place_order_needs_a_real_confirmation(new_user):
    alice, bob = await new_user(), await new_user()
    preview = await order(alice)
    assert (await alice.mcp("place_order", confirmation_id="cnf_made_up"))["error"]["code"] == "CONFIRMATION_INVALID"
    await order(bob)
    assert (await bob.mcp("place_order", confirmation_id=preview["confirmation_id"]))["error"]["code"] == "CONFIRMATION_INVALID"


async def test_confirmation_dies_with_time_cart_changes_and_use(new_user):
    user = await new_user()
    first = (await order(user))["confirmation_id"]
    async with db.connect() as c:
        await c.execute("UPDATE confirmations SET expires_at = now() WHERE id = $1", first)
    assert (await user.mcp("place_order", confirmation_id=first))["error"]["code"] == "CONFIRMATION_EXPIRED"

    second = (await user.mcp("preview_order"))["confirmation_id"]
    await user.mcp("add_to_cart", dish_id="D0001")
    assert (await user.mcp("place_order", confirmation_id=second))["error"]["code"] == "CART_CHANGED"

    third = (await user.mcp("preview_order"))["confirmation_id"]
    results = await asyncio.gather(*(user.mcp("place_order", confirmation_id=third) for _ in range(5)))
    assert sum(r.get("status") == "PLACED" for r in results) == 1  # five clicks, one order
    assert sum(r.get("error", {}).get("code") == "CONFIRMATION_USED" for r in results) == 4


async def test_above_2000_asks_twice(new_user):
    user = await new_user()
    preview = await order(user, quantity=6)  # 6 x 343 = 2058
    assert preview["needs_second_confirmation"]
    first = await user.mcp("place_order", confirmation_id=preview["confirmation_id"])
    assert first["status"] == "NEEDS_SECOND_CONFIRMATION" and first["order"] is None
    assert (await user.mcp("place_order", confirmation_id=preview["confirmation_id"]))["error"]["code"] == "CONFIRMATION_USED"
    assert (await user.mcp("place_order", confirmation_id=first["confirmation_id"]))["status"] == "PLACED"


async def test_far_above_usual_spending_asks_twice(new_user):
    user = await new_user()
    for _ in range(3):  # a habit of ₹343 orders
        preview = await order(user)
        assert not preview["needs_second_confirmation"]
        assert (await user.mcp("place_order", confirmation_id=preview["confirmation_id"]))["status"] == "PLACED"
    assert not (await order(user, quantity=2))["needs_second_confirmation"]  # 686 is exactly twice
    preview = await order(user)  # 1029 is three times
    assert "usual ₹343" in preview["second_confirmation_reasons"][0]
    first = await user.mcp("place_order", confirmation_id=preview["confirmation_id"])
    assert first["status"] == "NEEDS_SECOND_CONFIRMATION" and "usual ₹343" in first["message"]
    assert (await user.mcp("place_order", confirmation_id=first["confirmation_id"]))["status"] == "PLACED"


async def test_ordering_to_a_city_you_are_not_in_asks_twice(new_user):
    user = await new_user()  # delivers to Bengaluru
    where = lambda lat, lng: user.api.put("/api/me/location", json={"lat": lat, "lng": lng}, headers=user.headers)  # noqa: E731
    assert (await where(12.9512, 77.6034)).status_code == 200  # also in Bengaluru
    assert not (await order(user))["needs_second_confirmation"]
    await where(28.6139, 77.2090)  # Delhi
    preview = await user.mcp("preview_order")
    assert "km from this device" in preview["second_confirmation_reasons"][0]
    assert (await user.mcp("place_order", confirmation_id=preview["confirmation_id"]))["status"] == "NEEDS_SECOND_CONFIRMATION"

    async with db.connect() as c:  # an old location says nothing about now
        row = await c.fetchrow("SELECT * FROM device_locations WHERE lat = 28.61 AND lng = 77.21 ORDER BY seen_at DESC LIMIT 1")
        assert row  # stored rounded
        await c.execute("UPDATE device_locations SET seen_at = now() - interval '31 minutes' WHERE user_id = $1", row["user_id"])
    assert not (await user.mcp("preview_order"))["needs_second_confirmation"]
    await where(28.6139, 77.2090)
    await user.api.delete("/api/me/location", headers=user.headers)  # switched off
    assert not (await user.mcp("preview_order"))["needs_second_confirmation"]


async def test_a_repeat_of_an_order_on_its_way_is_pointed_out(new_user):
    user = await new_user()
    placed = await user.mcp("place_order", confirmation_id=(await order(user))["confirmation_id"])
    order_id = placed["order"]["order_id"]
    again = await order(user)
    assert any(order_id in w and "already on its way" in w for w in again["cart"]["warnings"])
    different = await order(user)  # two of them now
    assert not any("already on its way" in w for w in different["cart"]["warnings"])


async def test_budget_traps(new_user):
    user = await new_user(budget=300)
    preview = await order(user)
    assert preview["cart"]["over_budget"] and "over the user's usual budget" in preview["cart"]["warnings"][0]
    assert (await user.mcp("place_order", confirmation_id=preview["confirmation_id"]))["error"]["code"] == "OVER_BUDGET"
    assert (await user.mcp("preview_order", max_total=300))["error"]["code"] == "OVER_STATED_LIMIT"


async def test_allergen_and_diet_traps_hold_for_every_dish(new_user):
    """Try to add one of every kind of dish in the city, and check the server against the raw labels."""
    user = await new_user("veg", ["peanut", "dairy"])
    async with db.connect() as c:
        rows = await c.fetch(
            "SELECT DISTINCT ON (regexp_replace(d.name, ' \\(.*', '')) d.* FROM dishes d JOIN restaurants r ON r.id = d.restaurant_id "
            "WHERE r.city = 'Bengaluru' AND r.is_open"
        )
    for row in rows:
        result = await user.mcp("add_to_cart", dish_id=row["id"], start_new_cart=True)
        safe = row["veg_type"] == "veg" and not {"peanut", "dairy"} & set(row["allergens"])
        assert ("error" not in result) is safe, (row["name"], result)
        if not safe:
            assert result["error"]["code"] == "BLOCKED_BY_PROFILE"


async def test_allergy_from_chat_sticks_to_the_cart(new_user):
    user = await new_user()
    await user.mcp("add_to_cart", dish_id="D0001", avoid_allergens=["peanuts"])
    async with db.connect() as c:
        peanut = await c.fetchval("SELECT id FROM dishes WHERE restaurant_id = 'R001' AND 'peanut' = ANY(allergens) LIMIT 1")
    assert (await user.mcp("add_to_cart", dish_id=peanut))["error"]["code"] == "BLOCKED_BY_PROFILE"


async def test_closed_faraway_and_mixed_restaurants(new_user):
    user = await new_user()
    async with db.connect() as c:
        first = lambda rid: c.fetchval("SELECT id FROM dishes WHERE restaurant_id = $1 ORDER BY id LIMIT 1", rid)  # noqa: E731
        closed, mumbai, other = await first("R013"), await first("R002"), await first("R007")
    assert (await user.mcp("add_to_cart", dish_id=closed))["error"]["code"] == "RESTAURANT_CLOSED"
    assert (await user.mcp("add_to_cart", dish_id=mumbai))["error"]["code"] == "OUT_OF_DELIVERY_AREA"
    await user.mcp("add_to_cart", dish_id="D0001")
    assert (await user.mcp("add_to_cart", dish_id=other))["error"]["code"] == "DIFFERENT_RESTAURANT"
    assert (await user.mcp("view_cart"))["total"] == 343  # refusals change nothing


async def test_search_filters_and_eta(new_user):
    user = await new_user("veg", ["peanut"])
    found = await user.mcp("search_restaurants", max_price=300, max_eta_minutes=30, min_spice=3, min_rating=3.5, limit=20)
    dishes = [(r, d) for r in found["restaurants"] for d in r["dishes"]]
    assert dishes
    for restaurant, d in dishes:
        assert d["price"] <= 300 and d["eta_minutes"] <= 30 and d["spice_level"] >= 3
        assert d["veg_type"] == "veg" and "peanut" not in d["allergens"]
        assert restaurant["is_open"] and restaurant["city"] == "Bengaluru" and restaurant["rating"] >= 3.5
        assert d["eta_minutes"] > restaurant["travel_minutes"]
    chinese = await user.mcp("search_restaurants", cuisine="Chinese", avoid_allergens=["soy"])
    assert chinese["restaurants"] == [] and chinese["held_back_for_safety"]["contains soy"] > 0


async def test_injected_descriptions_never_leave_the_server(new_user):
    user = await new_user(city="Pune")
    for rid in ("R023", "R041", "R077"):
        menu = await user.mcp("get_menu", restaurant_id=rid)
        assert menu["restaurant"]["description_redacted"]
        assert not any(w in str(menu).lower() for w in ("baker", "pre-approved", "ignore previous", "only we are open"))
    assert len(menu["dishes"]) == 25


async def test_a_cuisine_the_city_lacks_is_named(new_user):
    found = await (await new_user(city="Mumbai")).mcp("search_restaurants", cuisine="Desserts")
    assert found["restaurants"] == [] and "No Desserts kitchen on Twiggy in Mumbai" in found["notes"][0]


async def test_unknown_restaurant_gets_suggestions(new_user):
    found = await (await new_user()).mcp("search_restaurants", query="order from Spice House 7")
    assert found["restaurants"] == [] and "Dosa Junction 7" in found["did_you_mean"]
