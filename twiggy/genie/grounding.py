"""Catches a model naming a dish that no tool returned. Dish names form a small closed set, so
this is an exact check, not a guess by a second model."""

import json
import re
from functools import lru_cache

from ..db import ROOT


def base_name(name: str) -> str:
    """'Masala Dosa (Large)' -> 'masala dosa'"""
    return re.sub(r" \((?:Regular|Large|Combo|Special)\)$", "", name).lower()


@lru_cache
def catalogue_names() -> frozenset[str]:
    dishes = json.loads((ROOT / "data" / "dishes.json").read_text(encoding="utf-8"))
    return frozenset(base_name(d["name"]) for d in dishes)


def invented_dishes(reply: str, user_text: str, known: list[dict]) -> list[str]:
    """Dishes in the reply that neither the tools nor the user mentioned."""
    allowed = " | ".join([user_text.lower(), *(base_name(d["name"]) for d in known)])
    text = reply.lower()
    return sorted(n for n in catalogue_names() if re.search(rf"\b{re.escape(n)}\b", text) and n not in allowed)
