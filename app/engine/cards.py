"""The fixed cards the engine sends for taps (PRD 4.4, 4.8, 4.9 and section 5).

Every card is built in code from the renewal record and the stored quotes; no
model is involved. The words come from a string table, ``STRINGS``, so another
language can be added with ``register_language`` without touching the builders.
A key that a language does not have falls back to English.

Each builder returns ``OutboundMessage`` objects that pass the channel limits:
at most 3 buttons, 10 list rows, 1,024 characters of text, 20 characters for a
button title and 24 for a row title. A card whose text would run over is sent as
text messages: a plain text message may hold 4,096 characters, the message that carries the buttons or
the list 1,024. The text is never cut inside a sentence, and the controls go on the last message.
"""

from __future__ import annotations

import os
from datetime import date, datetime
from typing import Any, Iterable, Mapping, Sequence

from app import clock
from app.channel.limits import MAX_BODY, MAX_BUTTON_TITLE, MAX_BUTTONS, MAX_LIST_ROWS, MAX_ROW_TITLE, MAX_TEXT
from app.channel.templates import format_date, rupees
from app.config import get_settings
from app.db import from_json
from app.models import Button, ListRow, OutboundMessage, Quote, QuoteSet, RenewalDue
from app.policy.posp import posp_line
from app.quotes import catalog, compare, rules

DEFAULT_LANGUAGE = "en"
CLOSURE_REASONS = ("not_my_car", "sold", "renewed_elsewhere")

