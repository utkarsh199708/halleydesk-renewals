"""Change cover by taps (FR-15): the cover card, its taps and the guard on rows of an earlier cover.

Built in code, with no model call; the rules are in ``app.quotes.cover`` and every premium comes from
the rate card (``app.quotes.pricing``). Loaded from the end of ``app.engine.cards_more``.

* ``change_cover`` (the Change cover row of the prices card) sends one list: a row per add-on on offer
  (Add or Remove it), Third party only (or Comprehensive cover when the owner is on third party only)
  and Talk to a person. It answers this way only while ``FULL_CARD_ON_CHANGE_COVER`` is on; off, it is
  the one-toggle card of the first build (``handlers_more.change_cover``). The id is registered with
  ``pin=True`` so that the later registration in ``handlers_more`` does not replace it.
* A row tap (``cover:add:<code>``, ``cover:drop:<code>``, ``cover:tp_only``, ``cover:comprehensive``)
  must be a row a card of this conversation offered. It works from the prices the owner is on (the set
  of the last card with Choose rows), prices the new cover into a NEW quote set with a new hold
  (``cover.new_quote_set``) and sends the standard prices card with one line: what changed and the
  current insurer's earlier and new figure. When the earlier hold has ended, the earlier figure is
  today's price for the earlier cover, so the difference is the change of cover alone. An earlier
  choice is cleared; a new Choose tap is needed. Audited as ``cover_changed`` and ``quotes_shown``.
* A refused tap (an add-on not on offer, an add-on on third party only, third party only on a
  standalone own damage policy, or a second tap of the same row) changes nothing and prices nothing.
* ``choose`` wraps ``handlers.choose``: once the cover has changed, a Choose row of any quote set other
  than the set of the last card with Choose rows is refused with a fixed line.

Strings are in English and Hinglish (FR-26); a language without a table, or a missing key, falls back to English.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from app import audit
from app.channel.limits import MAX_BUTTON_TITLE, MAX_ROW_TITLE
from app.channel.templates import rupees
from app.engine import cards, handlers, reprice, state
from app.engine import send as outbound
from app.engine.registry import on_tap
from app.models import Button, ListRow, OutboundMessage, QuoteSet, parse_quote_id
from app.quotes import catalog, compare, store
from app.quotes import cover as rules

FULL_CARD_ON_CHANGE_COVER = True
"""On: Change cover sends the full cover card of FR-15. Off: the one-toggle card of the first build."""

ACTION_CHANGED = "cover_changed"
ACTION_REFUSED = "cover_refused"
OPEN_STATES = ("quotes_shown", "insurer_chosen")

STRINGS: dict[str, dict[str, str]] = {
    "en": {
        "card.now": "Your prices now are for {cover}.",
        "card.how": (
            "Tap a row to add or remove one add-on, or to switch to third party only. Each change is priced "
            "again by the rate card, and the new prices replace the ones before."
        ),
        "card.tp_warning": (
            "Third party only pays for damage to other people and their property. It drops your own damage "
            "cover, the no-claim bonus discount and every add-on."
        ),
        "card.on_tp": "Tap Comprehensive cover to cover your own car again{addons}.",
        "card.on_tp_addons": ", with the add-ons of your current policy",
        "list.button": "Change cover",
        "row.add": "Add {addon}",
        "row.drop": "Remove {addon}",
        "row.third_party": "Third party only",
        "row.comprehensive": "Comprehensive cover",
        "change.add": "You added {addon}.",
        "change.drop": "You removed {addon}.",
        "change.third_party": (
            "You switched to third party only: no own damage cover, no no-claim bonus discount "
            "(it was {ncb}% before) and no add-ons."
        ),
        "change.comprehensive": "You switched back to {cover}.",
        "change.ended": (
            "The prices held until {hold} have ended, so these are today's prices, and the figure before is "
            "today's price for the earlier cover."
        ),
        "figure.more": "{insurer} (your current insurer) was {old} for the cover before and is {new} for this cover: {difference} more.",
        "figure.less": "{insurer} (your current insurer) was {old} for the cover before and is {new} for this cover: {difference} less.",
        "figure.same": "{insurer} (your current insurer) is {new} for this cover, the same as before.",
        "figure.gone": "{insurer} (your current insurer) did not return a price for this cover.",
        "refuse.not_offered": "That add-on is not offered here, so nothing has changed.",
        "refuse.third_party_no_addons": (
            "Third party only carries no add-ons, so nothing has changed. Tap Comprehensive cover on the cover card first."
        ),
        "refuse.own_damage_policy": (
            "Your policy is a standalone own damage policy: its third party cover is held separately, so third party "
            "only is not offered here. Tap Talk to a person if you would like help."
        ),
        "refuse.already": "Your prices are already for that cover, so nothing has changed.",
        "refuse.old_row": (
            "Those prices were for an earlier cover, so they can no longer be chosen. Please choose from the latest prices card."
        ),
    },
    "hinglish": {
        "card.now": "Aapke prices abhi {cover} ke liye hain.",
        "card.how": (
            "Ek add-on jodne ya hatane ke liye, ya sirf third party par jaane ke liye ek row dabayein. Har badlav ka "
            "price rate card se dobara nikalta hai, aur naye prices pehle walon ki jagah le lete hain."
        ),
        "card.tp_warning": (
            "Sirf third party mein sirf doosre logon aur unki property ke nuksaan ka paisa milta hai. Ismein aapki apni "
            "gaadi ka own damage cover, no-claim bonus ki chhoot aur saare add-ons nahi rehte."
        ),
        "card.on_tp": "Apni gaadi ko phir se cover karne ke liye Comprehensive lein dabayein{addons}.",
        "card.on_tp_addons": ", aapki current policy ke add-ons ke saath",
        "list.button": "Cover badlein",
        "row.add": "{addon} jodein",
        "row.drop": "{addon} hatayein",
        "row.third_party": "Sirf third party",
        "row.comprehensive": "Comprehensive lein",
        "change.add": "Aapne {addon} joda.",
        "change.drop": "Aapne {addon} hataya.",
        "change.third_party": (
            "Aap sirf third party par aa gaye: own damage cover nahi, no-claim bonus ki chhoot nahi "
            "(pehle {ncb}% thi) aur koi add-on nahi."
        ),
        "change.comprehensive": "Aap wapas {cover} par aa gaye.",
        "change.ended": (
            "{hold} tak ke held prices khatam ho gaye, isliye yeh aaj ke prices hain, aur pehle wala figure pehle ke "
            "cover ka aaj ka price hai."
        ),
        "figure.more": "{insurer} (aapka current insurer) pehle ke cover ke liye {old} tha aur is cover ke liye {new} hai: {difference} zyada.",
        "figure.less": "{insurer} (aapka current insurer) pehle ke cover ke liye {old} tha aur is cover ke liye {new} hai: {difference} kam.",
        "figure.same": "{insurer} (aapka current insurer) is cover ke liye {new} hai, pehle jitna hi.",
        "figure.gone": "{insurer} (aapka current insurer) ne is cover ke liye price nahi bheja.",
        "refuse.not_offered": "Yeh add-on yahan offer nahi hai, isliye kuch nahi badla.",
        "refuse.third_party_no_addons": (
            "Sirf third party mein koi add-on nahi hota, isliye kuch nahi badla. Pehle cover card par Comprehensive lein dabayein."
        ),
        "refuse.own_damage_policy": (
            "Aapki policy ek standalone own damage policy hai: uska third party cover alag se hai, isliye sirf third party "
            "yahan offer nahi hai. Madad ke liye Kisi se baat karein dabayein."
        ),
        "refuse.already": "Aapke prices pehle se usi cover ke hain, isliye kuch nahi badla.",
        "refuse.old_row": (
            "Woh prices pehle ke cover ke the, isliye ab unhe choose nahi kiya ja sakta. Kripya sabse naye prices card se chunein."
        ),
    },
}


def text(key: str, lang: str = cards.DEFAULT_LANGUAGE, **params: object) -> str:
    """The string ``key`` in ``lang``, filled with ``params``; English when the language lacks it."""
    english = STRINGS[cards.DEFAULT_LANGUAGE][key]
    template = STRINGS.get(lang, {}).get(key, english)
    try:
        return template.format(**params)
    except (KeyError, IndexError, ValueError):
        return english.format(**params)


def _fit(title: str, limit: int) -> str:
    return title if len(title) <= limit else title[: limit - 1].rstrip() + "…"


# --------------------------------------------------------------------------
# Words
# --------------------------------------------------------------------------


def cover_words(choice: rules.CoverChoice, lang: str) -> str:
    """'comprehensive, with zero depreciation and roadside assistance' or 'third party only'."""
    words = cards._cover_words(choice.cover_type, lang)
    addons = cards._addon_words(choice.addons, lang)
    if addons:
        words += cards.text_for("prices.addons_with", lang, addons=cards._join(addons, lang))
    return words


def _addon_name(code: str, lang: str) -> str:
    return cards._addon_words([code], lang)[0]


def cover_card(record: Any, current: rules.CoverChoice, lang: str = cards.DEFAULT_LANGUAGE) -> list[OutboundMessage]:
    """The cover card for the cover the owner is on: one row per change on offer, then a person."""
    paragraphs = [text("card.now", lang, cover=cover_words(current, lang))]
    listed = rules.rows_for(record, current)
    if current.cover_type == rules.THIRD_PARTY:
        own = rules.apply(record, current, ("comprehensive", None))
        paragraphs.append(text("card.on_tp", lang, addons=text("card.on_tp_addons", lang) if own.addons else ""))
    else:
        paragraphs.append(text("card.how", lang))
        if any(kind == "third_party" for _, kind, _ in listed):
            paragraphs.append(text("card.tp_warning", lang))
    rows = []
    for tap_id, kind, code in listed:
        if kind in ("add", "drop"):
            title = text(f"row.{kind}", lang, addon=catalog.ADDON_SHORT.get(code or "", (code or "").replace("_", " ")))
            title = title[:1].upper() + title[1:]
        else:
            title = text(f"row.{kind}", lang)
        rows.append(ListRow(id=tap_id, title=_fit(title, MAX_ROW_TITLE)))
    rows.append(ListRow(id="talk_to_person", title=cards._title("row.talk_to_person", lang, MAX_ROW_TITLE)))
    return cards._messages(paragraphs, rows=rows, list_button=_fit(text("list.button", lang), MAX_BUTTON_TITLE))


def change_note(
    record: Any,
    before: QuoteSet,
    after: QuoteSet,
    current: rules.CoverChoice,
    change: tuple[str, str | None],
    *,
    ended: bool,
    lang: str = cards.DEFAULT_LANGUAGE,
) -> str:
    """The one line on the new prices card: what changed, and the current insurer's earlier and new figure.

    ``before`` is the set the earlier figure is read from: the set the owner was on, or, when its hold
    has ended (``ended``), today's prices for the earlier cover.
    """
    kind, code = change
    if kind in ("add", "drop"):
        sentences = [text(f"change.{kind}", lang, addon=_addon_name(code or "", lang))]
    elif kind == "third_party":
        sentences = [text("change.third_party", lang, ncb=before.ncb_percent)]
    else:
        sentences = [text("change.comprehensive", lang, cover=cover_words(rules.of_set(after), lang))]
    if ended:
        sentences.append(text("change.ended", lang, hold=cards.hold_text(before.valid_until) if before.valid_until else ""))
    code_now = rules.as_record(record).policy.insurer_code
    name = catalog.insurer_name(code_now)
    old, new = rules.total_of(before, code_now), rules.total_of(after, code_now)
    if old is None or new is None:
        sentences.append(text("figure.gone", lang, insurer=name))
    elif old == new:
        sentences.append(text("figure.same", lang, insurer=name, new=rupees(new)))
    else:
        key = "figure.more" if new > old else "figure.less"
        sentences.append(text(key, lang, insurer=name, old=rupees(old), new=rupees(new), difference=rupees(abs(new - old))))
    return " ".join(sentences)


def refusal(reason: str, lang: str = cards.DEFAULT_LANGUAGE) -> list[OutboundMessage]:
    """The fixed answer to a refused cover tap: nothing has changed."""
    buttons = [cards._person_button(lang)]
    if reason != "own_damage_policy":
        buttons.insert(0, Button(id="change_cover", title=_fit(text("list.button", lang), MAX_BUTTON_TITLE)))
    return cards._messages([text(f"refuse.{reason}", lang)], buttons=buttons)


# --------------------------------------------------------------------------
# Where the owner is
# --------------------------------------------------------------------------


def _renewal(conn: sqlite3.Connection, renewal_id: int) -> dict[str, Any]:
    return handlers._renewal(conn, renewal_id)


def _on_set(conn: sqlite3.Connection, renewal_id: int) -> QuoteSet:
    """The prices the owner is on: the set of the last card with Choose rows, else today's standard set."""
    shown = reprice._last_card_set(conn, renewal_id)
    return shown if shown is not None else store.current_quote_set(conn, renewal_id)


