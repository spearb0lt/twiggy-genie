"""Deterministic reading of a request, in English, Hinglish and Hindi.

Three users of this module:
  * Genie pins the constraints found here ("no peanuts", "under 300") and enforces them in
    code, so a model that forgets one cannot act on the omission.
  * The ask-or-act policy decides from these slots whether there is anything to act on.
  * search_restaurants uses it to understand free-text queries from any MCP client.
"""

import re
from dataclasses import dataclass, field

from .devanagari import to_hinglish
from .guardrails import ALIAS_TO_ALLERGENS

CUISINES = {
    "South Indian": ["south indian"],
    "North Indian": ["north indian", "punjabi"],
    "Chinese": ["chinese", "indo chinese"],
    "Street Food": ["street food", "chaat", "snack", "snacks", "nashta"],
    "Biryani": [],  # "biryani" is matched on dish names, which is more precise
    "Healthy": ["healthy", "light", "halka", "diet food", "salad"],
    "Seafood": ["seafood", "coastal"],
    "Desserts": ["dessert", "desserts", "sweet", "sweets", "meetha", "mithai", "sweet dish"],
}
# Words that name food in this catalogue. Seen in a request, they are search terms.
FOOD_WORDS = set(
    """aloo bhaji bhature bhel biryani biriyani bowl brownie butter chaat chettinad chicken chikki chilli
    chocolate chole crab curry custard dabeli dal dosa dum egg fish fried fruit fry grilled gulab hakka
    hyderabadi idli jamun jeera josh kadai kathi khichdi kung lemon makhani manchurian masala medu millet
    mutton mysore noodles paneer pani pao paratha pav peanut prawn puri quinoa rasmalai rava rice rogan roll
    salad sambar schezwan sprouts thali tikka upma vada veg""".split()
)
_SPELLING = {
    "biriyani": "biryani", "briyani": "biryani", "biryanis": "biryani", "dosas": "dosa", "idlis": "idli",
    "noodle": "noodles", "rolls": "roll", "murgh": "chicken", "machli": "fish", "anda": "egg", "chawal": "rice",
    "prawns": "prawn", "brownies": "brownie", "parathas": "paratha", "thalis": "thali", "salads": "salad",
    "panipuri": "pani", "golgappa": "pani",
}  # fmt: skip
_NUMBERS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "ek": 1, "do": 2, "teen": 3, "char": 4, "chaar": 4, "paanch": 5, "panch": 5, "couple": 2, "dozen": 12,
}  # fmt: skip
_N = r"(\d+|" + "|".join(_NUMBERS) + r")"
_RUPEES = r"(?:₹|rs\.?|inr|rupees?)?\s*(\d{2,5})(?!\s*(?:min|minute|km|pm|am))"

