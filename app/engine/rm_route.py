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

import json
import sqlite3
from typing import Any, Mapping

from app import audit, db
from app.policy import segment

ACTION = "rm_notified"
KIND = "premium_rm_first"
HELD = "Premium owner: the relationship manager makes the first contact, not the automated reminder"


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


def manager_for(record: Any) -> dict[str, str] | None:
    """The named manager for a premium record: its own block, else the v2.0 list for its dealer. None otherwise."""
    record = _record(record)
    if not segment.is_premium(record):
        return None
    block = record.get("relationship_manager")
    if isinstance(block, Mapping) and " ".join(str(block.get("name") or "").split()):
        return {"name": " ".join(str(block["name"]).split()), "phone_e164": str(block.get("phone_e164") or "")}
    from app.v2 import get_adapter

    found = get_adapter().relationship_manager_for((record.get("dealer") or {}).get("dealer_code"))
    return dict(found) if found else None


def case_view(record: Any) -> dict[str, Any]:
    """What the console shows on the case: ``{premium, reason, manager}``."""
    record = _record(record)
    why = segment.reason(record)
    return {"premium": why is not None, "reason": why, "manager": manager_for(record)}


def can_send_automated(renewal_row: Mapping[str, Any]) -> tuple[bool, str | None]:
    """May the automated reminder go first? A premium case that has had no message is held for its manager."""
    if isinstance(renewal_row, sqlite3.Row):
        renewal_row = dict(renewal_row)
    if not segment.is_premium(_record(renewal_row)):
        return True, None
    if int(renewal_row.get("reminders_sent") or 0) > 0 or renewal_row.get("state") not in ("due", None):
        return True, None  # the owner is already in the flow (history, or they wrote first)
    return False, HELD


def notify_first(conn: sqlite3.Connection, renewal_id: int) -> bool:
    """Make the console notification entry for a premium renewal, once. Never commits.

    Returns True when an entry was made now, False when the case is not premium or was notified before.
    """
    row = conn.execute("SELECT record FROM renewals WHERE id = ?", (renewal_id,)).fetchone()
    if row is None:
        return False
    record = _record(row["record"])
    why = segment.reason(record)
    if why is None:
        return False
    if conn.execute(
        "SELECT 1 FROM audit_log WHERE renewal_id = ? AND action = ? LIMIT 1", (renewal_id, ACTION)
    ).fetchone():
        return False
    audit.record(conn, renewal_id, "system", ACTION, {"kind": KIND, "reason": why, "manager": manager_for(record)})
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
