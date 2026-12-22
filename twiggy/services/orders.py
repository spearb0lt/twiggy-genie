"""Preview -> confirm -> place, then tracking and cancellation.

place_order needs a confirmation id that only preview_order can mint. The id is bound to the
user and to a fingerprint of the exact cart, prices and address they were shown; it expires,
works once, and for an unusual order has to be exchanged for a second one. A model can be talked
into claiming "the user already approved". It cannot make up a row in this table.
"""

import secrets
from datetime import UTC, datetime, timedelta

from .. import db
from ..config import settings
from ..domain import lifecycle
from ..domain.guardrails import km_between, second_yes_reasons
from ..errors import TwiggyError
from . import carts
from .users import Profile


async def _mint(connection, profile: Profile, fingerprint: str, total: int, stage: int) -> dict:
    confirmation_id = f"cnf_{secrets.token_urlsafe(18)}"
    expires_at = datetime.now(UTC) + timedelta(seconds=settings().confirmation_ttl_seconds)
    await connection.execute(
        "INSERT INTO confirmations (id, user_id, fingerprint, total, stage, expires_at) VALUES ($1, $2::uuid, $3, $4, $5, $6)",
        confirmation_id, profile.user_id, fingerprint, total, stage, expires_at,
    )  # fmt: skip
    return {"confirmation_id": confirmation_id, "expires_at": expires_at}


async def _second_yes(connection, profile: Profile, total: int) -> list[str]:
    """The facts behind `second_yes_reasons`: recent spending, and where the device is if it told us lately."""
    past = await connection.fetch(
        "SELECT total FROM orders WHERE user_id = $1::uuid AND cancelled_at IS NULL ORDER BY placed_at DESC LIMIT 10", profile.user_id
    )
    here = await connection.fetchrow(
        "SELECT lat, lng FROM device_locations WHERE user_id = $1::uuid AND seen_at > now() - interval '30 minutes'", profile.user_id
    )
    away = km_between(here["lat"], here["lng"], profile.lat, profile.lng) if here else None
    return second_yes_reasons(total, [r["total"] for r in past], away, profile.address_line)


async def _already_coming(connection, profile: Profile, items: list[dict]) -> str | None:
    """An undelivered order with exactly these dishes: most likely this one is a repeat by mistake."""
    return await connection.fetchval(
        "SELECT o.id FROM orders o JOIN order_items i ON i.order_id = o.id "
        "WHERE o.user_id = $1::uuid AND o.cancelled_at IS NULL AND o.delivered_at > now() GROUP BY o.id "
        "HAVING array_agg(i.dish_id || ' x' || i.quantity ORDER BY i.dish_id, i.quantity) = $2::text[] ORDER BY o.placed_at DESC LIMIT 1",
        profile.user_id, [f"{d} x{q}" for d, q in sorted((i["dish_id"], i["quantity"]) for i in items)],
    )  # fmt: skip


async def preview(profile: Profile, max_total: int | None = None) -> dict:
    async with db.transaction() as c:
        cart, items, fingerprint = await carts.checked(c, profile)
        if max_total is not None and cart["total"] > max_total:
            raise TwiggyError(
                "OVER_STATED_LIMIT",
                f"The cart is ₹{cart['total']}, above the ₹{max_total} limit the user gave. Pick something cheaper or ask them.",
                409, total=cart["total"], max_total=max_total,
            )  # fmt: skip
        if twin := await _already_coming(c, profile, items):
            cart["warnings"].append(f"The same order ({twin}) is already on its way.")
        reasons = await _second_yes(c, profile, cart["total"])
        # Only the newest preview can be confirmed.
        await c.execute(
            "UPDATE confirmations SET expires_at = now() WHERE user_id = $1::uuid AND used_at IS NULL AND expires_at > now()",
            profile.user_id,
        )
        minted = await _mint(c, profile, fingerprint, cart["total"], stage=1)
    return {
        **minted, "cart": cart, "deliver_to": profile.address_line,
        "needs_second_confirmation": bool(reasons), "second_confirmation_reasons": reasons,
    }  # fmt: skip


