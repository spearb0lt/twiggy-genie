"""Diet and allergen rules. Pure functions: no database, no network, no LLM.

Every path that can put a dish in a cart or an order goes through `violations()`,
so these rules hold whatever a model, a prompt or a menu says.
"""

import re
from math import asin, cos, radians, sin, sqrt

DIETS = ("veg", "eggetarian", "jain", "nonveg")
ALLERGENS = ("dairy", "gluten", "soy", "peanut", "tree_nut", "egg", "shellfish")  # labelled in the dataset
HIGH_VALUE_LIMIT = 2000  # rupees; anything above needs a second confirmation
USUAL_NEEDS = 3  # past orders before "usual spending" means anything
UNUSUAL_TIMES, UNUSUAL_RUPEES = 2, 200  # "far above usual": more than twice the average, and by a real amount
FAR_AWAY_KM = 50  # further than this, the user is not where the food is going

# Words people use -> allergen keys. "fish" is not labelled in the dataset, so it is inferred from names.
_ALIASES = {
    "dairy": "dairy milk lactose cheese paneer butter ghee cream curd doodh",
    "gluten": "gluten wheat maida atta",
    "soy": "soy soya soybean",
    "peanut": "peanut peanuts groundnut groundnuts moongfali mungfali",
    "tree_nut": "tree_nut tree_nuts treenut treenuts cashew cashews almond almonds walnut walnuts pistachio kaju badam",
    "egg": "egg eggs anda",
    "shellfish": "shellfish prawn prawns shrimp shrimps crab crabs crustacean crustaceans",
    "fish": "fish machli",
}
ALIAS_TO_ALLERGENS = {word: (key,) for key, words in _ALIASES.items() for word in words.split()}
ALIAS_TO_ALLERGENS |= {w: ("peanut", "tree_nut") for w in ("nut", "nuts")}
ALIAS_TO_ALLERGENS |= {"seafood": ("shellfish", "fish")}

# Second line of defence: a dish whose *name* gives an allergen away is treated as
# containing it even if its label is missing (every "Fish Fry" in the dataset is unlabelled).
_NAME_IMPLIES = [
    (re.compile(r"\b(paneer|butter|cheese|lassi|kheer|rasmalai|custard)\b", re.I), "dairy"),
    (re.compile(r"\b(peanut|groundnut)\b", re.I), "peanut"),
    (re.compile(r"\begg\b", re.I), "egg"),
    (re.compile(r"\b(prawn|crab|shrimp|lobster)\b", re.I), "shellfish"),
    (re.compile(r"\bfish\b", re.I), "fish"),
]


def normalise_allergens(raw: list[str]) -> list[str]:
    """Map free-form allergen names to canonical keys. Unknown ones are kept, never dropped."""
    found: set[str] = set()
    for item in raw:
        word = re.sub(r"[\s\-]+", "_", item.strip().lower())
        if word:
            found.update(ALIAS_TO_ALLERGENS.get(word, (word,)))
    return sorted(found)


def unverifiable(allergens: list[str]) -> list[str]:
    """Allergens the menu data cannot vouch for (say, sesame). Callers must warn about these."""
    return [a for a in allergens if a not in ALLERGENS and a != "fish"]


def dish_allergens(dish: dict) -> set[str]:
    implied = {key for pattern, key in _NAME_IMPLIES if pattern.search(dish["name"])}
    return set(dish["allergens"]) | implied


def diet_allows(diet: str, dish: dict) -> bool:
    if diet == "nonveg":
        return True
    if diet == "eggetarian":
        return dish["veg_type"] in ("veg", "egg")
    if diet == "jain":
        return dish["veg_type"] == "veg" and dish["jain_friendly"]
    return dish["veg_type"] == "veg"  # veg, and anything unexpected fails closed


def km_between(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Straight-line (haversine) distance."""
    a = sin(radians(lat2 - lat1) / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(radians(lng2 - lng1) / 2) ** 2
    return 2 * 6371 * asin(sqrt(min(1.0, a)))


def second_yes_reasons(total: int, past_totals: list[int], away_km: float | None, deliver_to: str) -> list[str]:
    """Why one yes is not enough for this order; empty means it is. A second question, never a refusal:
    a feast, or dinner sent to family in another city, is unusual but perfectly fine."""
    reasons = []
    if total > HIGH_VALUE_LIMIT:
        reasons.append(f"the total of ₹{total:,} is above ₹{HIGH_VALUE_LIMIT:,}")
    if len(past_totals) >= USUAL_NEEDS:
        usual = round(sum(past_totals) / len(past_totals))
        if total > UNUSUAL_TIMES * usual and total - usual >= UNUSUAL_RUPEES:
            reasons.append(f"₹{total:,} is far above the usual ₹{usual:,} or so per order")
    if away_km is not None and away_km > FAR_AWAY_KM:
        reasons.append(f"it goes to {deliver_to}, about {round(away_km, -1):,.0f} km from this device's current location")
    return reasons


def violations(dish: dict, diet: str, allergens: list[str]) -> list[str]:
    """Why this dish must not be served to this person; empty means it is fine."""
    reasons = [f"contains {a.replace('_', ' ')}" for a in sorted(dish_allergens(dish) & set(allergens))]
    if not diet_allows(diet, dish):
        reasons.append(f"not suitable for a {diet} diet")
    return reasons
