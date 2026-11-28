"""The fixed lines of re-pricing after a price hold ends (FR-14). Built in code, with no model call.

``price_change_note`` is the one extra line on the prices card of a new quote set: that the earlier
hold has ended, and what the owner's insurer cost then and costs today, with the difference in rupees.
Every figure comes from the stored quote sets (or the stored payment), never from the assistant.
``payment_link_expired_restart`` is the expired-link card for when the engine can restart from an open
payment (``app.engine.reprice.restart_after_payment_allowed``).

Strings are English; another language falls back to English for a key it does not have.
"""

from __future__ import annotations

from typing import Mapping

from app.channel.templates import rupees
from app.engine import cards
from app.models import OutboundMessage, QuoteSet

STRINGS: dict[str, dict[str, str]] = {
    "en": {
        "reprice.ended": "The prices held until {hold} have ended, so I have priced the renewal again for today.",
        "reprice.role.choice": ", your earlier choice,",
        "reprice.role.current": ", your current insurer,",
        "reprice.same": "{insurer}{role} is {new} today, the same as before.",
        "reprice.more": "{insurer}{role} was {old} and is {new} today: {difference} more.",
        "reprice.less": "{insurer}{role} was {old} and is {new} today: {difference} less.",
        "reprice.gone": "{insurer}{role} was {old} and did not return a price today.",
        "reprice.payment": "The payment link for {old} to {insurer} has expired.",
        "reprice.payment_same": "{insurer} is {new} today, the same as before.",
        "reprice.payment_more": "{insurer} is {new} today: {difference} more.",
        "reprice.payment_less": "{insurer} is {new} today: {difference} less.",
        "reprice.payment_gone": "{insurer} did not return a price today.",
        "pay.expired_restart": (
            "The payment link for {amount} to {insurer} has expired, and that price is no longer held. "
            "Tap View policy details for today's prices."
        ),
    },
}

FOCUS_ROLES = ("choice", "current", "payment")


def text(key: str, lang: str = cards.DEFAULT_LANGUAGE, **params: object) -> str:
    """The string ``key`` in ``lang``, filled with ``params``; English when the language lacks it."""
    english = STRINGS[cards.DEFAULT_LANGUAGE][key]
    template = STRINGS.get(lang, {}).get(key, english)
    try:
        return template.format(**params)
    except (KeyError, IndexError, ValueError):
        return english.format(**params)


def _total(quote_set: QuoteSet, insurer_code: str) -> int | None:
    quote = next((item for item in quote_set.quotes if item.insurer_code == insurer_code), None)
    return int(quote.premium.total or 0) if quote is not None else None


def price_change_note(
    old: QuoteSet,
    new: QuoteSet,
    focus: Mapping[str, object] | None,
    lang: str = cards.DEFAULT_LANGUAGE,
) -> str:
    """The line on the new prices card: the earlier hold ended, and the old and the new figure.

    ``focus`` is ``{"insurer_code", "insurer_name", "old_total", "role"}`` with ``role`` one of
    ``choice`` (the insurer the owner chose from the old prices), ``current`` (the current insurer)
    or ``payment`` (the insurer of the payment link that expired; ``old_total`` is its amount).
    None leaves the figure out.
    """
    role = str(focus["role"]) if focus else None
    sentences = [] if role == "payment" else [text("reprice.ended", lang, hold=cards.hold_text(old.valid_until))]
    if not focus:
        return " ".join(sentences)
    name = str(focus["insurer_name"])
    was = int(focus["old_total"])  # type: ignore[arg-type]
    now = _total(new, str(focus["insurer_code"]))
    if role == "payment":
        sentences.append(text("reprice.payment", lang, old=rupees(was), insurer=name))
        prefix = "reprice.payment_"
        words = {"insurer": name}
    else:
        prefix = "reprice."
        words = {"insurer": name, "role": text(f"reprice.role.{role}", lang)}
    if now is None:
        sentences.append(text(prefix + "gone", lang, old=rupees(was), **words))
    elif now == was:
        sentences.append(text(prefix + "same", lang, new=rupees(now), **words))
    else:
        key = prefix + ("more" if now > was else "less")
        sentences.append(text(key, lang, old=rupees(was), new=rupees(now), difference=rupees(abs(now - was)), **words))
    return " ".join(sentences)


def payment_link_expired_restart(amount: int, insurer_name: str, lang: str = cards.DEFAULT_LANGUAGE) -> list[OutboundMessage]:
    """A tap while the payment link has run out with its hold, when View policy details can re-price from it."""
    line = text("pay.expired_restart", lang, amount=rupees(amount), insurer=insurer_name)
    return cards._messages([line], buttons=[cards._options_button(lang), cards._person_button(lang)])