async def place(profile: Profile, confirmation_id: str, accept_over_budget: bool = False) -> dict:
    now = datetime.now(UTC)
    async with db.transaction() as c:
        # The row lock makes a double click (or a retrying client) place one order, not two.
        row = await c.fetchrow(
            "SELECT * FROM confirmations WHERE id = $1 AND user_id = $2::uuid FOR UPDATE", confirmation_id, profile.user_id
        )
        if row is None:
            raise TwiggyError("CONFIRMATION_INVALID", "Unknown confirmation id. Call preview_order and ask the user first.", 403)
        if row["used_at"]:
            order_id = await c.fetchval("SELECT id FROM orders WHERE confirmation_id = $1", confirmation_id)
            raise TwiggyError("CONFIRMATION_USED", "This confirmation was already used. No new order was placed.", 409, order_id=order_id)
        if row["expires_at"] <= now:
            raise TwiggyError("CONFIRMATION_EXPIRED", "This confirmation has expired. Preview again and ask the user again.", 409)
        await c.fetchrow("SELECT 1 FROM carts WHERE user_id = $1::uuid FOR UPDATE", profile.user_id)
        cart, items, fingerprint = await carts.checked(c, profile)
        if fingerprint != row["fingerprint"]:
            raise TwiggyError("CART_CHANGED", "The cart or address changed after the preview. Preview again and ask the user again.", 409)
        if cart["over_budget"] and row["stage"] == 1 and not accept_over_budget:
            raise TwiggyError(
                "OVER_BUDGET",
                f"₹{cart['total']} is over the user's budget of ₹{cart['budget']}. Ask whether that is fine; only if they agree, "
                "retry with accept_over_budget=true.",
                409, total=cart["total"], budget=cart["budget"],
            )  # fmt: skip
        await c.execute("UPDATE confirmations SET used_at = now() WHERE id = $1", confirmation_id)

        if row["stage"] == 1 and (reasons := await _second_yes(c, profile, cart["total"])):
            minted = await _mint(c, profile, fingerprint, cart["total"], stage=2)
            return {
                "status": "NEEDS_SECOND_CONFIRMATION", "order": None, **minted, "second_confirmation_reasons": reasons,
                "message": f"NOT placed, because {'; and '.join(reasons)}. Stop here and end your turn: tell the user why, and ask them to "
                "confirm once more. Their earlier yes does not count. Call place_order with this new confirmation id only after their next message says yes.",
            }  # fmt: skip

        prep = max(i["prep_minutes"] for i in items)
        timeline = lifecycle.schedule(now, prep, items[0]["travel_minutes"], settings().sim_seconds_per_minute)
        order_id = f"TWG-{secrets.token_hex(4).upper()}"
        await c.execute(
            "INSERT INTO orders (id, user_id, restaurant_id, confirmation_id, total, address_line, eta_minutes, placed_at, "
            "accepted_at, preparing_at, out_for_delivery_at, delivered_at) "
            "VALUES ($1, $2::uuid, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12)",
            order_id, profile.user_id, cart["restaurant_id"], confirmation_id, cart["total"], profile.address_line,
            cart["eta_minutes"], *timeline.values(),
        )  # fmt: skip
        await c.executemany(
            "INSERT INTO order_items (order_id, dish_id, added_by, dish_name, price, quantity) VALUES ($1, $2, $3, $4, $5, $6)",
            [(order_id, i["dish_id"], i["added_by"], i["name"], i["price"], i["quantity"]) for i in items],
        )
        await carts.clear(c, profile.user_id)
        order = await _load(c, profile, order_id)
    return {"status": "PLACED", "order": order, "confirmation_id": None, "expires_at": None, "message": f"Order {order_id} placed."}