def _can_change(conn: sqlite3.Connection, renewal: dict[str, Any]) -> bool:
    """True when the cover can change now; otherwise the standard answer was sent and nothing changes."""
    if renewal["state"] in ("payment_pending", *state.FINISHED_STATES):
        handlers._not_available(conn, renewal)
        return False
    if handlers._hand_off_if_lapsed(conn, renewal):
        return False
    return True


def _clear_choice(conn: sqlite3.Connection, renewal: dict[str, Any]) -> None:
    if renewal["state"] == "insurer_chosen":
        state.transition(conn, renewal["id"], "change", "owner")
        conn.execute("UPDATE renewals SET chosen_quote_id = NULL WHERE id = ?", (renewal["id"],))


# --------------------------------------------------------------------------
# The taps
# --------------------------------------------------------------------------


@on_tap("change_cover", pin=True)
def change_cover(conn: sqlite3.Connection, renewal_id: int, tap_id: str) -> None:
    """'Change cover': the full cover card while ``FULL_CARD_ON_CHANGE_COVER`` is on, else the first build's card."""
    if not FULL_CARD_ON_CHANGE_COVER:
        from app.engine import handlers_more

        handlers_more.change_cover(conn, renewal_id, tap_id)
        return
    renewal = _renewal(conn, renewal_id)
    if not _can_change(conn, renewal):
        return
    record = rules.record_of(renewal)
    current = rules.of_set(_on_set(conn, renewal_id))
    outbound.send_all(conn, renewal_id, cover_card(record, current, cards.language_of(renewal)))