STRINGS: dict[str, dict[str, str]] = {
    "en": {
        # Buttons (20 characters at most) and list rows (24 at most).
        "button.see_options": "View policy details",
        "button.talk_to_person": "Talk to a person",
        "button.confirm_pay": "Confirm and pay",
        "button.change": "Change something",
        "button.check_again": "Check again",
        "list.button": "Choose or compare",
        "row.choose": "Choose {insurer}",
        "row.compare": "Compare these {count}",
        "row.help_me_choose": "Help me choose",
        "row.see_all": "See all {count} insurers",
        "row.change_cover": "Change cover",
        "row.something_wrong": "Something is wrong",
        "row.talk_to_person": "Talk to a person",
        "link.pay": "Pay {amount}",
        # Words used inside sentences.
        "cover.comprehensive": "comprehensive",
        "cover.own_damage": "own damage only",
        "cover.third_party": "third party only",
        "addon.zero_dep": "zero depreciation",
        "addon.roadside_assistance": "roadside assistance",
        "addon.engine_protect": "engine protect",
        "addon.consumables": "consumables cover",
        "join.and": " and ",
        "label.current": "your current insurer",
        "label.lowest": "lowest premium",
        "label.lowest_answered": "lowest of the insurers that answered",
        # The prices card (PRD 4.4, message 2).
        "prices.record": (
            "Here is what I have on record: {vehicle}, {year}, {registration}. "
            "Current policy: {insurer}, {cover}{addons}. Claims this policy year: {claims}."
        ),
        "prices.addons_with": ", with {addons}",
        "prices.claims_none": "none",
        "ncb.up": (
            "Because you made no claim, your No Claim Bonus goes up from {old}% to {new}%. "
            "That discount is already in these prices."
        ),
        "ncb.same": (
            "Because you made no claim, your No Claim Bonus stays at {new}%. That discount is already in these prices."
        ),
        "ncb.reset": (
            "Because of the claim in this policy year, your No Claim Bonus goes from {old}% to {new}%. "
            "These prices carry no bonus discount."
        ),
        "ncb.plain": "Your No Claim Bonus at renewal is {new}%. It is already in these prices.",
        "prices.same_cover": "Same cover as today, insured value {idv}, one year from {start}:",
        "prices.other_cover": "Cover: {cover}{addons}, insured value {idv}, one year from {start}:",
        "prices.row": "{n}. {insurer}: {premium}{labels}",
        "prices.answered": "{answered} of {panel} insurers returned a price.",
        "prices.current_no_price": "{insurer}, your current insurer, did not return a price.",
        "prices.footer": (
            "Prices include GST and are held until {hold}. I am showing {shown} of {panel} insurers by a fixed rule: "
            "your current insurer, then the three lowest premiums. "
            "This is information to help you choose, not advice. (Demo: sample prices.)"
        ),
        "prices.footer_also": (
            "Prices include GST and are held until {hold}. I am showing {shown} of {panel} insurers by a fixed rule: "
            "your current insurer, then the three lowest premiums, and {insurer} because you named it. "
            "This is information to help you choose, not advice. (Demo: sample prices.)"
        ),
        # The all-insurers card.
        "all.header": "All {answered} insurers that returned a price, for the same cover, insured value {idv}:",
        "all.footer": (
            "Prices include GST and are held until {hold}. They are listed with your current insurer first, "
            "then from the lowest premium up. This is information to help you choose, not advice. (Demo: sample prices.)"
        ),
        # The comparison card (PRD 4.4, message 3).
        "compare.header": "The cover is the same in all {count}. Here is what differs:",
        "compare.row": "• {insurer}: {premium}{facts}",
        "compare.cashless_yes": "cashless at your dealer's workshop: yes",
        "compare.cashless_no": "cashless at your dealer's workshop: no",
        "compare.claims": "claims paid {value}%",
        "compare.garages": "{value} garages",
        "compare.cheaper": "In plain words: {low} costs {difference} less than {current}, your current insurer.",
        "compare.current_lowest": "In plain words: {current}, your current insurer, has the lowest premium of these {count}.",
        "compare.lowest_only": "In plain words: {low} has the lowest premium of these {count}.",
        "compare.workshop_all": "All {count} have a cashless tie-up with the workshop of {dealer}.",
        "compare.workshop_none": "None of these {count} has a cashless tie-up with the workshop of {dealer}.",
        "compare.workshop_one": "{names} has a cashless tie-up with the workshop of {dealer}; {rest}.",
        "compare.workshop_many": "{names} have a cashless tie-up with the workshop of {dealer}; {rest}.",
        "compare.rest_one": "the other one does not",
        "compare.rest_many": "the other {count} do not",
        "compare.note": (
            '"Claims paid" is the share of claims an insurer settled in a year. '
            "It does not tell you how any one claim will go."
        ),
        "compare.demo_all": (
            "(Demo: claims-paid and garage numbers are sample figures, not published data. "
            "Workshop tie-ups are sample data from the dealer record.)"
        ),
        "compare.demo_figures": "(Demo: claims-paid and garage numbers are sample figures, not published data.)",
        "compare.demo_workshops": "(Demo: workshop tie-ups are sample data from the dealer record.)",
        # The summary before payment (PRD 4.4, message 4).
        "summary.head": "You chose {insurer}. Please check before I create the payment link:",
        "summary.car": "• Car: {vehicle}, {registration}",
        "summary.cover": "• Cover: {cover}",
        "summary.idv": "• Insured value: {idv}",
        "summary.ncb": "• No Claim Bonus: {ncb}%",
        "summary.period": "• Policy period: {start} to {end}",
        "summary.premium": "• Premium: {premium} including GST",
        "summary.kyc": "• KYC on record (simulated)",
        "summary.hold": "This price is held until {hold}.",
        # Payment.
        "pay.link": (
            "Here is your payment link for {amount} to {insurer}. (Demo payment page: no real money moves.)\n"
            "It works until {hold}. Your policy is issued as soon as the payment is confirmed.\n"
            "I will never ask for your card number, PIN or OTP in this chat."
        ),
        "pay.not_seen": (
            "I checked with the payment provider and I do not see a payment on this link yet. "
            "If money has left your account, it usually confirms within a few minutes. Please do not pay twice. "
            "I will message you the moment it is confirmed."
        ),
        "pay.open": (
            "A payment link for {amount} to {insurer} is already open. It is in an earlier message. "
            "To change the insurer or the cover now, please tap Talk to a person."
        ),
        "pay.expired": (
            "The payment link for {amount} to {insurer} has expired, and that price is no longer held. "
            "To renew at today's prices, please tap Talk to a person."
        ),
        "pay.expired_not_seen": (
            "I checked with the payment provider and I do not see a payment on this link. "
            "The link for {amount} to {insurer} has expired, and that price is no longer held. "
            "If money has left your account, or to renew at today's prices, please tap Talk to a person."
        ),
        "pay.after_close": (
            "A payment of {amount} was confirmed after this renewal was closed, so no policy has been issued. "
            "A member of the {partner} team will contact you about the payment."
        ),
        "pay.confirmed_not_issued": (  # RR-333: a confirmed payment the engine never finished (a crash)
            "Your payment of {amount} is confirmed. Your policy has not been issued yet, so I have asked a member of "
            "the {partner} team to finish it. It will be sent in this chat."
        ),
        "issued.done": (
            "This renewal is complete: your policy {policy_number} is issued. "
            "The policy document is in an earlier message."
        ),
        "issued.paid": "Your payment is confirmed. Your policy details are in an earlier message.",
        # Handoff, opt-out, closure.
        "handoff.message": (
            "I've asked a member of the {partner} team to help. They work 9:30 am to 6:30 pm, Monday to Saturday, "
            "and will message or call you on this number. I'll stay quiet until they hand back."
        ),
        "handoff.pay_paused": "The payment link is paused until then; nothing can be charged on it.",
        "handoff.lapsed": (
            "Because the policy has lapsed, the insurer may need to inspect the car first. "
            "I've asked a person to help. The {partner} team works 9:30 am to 6:30 pm, Monday to Saturday, "
            "and will message or call you on this number."
        ),
        "handoff.tap": (
            "A member of the {partner} team is helping you now, so the buttons are paused. They will reply here."
        ),
        "optout.confirm": (
            "Done. You will not get renewal messages from us on WhatsApp. "
            "Your policy on {registration} still ends on {expiry}. To start them again, reply START or contact {dealer}."
        ),
        "optout.confirm_lapsed": (
            "Done. You will not get renewal messages from us on WhatsApp. "
            "Your policy on {registration} ended on {expiry}. To start them again, reply START or contact {dealer}."
        ),
        "optout.stopped": "Messages are stopped for this number. To start them again, reply START or contact {dealer}.",
        # After "Not my car", "I sold the car" or "I already renewed" the number may belong to someone else:
        # no registration, no end date and no dealer (PRD 4.9).
        "optout.confirm_closed": (
            "Done. You will not get renewal messages from us on WhatsApp. "
            "To start them again, reply START or contact {partner}."
        ),
        "optout.stopped_closed": (
            "Messages are stopped for this number. To start them again, reply START or contact {partner}."
        ),
        # The confirm card for a message that may ask us to stop and is not clear (PRD 4.8). One fixed English
        # wording with no policy details, like the confirmation. Only a tap on one of its two rows acts.
        "optout.ask": (
            "I have not stopped anything yet. Do you want me to stop all renewal messages to this number? "
            "Please tap one of the two choices in the list below."
        ),
        "optout.ask_again": (
            "I can only act on a tap here, so nothing has changed. Do you want me to stop all renewal messages "
            "to this number? Please tap one of the two choices in the list below."
        ),
        "list.optout_button": "Choose one",
        "row.optout_yes": "Yes, stop all messages",
        "row.optout_no": "No, keep them",
        "optout.expired": (
            "That choice has expired, so nothing has been stopped. To stop all renewal messages to this number, "
            "reply STOP."
        ),
        "optout.kept": (
            "Okay, nothing has been stopped. You will keep getting renewal messages on this number. "
            "To stop them at any time, reply STOP."
        ),
        # START after an opt-out (PRD 4.8). One fixed English wording; no policy details on a closed renewal.
        "optin.confirm": (
            "Done. Renewal messages are on again for this number. "
            "Your policy on {registration} still ends on {expiry}. To stop them at any time, reply STOP."
        ),
        "optin.confirm_lapsed": (
            "Done. Renewal messages are on again for this number. "
            "Your policy on {registration} ended on {expiry}. To stop them at any time, reply STOP."
        ),
        "optin.confirm_closed": (
            "Done. Renewal messages are on again for this number. To stop them at any time, reply STOP."
        ),
        "optin.already_on": (
            "Messages are already on for this number, so there is nothing to start. To stop them at any time, reply STOP."
        ),
        # The reply to a wish for a break ("don't message me today", "stop for a while"). Nothing is paused.
        "break.cannot": "I can't pause the messages for a set time from a typed message, so nothing has changed.",
        "break.snooze": "For a break, tap Remind me later on the reminder message.",
        "break.stop": "To stop these messages for good, reply STOP: that only stops the renewal messages; {policy}.",
        "break.policy": "your policy stays as it is and still ends on {expiry}",
        "break.policy_lapsed": "your policy ended on {expiry}",
        "closed.not_my_car": "Sorry for the trouble. I won't message this number about this car again.",
        "closed.sold": "Thank you for telling me. I have closed this renewal and won't send more reminders about this car.",
        "closed.renewed_elsewhere": (
            "Thank you for telling me. I have noted that this car is already renewed and closed this renewal. "
            "I won't send more reminders about it."
        ),
        "closed.already": "This renewal is closed, so that option is no longer available.",
        "closed.text": (
            "This renewal is closed, so I can't help with it in this chat. If something is wrong, tap Talk to a person."
        ),
        # Short fixed lines.
        "line.expired": "That price is no longer held. Tap View policy details for today's prices.",
        "line.unknown": "Sorry, that option is not available right now. You can type your question, or use a button below.",
        "line.no_assistant": "Sorry, I can't answer typed questions right now. You can still use the buttons below.",
    }
}
"""The words of every card, by language. English is complete; other languages may be partial."""


