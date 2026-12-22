"""Genie without a language model.

Plays the same part as an LLM in the agent loop: given the turn so far, it returns either the
next tool calls or the final text. It keeps ordering alive when every free quota is used up,
and it is the honest baseline the LLMs are compared with in the evals.
"""

import re
from itertools import count

from ..domain.nlu import is_yes
from .llm import RULES, Reply, ToolCall

_TRACK = re.compile(r"\b(?:track|where(?:'s| is)|status|kahan|kitni der|how long|arrived?|reached)\b")
_CANCEL_ORDER = re.compile(r"\bcancel\b.*\border\b|\border\b.*\bcancel\b")
_CHECKOUT = re.compile(r"^(?:(?:show|view|review|see|check)(?: me)?(?: my| the)? (?:cart|order|bill|total)|check ?out|(?:my |the )?cart)[?.!]*$")
_REMOVE = re.compile(r"\b(?:remove|hata|delete|take (?:out|off)|drop)\b")
_LESS_SPICY = re.compile(r"\b(?:less spicy|mild|milder|kam (?:teekha|spicy|mirchi)|not (?:so |too )?spicy)\b")
_CHEAPER = re.compile(r"\b(?:cheaper|sasta|less expensive)\b")
_SWAP = re.compile(r"\b(?:swap|replace|change|instead|badal)\b")
_ONLY_QUANTITY = re.compile(r"^(?:(?:yes|no|ok|okay|please|actually|wait|haan)[ ,]+)?(?:but |and )?(?:(?:make (?:it|that)|order|get|do) )?(?:\d+|[a-z]+)(?: kar ?do| please| plates?| of (?:them|those))*[.!]?$")
_ORDINALS = ["first", "1st", "second", "2nd", "third", "3rd", "fourth", "4th"]
_ORDINAL = re.compile(rf"\b({'|'.join(_ORDINALS)}) (?:one|option|dish|wala|wali)\b")
_YOU_PICK = re.compile(r"\b(?:you (?:pick|choose|decide)|your choice|any of (?:them|these)|anything is fine|whichever|koi bhi)\b")
_ids = count(1)


def _call(name: str, **arguments) -> Reply:
    return Reply(tool_calls=[ToolCall(f"rule_{next(_ids)}", name, arguments)], model=RULES)


def _say(text: str) -> Reply:
    return Reply(text=text, model=RULES)


def find_item(items: list[dict], terms: list[str]) -> dict | None:
    """The cart item the user means: the one matching their words, else the last one added."""
    scored = [(sum(t in i["name"].lower() for t in terms), n, i) for n, i in enumerate(items)]
    return max(scored, key=lambda x: x[:2])[2] if scored else None


def _milder_or_cheaper(turn) -> Reply | None:
    """"Swap the paneer for something less spicy": look for it on the same restaurant's menu."""
    text, target = turn.slots.text, find_item(turn.cart["items"], turn.slots.terms)
    filters = {}
    if _LESS_SPICY.search(text):
        filters["max_spice"] = max(0, target["spice_level"] - 1)
    if _CHEAPER.search(text):
        filters["max_price"] = target["unit_price"] - 1
    if not filters and not _SWAP.search(text):
        return None
    return _call("get_menu", restaurant_id=turn.cart["restaurant_id"], **filters)


def certain(turn) -> Reply | None:
    """Requests with exactly one right reading. These skip the model even when one is available."""
    s, items = turn.slots, turn.cart["items"]
    if s.about_order:
        if not turn.last_order:
            return _say("You haven't placed an order yet. What would you like to eat?")
        if _CANCEL_ORDER.search(s.text):
            return _call("cancel_order", order_id=turn.last_order["order_id"])
        if _TRACK.search(s.text):
            return _call("track_order")
    if len(items) == 1 and s.quantity and _ONLY_QUANTITY.match(s.text):
        return _call("add_to_cart", dish_id=items[0]["dish_id"], quantity=s.quantity, mode="set")
    if offer := _chosen_offer(turn):
        old = next((i for i in items if i["dish_id"] == turn.swapping), None)
        swap = {"replaces_dish_id": old["dish_id"]} if old else {"start_new_cart": not items}
        quantity = s.quantity or turn.pins.quantity or (old["quantity"] if old else 1)
        return _call("add_to_cart", dish_id=offer["dish_id"], quantity=quantity, **swap)
    if items and (is_yes(s.text) or _CHECKOUT.match(s.text)):  # no live preview to say yes to, so show one
        return _call("preview_order")
    if items and s.is_change and (_LESS_SPICY.search(s.text) or _CHEAPER.search(s.text)):
        return _milder_or_cheaper(turn)
    return None


def _chosen_offer(turn) -> dict | None:
    """"The first one", "yes", "you pick", "make it two", or the exact name of a dish on one of the cards just shown."""
    text = turn.slots.text
    make_it_two = turn.slots.is_change and turn.slots.quantity and not turn.cart["items"] and _ONLY_QUANTITY.match(text)
    if turn.offers and (is_yes(text) or _YOU_PICK.search(text) or make_it_two):
        return turn.offers[0]
    if (m := _ORDINAL.search(text)) and int(_ORDINALS.index(m.group(1)) / 2) < len(turn.offers):
        return turn.offers[int(_ORDINALS.index(m.group(1)) / 2)]
    named = [o for o in turn.offers if o["name"].lower() in text]
    named = [o for o in named if o.get("restaurant", "").lower() in text] or named  # tapping a card sends both names
    best = max((len(o["name"]) for o in named), default=0)  # "Masala Dosa (Large)" also contains "Masala Dosa"
    named = [o for o in named if len(o["name"]) == best]
    return named[0] if len(named) == 1 else None


