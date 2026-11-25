"""The taps of the other paths (PRD 4.9): remind later, change cover, help me choose, claim teaser.

Registered through ``app.engine.registry.on_tap`` when ``app.engine`` is imported. Every reply is
a fixed card built in code; no model is called. Registering ``help_me_choose`` and
``change_cover`` also makes the two rows appear on the prices card (``cards.OPTIONAL_ROW_IDS``).
The words of the cards, in English and Hinglish, are in ``cards_more``.
"""

from __future__ import annotations

import sqlite3
from datetime import timedelta
from typing import Any

from app import audit, clock, db
from app.engine import cards, cards_more, conversation, handlers, state
from app.engine import send as outbound
from app.engine.registry import on_tap
from app.quotes import catalog, compare, rules, store

SNOOZE_DAYS = 3
ZERO_DEP = "zero_dep"


def _renewal(conn: sqlite3.Connection, renewal_id: int) -> dict[str, Any]:
    return handlers._renewal(conn, renewal_id)


def _record(renewal: dict[str, Any]) -> Any:
    return rules.as_record(db.from_json(renewal["record"], {}))


def _is_open(conn: sqlite3.Connection, renewal: dict[str, Any]) -> bool:
    """True when something can still be offered; otherwise the standard 'not available' reply is sent."""
    if renewal["state"] in ("payment_pending", *state.FINISHED_STATES):
        handlers._not_available(conn, renewal)
        return False
    return True


# --------------------------------------------------------------------------
# Remind me later
# --------------------------------------------------------------------------


@on_tap("remind_later")
def remind_later(conn: sqlite3.Connection, renewal_id: int, tap_id: str) -> None:
    """'Remind me later': the four-row list. Nothing changes until a row is tapped."""
    renewal = _renewal(conn, renewal_id)
    if _is_open(conn, renewal):
        outbound.send_all(conn, renewal_id, cards_more.remind_later_card(cards.language_of(renewal)))


@on_tap("snooze:3d")
def snooze_3d(conn: sqlite3.Connection, renewal_id: int, tap_id: str) -> None:
    """'Remind me in 3 days': stores the date the reminder gate holds sends until, and says so in one line."""
    renewal = _renewal(conn, renewal_id)
    if not _is_open(conn, renewal):
        return
    until = clock.now() + timedelta(days=SNOOZE_DAYS)
    conn.execute("UPDATE renewals SET snooze_until = ? WHERE id = ?", (clock.iso(until), renewal_id))
    audit.record(conn, renewal_id, "owner", "snoozed", {"until": clock.iso(until), "days": SNOOZE_DAYS})
    outbound.send(conn, renewal_id, cards_more.snoozed_line(renewal, until.date(), cards.language_of(renewal)))


@on_tap("stop_reminders")
def stop_reminders(conn: sqlite3.Connection, renewal_id: int, tap_id: str) -> None:
    """'Stop reminders': the same opt-out code as the typed word STOP (the engine also matches this id first)."""
    conversation.opt_out(conn, renewal_id, "Stop reminders")


# --------------------------------------------------------------------------
# Change cover
# --------------------------------------------------------------------------


def _has_zero_dep(renewal: dict[str, Any]) -> bool:
    return ZERO_DEP in _record(renewal).policy.addons


def _clear_choice(conn: sqlite3.Connection, renewal: dict[str, Any]) -> None:
    """A new Choose tap is needed after a change of cover: an earlier choice is cleared."""
    if renewal["state"] == "insurer_chosen":
        state.transition(conn, renewal["id"], "change", "owner")
        conn.execute("UPDATE renewals SET chosen_quote_id = NULL WHERE id = ?", (renewal["id"],))


def _premium_of(quote_set: Any, insurer_code: str) -> int | None:
    quote = next((item for item in quote_set.quotes if item.insurer_code == insurer_code), None)
    return int(quote.premium.total or 0) if quote is not None else None


@on_tap("change_cover")
def change_cover(conn: sqlite3.Connection, renewal_id: int, tap_id: str) -> None:
    """'Change cover': the one choice of the first build, zero depreciation on or off."""
    renewal = _renewal(conn, renewal_id)
    if not _is_open(conn, renewal):
        return
    if handlers._hand_off_if_lapsed(conn, renewal):
        return
    lang = cards.language_of(renewal)
    if _has_zero_dep(renewal):
        outbound.send_all(conn, renewal_id, cards_more.cover_choice_card(lang))
    else:
        outbound.send_all(conn, renewal_id, cards_more.nothing_to_change_card(lang))


@on_tap(cards_more.COVER_NO_ZERO_DEP)
def cover_without_zero_dep(conn: sqlite3.Connection, renewal_id: int, tap_id: str) -> None:
    """'Without zero dep': the same prices with the add-on removed, one added line with the difference."""
    renewal = _renewal(conn, renewal_id)
    if not _is_open(conn, renewal):
        return
    if handlers._hand_off_if_lapsed(conn, renewal):
        return
    lang = cards.language_of(renewal)
    if not _has_zero_dep(renewal):
        outbound.send_all(conn, renewal_id, cards_more.nothing_to_change_card(lang))
        return

    policy = _record(renewal).policy
    addons = [code for code in policy.addons if code != ZERO_DEP]
    before = store.current_quote_set(conn, renewal_id)
    after = store.current_quote_set(conn, renewal_id, addons=addons)
    name = catalog.insurer_name(policy.insurer_code)
    old, new = _premium_of(before, policy.insurer_code), _premium_of(after, policy.insurer_code)
    note = cards_more.difference_note(name, old, new, lang)

    _clear_choice(conn, renewal)
    handlers.show_options(conn, renewal_id, via="tap", actor="owner", addons=addons, note=note)


@on_tap(cards_more.COVER_SAME)
def cover_same(conn: sqlite3.Connection, renewal_id: int, tap_id: str) -> None:
    """'Keep as is': the standard prices card again."""
    renewal = _renewal(conn, renewal_id)
    if not _is_open(conn, renewal):
        return
    _clear_choice(conn, renewal)
    handlers.show_options(conn, renewal_id, via="tap", actor="owner")


# --------------------------------------------------------------------------
# Help me choose
# --------------------------------------------------------------------------


@on_tap("help_me_choose")
def help_me_choose(conn: sqlite3.Connection, renewal_id: int, tap_id: str) -> None:
    """'Help me choose': one fixed card of computed facts. It changes no state and picks nothing."""
    renewal = _renewal(conn, renewal_id)
    if not _is_open(conn, renewal):
        return
    if handlers._hand_off_if_lapsed(conn, renewal):
        return
    quote_set, _ = handlers._current_view(conn, renewal)  # the prices the owner is looking at
    record = _record(renewal)
    facts = compare.help_me_choose(quote_set, record)
    card = cards_more.help_me_choose_card(facts, record.dealer.dealer_name, cards.language_of(renewal))
    outbound.send_all(conn, renewal_id, card)


# --------------------------------------------------------------------------
# The phase-2 teaser
# --------------------------------------------------------------------------


@on_tap("report_claim")
def report_claim(conn: sqlite3.Connection, renewal_id: int, tap_id: str) -> None:
    """'Report a claim' (the button on the policy message): the one phase-2 teaser. Nothing else changes."""
    renewal = _renewal(conn, renewal_id)
    outbound.send(conn, renewal_id, cards_more.claim_teaser(cards.language_of(renewal)))