# --------------------------------------------------------------------------
# The string table
# --------------------------------------------------------------------------


def register_language(code: str, table: Mapping[str, str]) -> None:
    """Add (or extend) the strings of a language, for example ``register_language("hinglish", {...})``.

    Keys and ``{placeholders}`` are those of ``STRINGS["en"]``. A missing key, or a line whose
    placeholders do not fit, falls back to English.
    """
    if not code or not isinstance(code, str):
        raise ValueError("A language needs a code.")
    STRINGS.setdefault(code, {}).update(dict(table))


def languages() -> tuple[str, ...]:
    """The language codes that have a string table."""
    return tuple(STRINGS)


def language_of(renewal_row: Mapping[str, Any] | None) -> str:
    """The language for this owner's cards: the one stored on the renewal, if it has a table."""
    try:
        code = renewal_row["language"] if renewal_row is not None else None
    except (KeyError, IndexError, TypeError):
        code = None
    return code if code in STRINGS else DEFAULT_LANGUAGE


def text_for(key: str, lang: str = DEFAULT_LANGUAGE, **params: Any) -> str:
    """The string ``key`` in ``lang``, filled with ``params``; English when the language lacks it."""
    english = STRINGS[DEFAULT_LANGUAGE][key]
    template = STRINGS.get(lang, {}).get(key, english)
    try:
        return template.format(**params)
    except (KeyError, IndexError, ValueError):
        return english.format(**params)


def _title(key: str, lang: str, limit: int, **params: Any) -> str:
    """A button or row title that fits the limit: the language's, else the English one, else cut short."""
    title = text_for(key, lang, **params)
    if len(title) > limit:
        title = text_for(key, DEFAULT_LANGUAGE, **params)
    return title if len(title) <= limit else title[: limit - 1].rstrip() + "…"


# --------------------------------------------------------------------------
# Facts and formats
# --------------------------------------------------------------------------


class Facts:
    """The facts of one renewal that the cards print."""

    def __init__(self, renewal_row: Mapping[str, Any]) -> None:
        raw = renewal_row["record"]
        self.record: RenewalDue = rules.as_record(from_json(raw) if isinstance(raw, (str, bytes)) else raw)
        policy, vehicle = self.record.policy, self.record.vehicle
        self.partner = get_settings().partner_name
        self.dealer = self.record.dealer.dealer_name
        self.vehicle = f"{vehicle.make} {vehicle.model}"
        self.vehicle_long = " ".join(part for part in (vehicle.make, vehicle.model, vehicle.variant) if part)
        if vehicle.fuel:
            self.vehicle_long += f", {vehicle.fuel.lower()}"
        self.year = vehicle.manufacture_year
        self.registration = "".join(vehicle.registration_number.split())
        self.expiry: date = policy.expiry_date
        self.lapsed = rules.is_lapsed(self.record)
        self.current_code = policy.insurer_code
        self.current_name = catalog.insurer_name(policy.insurer_code)


def hold_text(moment: datetime | str | None) -> str:
    """When a price hold ends, as people say it: 10:00 am on 2 Dec 2026."""
    when = clock.to_ist(moment) if moment is not None else clock.now()
    hour = when.hour % 12 or 12
    return f"{hour}:{when.minute:02d} {'am' if when.hour < 12 else 'pm'} on {format_date(when.date())}"


def _join(names: Sequence[str], lang: str) -> str:
    """'A', 'A and B', 'A, B and C'."""
    names = list(names)
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + text_for("join.and", lang) + names[-1]


def _cover_words(cover_type: str, lang: str) -> str:
    return text_for(f"cover.{cover_type}", lang) if f"cover.{cover_type}" in STRINGS["en"] else cover_type


def _addon_words(addons: Iterable[str], lang: str) -> list[str]:
    return [text_for(f"addon.{code}", lang) if f"addon.{code}" in STRINGS["en"] else code.replace("_", " ") for code in addons]


def _number(value: float | int) -> str:
    """99.5 stays 99.5; 96.0 becomes 96."""
    return f"{float(value):g}"


def _count(value: float | int) -> str:
    return f"{int(value):,}"


# --------------------------------------------------------------------------
# Fitting text and controls into the channel limits
# --------------------------------------------------------------------------


def split_text(text: str, limit: int = MAX_TEXT) -> list[str]:
    """Cut long text into pieces of at most ``limit`` characters, at a line, sentence or word end.

    The default is the length of a plain WhatsApp text message, so an answer of up to 4,096 characters goes
    out as one message instead of two or three.
    """
    pieces: list[str] = []
    rest = (text or "").strip()
    while len(rest) > limit:
        window = rest[: limit + 1]
        cut = window.rfind("\n")
        if cut < limit // 2:
            cut = max(window.rfind(". "), window.rfind("? "), window.rfind("! ")) + 1
        if cut < limit // 2:
            cut = window.rfind(" ")
        if cut <= 0:
            cut = limit
        pieces.append(rest[:cut].rstrip())
        rest = rest[cut:].lstrip()
    if rest:
        pieces.append(rest)
    return pieces