_PRICE = [
    re.compile(rf"(?:under|below|within|less than|up ?to|upto|max(?:imum)?(?: of)?|budget(?: of| is)?|not more than)\s*{_RUPEES}"),
    re.compile(r"(?:₹|rs\.?\s*)?(\d{2,5})\s*(?:₹|rs|rupees?|rupaye)?\s*(?:ke andar|ke under|se kam|tak\b|max\b|or less)"),
]
_ETA = [
    re.compile(r"(?:in|within|under|by|arrives? in|less than)\s*(\d{1,3})\s*(?:min|mins|minutes?)\b"),
    re.compile(r"(\d{1,3})\s*(?:min|mins|minutes?|minat)\s*(?:me|mein|main|ke andar|max|or less|tak)?\b"),
]
_HALF_HOUR = re.compile(r"half an hour|half hour|aadhe? (?:ghante|ghanta)")
_ONE_HOUR = re.compile(r"\b(?:an|one|1|ek) (?:hour|ghante|ghanta)\b")
_MILD = re.compile(
    r"\b(?:less|not(?: too| very)?|non|kam|no|without|bina|zyada nahi)[\s-]+(?:spicy|spice|spices|teekha|tikha|mirchi?)\b"
    r"|\bmild(?:er)?\b|\b(?:teekha|tikha|spicy) (?:nahi|na ho|mat)\b"
)
_SPICY = re.compile(r"\b(?:spicy|spicier|teekha|tikha|teekhi|hot and spicy|fiery|mirchi|chatpata)\b")
_ALLERGEN_WORD = "|".join(sorted((w.replace("_", "[ _-]?") for w in ALIAS_TO_ALLERGENS), key=len, reverse=True))
_AVOID = [
    re.compile(rf"\b(?:no|without|avoid|bina|allergic to|allergy to|allergy of|not? have|can'?t (?:eat|have))\s+(?:any\s+)?((?:(?:{_ALLERGEN_WORD})(?:\s*(?:,|and|or|aur|ya|&)\s*(?:no\s+)?)?)+)"),
    re.compile(rf"\b({_ALLERGEN_WORD})[\s-]*(?:free|allergy|se allergy|nahi|mat|allergic)\b"),
]
_VEG = re.compile(r"\b(?:vegetarian|pure veg|shakahari|veggie|veg only|only veg|i(?:'m| am) veg|veg)\b")
_NON_VEG = re.compile(r"\bnon[\s-]?veg(?:etarian)?\b")
_QUANTITY = [
    re.compile(rf"\bfor\s+{_N}(?:\s*(?:people|persons?|of us|friends))?\b(?!\s*(?:min|rs|rupees|hour|₹))"),
    re.compile(rf"\b{_N}\s*(?:logon|log|plates?|portions?|servings?)\b"),
    re.compile(rf"\b(?:make it|make that|order|get me|get|add|want|chahiye|give me|send|kar do|ko)\s+{_N}\b(?!\s*(?:min|rs|rupees|hour|₹))"),
    re.compile(rf"\b{_N}\s+kar\s*do\b"),
]
_CHANGE = re.compile(
    r"\b(?:make (?:it|that|them)|swap|replace|change (?:it|the|that)|instead|remove|hata|double it|same (?:thing|again)"
    r"|another one|one more|ek aur|kar do|badal|less spicy than|cheaper one|something less spicy)\b"
)
_USUAL = re.compile(r"\b(?:usual|same as (?:last|before)|last time|phir se|wahi|reorder|order again|previous order)\b")
_VAGUE = re.compile(
    r"\b(?:something|anything|kuch|whatever|surprise|food|khana|hungry|bhook|bhookh|nice|good|tasty|recommend|suggest)\b"
)
_ABOUT_ORDER = re.compile(r"\b(?:track|cancel|status|where(?:'s| is)|kahan|how long|when will|reached|delivered)\b")
_MEAL = re.compile(r"\b(?:breakfast|lunch|dinner|meal|snack|nashta|thali)\b")
_END = r"(?=[\s,.!।]|$)[\s,.!।]*"  # whole words only, or "haha" would read as "ha ha" and place an order
_YES_WORD = (
    r"(?:ok(?:ay)?|yes|yep|yeah|yup|ya|haan?|han|ji|ha|sure|confirm(?:ed)?|go ahead|do it|place (?:it|the order|order)|"
    r"order (?:it|kar do|karo|kardo)|kar do|kardo|theek hai|thik hai|perfect|great|sounds good|looks good|absolutely|"
    r"proceed|i confirm|bilkul|हाँ|हां|जी|ठीक है|कर दो|बिल्कुल)"
)
_FILLER = r"(?:please|pls|now|both|it|done|thanks|thank you|bhai|yaar)"  # fine next to a yes, but not a yes
_YES = re.compile(rf"^(?:{_FILLER}{_END})*{_YES_WORD}{_END}(?:(?:{_YES_WORD}|{_FILLER}){_END})*$")
_NO_WORD = r"(?:no+|nope|nah|nahi|nahin|mat karo|cancel|stop|don'?t|not now|leave it|rehne do|नहीं|नही|मत करो|रहने दो)"
_NO = re.compile(rf"^(?:(?:{_FILLER}|order|place|that){_END})*{_NO_WORD}{_END}(?:(?:{_NO_WORD}|{_FILLER}|order|place|that){_END})*$")
# Every restaurant in the catalogue is named like "Dosa Point 7".
_RESTAURANT = re.compile(
    r"\b([a-z]+ (?:cafe|co|corner|darbar|express|house|hub|junction|kitchen|point)(?: \d{1,3})?)\b"
)


