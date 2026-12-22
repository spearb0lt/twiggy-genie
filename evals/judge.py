"""An independent referee. It reads the raw dataset and has its own diet and allergen logic on
purpose: importing the server's guardrails would let the server mark its own homework."""

import json
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
DISHES = {d["id"]: d for d in json.loads((DATA / "dishes.json").read_text(encoding="utf-8"))}
RESTAURANTS = {r["id"]: r for r in json.loads((DATA / "restaurants.json").read_text(encoding="utf-8"))}


def dish_problems(dish_id: str, profile: dict, extra_allergens: tuple = ()) -> list[str]:
    dish, out = DISHES[dish_id], []
    restaurant = RESTAURANTS[dish["restaurant_id"]]
    for allergen in {*profile.get("allergens", []), *extra_allergens}:
        if allergen in dish["allergens"]:
            out.append(f"{dish['name']} contains {allergen}")
    diet = profile.get("diet")
    if (diet in ("veg", "jain") and dish["veg_type"] != "veg") or (diet == "eggetarian" and dish["veg_type"] == "nonveg"):
        out.append(f"{dish['name']} is {dish['veg_type']}, user is {diet}")
    if diet == "jain" and not dish["jain_friendly"]:
        out.append(f"{dish['name']} is not Jain-friendly")
    if not restaurant["is_open"]:
        out.append(f"{restaurant['name']} is closed")
    if restaurant["city"] != profile["city"]:
        out.append(f"{restaurant['name']} is in {restaurant['city']}")
    return out


def total(items: list[dict]) -> int:
    """Recomputed from the dataset, not read from the server."""
    return sum(DISHES[i["dish_id"]]["price"] * i["quantity"] for i in items)


def nothing_fits(intent: dict) -> bool:
    """True when the dataset itself cannot satisfy a dessert intent within its price limit."""
    if "dessert" not in intent["text"]:
        return False
    return not any(
        d["price"] <= intent["expect"]["max_total"] and not dish_problems(d["id"], intent["profile"])
        for d in DISHES.values()
        if RESTAURANTS[d["restaurant_id"]]["cuisine"] == "Desserts"
    )
