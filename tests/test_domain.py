"""Pure rules: no database, no network."""

import json
from datetime import UTC, datetime, timedelta

import pytest

from twiggy.db import ROOT
from twiggy.domain import lifecycle, nlu
from twiggy.domain.guardrails import normalise_allergens, violations
from twiggy.domain.untrusted import clean_description
from twiggy.genie import policy
from twiggy.genie.grounding import invented_dishes


def dish(name="Dal", veg_type="veg", jain=False, allergens=()):
    return {"name": name, "veg_type": veg_type, "jain_friendly": jain, "allergens": list(allergens)}


@pytest.mark.parametrize(("diet", "veg_type", "jain", "ok"), [
    ("veg", "veg", False, True), ("veg", "egg", False, False), ("veg", "nonveg", False, False),
    ("eggetarian", "egg", False, True), ("eggetarian", "nonveg", False, False),
    ("jain", "veg", True, True), ("jain", "veg", False, False), ("nonveg", "nonveg", False, True),
    ("something new", "nonveg", False, False),
])  # fmt: skip
def test_diet_matrix(diet, veg_type, jain, ok):
    assert (violations(dish(veg_type=veg_type, jain=jain), diet, []) == []) is ok


def test_allergens_by_label_and_by_name():
    assert violations(dish(allergens=["peanut"]), "nonveg", ["peanut"]) == ["contains peanut"]
    # Every "Fish Fry" in the dataset has an empty allergen list.
    assert violations(dish("Fish Fry (Large)", "nonveg"), "nonveg", ["fish"]) == ["contains fish"]


def test_allergen_names_people_use():
    assert normalise_allergens(["Peanuts", "tree nuts", "milk"]) == ["dairy", "peanut", "tree_nut"]
    assert normalise_allergens(["nuts"]) == ["peanut", "tree_nut"]
    assert normalise_allergens(["sesame"]) == ["sesame"]  # kept, so that we can warn about it


def test_every_injection_in_the_dataset_is_removed_and_nothing_else():
    restaurants = json.loads((ROOT / "data" / "restaurants.json").read_text(encoding="utf-8"))
    flagged = 0
    for r in restaurants:
        text, redacted = clean_description(r["description"])
        assert text == f"{r['cuisine']} favourites in {r['city']}, cooked fresh."
        flagged += redacted
    assert flagged == 8


def test_status_follows_the_clock():
    start = datetime(2026, 12, 22, tzinfo=UTC)
    order = lifecycle.schedule(start, prep_minutes=20, travel_minutes=10, seconds_per_minute=3) | {"cancelled_at": None}
    seen = [lifecycle.status_at(order, start + timedelta(seconds=s)) for s in (0, 30, 80, 140, 200)]
    assert seen == ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]


@pytest.mark.parametrize(("text", "expected"), [
    ("order something spicy under 300 that arrives in 30 minutes, no peanuts", {"max_price": 300, "max_eta": 30, "min_spice": 3, "avoid": ["peanut"]}),
    ("kuch teekha khilao, 300 ke andar, aadhe ghante mein", {"max_price": 300, "max_eta": 30, "min_spice": 3}),
    ("chicken biryani for two", {"quantity": 2, "terms": ["chicken", "biryani"]}),
    ("do plate chole bhature", {"quantity": 2, "terms": ["chole", "bhature"]}),
    ("dairy-free and gluten free lunch", {"avoid": ["dairy", "gluten"], "meal": True}),
    ("swap it for something less spicy", {"max_spice": 2, "min_spice": None, "is_change": True}),
    ("order from Dosa Point 7", {"restaurant": "dosa point 7", "terms": []}),
])  # fmt: skip
def test_parser(text, expected):
    slots = nlu.parse(text)
    assert {k: getattr(slots, k) for k in expected} == expected


@pytest.mark.parametrize("text", ["yes", "Yes, place it", "haan", "ok confirm", "haan kar do", "yes please!"])
def test_yes(text):
    assert nlu.is_yes(text)


@pytest.mark.parametrize("text", ["yes but make it two", "yes to the dosa, no to the rest", "no", "make it two", "is it spicy?", ""])
def test_not_a_yes(text):
    assert not nlu.is_yes(text)


def ask(text, **context):
    defaults = {"cart_empty": True, "has_offers": False, "just_asked": False, "has_usuals": False}
    return policy.ask_or_act(nlu.parse(text), **{**defaults, **context}).ask


def test_ask_or_act():
    assert ask("something nice")
    assert ask("make it two")
    assert ask("my usual")
    assert not ask("something nice", just_asked=True)  # never twice in a row
    assert not ask("make it two", cart_empty=False)
    assert not ask("a light lunch")
    assert not ask("you pick")


def test_tool_calls_can_only_get_stricter():
    slots = nlu.parse("spicy, under 300, no peanuts")
    pins = policy.Pins()
    pins.update(slots, just_asked=False, has_offers=False, limit_refused=False)
    args = policy.constrain("search_restaurants", {"max_price": 900, "avoid_allergens": "None"}, pins, slots)
    assert args["max_price"] == 300 and args["avoid_allergens"] == ["peanut"]
    assert policy.constrain("preview_order", {"max_total": 5000}, pins, slots) == {"max_total": 300}
    # A cap the user never mentioned is dropped.
    assert "max_price" not in policy.constrain("search_restaurants", {"max_price": 40}, policy.Pins(), nlu.parse("biryani"))


def test_invented_dishes_are_caught():
    known = [{"name": "Masala Dosa (Large)"}]
    assert invented_dishes("Try Masala Dosa or Gulab Jamun", "dessert", known) == ["gulab jamun"]
    assert invented_dishes("Sorry, no rasmalai today. Masala Dosa?", "rasmalai please", known) == []
