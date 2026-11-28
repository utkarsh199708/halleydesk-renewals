"""The fixed lines of owner self-service after issue (RR-85): policy copy and the one-tap rating.

Every line is built in code; no model is called. English only, like the other fixed lines of the
opt-out path. The rating ids are ``rate:1`` to ``rate:5``.
"""

from __future__ import annotations

from app.channel.limits import MAX_BUTTON_TITLE, MAX_ROW_TITLE
from app.engine import cards
from app.models import ListRow, OutboundMessage

RATE_PREFIX = "rate:"
POLICY_COPY_TAP = "policy_copy"

LINES: dict[str, str] = {
    "copy.sent": "Here is your policy document again. The link is private to this chat.",
    "copy.none": "I do not have an issued policy on this chat yet, so there is no document to send.",
    "rate.ask": "How was getting your policy sorted today? Tap a rating from 1 (poor) to 5 (great).",
    "rate.button": "Rate us",
    "rate.thanks": "Thank you, you rated us {stars} out of 5.",
    "rate.not_yet": "You can rate us once your policy is issued.",
}
ROW_TITLES = {1: "1 - Poor", 2: "2 - Fair", 3: "3 - Good", 4: "4 - Very good", 5: "5 - Great"}


def _text(key: str, **values: object) -> str:
    return LINES[key].format(**values)


def copy_none() -> OutboundMessage:
    return cards._messages([_text("copy.none")])[0]


def copy_note() -> OutboundMessage:
    return cards._messages([_text("copy.sent")])[0]


def rating_card() -> OutboundMessage:
    rows = [ListRow(id=f"{RATE_PREFIX}{n}", title=ROW_TITLES[n][:MAX_ROW_TITLE]) for n in range(1, 6)]
    return cards._messages([_text("rate.ask")], rows=rows, list_button=_text("rate.button")[:MAX_BUTTON_TITLE])[0]


def rating_thanks(stars: int) -> OutboundMessage:
    return cards._messages([_text("rate.thanks", stars=stars)])[0]


def rating_not_yet() -> OutboundMessage:
    return cards._messages([_text("rate.not_yet")])[0]
