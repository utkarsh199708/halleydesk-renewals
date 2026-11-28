"""The mock v2.0 adapter (PRD 7, FR-49).

IN: reads ``app/data/v2_renewals_due.json`` and turns each item's
``_demo.expires_in_days`` into real dates relative to today.
OUT: every accepted push becomes one row in ``v2_outbox``. No real system is called.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import date, timedelta
from typing import Any

from pydantic import ValidationError

from app import audit, clock, db
from app.config import ROOT, get_settings
from app.models import Ack, RenewalDue, RenewedPolicy, StatusUpdate

FEED_PATH = ROOT / "app" / "data" / "v2_renewals_due.json"
"""The demo tenant's feed file. ``load_feed`` reads the active tenant's feed, not this."""
MOCK_LABEL = "Mock v2.0 adapter. No real system called."
MAX_PAGE = 500

# The responsible qualified person (POSP or BQP) v2.0 holds for each dealer's point of sale (RR-68).
# SYNTHETIC: made-up ids and names, marked "(sample POSP)" / "(sample BQP)" like the dealers. The
# sample file keeps the PRD 7.1 shape that tests/test_hygiene.py pins, so the mock adds this block
# to each item it serves; a real v2.0 sends ``qualified_person`` on the item itself.
QUALIFIED_PERSONS: dict[str, dict[str, str]] = {
    "DLR-014": {"person_id": "POSP-DEMO-0001", "name": "Priya Sample (sample POSP)", "role": "POSP"},
    "DLR-027": {"person_id": "POSP-DEMO-0002", "name": "Sanjay Specimen (sample POSP)", "role": "POSP"},
    "DLR-L03": {"person_id": "BQP-DEMO-0003", "name": "Kavita Example (sample BQP)", "role": "BQP"},
    "DLR-G41": {"person_id": "POSP-DEMO-0004", "name": "Rahul Fixture (sample POSP)", "role": "POSP"},
}


# The relationship manager v2.0 holds for each dealer's premium owners (RR-80). SYNTHETIC: made-up names,
# marked "(sample RM)", and phones shaped +9100000NNNNNN.
RELATIONSHIP_MANAGERS: dict[str, dict[str, str]] = {
    "DLR-014": {"name": "Nisha Sample (sample RM)", "phone_e164": "+910000000191"},
    "DLR-027": {"name": "Vikram Specimen (sample RM)", "phone_e164": "+910000000192"},
    "DLR-L03": {"name": "Tara Example (sample RM)", "phone_e164": "+910000000193"},
    "DLR-G41": {"name": "Imran Fixture (sample RM)", "phone_e164": "+910000000194"},
}


def relationship_manager_for(dealer_code: str | None) -> dict[str, str] | None:
    """The relationship manager v2.0 holds for this dealer, as a copy, or None when it holds none."""
    manager = RELATIONSHIP_MANAGERS.get(str(dealer_code or ""))
    return dict(manager) if manager else None


def qualified_person_for(dealer_code: str | None) -> dict[str, str] | None:
    """The qualified person v2.0 holds for this dealer, as a copy, or None when it holds none."""
    person = QUALIFIED_PERSONS.get(str(dealer_code or ""))
    return dict(person) if person else None


def load_feed() -> list[dict[str, Any]]:
    """The active tenant's raw feed items (dates not yet moved to today)."""
    with get_settings().renewals_feed_path.open(encoding="utf-8") as handle:
        return list(json.load(handle)["items"])


def rebase_item(item: dict[str, Any], today: date | None = None) -> dict[str, Any]:
    """A copy of one feed item with its policy dates set from ``_demo.expires_in_days``.

    The length of the policy term stays what the file says. An item with no
    ``_demo`` block keeps its dates. An item with no ``qualified_person`` gets its
    dealer's from ``QUALIFIED_PERSONS`` (none when the dealer has none).
    """
    result = json.loads(json.dumps(item))
    if "qualified_person" not in result:
        person = qualified_person_for((result.get("dealer") or {}).get("dealer_code"))
        if person:
            result["qualified_person"] = person
    days = (result.get("_demo") or {}).get("expires_in_days")
    if days is None:
        return result
    policy = result["policy"]
    term = date.fromisoformat(policy["expiry_date"]) - date.fromisoformat(policy["start_date"])
    expiry = (today or clock.today()) + timedelta(days=int(days))
    policy["expiry_date"] = expiry.isoformat()
    policy["start_date"] = (expiry - term).isoformat()
    return result


def with_manager(item: dict[str, Any]) -> dict[str, Any]:
    """A copy of one rebased item with its dealer's relationship manager added when the owner is premium (RR-80).

    Done when a page is served, not in ``rebase_item``: the sample file keeps the PRD 7.1 shape, and the strict
    check (RR-19) still sees exactly the contract's fields.
    """
    result = json.loads(json.dumps(item))
    if "relationship_manager" not in result:
        from app.policy import segment

        manager = relationship_manager_for((result.get("dealer") or {}).get("dealer_code"))
        if manager and segment.is_premium(result):
            result["relationship_manager"] = manager
    return result


