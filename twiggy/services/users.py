"""Accounts and profiles."""

import json
from dataclasses import dataclass

from .. import db
from ..domain.guardrails import DIETS, normalise_allergens
from ..domain.places import default_area, find_city
from ..errors import TwiggyError
from ..security import hash_password, password_matches

DEMO_EMAIL, DEMO_PASSWORD = "demo@twiggy.dev", "twiggy-demo-1"


@dataclass(frozen=True)
class Profile:
    """Who is ordering. Loaded from the token on every request; never taken from the caller."""

    user_id: str
    name: str
    kind: str
    diet: str
    allergens: tuple[str, ...]
    city: str
    address_line: str
    lat: float
    lng: float
    budget: int | None

    def public(self) -> dict:
        return {
            "name": self.name, "kind": self.kind, "diet": self.diet, "allergens": list(self.allergens),
            "city": self.city, "address_line": self.address_line, "lat": self.lat, "lng": self.lng,
            "budget": self.budget,
        }  # fmt: skip


async def load(user_id) -> Profile:
    async with db.connect() as c:
        row = await c.fetchrow(
            "SELECT u.id::text AS user_id, u.name, u.kind, p.diet, p.allergens, p.city, p.address_line, p.lat, p.lng, "
            "p.budget FROM users u JOIN profiles p ON p.user_id = u.id WHERE u.id = $1::uuid",
            str(user_id),
        )
    if row is None:
        raise TwiggyError("NOT_SIGNED_IN", "This account no longer exists.", 401)
    return Profile(**{**dict(row), "allergens": tuple(row["allergens"])})


def clean_profile(raw: dict) -> dict:
    """Validate and normalise profile fields shared by sign-up, settings and the eval endpoint."""
    diet = str(raw.get("diet") or "nonveg").strip().lower().replace("-", "").replace(" ", "")
    diet = {"vegetarian": "veg", "nonvegetarian": "nonveg", "eggitarian": "eggetarian", "egg": "eggetarian"}.get(diet, diet)
    if diet not in DIETS:
        raise TwiggyError("INVALID_PROFILE", f"diet must be one of {', '.join(DIETS)}.", 422)
    city = find_city(str(raw.get("city") or "Bengaluru"))
    if city is None:
        raise TwiggyError("INVALID_PROFILE", "Twiggy serves Bengaluru, Mumbai, Delhi, Hyderabad, Chennai and Pune.", 422)
    area, (lat, lng) = default_area(city)
    has_pin = raw.get("lat") is not None and raw.get("lng") is not None
    budget = raw.get("budget")
    return {
        "diet": diet,
        "allergens": normalise_allergens(list(raw.get("allergens") or [])),
        "city": city,
        "address_line": str(raw.get("address_line") or f"{area}, {city}").strip()[:200],
        "lat": float(raw["lat"]) if has_pin else lat,
        "lng": float(raw["lng"]) if has_pin else lng,
        "budget": int(budget) if budget else None,
    }


async def create(name: str, kind: str, profile: dict, email: str | None = None, password: str | None = None) -> str:
    fields = clean_profile(profile)
    async with db.transaction() as c:
        user_id = await c.fetchval(
            "INSERT INTO users (email, password_hash, name, kind) VALUES ($1, $2, $3, $4) "
            "ON CONFLICT (email) DO NOTHING RETURNING id::text",
            email, hash_password(password) if password else None, name, kind,
        )  # fmt: skip
        if user_id is None:
            raise TwiggyError("EMAIL_TAKEN", "An account with this email already exists. Try logging in.", 409)
        await c.execute(
            f"INSERT INTO profiles (user_id, {', '.join(fields)}) VALUES ($1::uuid, $2, $3, $4, $5, $6, $7, $8)",
            user_id, *fields.values(),
        )  # fmt: skip
    return user_id


async def update_profile(user_id: str, raw: dict) -> Profile:
    fields = clean_profile(raw)
    async with db.transaction() as c:
        await c.execute(
            "UPDATE profiles SET " + ", ".join(f"{k} = ${i + 2}" for i, k in enumerate(fields)) + " WHERE user_id = $1::uuid",
            user_id, *fields.values(),
        )  # fmt: skip
        # A changed diet, allergy or address makes an old preview meaningless.
        await c.execute("UPDATE confirmations SET expires_at = now() WHERE user_id = $1::uuid AND used_at IS NULL", user_id)
    return await load(user_id)


async def set_location(user_id: str, lat: float, lng: float) -> None:
    """Two decimals is about 1 km: enough to tell cities apart, too coarse to find a home."""
    async with db.connect() as c:
        await c.execute(
            "INSERT INTO device_locations (user_id, lat, lng) VALUES ($1::uuid, $2, $3) "
            "ON CONFLICT (user_id) DO UPDATE SET lat = $2, lng = $3, seen_at = now()",
            user_id, round(lat, 2), round(lng, 2),
        )  # fmt: skip


async def forget_location(user_id: str) -> None:
    async with db.connect() as c:
        await c.execute("DELETE FROM device_locations WHERE user_id = $1::uuid", user_id)


async def authenticate(email: str, password: str) -> str:
    async with db.connect() as c:
        row = await c.fetchrow("SELECT id::text, password_hash FROM users WHERE email = $1", email)
    if not password_matches(row["password_hash"] if row else None, password):
        raise TwiggyError("BAD_CREDENTIALS", "Email or password is incorrect.", 401)
    return row["id"]


async def ensure_demo_user() -> str:
    profile = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}
    try:
        await create("Demo Foodie", "member", profile, DEMO_EMAIL, DEMO_PASSWORD)
    except TwiggyError as error:
        if error.code != "EMAIL_TAKEN":
            raise
    return json.dumps({"email": DEMO_EMAIL, "password": DEMO_PASSWORD})