def _pack(paragraphs: Sequence[str], limit: int = MAX_BODY) -> list[str]:
    """Join paragraphs with line breaks into as few texts of at most ``limit`` characters as possible.

    A line break is put only between two paragraphs. A paragraph longer than ``limit`` is cut at a sentence or
    word end into pieces that each start a message of their own, so no line break is ever added inside one.
    """
    texts: list[str] = []
    current = ""
    for paragraph in paragraphs:
        for index, piece in enumerate(split_text(paragraph, limit)):
            if not current:
                current = piece
            elif index == 0 and len(current) + 1 + len(piece) <= limit:
                current = f"{current}\n{piece}"
            else:
                texts.append(current)
                current = piece
    if current:
        texts.append(current)
    return texts


def _text_pieces(paragraphs: Sequence[str]) -> list[str]:
    """The paragraphs as the texts of one card, fewest messages first, no sentence cut.

    A card that fits in one message, or in two of 1,024 characters, is packed as it always was. A longer
    one puts its closing paragraphs in the last message (it carries the controls, so 1,024 characters at
    most) and everything before them in plain text messages of up to 4,096 characters each. Lines are
    joined only between paragraphs; when the closing paragraph is itself too long, its first part is
    put back together with spaces, as it was written, and the last 1,024 characters or fewer stay with the controls.
    """
    packed = _pack(paragraphs, MAX_BODY) or [""]
    if len(packed) <= 2:
        return packed
    head = [paragraph for paragraph in paragraphs if paragraph and paragraph.strip()]
    last = head.pop()
    tail: list[str] = []
    if len(last) > MAX_BODY:
        pieces = split_text(last, MAX_BODY)
        tail = [pieces[-1]]
        head.append(" ".join(pieces[:-1]))
    else:
        tail = [last]
        size = len(last)
        while head and size + 1 + len(head[-1]) <= MAX_BODY:
            size += 1 + len(head[-1])
            tail.insert(0, head.pop())
    texts = _pack(head, MAX_TEXT) + ["\n".join(tail)]
    return texts if len(texts) < len(packed) else packed


def _messages(
    paragraphs: Sequence[str],
    *,
    buttons: Sequence[Button] = (),
    rows: Sequence[ListRow] = (),
    list_button: str | None = None,
    link_title: str | None = None,
    link_url: str | None = None,
) -> list[OutboundMessage]:
    """The paragraphs as one message, or more when the text is long; the controls go on the last."""
    controls = bool(rows or link_url or buttons)
    texts = _text_pieces(paragraphs) if controls else (_pack(paragraphs, MAX_TEXT) or [""])
    messages = [OutboundMessage(kind="text", category="session", text=text) for text in texts[:-1]]
    last = texts[-1]
    if rows:
        messages.append(
            OutboundMessage(kind="list", category="session", text=last, list_button=list_button, rows=list(rows)[:MAX_LIST_ROWS])
        )
    elif link_url:
        messages.append(
            OutboundMessage(kind="link_button", category="session", text=last, link_title=link_title, link_url=link_url)
        )
    elif buttons:
        messages.append(OutboundMessage(kind="buttons", category="session", text=last, buttons=list(buttons)[:MAX_BUTTONS]))
    else:
        messages.append(OutboundMessage(kind="text", category="session", text=last))
    return messages


def _button(tap_id: str, key: str, lang: str) -> Button:
    return Button(id=tap_id, title=_title(key, lang, MAX_BUTTON_TITLE))


def _person_button(lang: str) -> Button:
    return _button("talk_to_person", "button.talk_to_person", lang)


def _options_button(lang: str) -> Button:
    return _button("see_options", "button.see_options", lang)


def _choose_row(quote: Quote, lang: str) -> ListRow:
    """A 'Choose <insurer>' row. A long insurer name falls back to its short name."""
    names = [quote.insurer_name, (catalog.insurer(quote.insurer_code) or {}).get("short_name") or quote.insurer_code]
    for name in names:
        title = text_for("row.choose", lang, insurer=name)
        if len(title) <= MAX_ROW_TITLE:
            break
    else:
        title = _title("row.choose", lang, MAX_ROW_TITLE, insurer=names[-1])
    return ListRow(id=f"choose:{quote.quote_id}", title=title)


# The rows under the Choose rows. When an extra insurer row takes the list past ten rows,
# rows are dropped in the order of ``_DROP_ORDER`` until it fits.
_EXTRA_ROWS = (
    ("compare", "row.compare"),
    ("help_me_choose", "row.help_me_choose"),
    ("choose_for", ""),  # RR-15: only when RENEWALS_HELP_ME_CHOOSE_ROW is on (default off)
    ("see_all", "row.see_all"),
    ("change_cover", "row.change_cover"),
    ("something_wrong", "row.something_wrong"),
    ("talk_to_person", "row.talk_to_person"),
)
_DROP_ORDER = ("change_cover", "help_me_choose", "see_all", "compare", "something_wrong")
OPTIONAL_ROW_IDS = ("help_me_choose", "change_cover")
"""Rows that are shown only when a handler for them exists (they belong to the later paths)."""


CHOOSE_FOR_TITLE = "What matters most?"  # English only; kept out of STRINGS so the language tables stay as they are


def _choose_for_row_on() -> bool:
    """RR-15: the 'What matters most?' row (one question, three sorts). Off unless RENEWALS_HELP_ME_CHOOSE_ROW is true."""
    return os.environ.get("RENEWALS_HELP_ME_CHOOSE_ROW", "").strip().lower() in ("1", "true", "yes", "on")


