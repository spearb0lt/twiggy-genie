"""Search and menus. SQL applies the hard filters; Python matches text and applies the guardrails,
because we want to report *why* something was held back, not silently hide it."""

import re
from difflib import SequenceMatcher

from .. import db
from ..domain import nlu
from ..domain.guardrails import normalise_allergens, violations
from ..domain.untrusted import clean_description
from ..errors import TwiggyError
from .users import Profile

_DISH_COLUMNS = """
    d.id AS dish_id, d.name, d.veg_type, d.jain_friendly, d.spice_level, d.allergens, d.price, d.prep_minutes, d.rating,
    r.id AS restaurant_id, r.name AS restaurant, r.cuisine, r.city, r.rating AS restaurant_rating, r.is_open,
    travel_minutes(r.lat, r.lng, $1, $2) AS travel_minutes,
    d.prep_minutes + travel_minutes(r.lat, r.lng, $1, $2) AS eta_minutes
"""
_FROM = "FROM dishes d JOIN restaurants r ON r.id = d.restaurant_id"


def dish_card(row: dict) -> dict:
    keys = ("dish_id", "name", "price", "eta_minutes", "spice_level", "veg_type", "jain_friendly", "allergens", "rating")
    return {k: row[k] for k in keys}


def _name_score(query: str, name: str) -> float:
    """Similarity of a typed restaurant name to a real one; a matching number counts for a lot."""
    q, n = query.lower(), name.lower()
    score = SequenceMatcher(None, q, n).ratio()
    q_number, n_number = re.findall(r"\d+", q), re.findall(r"\d+", n)
    if q_number and q_number == n_number:
        score += 0.25
    elif q_number:
        score -= 0.1
    return score


def match_restaurant(query: str, names: dict[str, str]) -> tuple[str | None, list[str]]:
    """(id if the name clearly exists, otherwise the closest real names)."""
    wanted = re.sub(r"[^a-z0-9 ]", "", query.lower()).strip()
    for rid, name in names.items():
        # Exact, or the full name without its number ("Dosa Point") when that is unambiguous.
        if wanted == name.lower():
            return rid, []
    without_number = [rid for rid, name in names.items() if re.sub(r" \d+$", "", name.lower()) == wanted]
    if len(without_number) == 1:
        return without_number[0], []
    ranked = sorted(names.items(), key=lambda item: -_name_score(wanted, item[1]))
    return None, [name for _, name in ranked[:3]]


def _matches_terms(terms: list[str], row: dict, need=all) -> bool:
    words = re.findall(r"[a-z]+", row["name"].lower())
    return need(any(w == t or (len(t) > 3 and w.startswith(t)) for w in words) for t in terms)


async def search(
    profile: Profile, *, query: str = "", cuisine: str | None = None, veg_only: bool = False, max_price: int | None = None,
    min_rating: float | None = None, max_eta_minutes: int | None = None, min_spice: int | None = None,
    max_spice: int | None = None, avoid_allergens: list[str] | None = None, sort_by: str = "best", limit: int = 5,
) -> dict:  # fmt: skip
    # Free text from any client is read with the same parser Genie uses; explicit filters win.
    slots = nlu.parse(query)
    cuisine = cuisine or slots.cuisine
    max_price = max_price if max_price is not None else slots.max_price
    max_eta_minutes = max_eta_minutes if max_eta_minutes is not None else slots.max_eta
    min_spice = min_spice if min_spice is not None else slots.min_spice
    max_spice = max_spice if max_spice is not None else slots.max_spice
    allergens = sorted({*profile.allergens, *normalise_allergens(avoid_allergens or []), *slots.avoid})
    diet = "jain" if slots.jain and profile.diet != "jain" else profile.diet
    if (veg_only or slots.veg) and diet in ("nonveg", "eggetarian"):
        diet = "veg"

    async with db.connect() as c:
        rows = await c.fetch(
            f"""SELECT {_DISH_COLUMNS}, r.description, r.open_hours, r.price_band {_FROM}
            WHERE r.city = $3
              AND ($4::text IS NULL OR lower(r.cuisine) = lower($4))
              AND ($5::int IS NULL OR d.price <= $5)
              AND ($6::float8 IS NULL OR r.rating >= $6)
              AND ($7::int IS NULL OR d.prep_minutes + travel_minutes(r.lat, r.lng, $1, $2) <= $7)
              AND ($8::int IS NULL OR d.spice_level >= $8)
              AND ($9::int IS NULL OR d.spice_level <= $9)""",
            profile.lat, profile.lng, profile.city, cuisine, max_price, min_rating, max_eta_minutes, min_spice, max_spice,
        )  # fmt: skip
        kitchens = await c.fetch("SELECT id, name, cuisine FROM restaurants WHERE city = $1", profile.city)
    names = {k["id"]: k["name"] for k in kitchens}
    rows = [dict(r) for r in rows]
    notes: list[str] = []
    if cuisine and not any(k["cuisine"].lower() == cuisine.lower() for k in kitchens):
        # Told only "0 results", a model once offered biryani as a sweet.
        notes.append(f"No {cuisine} kitchen on Twiggy in {profile.city}. Say so plainly, and do not call any other dish {cuisine}.")

    did_you_mean: list[str] = []
    exact_match = True
    if slots.restaurant:
        rid, did_you_mean = match_restaurant(slots.restaurant, names)
        if rid:
            rows = [r for r in rows if r["restaurant_id"] == rid]
        else:
            rows = []
            notes.append(
                f"No restaurant called '{slots.restaurant.title()}' in {profile.city}. Tell the user, and ask which of "
                f"these they meant: {', '.join(did_you_mean)}."
            )
    if slots.terms:
        matching = [r for r in rows if _matches_terms(slots.terms, r)]
        if not matching and rows and not did_you_mean:
            matching = [r for r in rows if _matches_terms(slots.terms, r, need=any)]
            exact_match = False
            notes.append(
                f"No '{' '.join(slots.terms)}' with these filters in {profile.city}. "
                + ("These are only similar: tell the user, and ask before adding one." if matching else "Tell the user.")
            )
        rows = matching
    elif query.strip() and not slots.has_preference and not slots.is_vague and not slots.is_usual:
        # Words we do not know, e.g. "sushi": say so instead of returning unrelated food.
        rows = []
        notes.append(f"Nothing on Twiggy in {profile.city} matches '{query.strip()[:60]}'.")

    open_rows = [r for r in rows if r["is_open"]]
    closed = sorted({r["restaurant"] for r in rows if not r["is_open"]})
    safe, held_back = [], {}
    for row in open_rows:
        if reasons := violations(row, diet, allergens):
            for reason in reasons:
                held_back[reason] = held_back.get(reason, 0) + 1
        else:
            safe.append(row)

    order = {
        "best": lambda r: (-(r["rating"] + 0.4 * r["restaurant_rating"] - r["eta_minutes"] / 60), r["price"]),
        "price": lambda r: (r["price"], -r["rating"]),
        "eta": lambda r: (r["eta_minutes"], -r["rating"]),
        "rating": lambda r: (-r["rating"], r["eta_minutes"]),
    }
    safe.sort(key=order["eta" if slots.fast and sort_by == "best" else sort_by])

    results: dict[str, dict] = {}
    for row in safe:
        entry = results.get(row["restaurant_id"])
        if entry is None:
            if len(results) == limit:
                continue
            entry = results[row["restaurant_id"]] = _restaurant_card(row) | {"dishes": []}
        if len(entry["dishes"]) < 3:
            entry["dishes"].append(dish_card(row))

    if closed:
        notes.append(f"Closed right now, cannot take orders: {', '.join(closed[:3])}.")
    if held_back and not safe:
        notes.append("Everything that matched conflicts with this user's diet or allergies. Say so, then offer an alternative.")
    return {
        "city": profile.city, "restaurants": list(results.values()), "total_matching_dishes": len(safe),
        "exact_match": exact_match and bool(safe), "held_back_for_safety": held_back, "did_you_mean": did_you_mean, "closed": closed[:3], "notes": notes,
    }  # fmt: skip