class MockAdapter:
    """Implements ``PlatformAdapter`` against the sample file and the outbox table."""

    def relationship_manager_for(self, dealer_code: str | None) -> dict[str, str] | None:
        """The dealer's relationship manager in v2.0 (RR-80), for a record that came without one."""
        return relationship_manager_for(dealer_code)

    def qualified_person_for(self, dealer_code: str | None) -> dict[str, str] | None:
        """The dealer's qualified person in v2.0 (RR-68), for a record that came without one."""
        return qualified_person_for(dealer_code)

    def fetch_renewals_due(
        self, due_from: date, due_to: date, cursor: str | None = None, limit: int = 200
    ) -> dict[str, Any]:
        """Renewals whose policy ends from ``due_from`` to ``due_to`` (both included).

        Items come back in expiry order, as validated ``RenewalDue`` records.
        ``cursor`` is the ``next_cursor`` of the page before; the last page
        has a ``next_cursor`` of None.
        """
        limit = max(1, min(int(limit), MAX_PAGE))
        try:
            offset = int(cursor) if cursor else 0
            if offset < 0:
                raise ValueError
        except ValueError:
            raise ValueError("The cursor is not one this adapter gave out.") from None

        today = clock.today()
        due = []
        for raw in load_feed():
            item = RenewalDue.model_validate(with_manager(rebase_item(raw, today)))
            if due_from <= item.policy.expiry_date <= due_to:
                due.append(item)
        due.sort(key=lambda item: (item.policy.expiry_date, item.renewal_id))

        page = due[offset : offset + limit]
        next_cursor = str(offset + limit) if offset + limit < len(due) else None
        return {"items": page, "next_cursor": next_cursor}

    def push_status(self, conn: sqlite3.Connection, update: StatusUpdate | dict[str, Any]) -> Ack:
        """Record one status in the outbox. Never commits."""
        return self._push(conn, "status", StatusUpdate, update, "v2_status_pushed")

    def push_renewed_policy(self, conn: sqlite3.Connection, policy: RenewedPolicy | dict[str, Any]) -> Ack:
        """Record one renewed policy in the outbox. Never commits."""
        return self._push(conn, "renewed_policy", RenewedPolicy, policy, "v2_policy_pushed")

    def _push(self, conn: sqlite3.Connection, kind: str, model: Any, payload: Any, action: str) -> Ack:
        """Check the payload, then store it once per idempotency key."""
        try:
            data = payload.model_dump(mode="json") if isinstance(payload, model) else payload
            checked = model.model_validate(data)
        except (ValidationError, AttributeError, TypeError, ValueError) as error:
            return Ack(accepted=False, code="VALIDATION", message=_short_reason(error))

        renewal = conn.execute(
            "SELECT id FROM renewals WHERE v2_renewal_id = ?", (checked.renewal_id,)
        ).fetchone()
        if renewal is None:
            return Ack(
                accepted=False,
                code="UNKNOWN_RENEWAL",
                message=f"No renewal with the reference {checked.renewal_id}.",
            )
        seen = conn.execute(
            "SELECT 1 FROM v2_outbox WHERE idempotency_key = ?", (checked.idempotency_key,)
        ).fetchone()
        if seen is not None:
            return Ack(
                accepted=False,
                code="DUPLICATE",
                message="This idempotency key was already received. Nothing was stored again.",
            )

        now = clock.now().replace(microsecond=0)  # whole seconds, like every other time in the payloads
        body = checked.model_dump(mode="json")
        cursor = conn.execute(
            "INSERT INTO v2_outbox (kind, renewal_id, payload, idempotency_key, ack, at) VALUES (?, ?, ?, ?, NULL, ?)",
            (kind, renewal["id"], db.to_json(body), checked.idempotency_key, clock.iso(now)),
        )
        outbox_id = int(cursor.lastrowid)
        ack = Ack(accepted=True, v2_reference=f"V2-ACK-{outbox_id:06d}", received_at=now)
        conn.execute(
            "UPDATE v2_outbox SET ack = ? WHERE id = ?", (db.to_json(ack.model_dump(mode="json")), outbox_id)
        )
        detail: dict[str, Any] = {"idempotency_key": checked.idempotency_key, "v2_reference": ack.v2_reference}
        if kind == "status":
            detail["event"] = checked.event
        else:
            detail["policy_number"] = checked.new_policy.policy_number
        audit.record(conn, renewal["id"], "v2_adapter", action, detail)
        return ack


def _short_reason(error: Exception) -> str:
    """One plain sentence for a refused payload (no payload values are repeated)."""
    if isinstance(error, ValidationError):
        problems = [
            f"{'.'.join(str(part) for part in item['loc']) or 'payload'}: {item['msg']}"
            for item in error.errors()[:3]
        ]
        return "The payload is not valid. " + "; ".join(problems)
    return "The payload is not valid."
