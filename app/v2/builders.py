"""Build the two payloads we send back to the platform (PRD 7.2 and 7.3, FR-50).

``build_status`` is pure. ``build_renewed_policy`` reads the policy, the payment
and the audit trail, and writes nothing.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from typing import Any, Mapping

from app import audit, clock, db
from app.models import RenewedPolicy, StatusUpdate
from app.policy.posp import person_as_printed

DOCUMENT_LINK_SECONDS = 7 * 24 * 3600  # how long the signed policy document link lasts
PERSON_ACTIONS = ("operator_takeover", "operator_reply")


def build_status(
    renewal_row: Mapping[str, Any],
    event: str,
    detail: dict[str, Any] | None = None,
    *,
    conn: sqlite3.Connection | None = None,
    n: int | None = None,
    occurred_at: datetime | None = None,
) -> StatusUpdate:
    """A status for the platform. The key is ``<v2_renewal_id>-<event>-<n>``.

    ``n`` counts how often this event has been sent for this renewal. Give it,
    or give ``conn`` and it is worked out from the outbox; with neither it is 1.
    """
    v2_id = renewal_row["v2_renewal_id"]
    if n is None:
        n = 1
        if conn is not None:
            used = conn.execute(
                "SELECT COUNT(*) FROM v2_outbox WHERE kind = 'status' AND idempotency_key LIKE ?",
                (f"{v2_id}-{event}-%",),
            ).fetchone()[0]
            n = int(used) + 1
    return StatusUpdate(
        renewal_id=v2_id,
        event=event,
        occurred_at=(clock.to_ist(occurred_at) if occurred_at else clock.now()).replace(microsecond=0),
        channel="whatsapp",
        detail=dict(detail or {}),
        idempotency_key=f"{v2_id}-{event}-{n}",
    )


def _first_audit_time(conn: sqlite3.Connection, renewal_id: int, action: str) -> datetime | None:
    """When the first audit row with this action was written, or None."""
    rows = audit.list(conn, renewal_id, action=action, limit=1)
    return clock.parse(rows[0]["at"]) if rows else None


def _seconds(later: datetime | None, earlier: datetime | None) -> int | None:
    """Whole seconds from ``earlier`` to ``later``, or None when either is missing."""
    if later is None or earlier is None:
        return None
    return int((later - earlier).total_seconds())


def _document_link(policy_id: int) -> tuple[str, datetime | None]:
    """A signed, expiring link to the policy PDF, or an empty link if the PDF route is not built yet."""
    try:
        from app.api.policy import pdf_link
    except ImportError:
        return "", None
    link = pdf_link(policy_id, DOCUMENT_LINK_SECONDS)
    if isinstance(link, (tuple, list)):
        link = link[0]
    return str(link or ""), clock.now().replace(microsecond=0) + timedelta(seconds=DOCUMENT_LINK_SECONDS)


def _premium_from_quote(conn: sqlite3.Connection, payment: Mapping[str, Any]) -> dict[str, Any]:
    """The premium lines of the quote the owner paid for (used when the policy record lacks them)."""
    row = conn.execute("SELECT quotes FROM quote_sets WHERE id = ?", (payment["quote_set_id"],)).fetchone()
    for quote in db.from_json(row["quotes"], []) if row else []:
        if quote.get("quote_id") == payment["quote_id"]:
            return dict(quote.get("premium") or {})
    return {}


def build_renewed_policy(conn: sqlite3.Connection, renewal_id: int, *, n: int = 1) -> RenewedPolicy:
    """The ``RenewedPolicy`` of PRD 7.3 for an issued renewal.

    Raises ValueError when the renewal has no policy or no paid payment yet. The person is the
    one copied onto the policy at issue ("as printed on the policy", RR-68); a policy issued
    before the rule carries none and is written back with ``qualified_person`` None — the dealer's
    current person in v2.0 is never substituted for it.
    """
    renewal = conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone()
    if renewal is None:
        raise ValueError(f"There is no renewal {renewal_id}.")
    policy_row = conn.execute("SELECT * FROM policies WHERE renewal_id = ?", (renewal_id,)).fetchone()
    payment = conn.execute(
        "SELECT * FROM payments WHERE renewal_id = ? AND status = 'paid' ORDER BY id DESC LIMIT 1", (renewal_id,)
    ).fetchone()
    if policy_row is None or payment is None:
        raise ValueError("The renewed policy can only be built once a payment is confirmed and the policy is issued.")

    record = db.from_json(renewal["record"], {})
    policy = db.from_json(policy_row["policy"], {})
    premium = dict(policy.get("premium") or _premium_from_quote(conn, payment))
    # "As printed on the policy" (PRD 7.3): only the person stored on the policy is written back.
    # A policy issued before the rule carries none, so it is written back with no person; the
    # dealer's current person in v2.0 is never substituted for it.
    person = person_as_printed(policy)
    url, expires_at = _document_link(policy_row["id"])

    issued_at = clock.parse(policy_row["issued_at"])
    first_reminder = _first_audit_time(conn, renewal_id, "reminder_sent")
    first_reply = _first_audit_time(conn, renewal_id, "owner_replied")
    by_person = any(audit.list(conn, renewal_id, action=name, limit=1) for name in PERSON_ACTIONS)

    v2_id = renewal["v2_renewal_id"]
    return RenewedPolicy.model_validate(
        {
            "renewal_id": v2_id,
            "idempotency_key": f"{v2_id}-renewed_policy-{n}",
            "previous_policy_number": record["policy"]["policy_number"],
            "dealer_code": renewal["dealer_code"],
            "qualified_person": person,
            "new_policy": {
                "policy_number": policy_row["policy_number"],
                "insurer_code": policy.get("insurer_code", payment["insurer_code"]),
                "cover_type": policy.get("cover_type", record["policy"]["cover_type"]),
                "start_date": policy.get("start_date"),
                "end_date": policy.get("end_date") or policy.get("expiry_date"),
                "idv": policy.get("idv"),
                "ncb_percent": policy.get("ncb_percent"),
                "addons": list(policy.get("addons") or []),
                "premium": premium,
            },
            "payment": {
                "provider_ref": payment["provider_ref"],
                "amount": payment["amount"],
                "paid_at": payment["paid_at"],
                "method": payment["method"] or "simulated",
            },
            "documents": {"policy_pdf_url": url, "url_expires_at": expires_at},
            "journey": {
                "first_reminder_at": first_reminder,
                "first_reply_at": first_reply,
                "issued_at": issued_at,
                "tat_seconds": _seconds(issued_at, first_reminder),
                "engaged_tat_seconds": _seconds(issued_at, first_reply),
                "assisted_by_person": by_person,
            },
        }
    )
