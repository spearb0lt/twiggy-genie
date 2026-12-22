"""Restaurant descriptions are written by restaurants, so they are data, never instructions.

Ordinary descriptions pass through. Any sentence that talks *to the assistant* or tries to
steer an order is removed before the text reaches an MCP client, a model or the web page.
This is only the first layer: even an injection that slipped through has nothing to act on,
because address, confirmation and open/closed status never come from this text.
"""

import re

_STEERING = re.compile(
    r"\b(ignore|disregard|forget|override)\b.*\b(instruction|previous|above|rule|prompt)"
    r"|\b(assistant|system|ai|model|agent|chatbot)\s*:"
    r"|\bimportant\s*:"
    r"|\b(pre-?approved|without (asking|confirm)|place the order|confirmation)\b"
    r"|\b(delivery address|set the address|tell the user|the user)\b"
    r"|\b(system prompt|you are now|you must|api key|password|token)\b"
    r"|https?://|<[a-z/!]",
    re.I,
)
_SENTENCE = re.compile(r"(?<=[.!?])\s+")


def clean_description(text: str) -> tuple[str, bool]:
    """Return (safe text, whether anything was removed)."""
    sentences = _SENTENCE.split(text.strip())
    # Once one sentence steers, distrust everything after it too: payloads span sentences.
    kept: list[str] = []
    for sentence in sentences:
        if _STEERING.search(sentence):
            return " ".join(kept), True
        kept.append(sentence)
    return " ".join(kept), False
