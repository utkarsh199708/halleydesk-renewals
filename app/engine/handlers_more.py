"""The taps of the other paths (PRD 4.9): remind later, change cover, help me choose, claim teaser.

Registered through ``app.engine.registry.on_tap`` when ``app.engine`` is imported. Every reply is
a fixed card built in code; no model is called. Registering ``help_me_choose`` and
``change_cover`` also makes the two rows appear on the prices card (``cards.OPTIONAL_ROW_IDS``).
The words of the cards, in English and Hinglish, are in ``cards_more``.
"""

from __future__ import annotations

import sqlite3
from datetime import date, datetime, timedelta
from typing import Any

from app import audit, clock, db
from app.channel.templates import format_date
from app.engine import cards, cards_more, conversation, handlers, reminders, state
from app.engine import send as outbound
from app.engine.registry import on_tap
from app.quotes import catalog, compare, rules, store

SNOOZE_DAYS = 3
SNOOZE_CHOICES: tuple[dict[str, Any], ...] = (
    {"id": cards_more.SNOOZE_3D, "choice": "3d", "days": SNOOZE_DAYS},
    {"id": cards_more.SNOOZE_7D, "choice": "7d", "days": 7},
    {"id": cards_more.SNOOZE_DAY_BEFORE, "choice": "day_before", "days": None},
)
"""The three choices under Remind me later (FR-5, RR-16), in the order of the list.

Every choice lands at the schedule's own time of day (``send_time`` in the schedule file, India
time), never at the hour of the tap: a number of days is that many days after the day of the tap,
and "A day before it ends" is the day before the policy end date. Each choice stores ``snooze_until``: the reminder gate refuses sends before it, and the one
reminder the owner asked for goes out after it (from the console's button, or from the scheduler
when it is on).

A choice is on the list only when its reminder would come before the policy ends
(``snooze_moment``): while the policy runs, "in 3 days" or "in 7 days" is left out when that day is
after the end date (the end date itself is fine: the policy runs until midnight), and "a day
before it ends" is left out once that moment has passed. A policy that has already ended has no
end left to stay ahead of, so the two day counts are offered as before.
"""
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


def snooze_moment(renewal: dict[str, Any], choice: dict[str, Any], now: Any = None, at_time: Any = None) -> Any:
    """The moment this choice would store as ``snooze_until``, or None when the choice is not on offer now."""
    now = clock.to_ist(now) if now is not None else clock.now()
    if choice["days"] is None:
        return reminders.day_before_end(renewal, now, at_time=at_time)
    # The day that many days on, at the schedule's time of day: a tap at ten to midnight is not a
    # reminder at ten to midnight. ``at_time`` lets a caller that already read the schedule pass it in.
    send_at = reminders.send_time() if at_time is None else at_time
    day = (now + timedelta(days=int(choice["days"]))).date()
    until = datetime.combine(day, send_at, tzinfo=clock.IST)
    expiry = date.fromisoformat(str(renewal["expiry_date"])[:10])
    if now.date() <= expiry < until.date():
        return None  # the policy is still running, and this reminder would come after it has ended
    return until


def snooze_on_offer(renewal: dict[str, Any]) -> bool:
    """Would the Remind me later list have at least one snooze row for this renewal now?"""
    return bool(_offered(renewal))


def _offered(renewal: dict[str, Any]) -> list[str]:
    """The ids of the snooze rows that are on offer for this renewal now.

    The schedule's time of day is read once here and handed to each choice, so the list never
    re-reads ``reminder_schedule.json`` per row.
    """
    now = clock.now()
    at_time = reminders.send_time()
    return [choice["id"] for choice in SNOOZE_CHOICES if snooze_moment(renewal, choice, now, at_time) is not None]


@on_tap("remind_later")
def remind_later(conn: sqlite3.Connection, renewal_id: int, tap_id: str) -> None:
    """'Remind me later': the list of choices. Nothing changes until a row is tapped."""
    renewal = _renewal(conn, renewal_id)
    if _is_open(conn, renewal):
        card = cards_more.remind_later_card(cards.language_of(renewal), offered=_offered(renewal))
        outbound.send_all(conn, renewal_id, card)


def _snooze(conn: sqlite3.Connection, renewal_id: int, choice: dict[str, Any]) -> None:
    """Store the moment the reminder gate holds sends until, audit ``snoozed`` and say so in one line."""
    renewal = _renewal(conn, renewal_id)
    if not _is_open(conn, renewal):
        return
    lang = cards.language_of(renewal)
    until = snooze_moment(renewal, choice)
    if until is None:
        # A tap on an older list: the choice is no longer on offer. Nothing is stored; the list comes up again.
        if choice["days"] is None:
            card = cards_more.remind_later_card(lang, offered=_offered(renewal), intro="remind.ask_again")
        else:
            expiry = format_date(date.fromisoformat(str(renewal["expiry_date"])[:10]))
            card = cards_more.remind_later_card(lang, offered=_offered(renewal), intro="remind.ask_after_end", expiry=expiry)
        outbound.send_all(conn, renewal_id, card)
        return
    detail: dict[str, Any] = {"until": clock.iso(until)}
    if choice["days"] is not None:
        detail["days"] = int(choice["days"])
    detail["choice"] = choice["choice"]
    conn.execute("UPDATE renewals SET snooze_until = ? WHERE id = ?", (clock.iso(until), renewal_id))
    audit.record(conn, renewal_id, "owner", "snoozed", detail)
    outbound.send(conn, renewal_id, cards_more.snoozed_line(renewal, until.date(), lang))


@on_tap(cards_more.SNOOZE_3D)
def snooze_3d(conn: sqlite3.Connection, renewal_id: int, tap_id: str) -> None:
    """'Remind me in 3 days'."""
    _snooze(conn, renewal_id, SNOOZE_CHOICES[0])


@on_tap(cards_more.SNOOZE_7D)
def snooze_7d(conn: sqlite3.Connection, renewal_id: int, tap_id: str) -> None:
    """'Remind me in 7 days'."""
    _snooze(conn, renewal_id, SNOOZE_CHOICES[1])


@on_tap(cards_more.SNOOZE_DAY_BEFORE)
def snooze_day_before(conn: sqlite3.Connection, renewal_id: int, tap_id: str) -> None:
    """'A day before it ends': the day before the policy end date, at the schedule's time of day."""
    _snooze(conn, renewal_id, SNOOZE_CHOICES[2])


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


from app.engine import self_service  # noqa: E402,F401  (RR-85: registers the policy copy and rating taps)
