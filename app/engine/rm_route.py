"""Premium owners go to a named relationship manager first (RR-80).

For a renewal in the premium segment (``app.policy.segment``):

* the named manager (from v2.0, synthetic in the demo) is shown on the case;
* a console notification entry is made once, as the audit row ``rm_notified``;
* the automated reminder is not sent first (``can_send_automated``);
* the assistant is not changed: it answers when the owner writes first.

Everything here is decided in code. No manager is ever made up: with none named, the case is still
premium and still not messaged first, and the console says no manager is named.
"""

from __future__ import annotations

import contextlib
import contextvars
import json
import re
import sqlite3
from typing import Any, Mapping

from app import audit, db
from app.policy import segment
from app.policy.posp import _readable, _visible

ACTION = "rm_notified"
KIND = "premium_rm_first"
HELD = "Premium owner: the relationship manager makes the first contact, not the automated reminder"


_SEEDING: contextvars.ContextVar[bool] = contextvars.ContextVar("rm_route_seeding", default=False)


@contextlib.contextmanager
def history_seeding():
    """The demo seeder writes sample history through the real engine: inside this block the hold is off."""
    token = _SEEDING.set(True)
    try:
        yield
    finally:
        _SEEDING.reset(token)


def _record(value: Any) -> dict[str, Any]:
    if isinstance(value, sqlite3.Row):
        value = dict(value)
    if isinstance(value, Mapping) and "record" in value and not isinstance(value.get("record"), Mapping):
        value = value["record"]
    if isinstance(value, (str, bytes)):
        try:
            value = json.loads(value)
        except ValueError:
            return {}
    return dict(value) if isinstance(value, Mapping) else {}


def _phone(value: Any) -> str:
    """The phone when it is E.164 (a plus and 8 to 15 digits, spaces allowed), else empty."""
    text = "".join(_visible(value).split()) if isinstance(value, str) else ""
    return text if re.fullmatch(r"\+[0-9]{8,15}", text) else ""


def manager_for(record: Any) -> dict[str, str] | None:
    """The named manager for a premium record: its own block, else the v2.0 list for its dealer. None otherwise."""
    record = _record(record)
    if not segment.is_premium(record):
        return None
    block = record.get("relationship_manager")
    if isinstance(block, Mapping):
        raw_name = block.get("name")
        name = _visible(raw_name) if isinstance(raw_name, str) else ""
        if _readable(name):  # a name with no visible letter or digit is no name: ask the v2.0 list
            return {"name": name, "phone_e164": _phone(block.get("phone_e164"))}
    from app.v2 import get_adapter

    lookup = getattr(get_adapter(), "relationship_manager_for", None)  # not part of the PlatformAdapter protocol
    found = lookup((record.get("dealer") or {}).get("dealer_code")) if callable(lookup) else None
    return dict(found) if found else None


def case_view(record: Any) -> dict[str, Any]:
    """What the console shows on the case: ``{premium, reason, manager}``."""
    record = _record(record)
    why = segment.reason(record)
    return {"premium": why is not None, "reason": why, "manager": manager_for(record)}


def can_send_automated(renewal_row: Mapping[str, Any]) -> tuple[bool, str | None]:
    """The premium hold: a premium case that is due and has had no message is not sent the automated reminder.

    This is only the hold. ``reminders.can_send`` runs the consent and opt-out checks first and calls this one.
    """
    if _SEEDING.get():
        return True, None
    if isinstance(renewal_row, sqlite3.Row):
        renewal_row = dict(renewal_row)
    if not segment.is_premium(_record(renewal_row)):
        return True, None
    if int(renewal_row.get("reminders_sent") or 0) > 0 or renewal_row.get("state") != "due":
        return True, None  # the owner is already in the flow (history, or they wrote first)
    return False, HELD


def hold_applies(renewal_row: Mapping[str, Any]) -> bool:
    """True when the hold is what stops the first reminder: consented, not opted out, premium, due, none sent."""
    if isinstance(renewal_row, sqlite3.Row):
        renewal_row = dict(renewal_row)
    consented = renewal_row.get("consent_opted_in") and renewal_row.get("consent_at") and renewal_row.get("consent_source")
    if not consented or not renewal_row.get("mobile") or renewal_row.get("opted_out_at"):
        return False
    return not can_send_automated(renewal_row)[0]


def notify_first(conn: sqlite3.Connection, renewal_id: int) -> bool:
    """Make the console notification entry for a held premium renewal, once. Never commits.

    Returns True when an entry was made now. False when the hold does not apply (not premium, opted out,
    no consent, already past the first message) or the manager was notified before.
    """
    row = conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone()
    if row is None or not hold_applies(row):
        return False
    record = _record(row["record"])
    if conn.execute(
        "SELECT 1 FROM audit_log WHERE renewal_id = ? AND action = ? LIMIT 1", (renewal_id, ACTION)
    ).fetchone():
        return False
    audit.record(conn, renewal_id, "system", ACTION, {"kind": KIND, "reason": segment.reason(record), "manager": manager_for(record)})
    return True


def notifications(conn: sqlite3.Connection, limit: int = 200) -> list[dict[str, Any]]:
    """The console notification entries, oldest first: ``{id, at, renewal_id, kind, reason, manager}``."""
    items = []
    for entry in audit.list(conn, action=ACTION, limit=limit):
        detail = entry["detail"] or {}
        items.append(
            {
                "id": entry["id"],
                "at": entry["at"],
                "renewal_id": entry["renewal_id"],
                "kind": detail.get("kind", KIND),
                "reason": detail.get("reason"),
                "manager": detail.get("manager"),
            }
        )
    return items
