"""Order lifecycle simulator: PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED.

Serverless functions cannot keep a background worker alive, so nothing "advances" an order.
The timeline is fixed when the order is placed and the status is a function of the clock.
"""

from datetime import datetime, timedelta

MILESTONES = (
    ("PLACED", "placed_at"),
    ("ACCEPTED", "accepted_at"),
    ("PREPARING", "preparing_at"),
    ("OUT_FOR_DELIVERY", "out_for_delivery_at"),
    ("DELIVERED", "delivered_at"),
)
ACCEPT_AFTER, PREPARE_AFTER = timedelta(seconds=25), timedelta(seconds=75)  # real time: a fair window to cancel
CANCELLABLE = ("PLACED", "ACCEPTED")


def schedule(placed_at: datetime, prep_minutes: int, travel_minutes: int, seconds_per_minute: float) -> dict:
    preparing = placed_at + PREPARE_AFTER
    leaving = preparing + timedelta(seconds=prep_minutes * seconds_per_minute)
    return {
        "placed_at": placed_at,
        "accepted_at": placed_at + ACCEPT_AFTER,
        "preparing_at": preparing,
        "out_for_delivery_at": leaving,
        "delivered_at": leaving + timedelta(seconds=max(1, travel_minutes) * seconds_per_minute),
    }


def status_at(order: dict, now: datetime) -> str:
    if order["cancelled_at"] is not None:
        return "CANCELLED"
    return [status for status, column in MILESTONES if order[column] <= now][-1] if order["placed_at"] <= now else "PLACED"


def next_change(order: dict, now: datetime) -> datetime | None:
    if order["cancelled_at"] is not None:
        return None
    return next((order[column] for _, column in MILESTONES if order[column] > now), None)