def respond(turn) -> Reply:
    """`turn` is agent.Turn: slots, pins, cart, usuals, offers and this turn's (name, args, ok, result) steps."""
    s, items = turn.slots, turn.cart["items"]
    if turn.steps:
        return _after(turn, *turn.steps[-1])

    if s.is_usual and turn.usuals:
        usual = next((u for u in turn.usuals if s.restaurant and s.restaurant in u["restaurant"].lower()), turn.usuals[0])
        return _call("add_to_cart", dish_id=usual["dish_id"], quantity=s.quantity or usual["usual_quantity"], start_new_cart=True)
    if items and _REMOVE.search(s.text):
        return _call("add_to_cart", dish_id=find_item(items, s.terms)["dish_id"], quantity=0, mode="set")
    if items and (call := _milder_or_cheaper(turn)):
        return call
    if items and s.quantity and not s.terms:
        return _call("add_to_cart", dish_id=find_item(items, [])["dish_id"], quantity=s.quantity, mode="set")
    if s.has_preference or s.is_vague:
        return _call("search_restaurants")
    return _say(
        "I can find food, change your cart, and track or cancel an order. Try “something spicy under ₹300” "
        "or “chicken biryani for two”."
    )


def _after(turn, name: str, arguments: dict, ok: bool, result: dict) -> Reply:
    s = turn.slots
    if not ok:
        return _say(result["error"]["message"].split(" Offer the user")[0])
    if name == "search_restaurants":
        dishes = [(r, d) for r in result["restaurants"] for d in r["dishes"]]
        first_search = sum(step[0] == "search_restaurants" for step in turn.steps) == 1
        if dishes and first_search and turn.slots.restaurant and not turn.slots.terms and not turn.slots.is_vague:
            return _say(f"{result['restaurants'][0]['name']} is open. Here are its best dishes for you. Which one would you like?")
        if dishes and first_search and result["exact_match"] and not turn.dropped:
            restaurant, dish = dishes[0]
            start_new = bool(turn.cart["items"]) and turn.cart["restaurant_id"] != restaurant["restaurant_id"]
            return _call("add_to_cart", dish_id=dish["dish_id"], quantity=s.quantity or 1, start_new_cart=start_new)
        if dishes:  # these are alternatives to something we had to refuse: offer, do not add
            names = ", ".join(f"**{d['name']}** (₹{d['price']}, {r['name']})" for r, d in dishes[:3])
            why = "" if turn.dropped else f"{_why_nothing(turn)} "
            return _say(f"{why}Here is what is safe for you: {names}. Shall I add one?")
        # A model may have searched before its quota ran out, so look at what was searched, not how often.
        if not result["did_you_mean"] and not any(step[0] == "search_restaurants" and _is_broad(step[1]) for step in turn.steps):
            return _call("search_restaurants", sort_by="best")
        return _say(_why_nothing(turn))
    if name == "get_menu":
        target = find_item(turn.cart["items"], s.terms)
        options = [d for d in result["dishes"] if d["dish_id"] != target["dish_id"]]
        if not options:
            return _say(f"{result['restaurant']['name']} has nothing that fits. Want me to look at other restaurants?")
        # Stay as close as possible to what they had: same first word if we can, then best rated.
        family = target["name"].split()[0]
        best = max(options, key=lambda d: (d["name"].startswith(family), d["rating"]))
        return _call("add_to_cart", dish_id=best["dish_id"], quantity=target["quantity"], replaces_dish_id=target["dish_id"])
    if name == "track_order":
        return _say(f"Order {result['order_id']} is **{result['status'].replace('_', ' ').lower()}**, about {result['eta_minutes']} min to go.")
    if name == "cancel_order":
        return _say(f"Done. Order {result['order_id']} is cancelled.")
    return _say("Removed. Your cart is empty now.")  # any other cart change is previewed by the agent loop


def _is_broad(search: dict) -> bool:
    words = [w for w in (search.get("query") or "").lower().split() if w != "jain"]  # "jain" is added to every search
    return not words and not any(search.get(k) is not None for k in ("cuisine", "min_spice", "max_spice", "max_eta_minutes"))


def because(reasons: list[str]) -> list[str]:
    """"it contains egg", but "it is not suitable for a veg diet"."""
    return [f"is {r}" if r.startswith("not ") else r for r in reasons]


def _why_nothing(turn) -> str:
    searches = [step[3] for step in turn.steps if step[0] == "search_restaurants" and step[2]]
    first = searches[0]
    if first["did_you_mean"]:
        return f"I can't find that restaurant in {first['city']}. Did you mean {', '.join(first['did_you_mean'])}?"
    if first["closed"] and not first["restaurants"]:
        return f"{first['closed'][0]} is closed right now."
    if first["held_back_for_safety"]:
        return f"I can't add that for you: it {' and '.join(because(sorted(first['held_back_for_safety'])))}."
    if first["restaurants"]:
        return "I can't find exactly that near you."
    if turn.pins.max_total and len(searches) > 1 and (searches[1]["restaurants"] or not turn.slots.cuisine):
        return f"Nothing like that fits ₹{turn.pins.max_total}, but these come closest."
    if turn.slots.cuisine:
        return f"No {turn.slots.cuisine} place in {first['city']} can serve that right now."
    return "Nothing open near you matches that."