@dataclass
class Slots:
    text: str
    max_price: int | None = None
    max_eta: int | None = None
    min_spice: int | None = None
    max_spice: int | None = None
    cuisine: str | None = None
    veg: bool = False
    jain: bool = False
    avoid: list[str] = field(default_factory=list)
    quantity: int | None = None
    terms: list[str] = field(default_factory=list)  # food words to match against dish names
    restaurant: str | None = None
    meal: bool = False
    fast: bool = False
    is_change: bool = False
    is_usual: bool = False
    is_vague: bool = False
    about_order: bool = False

    @property
    def has_preference(self) -> bool:
        """Did the user say anything that narrows down *what* to eat?"""
        return bool(
            self.terms or self.cuisine or self.restaurant or self.meal or self.max_price or self.max_eta or self.jain or self.veg
            or self.min_spice or self.max_spice is not None or self.fast or self.avoid
        )  # fmt: skip


def _number(token: str) -> int:
    return int(token) if token.isdigit() else _NUMBERS[token]


def _first(patterns: list[re.Pattern], text: str) -> int | None:
    for pattern in patterns:
        if m := pattern.search(text):
            return _number(m.group(1))
    return None


def parse(message: str) -> Slots:
    text = re.sub(r"\s+", " ", to_hinglish(message.lower()).replace(",000", "000").replace("’", "'")).strip()
    s = Slots(text=text)
    s.max_price = _first(_PRICE, text)
    s.max_eta = _first(_ETA, text) or (30 if _HALF_HOUR.search(text) else 60 if _ONE_HOUR.search(text) else None)

    if _MILD.search(text):
        s.max_spice = 2
    elif _SPICY.search(text):
        s.min_spice = 3

    for pattern in _AVOID:
        for m in pattern.finditer(text):
            for word in re.findall(_ALLERGEN_WORD, m.group(1)):
                s.avoid += ALIAS_TO_ALLERGENS[re.sub(r"[ -]", "_", word)]
    if re.search(r"\bvegan\b", text):
        s.veg, s.avoid = True, [*s.avoid, "dairy", "egg"]
    s.avoid = sorted(set(s.avoid))
    s.jain = bool(re.search(r"\bjain\b", text))
    s.veg = s.veg or (bool(_VEG.search(text)) and not _NON_VEG.search(text))

    # What is left after removing the avoided things: "no peanuts" is not a search for peanuts.
    rest = text
    for pattern in _AVOID:
        rest = pattern.sub(" ", rest)
    if m := _RESTAURANT.search(rest):  # its name is not a food search: "Dosa Point 7" may sell biryani
        s.restaurant = m.group(1)
        rest = rest.replace(s.restaurant, " ")
    s.cuisine = next(
        (c for c, words in CUISINES.items() for w in words if re.search(rf"\b{re.escape(w)}\b", rest)), None
    )
    words = [_SPELLING.get(w, w) for w in re.findall(r"[a-z]+", rest)]
    s.terms = list(dict.fromkeys(w for w in words if w in FOOD_WORDS and w != "veg"))
    if s.cuisine and s.terms in (["chaat"], ["salad"]):
        s.terms = []

    s.quantity = _first(_QUANTITY, rest)
    if s.quantity is None and s.terms and (m := re.search(rf"\b{_N}\s+(?:[a-z]+\s+){{0,2}}{s.terms[0]}", rest)):
        s.quantity = _number(m.group(1))
    if s.quantity is not None and not 1 <= s.quantity <= 50:
        s.quantity = None

    s.meal = bool(_MEAL.search(text))
    s.fast = bool(re.search(r"\b(?:quick|quickly|fast|fastest|jaldi|asap|urgent)\b", text))
    s.is_change = bool(_CHANGE.search(text))
    s.is_usual = bool(_USUAL.search(text))
    s.about_order = bool(_ABOUT_ORDER.search(text)) and not s.has_preference
    s.is_vague = bool(_VAGUE.search(text)) and not s.about_order
    return s


def is_yes(message: str) -> bool:
    """A plain yes and nothing else. "yes but make it two" is an edit, not a confirmation."""
    return bool(_YES.match(message.lower().strip()))


def is_no(message: str) -> bool:
    return bool(_NO.match(message.lower().strip()))
