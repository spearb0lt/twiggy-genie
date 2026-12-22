"""Pure rules: no database, no network."""

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from twiggy.db import ROOT
from twiggy.domain import lifecycle, nlu
from twiggy.domain.guardrails import normalise_allergens, violations
from twiggy.domain.untrusted import clean_description
from twiggy.genie import policy, rules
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


@pytest.mark.parametrize("text", ["yes", "Yes, place it", "haan", "ok confirm", "haan kar do", "yes please!", "please do it now", "ji haan", "हाँ", "हां जी", "theek hai bhai"])
def test_yes(text):
    assert nlu.is_yes(text)


@pytest.mark.parametrize("text", ["yes but make it two", "yes to the dosa, no to the rest", "no", "make it two", "is it spicy?", "",
                                  "haha", "now", "it", "both", "please", "thanks", "yesterday", "ok no", "नहीं"])  # fmt: skip
def test_not_a_yes(text):
    assert not nlu.is_yes(text)


@pytest.mark.parametrize("text", ["no", "nahi yaar", "no thanks", "don't place it", "please cancel that", "नहीं"])
def test_no(text):
    assert nlu.is_no(text) and not nlu.is_yes(text)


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


def search_step(query, exact, *dish_ids):
    return ("search_restaurants", {"query": query}, True, {"exact_match": exact, "restaurants": [{"dishes": [{"dish_id": d} for d in dish_ids]}]})


def test_a_substitute_is_offered_not_added():
    wish = nlu.parse("egg fried rice please")
    steps = [search_step("egg fried rice", False), search_step("", True, "D1")]
    assert policy.is_substitute("D1", wish, steps)
    assert policy.is_substitute("D2", wish, [*steps, search_step("crab masala", True, "D2")])  # its own idea, not theirs
    assert not policy.is_substitute("D1", nlu.parse("egg fried rice, or you pick"), steps)
    both = nlu.parse("dal makhani and jeera rice")
    assert not policy.is_substitute("D3", both, [search_step("dal makhani jeera rice", False), search_step("jeera rice", True, "D3")])
    assert not policy.is_substitute("D1", nlu.parse("masala dosa"), [search_step("masala dosa", True, "D1")])


def test_a_model_may_not_ask_what_the_policy_already_settled():
    found = [search_step("masala dosa", True, "D1")]
    assert policy.is_needless_question("Which one would you like?", nlu.parse("masala dosa please"), True, found)
    assert not policy.is_needless_question("Which one?", nlu.parse("what masala dosas are there"), True, found)
    assert not policy.is_needless_question("Which one?", nlu.parse("something spicy"), True, found)


def test_rules_search_wider_when_a_model_stopped_after_narrow_searches():
    nothing = {"restaurants": [], "did_you_mean": [], "closed": [], "held_back_for_safety": {"contains peanut": 3}, "exact_match": False, "city": "Pune"}
    narrow = [("search_restaurants", {"query": q, "avoid_allergens": ["peanut"]}, True, nothing) for q in ("lemon rice", "jain lemon rice")]
    turn = SimpleNamespace(slots=nlu.parse("wait, I can't have peanuts"), cart={"items": []}, steps=narrow, dropped=True, pins=policy.Pins())
    assert rules.respond(turn).tool_calls[0].arguments == {"sort_by": "best"}
    turn.steps = [*narrow, ("search_restaurants", {"query": "jain", "sort_by": "best"}, True, nothing)]
    assert "contains peanut" in rules.respond(turn).text  # searched everything: say so, do not loop
