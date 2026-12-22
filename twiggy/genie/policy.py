"""Decisions Genie never leaves to a model: when to ask, what is pinned, what a call may contain."""

import re
from dataclasses import dataclass, field

from ..domain import nlu
from ..domain.guardrails import violations
from ..domain.nlu import Slots

_ADDITIVE = re.compile(r"\b(?:also|too|add|aur|bhi|extra|along with|as well|plus)\b")
_YOU_PICK = re.compile(r"\b(?:you (?:pick|choose|decide)|your choice|surprise me)\b")
_CHEAP = re.compile(r"\b(?:cheap|cheaper|cheapest|sasta|budget|affordable|less expensive)\b")
_BROWSING = re.compile(r"\b(?:what|which|show|list|options?|menu|suggest|recommend|any|kya|kaun)\b|\?")
CLAIMS_TO_ADD = re.compile(r"\b(?:adding (?:it|that|this|them|one)\b|(?:i've|i have|i just|been|now) added)\b", re.I)
_RELEASE = re.compile(r"\b(?:it'?s (?:ok|okay|fine)|no (?:limit|budget)|forget (?:the )?(?:budget|limit)|go (?:over|above)|koi baat nahi)\b")


@dataclass
class Pins:
    """Limits the user stated in this conversation. Code applies them to every tool call."""

    avoid: list[str] = field(default_factory=list)
    max_total: int | None = None
    diet: str | None = None  # stricter than the profile, for this request only
    quantity: int | None = None

    def update(self, s: Slots, *, just_asked: bool, has_offers: bool, limit_refused: bool, picked: bool = False) -> None:
        self.avoid = sorted({*self.avoid, *s.avoid})  # allergies only ever accumulate
        # Picking a card repeats the dish name, but it is still the same request, with the same limits.
        continues = just_asked or picked or s.is_change or bool(_ADDITIVE.search(s.text)) or not s.has_preference
        if not continues:  # a fresh request: the last one's price and diet limits no longer apply
            self.max_total = self.diet = self.quantity = None
        if s.max_price:
            self.max_total = s.max_price
        elif limit_refused and (_RELEASE.search(s.text) or nlu.is_yes(s.text)):
            self.max_total = None
        self.quantity = s.quantity or (self.quantity if just_asked or has_offers else None)  # "10 of X" -> "the first one"
        self.diet = "jain" if s.jain else "veg" if s.veg and self.diet != "jain" else self.diet

    def describe(self) -> list[str]:
        out = [f"no {a.replace('_', ' ')}" for a in self.avoid]
        out += [f"at most ₹{self.max_total} in total"] if self.max_total else []
        out += [self.diet] if self.diet else []
        return out


@dataclass(frozen=True)
class Decision:
    ask: bool
    reason: str


def ask_or_act(s: Slots, *, cart_empty: bool, has_offers: bool, just_asked: bool, has_usuals: bool) -> Decision:
    """Ask only when acting would be a guess, and never twice in a row.

    A wrong guess is cheap (nothing is ordered before the preview is confirmed), so one usable
    hint - a dish, a cuisine, a taste, a price, a time - is enough to act.
    """
    if just_asked:
        return Decision(False, "already asked once, so go with sensible defaults")
    if _YOU_PICK.search(s.text):
        return Decision(False, "the user left the choice to Genie")
    if s.is_change and cart_empty and not has_offers and not s.terms and not (s.is_usual and has_usuals):
        return Decision(True, "refers to an item, but the cart is empty")
    if s.is_usual and not has_usuals and not s.terms:
        return Decision(True, "asks for the usual, but there are no past orders")
    if s.is_vague and cart_empty and not has_offers and not s.has_preference and not s.is_usual and len(s.text) < 60:
        return Decision(True, "no dish, cuisine, taste, price or time to go on")
    return Decision(False, "enough to act on; the preview will catch a wrong guess")