def option_rows(
    shown: Sequence[Quote], quote_set: QuoteSet, lang: str = DEFAULT_LANGUAGE, optional_rows: Iterable[str] = ()
) -> list[ListRow]:
    """The list under a prices or comparison card: one Choose row per insurer shown, then the other rows."""
    allowed = set(optional_rows)
    panel = len(quote_set.quotes) + len(quote_set.unanswered)
    extras: list[tuple[str, str]] = []
    for tap_id, key in _EXTRA_ROWS:
        if tap_id in OPTIONAL_ROW_IDS and tap_id not in allowed:
            continue
        if tap_id == "choose_for" and not _choose_for_row_on():
            continue
        if tap_id == "choose_for":
            extras.append((tap_id, CHOOSE_FOR_TITLE))
            continue
        extras.append((tap_id, _title(key, lang, MAX_ROW_TITLE, count=panel if tap_id == "see_all" else len(shown))))
    for tap_id in _DROP_ORDER:
        if len(shown) + len(extras) <= MAX_LIST_ROWS:
            break
        extras = [item for item in extras if item[0] != tap_id]
    rows = [_choose_row(quote, lang) for quote in shown]
    rows += [ListRow(id=tap_id, title=title) for tap_id, title in extras]
    return rows[:MAX_LIST_ROWS]


# --------------------------------------------------------------------------
# Prices, all insurers, comparison
# --------------------------------------------------------------------------


def _ncb_line(facts: Facts, quote_set: QuoteSet, lang: str) -> str | None:
    """What happens to the No Claim Bonus at this renewal, from the record and the quote set."""
    if quote_set.cover_type == "third_party":
        return None
    old, new = facts.record.policy.ncb_percent, quote_set.ncb_percent
    if facts.record.policy.claims_in_term > 0:
        return text_for("ncb.reset" if old > 0 else "ncb.plain", lang, old=old, new=new)
    if new > old:
        return text_for("ncb.up", lang, old=old, new=new)
    if new == old:
        return text_for("ncb.same", lang, new=new)
    return text_for("ncb.plain", lang, new=new)


def _price_labels(option: Mapping[str, Any], lang: str) -> str:
    """' (your current insurer, lowest premium)' for a price row, or ''."""
    words = []
    for label in option["labels"]:
        if label == compare.LABEL_CURRENT:
            words.append(text_for("label.current", lang))
        elif label == compare.LABEL_LOWEST:
            words.append(text_for("label.lowest", lang))
        elif label == compare.LABEL_LOWEST_ANSWERED:
            words.append(text_for("label.lowest_answered", lang))
    return f" ({', '.join(words)})" if words else ""


def _price_rows(facts: Facts, quote_set: QuoteSet, shown: Sequence[Quote], lang: str) -> list[str]:
    view = compare.compare(quote_set, facts.record, [quote.insurer_code for quote in shown])
    return [
        text_for(
            "prices.row", lang, n=index, insurer=option["insurer_name"], premium=rupees(option["premium"]),
            labels=_price_labels(option, lang),
        )
        for index, option in enumerate(view["options"], start=1)
    ]


def _cover_phrase(facts: Facts, quote_set: QuoteSet, lang: str) -> str:
    """The line that says which cover the prices are for."""
    policy = facts.record.policy
    start = format_date(quote_set.period_start) if quote_set.period_start else ""
    same = quote_set.cover_type == policy.cover_type and set(quote_set.addons) == set(policy.addons)
    if same:
        return text_for("prices.same_cover", lang, idv=rupees(quote_set.idv), start=start)
    addons = _addon_words(quote_set.addons, lang)
    return text_for(
        "prices.other_cover", lang, cover=_cover_words(quote_set.cover_type, lang),
        addons=text_for("prices.addons_with", lang, addons=_join(addons, lang)) if addons else "",
        idv=rupees(quote_set.idv), start=start,
    )


def prices_card(
    renewal_row: Mapping[str, Any],
    quote_set: QuoteSet,
    shown: Sequence[Quote],
    lang: str = DEFAULT_LANGUAGE,
    *,
    also: str | None = None,
    optional_rows: Iterable[str] = (),
    note: str | None = None,
) -> list[OutboundMessage]:
    """The standard prices card: the record facts used, the insurers shown, the rule, the hold.

    ``shown`` comes from ``app.quotes.compare.shortlist`` (the fixed rule); ``also`` is the code of
    an insurer added because the owner named it. ``note`` is one extra line (a later path uses it
    to state a price difference).
    """
    from app.engine import cards_tata  # RR-12: the four-section card, behind RENEWALS_TATA_FIT (off by default)

    if cards_tata.enabled():
        return cards_tata.prices_card(renewal_row, quote_set, shown, lang, also=also, optional_rows=optional_rows, note=note)
    facts = Facts(renewal_row)
    policy = facts.record.policy
    addons = _addon_words(policy.addons, lang)
    claims = text_for("prices.claims_none", lang) if policy.claims_in_term == 0 else str(policy.claims_in_term)
    paragraphs = [
        text_for(
            "prices.record", lang, vehicle=facts.vehicle_long, year=facts.year, registration=facts.registration,
            insurer=facts.current_name, cover=_cover_words(policy.cover_type, lang),
            addons=text_for("prices.addons_with", lang, addons=_join(addons, lang)) if addons else "", claims=claims,
        )
    ]
    ncb = _ncb_line(facts, quote_set, lang)
    if ncb:
        paragraphs.append(ncb)
    # RR-178: imported OEM driving score and eligible own-damage benefit (programme terms; subject to insurer).
    try:
        from app.policy import connected_car

        viewed = connected_car.view_for(facts.record.model_dump(mode="python", by_alias=True))
        if viewed is not None:
            paragraphs.extend(viewed.lines)
    except Exception:
        pass
    paragraphs.append(_cover_phrase(facts, quote_set, lang))
    paragraphs += _price_rows(facts, quote_set, shown, lang)
    if note:
        paragraphs.append(note)

    panel = len(quote_set.quotes) + len(quote_set.unanswered)
    if quote_set.unanswered:
        paragraphs.append(text_for("prices.answered", lang, answered=len(quote_set.quotes), panel=panel))
        if all(quote.insurer_code != facts.current_code for quote in quote_set.quotes):
            paragraphs.append(text_for("prices.current_no_price", lang, insurer=facts.current_name))
    hold = hold_text(quote_set.valid_until)
    named = also if also and any(quote.insurer_code == also for quote in shown) else None
    standard = compare.shortlist(quote_set, facts.current_code)
    if named and all(quote.insurer_code != named for quote in standard):
        paragraphs.append(
            text_for("prices.footer_also", lang, hold=hold, shown=len(shown), panel=panel, insurer=catalog.insurer_name(named))
        )
    else:
        paragraphs.append(text_for("prices.footer", lang, hold=hold, shown=len(shown), panel=panel))
    return _messages(
        paragraphs, rows=option_rows(shown, quote_set, lang, optional_rows),
        list_button=_title("list.button", lang, MAX_BUTTON_TITLE),
    )


