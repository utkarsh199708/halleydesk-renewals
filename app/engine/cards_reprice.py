"""The fixed lines of re-pricing after a price hold ends (FR-14). Built in code, with no model call.

``price_change_note`` is the one extra line on the prices card of a new quote set: that the earlier
hold has ended, and what the owner's insurer cost then and costs today, with the difference in rupees.
Every figure comes from the stored quote sets (or the stored payment), never from the assistant.
``payment_link_expired_restart`` is the expired-link card for when the engine can restart from an open
payment (``app.engine.reprice.restart_after_payment_allowed``).

Strings are English and Hinglish (FR-26); another language falls back to English for a key it does not have,
and ``with_earlier_choice`` then leaves the extra row out rather than mix languages in the footer.
"""

from __future__ import annotations

from typing import Mapping, Sequence

from app.channel.limits import validate
from app.channel.templates import rupees
from app.engine import cards
from app.interfaces import ChannelLimitError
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
        "prices.footer_choice": (
            "Prices include GST and are held until {hold}. I am showing {shown} of {panel} insurers by a fixed rule: "
            "your current insurer, then the three lowest premiums, and {insurer}, your earlier choice. "
            "This is information to help you choose, not advice. (Demo: sample prices.)"
        ),
        "pay.expired_restart": (
            "The payment link for {amount} to {insurer} has expired, and that price is no longer held. "
            "Tap View policy details for today's prices."
        ),
    },
    # Roman-script Hinglish in the style of app/engine/cards_more.py. Button names are its Hinglish titles
    # ("Options dekhein" is View policy details). Past actions are said with "ho gaya" or "nikala".
    "hinglish": {
        "reprice.ended": "{hold} tak ke prices ab held nahi hain, isliye maine aaj ke liye renewal ka price phir se nikala hai.",
        "reprice.role.choice": ", aapki pehli choice,",
        "reprice.role.current": ", aapka current insurer,",
        "reprice.same": "{insurer}{role} aaj {new} hai, pehle jitna hi.",
        "reprice.more": "{insurer}{role} pehle {old} tha, aaj {new} hai: {difference} zyada.",
        "reprice.less": "{insurer}{role} pehle {old} tha, aaj {new} hai: {difference} kam.",
        "reprice.gone": "{insurer}{role} pehle {old} tha, aur aaj usne price nahi bheja.",
        "reprice.payment": "{insurer} ke liye {old} ka payment link expire ho gaya hai.",
        "reprice.payment_same": "{insurer} aaj {new} hai, pehle jitna hi.",
        "reprice.payment_more": "{insurer} aaj {new} hai: {difference} zyada.",
        "reprice.payment_less": "{insurer} aaj {new} hai: {difference} kam.",
        "reprice.payment_gone": "{insurer} ne aaj price nahi bheja.",
        "prices.footer_choice": (
            "Prices mein GST shaamil hai aur {hold} tak valid hain. Main ek tay niyam se {panel} mein se {shown} insurers "
            "dikha rahi hoon: aapka current insurer, phir sabse kam premium wale teen, aur {insurer}, aapki pehli choice. "
            "Yeh chunne mein madad ke liye jaankari hai, salah nahi. (Demo: sample prices.)"
        ),
        "pay.expired_restart": (
            "{insurer} ke liye {amount} ka payment link expire ho gaya hai, aur woh price ab held nahi hai. "
            "Aaj ke prices ke liye Options dekhein dabayein."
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


def with_earlier_choice(
    messages: Sequence[OutboundMessage], new: QuoteSet, shown_count: int, insurer_name: str, lang: str = cards.DEFAULT_LANGUAGE
) -> list[OutboundMessage] | None:
    """The prices card with its footer saying why the extra last row is there: the owner's earlier choice.

    ``messages`` is ``cards.prices_card`` for the shortlist plus that one row (``also`` not used, so the
    card carries the standard footer). Returns None when the footer cannot be put right (another
    language's footer, or a message past the channel limits): the caller then leaves the row out, so a
    card never states a rule it does not follow.
    """
    if lang not in STRINGS and lang != cards.DEFAULT_LANGUAGE:
        if cards.text_for("prices.footer", lang, hold="", shown=0, panel=0) != cards.text_for("prices.footer", hold="", shown=0, panel=0):
            return None  # that language has its own footer; an English replacement would mix languages
    panel = len(new.quotes) + len(new.unanswered)
    hold = cards.hold_text(new.valid_until)
    standard = cards.text_for("prices.footer", lang, hold=hold, shown=shown_count, panel=panel)
    footer = text("prices.footer_choice", lang, hold=hold, shown=shown_count, panel=panel, insurer=insurer_name)
    found = False
    out: list[OutboundMessage] = []
    for message in messages:
        if message.text and standard in message.text and not found:
            message = message.model_copy(update={"text": message.text.replace(standard, footer, 1)})
            found = True
        try:
            validate(message)
        except ChannelLimitError:
            return None
        out.append(message)
    return out if found else None


def payment_link_expired_restart(amount: int, insurer_name: str, lang: str = cards.DEFAULT_LANGUAGE) -> list[OutboundMessage]:
    """A tap while the payment link has run out with its hold, when View policy details can re-price from it."""
    line = text("pay.expired_restart", lang, amount=rupees(amount), insurer=insurer_name)
    return cards._messages([line], buttons=[cards._options_button(lang), cards._person_button(lang)])
