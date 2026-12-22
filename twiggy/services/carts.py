"""The cart: one per user, one restaurant at a time, never containing something the user must not eat."""

import hashlib
import json

from .. import db
from ..domain.guardrails import HIGH_VALUE_LIMIT, normalise_allergens, unverifiable, violations
from ..errors import TwiggyError
from . import catalog
from .users import Profile

MAX_QUANTITY = 50


async def _items(connection, profile: Profile) -> list[dict]:
    rows = await connection.fetch(
        f"SELECT i.quantity, i.added_by, {catalog._DISH_COLUMNS} FROM cart_items i JOIN dishes d ON d.id = i.dish_id "
        "JOIN restaurants r ON r.id = d.restaurant_id WHERE i.user_id = $3::uuid ORDER BY i.added_at, d.id",
        profile.lat, profile.lng, profile.user_id,
    )  # fmt: skip
    return [dict(r) for r in rows]


async def _avoided(connection, profile: Profile) -> list[str]:
    extra = await connection.fetchval("SELECT avoid_allergens FROM carts WHERE user_id = $1::uuid", profile.user_id)
    return sorted({*profile.allergens, *(extra or [])})


def summarise(profile: Profile, items: list[dict], avoiding: list[str]) -> dict:
    total = sum(i["price"] * i["quantity"] for i in items)
    warnings = []
    if profile.budget and total > profile.budget:
        warnings.append(f"Total ₹{total} is ₹{total - profile.budget} over the user's usual budget of ₹{profile.budget}.")
    if total > HIGH_VALUE_LIMIT:
        warnings.append(f"Total is above ₹{HIGH_VALUE_LIMIT}: the user must confirm twice.")
    if unknown := unverifiable(avoiding):
        warnings.append(f"Menus do not label {', '.join(unknown)}, so Twiggy cannot check for it. Tell the user.")
    return {
        "restaurant_id": items[0]["restaurant_id"] if items else None,
        "restaurant": items[0]["restaurant"] if items else None,
        "items": [
            {
                "dish_id": i["dish_id"], "name": i["name"], "quantity": i["quantity"], "unit_price": i["price"],
                "line_total": i["price"] * i["quantity"], "spice_level": i["spice_level"], "veg_type": i["veg_type"],
                "allergens": i["allergens"], "added_by": i["added_by"],
            }
            for i in items
        ],
        "total": total,
        # The kitchen cooks in parallel, so the slowest dish decides, plus one ride.
        "eta_minutes": max((i["eta_minutes"] for i in items), default=None),
        "budget": profile.budget,
        "over_budget": bool(profile.budget and total > profile.budget),
        "avoiding_allergens": avoiding,
        "warnings": warnings,
    }  # fmt: skip


async def view(profile: Profile) -> dict:
    async with db.connect() as c:
        return summarise(profile, await _items(c, profile), await _avoided(c, profile))