def all_insurers_card(
    renewal_row: Mapping[str, Any], quote_set: QuoteSet, lang: str = DEFAULT_LANGUAGE
) -> list[OutboundMessage]:
    """Every insurer that returned a price, with one Choose row each (ten on the full panel)."""
    facts = Facts(renewal_row)
    ordered = compare.order(quote_set, facts.current_code)[:MAX_LIST_ROWS]
    panel = len(quote_set.quotes) + len(quote_set.unanswered)
    paragraphs = [text_for("all.header", lang, answered=len(ordered), idv=rupees(quote_set.idv))]
    paragraphs += _price_rows(facts, quote_set, ordered, lang)
    if quote_set.unanswered:
        paragraphs.append(text_for("prices.answered", lang, answered=len(quote_set.quotes), panel=panel))
    paragraphs.append(text_for("all.footer", lang, hold=hold_text(quote_set.valid_until)))
    return _messages(
        paragraphs, rows=[_choose_row(quote, lang) for quote in ordered],
        list_button=_title("list.button", lang, MAX_BUTTON_TITLE),
    )


def _workshop_line(options: Sequence[Mapping[str, Any]], dealer: str, lang: str) -> str | None:
    """Which of the options have a cashless tie-up with the dealer's workshop, in one sentence."""
    if not options or any("cashless_at_dealer_workshop" not in option for option in options):
        return None
    with_tie_up = [option["insurer_name"] for option in options if option["cashless_at_dealer_workshop"]]
    others = len(options) - len(with_tie_up)
    if others == 0:
        return text_for("compare.workshop_all", lang, count=len(options), dealer=dealer)
    if not with_tie_up:
        return text_for("compare.workshop_none", lang, count=len(options), dealer=dealer)
    rest = text_for("compare.rest_one", lang) if others == 1 else text_for("compare.rest_many", lang, count=others)
    key = "compare.workshop_one" if len(with_tie_up) == 1 else "compare.workshop_many"
    return text_for(key, lang, names=_join(with_tie_up, lang), dealer=dealer, rest=rest)


def comparison_card(
    renewal_row: Mapping[str, Any],
    quote_set: QuoteSet,
    shown: Sequence[Quote],
    lang: str = DEFAULT_LANGUAGE,
    *,
    optional_rows: Iterable[str] = (),
) -> list[OutboundMessage]:
    """The comparison in plain words: premium, the dealer-workshop fact and the service figures.

    Figures print their source label when the panel file has one and are called sample figures
    when it does not. Sent as two messages when the text would pass the channel limit.
    """
    facts = Facts(renewal_row)
    view = compare.compare(quote_set, facts.record, [quote.insurer_code for quote in shown])
    options = view["options"]
    from app.engine import cards_tata  # RR-12: with RENEWALS_TATA_FIT on, a figure with no source is not shown

    if cards_tata.enabled():
        options = cards_tata.sourced_only(options)
    figure_labels = {
        option[key]["label"] for option in options for key in ("claims_paid", "garages") if key in option
    }
    all_sample = figure_labels <= {"sample figure"}

    paragraphs = [text_for("compare.header", lang, count=len(options))]
    for option in options:
        parts: list[str] = []
        if "cashless_at_dealer_workshop" in option:
            parts.append(text_for("compare.cashless_yes" if option["cashless_at_dealer_workshop"] else "compare.cashless_no", lang))
        if "claims_paid" in option:
            piece = text_for("compare.claims", lang, value=_number(option["claims_paid"]["value"]))
            parts.append(piece if all_sample else f"{piece} ({option['claims_paid']['label']})")
        if "garages" in option:
            piece = text_for("compare.garages", lang, value=_count(option["garages"]["value"]))
            parts.append(piece if all_sample else f"{piece} ({option['garages']['label']})")
        paragraphs.append(
            text_for(
                "compare.row", lang, insurer=option["insurer_name"], premium=rupees(option["premium"]),
                facts="".join(f" · {part}" for part in parts),
            )
        )

    if options:
        low = min(options, key=lambda option: (option["premium"], option["insurer_code"]))
        current = next((option for option in options if option["is_current_insurer"]), None)
        if current is None:
            paragraphs.append(text_for("compare.lowest_only", lang, low=low["insurer_name"], count=len(options)))
        elif current["premium"] == low["premium"]:
            paragraphs.append(text_for("compare.current_lowest", lang, current=current["insurer_name"], count=len(options)))
        else:
            paragraphs.append(
                text_for(
                    "compare.cheaper", lang, low=low["insurer_name"], current=current["insurer_name"],
                    difference=rupees(abs(low["difference_vs_current"])),
                )
            )
    workshop = _workshop_line(options, view["dealer_name"], lang)
    if workshop:
        paragraphs.append(workshop)
    if figure_labels:
        paragraphs.append(text_for("compare.note", lang))
    if figure_labels and all_sample:
        paragraphs.append(text_for("compare.demo_all" if workshop else "compare.demo_figures", lang))
    elif workshop:
        paragraphs.append(text_for("compare.demo_workshops", lang))
    return _messages(
        paragraphs, rows=option_rows(shown, quote_set, lang, optional_rows),
        list_button=_title("list.button", lang, MAX_BUTTON_TITLE),
    )


# --------------------------------------------------------------------------
# Summary and payment
# --------------------------------------------------------------------------


