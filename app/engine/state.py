"""The journey state machine (PRD 11.5, rule R-2).

A renewal moves only on a typed event: something the console did (a reminder),
something the owner did in the channel (a message, a tap), or a verified event
from the payment provider. ``TABLE`` lists every ``(state, event)`` pair that is
allowed. ``transition`` is the only code that changes ``renewals.state``; any
other pair raises ``IllegalTransition`` and leaves an audit row.

Opt-out and handoff are flags on the renewal, not states, so they never erase
where the owner was.
"""

from __future__ import annotations

import sqlite3
from typing import Any, Callable

from app import audit
from app.db import STATES, transaction

OPEN_STATES = ("due", "reminded", "engaged", "quotes_shown", "insurer_chosen", "payment_pending")
"""States in which the renewal can still be closed by the owner."""

FINISHED_STATES = ("paid", "issued", "closed")
"""States in which nothing more is offered: no reminder, no prices."""

CLOSE_REASONS = ("not_my_car", "sold", "renewed_elsewhere")

TABLE: dict[tuple[str, str], str] = {
    ("due", "reminder_sent"): "reminded",
    # Not a row of PRD 11.5: an owner who writes before any reminder is engaged too (see the hand-off note).
    ("due", "inbound"): "engaged",
    ("reminded", "inbound"): "engaged",
    ("engaged", "options_shown"): "quotes_shown",
    ("quotes_shown", "choose"): "insurer_chosen",
    ("insurer_chosen", "confirm_pay"): "payment_pending",
    ("insurer_chosen", "change"): "quotes_shown",
    ("payment_pending", "paid"): "paid",
    ("payment_pending", "failed"): "payment_pending",
    ("payment_pending", "reprice"): "quotes_shown",  # FR-14: the link ran out with its price hold (app.engine.reprice)
    ("paid", "issued"): "issued",
    **{(state, "close"): "closed" for state in OPEN_STATES},
}
"""Every allowed move: ``(state, event) -> next state``."""

EVENTS = tuple(sorted({event for _, event in TABLE}))

# Who may cause each event. A choice, a confirmation and a change are the owner's taps only;
# ``paid`` comes from the payment provider only. The assistant can cause one event: options_shown.
ACTORS_FOR: dict[str, tuple[str, ...]] = {
    "reminder_sent": ("operator", "system"),
    "inbound": ("owner",),
    "options_shown": ("owner", "assistant", "simulated_assistant"),
    "choose": ("owner",),
    "confirm_pay": ("owner",),
    "change": ("owner",),
    "reprice": ("owner",),
    "paid": ("payment_provider",),
    "failed": ("payment_provider",),
    "issued": ("system",),
    "close": ("owner", "operator"),
}

# The audit row each event leaves, and the detail keys it must carry (PRD 11.5).
# ``paid``, ``failed`` and ``issued`` leave none here: the payment and policy code writes
# payment_confirmed, payment_failed and policy_issued in the same transaction.
AUDIT_FOR: dict[str, tuple[str | None, tuple[str, ...]]] = {
    "reminder_sent": ("reminder_sent", ("step", "template")),
    "inbound": ("owner_replied", ("kind",)),
    "options_shown": ("quotes_shown", ("quote_set_id", "via")),
    "choose": ("insurer_chosen", ("quote_id", "insurer_code", "current_insurer_code", "premium")),
    "confirm_pay": ("payment_link_created", ("payment_id",)),
    "change": ("choice_cleared", ()),
    "reprice": ("choice_cleared", ("payment_id",)),
    "paid": (None, ()),
    "failed": (None, ()),
    "issued": (None, ()),
    "close": ("closed", ("reason",)),
}

REJECTED_ACTION = "transition_rejected"


class IllegalTransition(Exception):
    """The event is not allowed in this state. An audit row has been written."""

    def __init__(self, state: str, event: str, reason: str) -> None:
        super().__init__(f"'{event}' is not allowed in state '{state}': {reason}.")
        self.state = state
        self.event = event
        self.reason = reason


def can(state: str, event: str) -> bool:
    """Is this event in the table for this state? (The actor and the guards are checked by ``transition``.)"""
    return (state, event) in TABLE


def _has_paid_payment(conn: sqlite3.Connection, renewal_id: int) -> bool:
    row = conn.execute("SELECT 1 FROM payments WHERE renewal_id = ? AND status = 'paid'", (renewal_id,)).fetchone()
    return row is not None


def _has_policy(conn: sqlite3.Connection, renewal_id: int) -> bool:
    return conn.execute("SELECT 1 FROM policies WHERE renewal_id = ?", (renewal_id,)).fetchone() is not None


# What must already be true in the database before an event is accepted (rules R-3 and R-4).
GUARDS: dict[str, tuple[Callable[[sqlite3.Connection, int], bool], str]] = {
    "paid": (_has_paid_payment, "no payment of this renewal is confirmed by the payment provider"),
    "issued": (_has_policy, "no policy has been issued for this renewal"),
}


def get_state(conn: sqlite3.Connection, renewal_id: int) -> str:
    """The renewal's current state. Raises LookupError when there is no such renewal."""
    row = conn.execute("SELECT state FROM renewals WHERE id = ?", (renewal_id,)).fetchone()
    if row is None:
        raise LookupError(f"There is no renewal {renewal_id}.")
    return str(row["state"])


def transition(
    conn: sqlite3.Connection, renewal_id: int, event: str, actor: str, detail: dict[str, Any] | None = None
) -> str:
    """Apply one event to a renewal and return the new state. Takes ``conn`` and never commits.

    Writes the audit row of the event with ``detail`` (the shapes of PRD 11.5). A pair that is
    not in the table, an actor who may not cause the event, or a failed guard writes a
    ``transition_rejected`` row and raises ``IllegalTransition``; the state does not change.
    """
    current = get_state(conn, renewal_id)
    target = TABLE.get((current, event))
    reason = None
    if target is None:
        reason = "not in the table"
    elif actor not in ACTORS_FOR[event]:
        reason = f"{actor} may not cause it"
    elif event in GUARDS and not GUARDS[event][0](conn, renewal_id):
        reason = GUARDS[event][1]
    if reason is not None:
        audit.record(
            conn,
            renewal_id,
            actor if actor in audit.ACTORS else "system",
            REJECTED_ACTION,
            {"state": current, "event": event, "reason": reason},
        )
        raise IllegalTransition(current, event, reason)

    action, needed = AUDIT_FOR[event]
    detail = dict(detail or {})
    missing = [key for key in needed if key not in detail]
    if missing:
        raise ValueError(f"The '{event}' event needs these detail keys: {', '.join(missing)}.")
    assert target in STATES

    with transaction(conn):
        if event == "close":
            conn.execute(
                "UPDATE renewals SET state = ?, closed_reason = ? WHERE id = ?", (target, detail["reason"], renewal_id)
            )
        else:
            conn.execute("UPDATE renewals SET state = ? WHERE id = ?", (target, renewal_id))
        if action is not None:
            audit.record(conn, renewal_id, actor, action, detail)
    return target


def try_transition(
    conn: sqlite3.Connection, renewal_id: int, event: str, actor: str, detail: dict[str, Any] | None = None
) -> str | None:
    """Like ``transition``, but a refused move gives None (the audit row is still written)."""
    try:
        return transition(conn, renewal_id, event, actor, detail)
    except IllegalTransition:
        return None
