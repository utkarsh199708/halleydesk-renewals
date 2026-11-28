"""'Help me choose' (FR-31): one question, then the same insurers sorted one of three ways.

The question is "What matters most to you?" with three buttons: lowest price, claim service
(highest share of claims paid) and widest cashless garage network. The owner's answer picks one
fixed sort rule; code sorts, no model does. Every insurer that answered stays on the card, whatever
the sort: an insurer with no figure for the chosen sort goes last and says so. The figures are the
ones ``app.quotes.compare`` computes (the same facts the compare tool returns), and the card names
no pick.

Rules, all fixed: price is the lowest premium first; claims is the highest claims-paid share first;
garages is the largest garage count first. Ties and unknowns fall back to the lowest premium, then
the insurer code, so the order never changes between runs. When service facts are switched off
(RENEWALS_SHOW_SERVICE_FACTS), the figures are hidden and the claims and garages sorts fall back to
price order, and the card says so.

Taps: ``choose_for`` sends the question; ``sort:price``, ``sort:claims`` and ``sort:garages`` send
the sorted card. None of them changes any state.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from app.channel.templates import rupees
from app.channel.limits import MAX_LIST_ROWS
from app.config import get_settings
from app.engine import cards, handlers, handlers_more
from app.engine import send as outbound
from app.engine.registry import on_tap
from app.models import Button, ListRow, OutboundMessage, Quote, QuoteSet
from app.quotes import compare

SORTS = ("price", "claims", "garages")
QUESTION_TAP = "choose_for"
SORT_PREFIX = "sort:"

STRINGS: dict[str, dict[str, str]] = {"en": {
    "choose_for.question": "What matters most to you when you choose?",
    "button.sort_price": "Lowest price",
    "button.sort_claims": "Claim service",
    "button.sort_garages": "Garage network",
    "row.sort_price": "Sort by lowest price",
    "row.sort_claims": "Sort by claim service",
    "row.sort_garages": "Sort by garage network",
    "choose_for.head_price": "All {count} insurers, lowest premium first. The cover is the same in all.",
    "choose_for.head_claims": (
        "All {count} insurers, highest share of claims paid first. The cover is the same in all."
    ),
    "choose_for.head_garages": "All {count} insurers, largest garage network first. The cover is the same in all.",
    "choose_for.facts_hidden": "Claims and garage figures are not shown here, so this list is in price order.",
    "choose_for.row": "{n}. {insurer}: {premium}{facts}",
    "choose_for.claims": "claims paid {value}%",
    "choose_for.garages": "{value} garages",
    "choose_for.no_claims": "no claims-paid figure available",
    "choose_for.no_garages": "no garage figure available",
    "choose_for.demo": "(Demo: claims-paid and garage numbers are sample figures, not published data.)",
    "choose_for.closing": "This is information to help you choose, not advice. The choice is yours.",
}}
"""The words of this card, kept here so the main string table is untouched. Another language can add a table."""


def text_for(key: str, lang: str = cards.DEFAULT_LANGUAGE, **params: Any) -> str:
    template = STRINGS.get(lang, {}).get(key) or STRINGS["en"][key]
    return template.format(**params)


def _title(key: str, lang: str, limit: int) -> str:
    title = text_for(key, lang)
    return title if len(title) <= limit else text_for(key, "en")[:limit]


def _total(quote: Quote) -> int:
    return int(quote.premium.total or 0)


def _value(quote: Quote, attr: str) -> float | None:
    figure = getattr(quote, attr)
    return None if figure is None or figure.value is None else float(figure.value)


def sort_quotes(quote_set: QuoteSet, sort: str, *, service_facts: bool = True) -> list[Quote]:
    """Every answered quote, in the order of one fixed rule. Nothing is dropped."""
    if sort not in SORTS:
        raise ValueError(f"Unknown sort {sort!r}.")
    quotes = list(quote_set.quotes)
    base = lambda q: (_total(q), q.insurer_code)  # noqa: E731
    if sort == "price" or not service_facts:
        return sorted(quotes, key=base)
    attr = "claims_paid" if sort == "claims" else "garages"
    known = sorted((q for q in quotes if _value(q, attr) is not None), key=lambda q: (-_value(q, attr), *base(q)))
    unknown = sorted((q for q in quotes if _value(q, attr) is None), key=base)
    return known + unknown


def _line(n: int, quote: Quote, sort: str, lang: str, service_facts: bool) -> str:
    facts: list[str] = []
    if service_facts and sort in ("claims", "garages"):
        attr, key, missing = ("claims_paid", "choose_for.claims", "choose_for.no_claims") if sort == "claims" else (
            "garages", "choose_for.garages", "choose_for.no_garages")
        value = _value(quote, attr)
        facts.append(
            text_for(missing, lang) if value is None
            else text_for(key, lang, value=cards._number(value) if sort == "claims" else cards._count(value))
        )
    suffix = f" ({'; '.join(facts)})" if facts else ""
    return text_for("choose_for.row", lang, n=n, insurer=quote.insurer_name, premium=rupees(_total(quote)),
                          facts=suffix)


def question_card(lang: str = cards.DEFAULT_LANGUAGE) -> list[OutboundMessage]:
    """The one question, with one button per sort."""
    buttons = [Button(id=f"{SORT_PREFIX}{sort}", title=_title(f"button.sort_{sort}", lang, 20)) for sort in SORTS]
    return cards._messages([text_for("choose_for.question", lang)], buttons=buttons)


def sorted_card(
    quote_set: QuoteSet, sort: str, lang: str = cards.DEFAULT_LANGUAGE, *, service_facts: bool | None = None,
) -> list[OutboundMessage]:
    """The same insurers in the order of ``sort``, as text, with Choose rows, the other two sorts and a person row.

    The list holds ten rows. The other-sort rows and the Talk-to-a-person row are always kept; when there are
    more Choose rows than room is left, the last Choose rows (lowest in this order) are dropped from the list.
    Every insurer stays in the text of the card.
    """
    if service_facts is None:
        service_facts = get_settings().show_service_facts
    ordered = sort_quotes(quote_set, sort, service_facts=service_facts)
    lines = [_line(n, quote, sort, lang, service_facts) for n, quote in enumerate(ordered, start=1)]
    paragraphs = [text_for(f"choose_for.head_{sort}", lang, count=len(ordered)), "\n".join(lines)]
    if not service_facts and sort != "price":
        paragraphs.append(text_for("choose_for.facts_hidden", lang))
    elif service_facts and any(
        getattr(q, attr) is not None and getattr(q, attr).label == "sample figure"
        for q in ordered for attr in ("claims_paid", "garages")
    ):
        paragraphs.append(text_for("choose_for.demo", lang))
    paragraphs.append(text_for("choose_for.closing", lang))
    tail = [ListRow(id=f"{SORT_PREFIX}{other}", title=_title(f"row.sort_{other}", lang, 24))
            for other in SORTS if other != sort and service_facts]
    tail.append(ListRow(id="talk_to_person", title=cards.text_for("row.talk_to_person", lang)))
    rows = [cards._choose_row(quote, lang) for quote in ordered][: MAX_LIST_ROWS - len(tail)] + tail
    return cards._messages(paragraphs, rows=rows, list_button=cards.text_for("list.button", lang))


def _ready(conn: sqlite3.Connection, renewal_id: int) -> dict[str, Any] | None:
    renewal = handlers_more._renewal(conn, renewal_id)
    if not handlers_more._is_open(conn, renewal) or handlers._hand_off_if_lapsed(conn, renewal):
        return None
    return renewal


@on_tap(QUESTION_TAP)
def ask(conn: sqlite3.Connection, renewal_id: int, tap_id: str) -> None:
    """Send the one question. It changes no state."""
    renewal = _ready(conn, renewal_id)
    if renewal is not None:
        outbound.send_all(conn, renewal_id, question_card(cards.language_of(renewal)))


@on_tap(SORT_PREFIX)
def answer(conn: sqlite3.Connection, renewal_id: int, tap_id: str) -> None:
    """Send the insurers on the prices the owner is looking at, sorted by the answer. No state changes."""
    sort = tap_id[len(SORT_PREFIX):]
    renewal = _ready(conn, renewal_id)
    if renewal is None:
        return
    if sort not in SORTS:
        outbound.send_all(conn, renewal_id, question_card(cards.language_of(renewal)))
        return
    quote_set, _ = handlers._current_view(conn, renewal)
    outbound.send_all(conn, renewal_id, sorted_card(quote_set, sort, cards.language_of(renewal)))