def summary_card(
    renewal_row: Mapping[str, Any], quote: Quote, quote_set: QuoteSet, lang: str = DEFAULT_LANGUAGE
) -> list[OutboundMessage]:
    """The summary the owner confirms before a payment link exists (FR-9), with the KYC line."""
    facts = Facts(renewal_row)
    cover = ", ".join([_cover_words(quote.cover_type, lang), *_addon_words(quote.addons, lang)])
    paragraphs = [
        text_for("summary.head", lang, insurer=quote.insurer_name),
        text_for("summary.car", lang, vehicle=facts.vehicle, registration=facts.registration),
        text_for("summary.cover", lang, cover=cover),
        text_for("summary.idv", lang, idv=rupees(quote.idv)),
        text_for("summary.ncb", lang, ncb=quote.ncb_percent),
        text_for(
            "summary.period", lang,
            start=format_date(quote_set.period_start) if quote_set.period_start else "",
            end=format_date(quote_set.period_end) if quote_set.period_end else "",
        ),
        text_for("summary.premium", lang, premium=rupees(quote.premium.total or 0)),
        text_for("summary.kyc", lang),
    ]
    person = posp_line(renewal_row)
    if person:
        paragraphs.append(person)
    paragraphs.append(text_for("summary.hold", lang, hold=hold_text(quote_set.valid_until)))
    buttons = [
        _button("confirm_pay", "button.confirm_pay", lang),
        _button("change", "button.change", lang),
        _person_button(lang),
    ]
    return _messages(paragraphs, buttons=buttons)


def pay_link_message(
    amount: int, insurer_name: str, url: str, link_expires_at: datetime | str | None, lang: str = DEFAULT_LANGUAGE
) -> list[OutboundMessage]:
    """The payment link. The amount and the insurer come from the stored payment."""
    text = text_for("pay.link", lang, amount=rupees(amount), insurer=insurer_name, hold=hold_text(link_expires_at))
    return _messages(
        [text], link_title=_title("link.pay", lang, MAX_BUTTON_TITLE, amount=rupees(amount)), link_url=url
    )


def payment_not_seen(lang: str = DEFAULT_LANGUAGE) -> list[OutboundMessage]:
    """The reply to "I have paid" while the payment provider has confirmed nothing."""
    buttons = [_button("check_again", "button.check_again", lang), _person_button(lang)]
    return _messages([text_for("pay.not_seen", lang)], buttons=buttons)


def payment_open(amount: int, insurer_name: str, lang: str = DEFAULT_LANGUAGE) -> list[OutboundMessage]:
    """A tap that would change the choice while a payment link is open."""
    text = text_for("pay.open", lang, amount=rupees(amount), insurer=insurer_name)
    return _messages([text], buttons=[_person_button(lang)])


def payment_link_expired(amount: int, insurer_name: str, lang: str = DEFAULT_LANGUAGE) -> list[OutboundMessage]:
    """A tap while the payment link has run out with its price hold. Only a person can start again from here."""
    text = text_for("pay.expired", lang, amount=rupees(amount), insurer=insurer_name)
    return _messages([text], buttons=[_person_button(lang)])


def payment_expired_not_seen(amount: int, insurer_name: str, lang: str = DEFAULT_LANGUAGE) -> list[OutboundMessage]:
    """The reply to "I have paid" when the link has run out and the payment provider has confirmed nothing."""
    text = text_for("pay.expired_not_seen", lang, amount=rupees(amount), insurer=insurer_name)
    return _messages([text], buttons=[_person_button(lang)])


def paid_after_close(amount: int, lang: str = DEFAULT_LANGUAGE) -> OutboundMessage:
    """What the payer is told when a payment is confirmed on a renewal that was already closed. No policy details."""
    text = text_for("pay.after_close", lang, amount=rupees(amount), partner=get_settings().partner_name)
    return _messages([text])[0]


def paid_not_issued(amount: int, lang: str = DEFAULT_LANGUAGE) -> OutboundMessage:
    """RR-333: the answer to the owner while a confirmed payment has no policy and a person is finishing it."""
    text = text_for("pay.confirmed_not_issued", lang, amount=rupees(amount), partner=get_settings().partner_name)
    return _messages([text])[0]


def already_issued(policy_number: str | None, lang: str = DEFAULT_LANGUAGE) -> list[OutboundMessage]:
    """A tap on an old card after the payment is confirmed."""
    if policy_number:
        return _messages([text_for("issued.done", lang, policy_number=policy_number)])
    return _messages([text_for("issued.paid", lang)])


# --------------------------------------------------------------------------
# Handoff, opt-out, closure and the short lines
# --------------------------------------------------------------------------


def handoff_message(
    renewal_row: Mapping[str, Any], lang: str = DEFAULT_LANGUAGE, *, pay_link_paused: bool = False
) -> OutboundMessage:
    """What the owner is told when a person is brought in. With a payment link open, it says the link is paused."""
    text = text_for("handoff.message", lang, partner=get_settings().partner_name)
    if pay_link_paused:
        text = f"{text} {text_for('handoff.pay_paused', lang)}"
    from app.engine import cards_tata  # RR-12: the fixed 1600-number line, only with RENEWALS_TATA_FIT on

    return _messages([cards_tata.with_call_line(text)])[0]


def lapsed_handoff(renewal_row: Mapping[str, Any], lang: str = DEFAULT_LANGUAGE) -> OutboundMessage:
    """The handoff message for a lapsed policy (PRD 4.9). No prices are shown."""
    from app.engine import cards_tata  # RR-12: the fixed 1600-number line, only with RENEWALS_TATA_FIT on

    return _messages([cards_tata.with_call_line(text_for("handoff.lapsed", lang, partner=get_settings().partner_name))])[0]


def with_a_person(lang: str = DEFAULT_LANGUAGE) -> OutboundMessage:
    """The one line for a tap while a person holds the conversation: the buttons wait until the hand-back."""
    return _messages([text_for("handoff.tap", lang, partner=get_settings().partner_name)])[0]


def _is_closed(renewal_row: Mapping[str, Any]) -> bool:
    try:
        return renewal_row["state"] == "closed"
    except (KeyError, IndexError, TypeError):
        return False


def opt_out_confirmation(renewal_row: Mapping[str, Any], lang: str = DEFAULT_LANGUAGE) -> OutboundMessage:
    """The one reply to an opt-out (PRD 4.8). On a closed renewal it carries no policy details (PRD 4.9)."""
    if _is_closed(renewal_row):
        return _messages([text_for("optout.confirm_closed", lang, partner=get_settings().partner_name)])[0]
    facts = Facts(renewal_row)
    key = "optout.confirm_lapsed" if facts.lapsed else "optout.confirm"
    text = text_for(key, lang, registration=facts.registration, expiry=format_date(facts.expiry), dealer=facts.dealer)
    return _messages([text])[0]