def _restaurant_card(row: dict) -> dict:
    description, redacted = clean_description(row["description"])
    return {
        "restaurant_id": row["restaurant_id"], "name": row["restaurant"], "cuisine": row["cuisine"], "city": row["city"],
        "rating": row["restaurant_rating"], "is_open": row["is_open"], "open_hours": row["open_hours"],
        "price_band": row["price_band"], "travel_minutes": row["travel_minutes"], "description": description,
        "description_redacted": redacted,
    }  # fmt: skip


async def menu(
    profile: Profile, restaurant: str, *, query: str = "", max_price: int | None = None, max_spice: int | None = None,
    avoid_allergens: list[str] | None = None, only_suitable: bool = False,
) -> dict:  # fmt: skip
    async with db.connect() as c:
        rid = restaurant.strip().upper()
        if not re.fullmatch(r"R\d{3}", rid):
            names = dict(await c.fetch("SELECT id, name FROM restaurants WHERE city = $1", profile.city))
            rid, close = match_restaurant(restaurant, names)
            if rid is None:
                raise TwiggyError(
                    "RESTAURANT_NOT_FOUND", f"No restaurant '{restaurant[:40]}' in {profile.city}. Closest: {', '.join(close)}.",
                    404, did_you_mean=close,
                )  # fmt: skip
        rows = await c.fetch(
            f"SELECT {_DISH_COLUMNS}, r.description, r.open_hours, r.price_band {_FROM} WHERE r.id = $3 ORDER BY d.id",
            profile.lat, profile.lng, rid,
        )  # fmt: skip
    if not rows:
        raise TwiggyError("RESTAURANT_NOT_FOUND", f"No restaurant with id {rid}.", 404)
    slots = nlu.parse(query)
    max_price = max_price if max_price is not None else slots.max_price
    max_spice = max_spice if max_spice is not None else slots.max_spice
    allergens = sorted({*profile.allergens, *normalise_allergens(avoid_allergens or []), *slots.avoid})
    dishes, hidden = [], 0
    for row in map(dict, rows):
        if (
            (max_price is not None and row["price"] > max_price)
            or (max_spice is not None and row["spice_level"] > max_spice)
            or not _matches_terms(slots.terms, row)
        ):
            continue
        reasons = violations(row, profile.diet, allergens)
        if reasons and only_suitable:
            hidden += 1
            continue
        dishes.append(dish_card(row) | {"unsuitable_because": reasons})
    dishes.sort(key=lambda d: bool(d["unsuitable_because"]))  # what this user can eat comes first
    first = dict(rows[0])
    return {
        "restaurant": _restaurant_card(first), "delivers_to_you": first["city"] == profile.city, "dishes": dishes,
        "hidden_unsuitable": hidden,
    }  # fmt: skip


async def dish(connection, profile: Profile, dish_id: str) -> dict:
    row = await connection.fetchrow(
        f"SELECT {_DISH_COLUMNS} {_FROM} WHERE d.id = $3", profile.lat, profile.lng, dish_id.strip().upper()
    )
    if row is None:
        raise TwiggyError("DISH_NOT_FOUND", f"No dish with id {dish_id[:20]}. Use ids returned by search or get_menu.", 404)
    return dict(row)
