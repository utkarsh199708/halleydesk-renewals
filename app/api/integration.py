"""GET /api/console/integration: the Integration tab (PRD 6 item 7 and 7.4).

Shows the three calls of the demo contract, what the mock last read and was
sent, and the "In the pilot" panel that says where prices, payment and
issuance come from in the pilot.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from fastapi import APIRouter

from app import clock, db
from app.v2 import get_adapter
from app.v2.mock import MOCK_LABEL

router = APIRouter()

RECENT_IN = 5
RECENT_OUT = 50
PROPOSED = "Proposed, not in this demo"

CONTRACT_CALLS = [
    {
        "name": "fetch_renewals_due",
        "signature": "fetch_renewals_due(due_from, due_to, cursor=None, limit=200) -> {items: [RenewalDue], next_cursor}",
        "direction": "IN",
        "description": "Reads the policies that end in a date range, a page at a time.",
    },
    {
        "name": "push_status",
        "signature": "push_status(StatusUpdate) -> Ack",
        "direction": "OUT",
        "description": "Tells v2.0 each step an owner reaches, so the record there stays current.",
    },
    {
        "name": "push_renewed_policy",
        "signature": "push_renewed_policy(RenewedPolicy) -> Ack",
        "direction": "OUT",
        "description": "Sends the renewed policy with the dealer code and the journey times.",
    },
]

PILOT_ROWS = [
    {
        "capability": "Renewals due",
        "in_demo": "Mock file",
        "in_pilot": "fetch_renewals_due against v2.0",
        "status": "In the demo contract",
    },
    {
        "capability": "Status back",
        "in_demo": "Mock outbox",
        "in_pilot": "push_status to v2.0",
        "status": "In the demo contract",
    },
    {
        "capability": "Prices",
        "in_demo": "Sample rate card inside the demo",
        "in_pilot": "v2.0, which already has the insurer tie-ups: get_renewal_quotes",
        "status": PROPOSED,
    },
    {
        "capability": "Payment link",
        "in_demo": "Simulated payment page",
        "in_pilot": "v2.0: the link their process uses today, returned by request_issuance",
        "status": PROPOSED,
    },
    {
        "capability": "Issuance and policy document",
        "in_demo": "Simulator",
        "in_pilot": "v2.0: issued there; v2.0 tells us the result",
        "status": PROPOSED,
    },
    {
        "capability": "Renewed policy record",
        "in_demo": "push_renewed_policy to the mock",
        "in_pilot": (
            "Not needed when v2.0 issues: the policy is already there. "
            "We send only the journey times with the issued status."
        ),
        "status": "Changes in the pilot",
    },
]

PROPOSED_CALLS = [
    {
        "name": "get_renewal_quotes",
        "label": PROPOSED,
        "signature": "get_renewal_quotes(renewal_id, cover_type, addons)",
        "returns": (
            "{quotes: [{v2_quote_ref, insurer_code, idv, addons, premium{...}, valid_until}], "
            "unanswered: [insurer_code]}"
        ),
    },
    {
        "name": "request_issuance",
        "label": PROPOSED,
        "signature": "request_issuance(renewal_id, v2_quote_ref, idempotency_key)",
        "returns": "{payment_url, payment_ref, expires_at}",
        "then": (
            "v2.0 reports the result (callback or poll): "
            '{renewal_id, payment_ref, status: "paid" | "failed", policy_number, policy_pdf_url}'
        ),
    },
]

DEEP_LINK = {
    "label": PROPOSED,
    "text": (
        "If v2.0 has no such calls, the pilot starts with a deep link: after the owner taps Confirm, "
        "we hand them into v2.0's existing renewal journey at the payment step with the chosen insurer, "
        "and listen for the status."
    ),
}

NEVER = "In every option we never connect to insurers, never hold money and never issue a policy."
OUTBOX_NOTE = (
    "OUT calls go through an outbox with retry, so a v2.0 outage never blocks an owner. "
    "The demo records to the same table without a retry worker."
)


def pilot_block() -> dict[str, Any]:
    """The "In the pilot" panel: the six rows of PRD 7.4 and what is proposed."""
    return {
        "title": "In the pilot: prices, payment and issuance stay in v2.0",
        "rows": PILOT_ROWS,
        "proposed_calls": PROPOSED_CALLS,
        "deep_link": DEEP_LINK,
        "never": NEVER,
        "outbox_note": OUTBOX_NOTE,
        "label": PROPOSED,
    }


def _recent_in(conn: Any) -> list[dict[str, Any]]:
    """The last items read from the feed, as stored. Falls back to a page from the adapter."""
    rows = conn.execute(
        "SELECT r.record FROM audit_log a JOIN renewals r ON r.id = a.renewal_id"
        " WHERE a.action = 'record_imported' ORDER BY a.id DESC LIMIT ?",
        (RECENT_IN,),
    ).fetchall()
    if rows:
        return [db.from_json(row["record"], {}) for row in rows]
    today = clock.today()
    page = get_adapter().fetch_renewals_due(today, today + timedelta(days=60), limit=RECENT_IN)
    return [item.to_record() for item in page["items"]]


def _recent_out(conn: Any) -> list[dict[str, Any]]:
    """The rows the mock received, newest first, with the answer it gave."""
    rows = conn.execute(
        "SELECT o.id, o.kind, o.payload, o.idempotency_key, o.ack, o.at, r.v2_renewal_id"
        " FROM v2_outbox o JOIN renewals r ON r.id = o.renewal_id ORDER BY o.id DESC LIMIT ?",
        (RECENT_OUT,),
    ).fetchall()
    return [
        {
            "id": row["id"],
            "kind": row["kind"],
            "renewal_id": row["v2_renewal_id"],
            "idempotency_key": row["idempotency_key"],
            "at": row["at"],
            "payload": db.from_json(row["payload"], {}),
            "ack": db.from_json(row["ack"], None),
        }
        for row in rows
    ]


@router.get("/api/console/integration")
def integration() -> dict[str, Any]:
    """Everything the Integration tab shows."""
    conn = db.connect()
    try:
        recent_in = _recent_in(conn)
        recent_out = _recent_out(conn)
    finally:
        conn.close()
    return {
        "label": MOCK_LABEL,
        "calls": CONTRACT_CALLS,
        "in": recent_in,
        "out": recent_out,
        "pilot": pilot_block(),
    }