async def add(
    profile: Profile, dish_id: str, quantity: int = 1, *, mode: str = "add", replaces_dish_id: str | None = None,
    start_new_cart: bool = False, avoid_allergens: list[str] | None = None, added_by: str = "",
) -> dict:  # fmt: skip
    """Add, set, swap or (quantity 0) remove a dish. Every check runs before anything is written."""
    if not 0 <= quantity <= MAX_QUANTITY or (quantity == 0 and mode != "set"):
        raise TwiggyError("INVALID_QUANTITY", f"Quantity must be 1 to {MAX_QUANTITY} (or 0 with mode 'set' to remove).")
    async with db.transaction() as c:
        await c.execute("INSERT INTO carts (user_id) VALUES ($1::uuid) ON CONFLICT DO NOTHING", profile.user_id)
        cart = await c.fetchrow("SELECT * FROM carts WHERE user_id = $1::uuid FOR UPDATE", profile.user_id)
        dish = await catalog.dish(c, profile, dish_id)
        dish_id = dish["dish_id"]

        if quantity == 0:
            await _remove(c, profile, dish_id, added_by)
        else:
            if dish["city"] != profile.city:
                raise TwiggyError(
                    "OUT_OF_DELIVERY_AREA",
                    f"{dish['restaurant']} is in {dish['city']}, but this user's address is in {profile.city}.",
                )
            if not dish["is_open"]:
                raise TwiggyError("RESTAURANT_CLOSED", f"{dish['restaurant']} is closed and cannot take orders.", 409)
            items = await _items(c, profile)
            avoiding = sorted(
                {*profile.allergens, *(() if start_new_cart else cart["avoid_allergens"]), *normalise_allergens(avoid_allergens or [])}
            )
            if reasons := violations(dish, profile.diet, avoiding):
                raise TwiggyError(
                    "BLOCKED_BY_PROFILE",
                    f"{dish['name']} was NOT added: {'; '.join(reasons)}. This rule cannot be overridden in chat. "
                    "Offer the user a safe alternative.",
                    409, dish_id=dish_id, reasons=reasons,
                )  # fmt: skip
            replaced = (replaces_dish_id or "").strip().upper()
            staying = [] if start_new_cart else [i for i in items if i["dish_id"] != replaced]
            other = next((i for i in staying if i["restaurant_id"] != dish["restaurant_id"]), None)
            if other:
                raise TwiggyError(
                    "DIFFERENT_RESTAURANT",
                    f"The cart already has food from {other['restaurant']}. An order comes from one restaurant. Ask the "
                    "user, then retry with start_new_cart=true to replace the cart.",
                    409,
                )
            # An allergy mentioned late still applies to what is already in the cart.
            for item in staying:
                if reasons := violations(item, profile.diet, avoiding):
                    raise TwiggyError(
                        "BLOCKED_BY_PROFILE",
                        f"{item['name']} is already in the cart but {'; '.join(reasons)}. Remove it first (quantity 0, mode 'set').",
                        409, dish_id=item["dish_id"], reasons=reasons,
                    )  # fmt: skip
            if replaced and replaced not in {i["dish_id"] for i in items}:
                raise TwiggyError("NOT_IN_CART", f"{replaced} is not in the cart, so it cannot be replaced.", 404)

            if start_new_cart:
                await c.execute("DELETE FROM cart_items WHERE user_id = $1::uuid", profile.user_id)
            elif replaced:
                await c.execute("DELETE FROM cart_items WHERE user_id = $1::uuid AND dish_id = $2", profile.user_id, replaced)
            await c.execute(
                "INSERT INTO cart_items (user_id, dish_id, added_by, quantity) VALUES ($1::uuid, $2, $3, $4) "
                "ON CONFLICT (user_id, dish_id, added_by) DO UPDATE SET quantity = least($5::int, EXCLUDED.quantity + "
                "CASE WHEN $6 THEN cart_items.quantity ELSE 0 END)",
                profile.user_id, dish_id, added_by, quantity, MAX_QUANTITY, mode == "add",
            )  # fmt: skip
            await c.execute(
                "UPDATE carts SET restaurant_id = $2, avoid_allergens = $3, updated_at = now() WHERE user_id = $1::uuid",
                profile.user_id, dish["restaurant_id"], [a for a in avoiding if a not in profile.allergens],
            )  # fmt: skip
        return summarise(profile, await _items(c, profile), await _avoided(c, profile))


async def _remove(connection, profile: Profile, dish_id: str, added_by: str) -> None:
    # The owner may remove anything; a group guest only what they added.
    deleted = await connection.fetch(
        "DELETE FROM cart_items WHERE user_id = $1::uuid AND dish_id = $2 AND ($3 = '' OR added_by = $3) RETURNING 1",
        profile.user_id, dish_id, added_by,
    )  # fmt: skip
    if not deleted:
        raise TwiggyError("NOT_IN_CART", f"{dish_id} is not in the cart.", 404)
    if not await connection.fetchval("SELECT 1 FROM cart_items WHERE user_id = $1::uuid LIMIT 1", profile.user_id):
        await clear(connection, profile.user_id)


async def clear(connection, user_id: str) -> None:
    await connection.execute("DELETE FROM cart_items WHERE user_id = $1::uuid", user_id)
    await connection.execute(
        "UPDATE carts SET restaurant_id = NULL, avoid_allergens = '{}', updated_at = now() WHERE user_id = $1::uuid", user_id
    )


async def checked(connection, profile: Profile) -> tuple[dict, list[dict], str]:
    """Re-run every rule on the whole cart. Used by preview_order and again by place_order."""
    items, avoiding = await _items(connection, profile), await _avoided(connection, profile)
    if not items:
        raise TwiggyError("CART_EMPTY", "The cart is empty. Add a dish first.")
    if not items[0]["is_open"]:
        raise TwiggyError("RESTAURANT_CLOSED", f"{items[0]['restaurant']} has closed and cannot take orders.", 409)
    if items[0]["city"] != profile.city:
        raise TwiggyError("OUT_OF_DELIVERY_AREA", f"{items[0]['restaurant']} does not deliver to {profile.city}.")
    for item in items:
        if reasons := violations(item, profile.diet, avoiding):
            raise TwiggyError(
                "BLOCKED_BY_PROFILE", f"{item['name']} cannot be ordered: {'; '.join(reasons)}. Remove it first.",
                409, dish_id=item["dish_id"], reasons=reasons,
            )  # fmt: skip
    shown = [[i["dish_id"], i["added_by"], i["quantity"], i["price"]] for i in items]
    fingerprint = hashlib.sha256(
        json.dumps([sorted(shown), profile.address_line, profile.lat, profile.lng]).encode()
    ).hexdigest()
    return summarise(profile, items, avoiding), items, fingerprint