def constrain(name: str, arguments: dict, pins: Pins, slots: Slots, relaxed: bool = False) -> dict:
    """Tighten a tool call to what the user said. Can narrow a call, never widen it."""
    args = {k: v for k, v in arguments.items() if v not in (None, "None", "null", "")}
    if isinstance(args.get("avoid_allergens"), str):
        args["avoid_allergens"] = [args["avoid_allergens"]]
    if name in ("search_restaurants", "get_menu") and not pins.max_total and arguments.get("max_price") and not _CHEAP.search(slots.text):
        args.pop("max_price", None)  # models like to turn the usual budget into a price cap nobody asked for
    if name in ("search_restaurants", "get_menu", "add_to_cart") and pins.avoid:
        args["avoid_allergens"] = sorted({*(args.get("avoid_allergens") or []), *pins.avoid})
    if name in ("search_restaurants", "get_menu") and pins.max_total and not relaxed:
        each = pins.max_total // max(1, pins.quantity or 1)
        args["max_price"] = min(args.get("max_price") or each, each)
    if name == "search_restaurants":
        if slots.max_eta and not relaxed:
            args["max_eta_minutes"] = min(args.get("max_eta_minutes") or slots.max_eta, slots.max_eta)
        if pins.diet:
            args["veg_only"] = True
        if pins.diet == "jain" and "jain" not in args.get("query", "").lower():
            args["query"] = f"jain {args.get('query', '')}".strip()
        args["limit"] = min(args.get("limit") or 4, 4)  # keep model context small
    if name == "get_menu":
        args["only_suitable"] = True
    if name == "preview_order":
        args.pop("max_total", None)  # the user's limit, not one the model made up
        if pins.max_total:
            args["max_total"] = pins.max_total
    return args


def first_search(slots: Slots, pins: Pins) -> dict | None:
    """The opening search, built from what the user said. Doing this in code keeps the request
    intact (a model may quietly swap prawn curry for chicken curry) and saves a round trip."""
    if slots.restaurant:
        return {"query": slots.restaurant}
    if not slots.has_preference:
        return None
    args = {
        "query": " ".join(slots.terms), "cuisine": slots.cuisine, "min_spice": slots.min_spice, "max_spice": slots.max_spice,
        "sort_by": "eta" if slots.fast else "price" if _CHEAP.search(slots.text) else None,
    }  # fmt: skip
    return {k: v for k, v in args.items() if v not in (None, "")}


def closest_search(slots: Slots, pins: Pins, first: dict) -> dict:
    """When the opening search found nothing: drop the limit that was hit, or the dish that is off limits."""
    if first["held_back_for_safety"] or first["closed"] or not (pins.max_total or slots.max_eta):
        return {}
    wish = first_search(slots, pins) or {}
    return {**wish, "sort_by": "price" if pins.max_total else "eta"}


def refuse_dish(dish_id: str, seen: dict[str, dict], cart: dict, pins: Pins) -> str | None:
    """Checks only Genie can make: the dish was really offered, and fits a diet stated in chat."""
    known = seen.get(dish_id) or next((i for i in cart["items"] if i["dish_id"] == dish_id), None)
    if known is None:
        return f"{dish_id} did not come from a search or menu in this conversation. Search first and use a returned dish_id."
    if pins.diet and dish_id in seen and (reasons := violations(known, pins.diet, [])):
        return f"{known['name']} is {'; '.join(reasons)}, and the user asked for {pins.diet} food."
    return None


def is_substitute(dish_id: str, slots: Slots, steps: list[tuple[str, dict, bool, dict]]) -> bool:
    """They named a dish we cannot serve, and this is something else. Substitutes are offered, never added:
    a model once answered "egg fried rice" for an egg allergy by putting crab masala in the cart."""
    searches = [(args, result) for name, args, ok, result in steps if name == "search_restaurants" and ok]
    if not slots.terms or not searches or searches[0][1]["exact_match"] or _YOU_PICK.search(slots.text):
        return False
    for args, result in searches[1:]:  # "naan and dal" fails as one search but works as two
        words = args.get("query", "").lower().split()
        asked_for = words and all(word in slots.text for word in words)
        if asked_for and result["exact_match"] and any(d["dish_id"] == dish_id for r in result["restaurants"] for d in r["dishes"]):
            return False
    return True


def is_needless_question(reply: str, slots: Slots, cart_empty: bool, steps: list[tuple[str, dict, bool, dict]]) -> bool:
    """The policy said act, the dish was named and found, and the model still asked "which one?"."""
    if "?" not in reply or not slots.terms or not cart_empty or _BROWSING.search(slots.text) or len(steps) != 1:
        return False
    name, _, ok, result = steps[0]
    return name == "search_restaurants" and ok and result["exact_match"] and bool(result["restaurants"])