def cover_tap(conn: sqlite3.Connection, renewal_id: int, tap_id: str) -> None:
    """A row of the cover card: price the new cover into a new quote set and send its prices card."""
    renewal = _renewal(conn, renewal_id)
    lang = cards.language_of(renewal)
    if not _can_change(conn, renewal):
        return
    change = rules.parse_tap(tap_id)
    if change is None or not handlers._was_offered(conn, renewal_id, tap_id):
        audit.record(conn, renewal_id, "owner", "unknown_tap", {"tap_id": tap_id[:120]})
        outbound.send(conn, renewal_id, cards.unknown_option(lang))
        return
    if renewal["state"] not in OPEN_STATES:  # no prices seen yet: the standard card comes first
        handlers.show_options(conn, renewal_id, via="tap", actor="owner")
        return

    record = rules.record_of(renewal)
    before = _on_set(conn, renewal_id)
    current = rules.of_set(before)
    try:
        target = rules.apply(record, current, change)
    except rules.CoverRefused as refused:
        audit.record(conn, renewal_id, "owner", ACTION_REFUSED, {"tap_id": tap_id[:120], "reason": refused.reason})
        outbound.send_all(conn, renewal_id, refusal(refused.reason, lang))
        return

    ended = store.hold_ended(before.valid_until)
    compared = rules.price_today(record, current) if ended else before
    if ended:
        compared.valid_until = before.valid_until  # the line names the hold that ended
    after = rules.new_quote_set(conn, renewal_id, target)
    _clear_choice(conn, renewal)
    note = change_note(record, compared, after, current, change, ended=ended, lang=lang)
    shown = compare.shortlist(after, record.policy.insurer_code)
    card = cards.prices_card(renewal, after, shown, lang, optional_rows=handlers._optional_rows(), note=note)
    if not all(outcome.ok for outcome in outbound.send_all(conn, renewal_id, card)):
        return
    audit.record(conn, renewal_id, "owner", ACTION_CHANGED, {
        "tap_id": tap_id, "from_quote_set_id": before.id, "to_quote_set_id": after.id,
        "cover_type": after.cover_type, "addons": list(after.addons), "hold_had_ended": ended,
    })
    audit.record(conn, renewal_id, "owner", "quotes_shown", {"quote_set_id": after.id, "via": "tap", "reason": ACTION_CHANGED})