def messages_stopped(renewal_row: Mapping[str, Any], lang: str = DEFAULT_LANGUAGE) -> OutboundMessage:
    """The fixed line for an opted-out owner who writes again. On a closed renewal it does not name the dealer."""
    if _is_closed(renewal_row):
        return _messages([text_for("optout.stopped_closed", lang, partner=get_settings().partner_name)])[0]
    return _messages([text_for("optout.stopped", lang, dealer=Facts(renewal_row).dealer)])[0]


OPT_OUT_YES_TAP_ID = "stop_confirm:yes"
OPT_OUT_NO_TAP_ID = "stop_confirm:no"
"""The two rows of the confirm card. The engine acts on them only while the card is open (PRD 4.8)."""


def opt_out_confirm_card(lang: str = DEFAULT_LANGUAGE, *, again: bool = False) -> OutboundMessage:
    """The one question for a message that may ask us to stop and is not clear: two rows, "Yes, stop all
    messages" and "No, keep them". Nothing is stopped by the card. It is a list because the first title
    is too long for a reply button, and it is the same English wording in every language, with no policy
    details. ``again`` is the wording for an owner who typed "yes" or "no" under the card."""
    rows = [
        ListRow(id=OPT_OUT_YES_TAP_ID, title=text_for("row.optout_yes", DEFAULT_LANGUAGE)),
        ListRow(id=OPT_OUT_NO_TAP_ID, title=text_for("row.optout_no", DEFAULT_LANGUAGE)),
    ]
    return _messages(
        [text_for("optout.ask_again" if again else "optout.ask", DEFAULT_LANGUAGE)], rows=rows,
        list_button=text_for("list.optout_button", DEFAULT_LANGUAGE),
    )[0]


def opt_out_declined(lang: str = DEFAULT_LANGUAGE) -> OutboundMessage:
    """The reply to "No, keep them": nothing was stopped, and STOP works at any time."""
    return _messages([text_for("optout.kept", DEFAULT_LANGUAGE)])[0]


def opt_out_confirm_expired(lang: str = DEFAULT_LANGUAGE) -> OutboundMessage:
    """The reply to a tap on a confirm card that is too old to act on: nothing was stopped; send STOP."""
    return _messages([text_for("optout.expired", DEFAULT_LANGUAGE)])[0]


def opt_in_confirmation(renewal_row: Mapping[str, Any], lang: str = DEFAULT_LANGUAGE) -> OutboundMessage:
    """The one reply to START after an opt-out (PRD 4.8). On a closed renewal it carries no policy details."""
    if _is_closed(renewal_row):
        return _messages([text_for("optin.confirm_closed", DEFAULT_LANGUAGE)])[0]
    facts = Facts(renewal_row)
    key = "optin.confirm_lapsed" if facts.lapsed else "optin.confirm"
    text = text_for(key, DEFAULT_LANGUAGE, registration=facts.registration, expiry=format_date(facts.expiry))
    return _messages([text])[0]


def messages_already_on(lang: str = DEFAULT_LANGUAGE) -> OutboundMessage:
    """The reply to START from an owner who has not opted out. Nothing changes."""
    return _messages([text_for("optin.already_on", DEFAULT_LANGUAGE)])[0]


def break_reply(renewal_row: Mapping[str, Any], lang: str = DEFAULT_LANGUAGE, *, can_snooze: bool = False) -> OutboundMessage:
    """The reply to a wish for a break that ends ("don't message me today", "stop for a while", "not today").

    Nothing is stopped or paused by it: it says so, names Remind me later when that tap can still be
    used (``can_snooze``), and says how to stop for good. Built in code, so it reads the same with any
    assistant and with none.
    """
    facts = Facts(renewal_row)
    policy = text_for("break.policy_lapsed" if facts.lapsed else "break.policy", lang, expiry=format_date(facts.expiry))
    sentences = [text_for("break.cannot", lang)]
    if can_snooze:
        sentences.append(text_for("break.snooze", lang))
    sentences.append(text_for("break.stop", lang, policy=policy))
    return _messages([" ".join(sentences)])[0]


def closure_message(reason: str, lang: str = DEFAULT_LANGUAGE) -> OutboundMessage | None:
    """The one-line reply to 'Not my car', 'I sold the car' or 'I already renewed'. No policy details."""
    if reason not in CLOSURE_REASONS:
        return None
    return _messages([text_for(f"closed.{reason}", lang)])[0]


def closed_line(lang: str = DEFAULT_LANGUAGE) -> OutboundMessage:
    """A tap on an old card after the renewal was closed."""
    return _messages([text_for("closed.already", lang)], buttons=[_person_button(lang)])[0]


def closed_text(lang: str = DEFAULT_LANGUAGE) -> OutboundMessage:
    """Typed text after the renewal was closed. One fixed line with no policy details; the assistant is not asked."""
    return _messages([text_for("closed.text", lang)], buttons=[_person_button(lang)])[0]


def expired_price(lang: str = DEFAULT_LANGUAGE) -> OutboundMessage:
    """A tap on a price whose hold has ended (FR-14). Nothing changes."""
    return _messages([text_for("line.expired", lang)], buttons=[_options_button(lang)])[0]


def unknown_option(lang: str = DEFAULT_LANGUAGE, *, offer_options: bool = True) -> OutboundMessage:
    """A tap the engine does not know, or one that is not allowed at this step."""
    buttons = ([_options_button(lang)] if offer_options else []) + [_person_button(lang)]
    return _messages([text_for("line.unknown", lang)], buttons=buttons)[0]


def no_assistant(lang: str = DEFAULT_LANGUAGE, *, offer_options: bool = True) -> OutboundMessage:
    """Typed text when no assistant can answer."""
    buttons = ([_options_button(lang)] if offer_options else []) + [_person_button(lang)]
    return _messages([text_for("line.no_assistant", lang)], buttons=buttons)[0]


# RR-74: Hindi and Marathi tables and the choose-language card. Late import: both modules take what they need from here at call time.
from app import i18n as _i18n  # noqa: E402
from app.engine import cards_lang as _cards_lang  # noqa: E402,F401

_i18n.register_cards(register_language)
