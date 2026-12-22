"""Ideas for right now, from the clock, the weather and past orders. Every idea is just a message
the user could have typed, so it goes through the same agent and the same guardrails."""

import time
from datetime import datetime

import httpx

from ..domain.places import IST, default_area
from . import orders
from .users import Profile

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


def ideas(hour: int, weather: dict | None, diet: str) -> tuple[str, list[str]]:
    """Pure function: (headline, prompts)."""
    if 5 <= hour < 11:
        headline, prompts = "Good morning", ["Idli sambar", "Masala dosa for two", "Something healthy", "Something quick in 30 minutes"]
    elif hour < 16:
        headline, prompts = "Lunch time", ["A light lunch", "Biryani under ₹300", "Kuch teekha khilao", "Noodles, quickly"]
    elif hour < 19:
        headline, prompts = "Evening snack time", ["Pani puri", "Street food under ₹200", "Kuch meetha khilao", "Something quick in 30 minutes"]
    elif hour < 23:
        headline, prompts = "Dinner time", ["Something spicy for dinner", "Dal makhani and jeera rice", "Paneer under ₹400", "Noodles, quickly"]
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
    return headline, prompts[:4]


async def for_user(profile: Profile) -> dict:
    weather = await current_weather(profile.city)
    headline, prompts = ideas(datetime.now(IST).hour, weather, profile.diet)
    if usual := await orders.usuals(profile, 1):
        prompts.insert(0, f"My usual from {usual[0]['restaurant']}")
    return {"headline": headline, "weather": weather, "prompts": prompts[:5]}