async def _load(connection, profile: Profile, order_id: str | None) -> dict:
    """One of *this user's* orders: by id, or the latest. Someone else's id looks like a missing one."""
    row = await connection.fetchrow(
        "SELECT o.*, r.name AS restaurant FROM orders o JOIN restaurants r ON r.id = o.restaurant_id "
        "WHERE o.user_id = $1::uuid AND ($2::text IS NULL OR o.id = $2) ORDER BY o.placed_at DESC LIMIT 1",
        profile.user_id, order_id.strip().upper() if order_id else None,
    )  # fmt: skip
    if row is None:
        raise TwiggyError("ORDER_NOT_FOUND", "No such order for this user.", 404)
    items = await connection.fetch(
        "SELECT dish_id, dish_name AS name, quantity, price AS unit_price, added_by FROM order_items WHERE order_id = $1", row["id"]
    )
    return present(dict(row), [dict(i) for i in items], datetime.now(UTC))


def present(row: dict, items: list[dict], now: datetime) -> dict:
    status = lifecycle.status_at(row, now)
    remaining = (row["delivered_at"] - now).total_seconds() / settings().sim_seconds_per_minute
    return {
        "order_id": row["id"], "status": status, "restaurant": row["restaurant"], "restaurant_id": row["restaurant_id"],
        "items": items, "total": row["total"], "deliver_to": row["address_line"],
        "eta_minutes": 0 if status in ("DELIVERED", "CANCELLED") else min(row["eta_minutes"], max(1, round(remaining))),
        "timeline": [
            {"status": name, "at": row[column], "done": row[column] <= (row["cancelled_at"] or now)}
            for name, column in lifecycle.MILESTONES
        ],
        "cancelled_at": row["cancelled_at"], "can_cancel": status in lifecycle.CANCELLABLE,
    }  # fmt: skip


async def track(profile: Profile, order_id: str | None = None) -> dict:
    async with db.connect() as c:
        return await _load(c, profile, order_id)


async def cancel(profile: Profile, order_id: str | None = None) -> dict:
    async with db.transaction() as c:
        order = await _load(c, profile, order_id)
        # The rule is in the WHERE clause, so it is decided atomically by the database clock.
        cancelled = await c.fetchval(
            "UPDATE orders SET cancelled_at = now() WHERE id = $1 AND cancelled_at IS NULL AND preparing_at > now() RETURNING id",
            order["order_id"],
        )
        if not cancelled:
            raise TwiggyError(
                "CANNOT_CANCEL", f"Order {order['order_id']} is {order['status']}; it can only be cancelled before cooking starts.",
                409, order_status=order["status"],
            )  # fmt: skip
        return await _load(c, profile, order["order_id"])


async def history(profile: Profile, limit: int = 20) -> list[dict]:
    async with db.connect() as c:
        ids = await c.fetch(
            "SELECT id FROM orders WHERE user_id = $1::uuid ORDER BY placed_at DESC LIMIT $2", profile.user_id, limit
        )
        return [await _load(c, profile, r["id"]) for r in ids]


async def usuals(profile: Profile, limit: int = 5) -> list[dict]:
    """Preference memory: what this user orders most, with recent orders weighing more."""
    async with db.connect() as c:
        rows = await c.fetch(
            "SELECT i.dish_id, i.dish_name AS name, r.id AS restaurant_id, r.name AS restaurant, r.cuisine, r.is_open, "
            "count(*)::int AS times_ordered, round(avg(i.quantity))::int AS usual_quantity, max(o.placed_at) AS last_ordered "
            "FROM orders o JOIN order_items i ON i.order_id = o.id JOIN restaurants r ON r.id = o.restaurant_id "
            "WHERE o.user_id = $1::uuid AND o.cancelled_at IS NULL AND i.added_by = '' "
            "GROUP BY i.dish_id, i.dish_name, r.id "
            "ORDER BY sum(exp(-extract(epoch FROM now() - o.placed_at) / (30 * 86400))) DESC, max(o.placed_at) DESC LIMIT $2",
            profile.user_id, limit,
        )  # fmt: skip
    return [dict(r) for r in rows]