for _tap_id in (rules.TAP_ADD, rules.TAP_DROP, rules.TAP_THIRD_PARTY, rules.TAP_COMPREHENSIVE):
    on_tap(_tap_id)(cover_tap)


def _shown_before_a_change(conn: sqlite3.Connection, renewal_id: int, tap_id: str) -> bool:
    """Once the cover has changed, is this Choose row from any quote set other than the last card's?

    Only the set of the last card with Choose rows can be chosen from then on, whichever card came last
    (a cover tap, View policy details, See all or a re-price). A row of another renewal's set, or an id
    that names no stored set, is left to ``handlers.choose``.
    """
    parsed = parse_quote_id(tap_id.split(":", 1)[1] if ":" in tap_id else "")
    if parsed is None:
        return False
    if not audit.list(conn, renewal_id, action=ACTION_CHANGED, newest_first=True, limit=1):
        return False
    tapped = store.get_quote_set(conn, parsed[0])
    if tapped is None or tapped.renewal_id != renewal_id:
        return False
    shown = reprice._last_card_set(conn, renewal_id)
    return shown is not None and shown.id != tapped.id


@on_tap("choose:")
def choose(conn: sqlite3.Connection, renewal_id: int, tap_id: str) -> None:
    """'Choose <insurer>': refused for a row of an earlier cover, otherwise ``handlers.choose`` as before."""
    renewal = _renewal(conn, renewal_id)
    if renewal["state"] in OPEN_STATES and _shown_before_a_change(conn, renewal_id, tap_id):
        audit.record(conn, renewal_id, "owner", "unknown_tap", {"tap_id": tap_id[:120], "reason": "earlier cover"})
        outbound.send(conn, renewal_id, cards._messages([text("refuse.old_row", cards.language_of(renewal))])[0])
        return
    handlers.choose(conn, renewal_id, tap_id)
