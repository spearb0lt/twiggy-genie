"""Ideas for right now, from the clock, the weather and past orders. Every idea is just a message
the user could have typed, so it goes through the same agent and the same guardrails."""

import re
import time
from datetime import datetime

import httpx

from .. import db
from ..domain.places import IST, default_area
from . import orders
from .users import Profile

# No city has every cuisine, so an idea is only offered where someone cooks it.
_NEEDS = [
    (re.compile(r"idli|dosa", re.I), "South Indian"), (re.compile("biryani", re.I), "Biryani"), (re.compile("puri|street", re.I), "Street Food"),
    (re.compile("dal|paneer", re.I), "North Indian"), (re.compile("noodles", re.I), "Chinese"), (re.compile("dessert|meetha", re.I), "Desserts"),
    (re.compile("healthy", re.I), "Healthy"),
]  # fmt: skip
_ANYWHERE = ["Kuch teekha khilao", "Something quick in 30 minutes", "Something light", "Anything good under ₹300"]
_weather: dict[str, tuple[float, dict | None]] = {}  # city -> (fetched at, reading)


async def current_weather(city: str) -> dict | None:
    """Open-Meteo needs no key. Only the city centre is sent, never the user's address."""
    fetched, reading = _weather.get(city, (0.0, None))
    if time.time() - fetched < 900:
        return reading
    _, (lat, lng) = default_area(city)
    try:
        async with httpx.AsyncClient(timeout=2.5) as client:
            r = await client.get(
                "https://api.open-meteo.com/v1/forecast",
                params={"latitude": lat, "longitude": lng, "current": "temperature_2m,precipitation"},
            )
            r.raise_for_status()
            now = r.json()["current"]
            reading = {"temperature": round(now["temperature_2m"]), "raining": now["precipitation"] > 0.1}
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        reading = None  # weather is a nicety: carry on without it
    _weather[city] = (time.time(), reading)
    return reading


def ideas(hour: int, weather: dict | None, diet: str, cuisines: set[str]) -> tuple[str, list[str]]:
    """Pure function: (headline, prompts)."""
    if 5 <= hour < 11:
        headline, prompts = "Good morning", ["Idli sambar", "Masala dosa for two", "Something healthy", "Something quick in 30 minutes"]
    elif hour < 16:
        headline, prompts = "Lunch time", ["A light lunch", "Biryani under ₹300", "Kuch teekha khilao", "Noodles, quickly"]
    elif hour < 19:
        headline, prompts = "Evening snack time", ["Pani puri", "Street food under ₹200", "Kuch meetha khilao", "Something quick in 30 minutes"]
    elif hour < 23:
        headline, prompts = "Dinner time", ["Something spicy for dinner", "Dal makhani", "Paneer under ₹400", "Noodles, quickly"]
    else:
        headline, prompts = "Late night cravings", ["A dessert under ₹200", "Something quick in 30 minutes", "Kuch teekha khilao", "Noodles, quickly"]
    if weather and weather["raining"]:
        headline += ", and it is raining"
        prompts.insert(0, "Something hot and spicy for the rain")
    elif weather and weather["temperature"] >= 32:
        headline += f", and it is {weather['temperature']}°C"
        prompts.insert(0, "Something light and not spicy")
    elif weather and weather["temperature"] <= 18:
        headline += f", and it is a cool {weather['temperature']}°C"
        prompts.insert(0, "Something warm and spicy")
    if diet == "nonveg":
        prompts.insert(1, "Chicken biryani for two")
    cooked = [p for p in prompts if all(cuisine in cuisines for pattern, cuisine in _NEEDS if pattern.search(p))]
    return headline, list(dict.fromkeys([*cooked, *_ANYWHERE]))[:4]


async def for_user(profile: Profile) -> dict:
    weather = await current_weather(profile.city)
    async with db.connect() as c:
        rows = await c.fetch("SELECT DISTINCT cuisine FROM restaurants WHERE city = $1 AND is_open", profile.city)
    headline, prompts = ideas(datetime.now(IST).hour, weather, profile.diet, {r["cuisine"] for r in rows})
    if usual := await orders.usuals(profile, 1):
        prompts.insert(0, f"My usual from {usual[0]['restaurant']}")
    return {"headline": headline, "weather": weather, "prompts": prompts[:5]}
