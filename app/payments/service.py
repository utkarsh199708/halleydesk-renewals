"""The payment table rules (PRD 10 R-3, 11.4).

Building blocks: these functions take ``conn`` and never commit. ``apply_event``
is the only code that sets a payment to ``paid`` or ``failed``.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Any

from app import audit, clock, db
from app.db import from_json
from app.models import PaymentEvent, Quote, parse_quote_id
from app.quotes.store import hold_ended

ACTOR = "payment_provider"

_created_at: dict[int, str] = {}
"""The ``created_at`` of payments made in this process, by id: the engine signs a pay link inside the
transaction that inserts the payment, before another connection can read the row (RR-101)."""


def payment_stamp(payment_id: int) -> str:
    """The stamp a pay link is bound to: the payment's ``created_at`` (RR-101).

    Read from the database; a row that is not yet committed is read from the value ``create_payment``
    kept for it. A committed row always wins, so a value kept from an earlier book is never used.
    """
    conn = db.connect()
    try:
        row = conn.execute("SELECT created_at FROM payments WHERE id = ?", (int(payment_id),)).fetchone()
    finally:
        conn.close()
    if row is not None:
        return row["created_at"] or ""
    return _created_at.get(int(payment_id), "")


def get_payment(conn: sqlite3.Connection, payment_id: int) -> dict[str, Any] | None:
    """One payment row as a dict, or None."""
    row = conn.execute("SELECT * FROM payments WHERE id = ?", (int(payment_id),)).fetchone()
    return dict(row) if row is not None else None


def create_payment(
    conn: sqlite3.Connection, renewal_id: int, quote: Quote | dict[str, Any], link_expires_at: datetime
) -> dict[str, Any]:
    """Insert a pending payment. Amount and insurer come from the quote, never from the owner.

    Raises ValueError when the quote does not belong to a stored quote set of this renewal.
    """
    data = quote.model_dump(mode="json") if isinstance(quote, Quote) else dict(quote)
    quote_id = data.get("quote_id") or ""
    parsed = parse_quote_id(quote_id)
    if parsed is None:
        raise ValueError("The quote has no stored quote id.")
    quote_set_id, _ = parsed
    owner = conn.execute("SELECT renewal_id FROM quote_sets WHERE id = ?", (quote_set_id,)).fetchone()
    if owner is None or int(owner["renewal_id"]) != int(renewal_id):
        raise ValueError("The quote does not belong to this renewal.")
    total = (data.get("premium") or {}).get("total")
    if not isinstance(total, int) or total <= 0:
        raise ValueError("The quote has no premium to pay.")
    if hold_ended(link_expires_at):
        raise ValueError("The price hold has ended; no payment is created on it (FR-14).")
    cursor = conn.execute(
        "INSERT INTO payments (renewal_id, quote_set_id, quote_id, insurer_code, amount, status, attempts,"
        " link_expires_at, created_at) VALUES (?, ?, ?, ?, ?, 'pending', 0, ?, ?)",
        (renewal_id, quote_set_id, quote_id, data["insurer_code"], total, clock.iso(link_expires_at), clock.iso()),
    )
    payment = get_payment(conn, int(cursor.lastrowid))
    _created_at[payment["id"]] = payment["created_at"] or ""  # type: ignore[index]
    return payment  # type: ignore[return-value]


def link_refusal(conn: sqlite3.Connection, payment: dict[str, Any]) -> str | None:
    """Why this unpaid payment's link cannot take a payment now, or None when it can (FR-14).

    ``expired``: its link time or the hold of its quote set has ended (``app.quotes.store.hold_ended``,
    so the pay page and the chat agree on the last second). ``superseded``: a newer payment of the same
    renewal exists, so only the latest link in the chat is valid. A paid payment is never refused here.
    """
    if payment["status"] == "paid":
        return None
    quote_set = conn.execute("SELECT valid_until FROM quote_sets WHERE id = ?", (payment["quote_set_id"],)).fetchone()
    if hold_ended(payment["link_expires_at"]) or quote_set is None or hold_ended(quote_set["valid_until"]):
        return "expired"
    newer = conn.execute(
        "SELECT 1 FROM payments WHERE renewal_id = ? AND id > ? LIMIT 1", (payment["renewal_id"], payment["id"])
    ).fetchone()
    return "superseded" if newer is not None else None


def paid_after_hold(payment: dict[str, Any], now: datetime | None = None) -> bool:
    """Did a paid event for this payment arrive once its price hold had ended (RR-105)?

    The hold ends at ``link_expires_at`` exactly, the same second the pay page answers 410
    (``hold_ended``). Such a payment stands, but no policy is issued at the price that is no longer
    held: a person decides whether to honour it or refund (``app.engine.conversation._on_paid``).
    """
    return hold_ended(payment.get("link_expires_at"), now)


def late_paid_payment(conn: sqlite3.Connection, renewal_id: int) -> dict[str, Any] | None:
    """The paid payment of this renewal that arrived after its price hold ended and has no policy, or None.

    Such a renewal stays at ``payment_pending`` with a paid payment until a person decides (RR-105).
    """
    if conn.execute("SELECT 1 FROM policies WHERE renewal_id = ?", (renewal_id,)).fetchone() is not None:
        return None
    late = {item["detail"].get("payment_id") for item in audit.list(conn, renewal_id, action="paid_after_hold")}
    rows = conn.execute(
        "SELECT * FROM payments WHERE renewal_id = ? AND status = 'paid' ORDER BY id DESC", (renewal_id,)
    ).fetchall()
    return next((dict(row) for row in rows if row["id"] in late), None)


def _reject(
    conn: sqlite3.Connection, row: dict[str, Any] | None, event: PaymentEvent, reason: str, **extra: Any
) -> dict[str, Any]:
    detail = {"payment_id": event.payment_id, "provider_ref": event.provider_ref, "status": event.status, "reason": reason}
    detail.update(extra)
    audit.record(conn, row["renewal_id"] if row else None, ACTOR, "payment_event_rejected", detail)
    return {"outcome": "rejected", "reason": reason, "payment": row}


def _seen_before(conn: sqlite3.Connection, row: dict[str, Any], event: PaymentEvent) -> bool:
    """Has this provider reference already been applied to this payment (as a paid or a failed event)?"""
    if row["provider_ref"] == event.provider_ref:
        return True
    action = "payment_confirmed" if event.status == "paid" else "payment_failed"
    for item in audit.list(conn, row["renewal_id"], action=action, actor=ACTOR):
        detail = item["detail"]
        if detail.get("payment_id") == row["id"] and detail.get("provider_ref") == event.provider_ref:
            return True
    return False


def apply_event(conn: sqlite3.Connection, event: PaymentEvent) -> dict[str, Any]:
    """Apply a verified payment event. Returns ``{"outcome", "reason", "payment"}``.

    ``outcome`` is ``applied``, ``duplicate`` (a provider reference already applied:
    nothing changes) or ``rejected`` (unknown payment, an amount that differs from the
    stored one, a payment already paid, a reference used by another payment; a
    ``payment_event_rejected`` audit row is written). The signature and age of the
    event are checked before this is called.
    """
    row = get_payment(conn, event.payment_id)
    if row is None:
        return _reject(conn, None, event, "unknown_payment")
    if event.amount != row["amount"]:
        return _reject(conn, row, event, "amount_mismatch", expected_amount=row["amount"], received_amount=event.amount)
    if _seen_before(conn, row, event):
        return {"outcome": "duplicate", "reason": None, "payment": row}
    if row["status"] == "paid":
        return _reject(conn, row, event, "already_paid")
    other = conn.execute(
        "SELECT 1 FROM payments WHERE provider_ref = ? AND id != ?", (event.provider_ref, row["id"])
    ).fetchone()
    if other is not None:
        return _reject(conn, row, event, "reference_in_use")

    attempts = row["attempts"] + 1
    if event.status == "paid":
        conn.execute(
            "UPDATE payments SET status = 'paid', provider_ref = ?, method = ?, attempts = ?, paid_at = ? WHERE id = ?",
            (event.provider_ref, event.method, attempts, clock.iso(event.occurred_at), row["id"]),
        )
        audit.record(
            conn, row["renewal_id"], ACTOR, "payment_confirmed",
            {"payment_id": row["id"], "provider_ref": event.provider_ref, "amount": row["amount"]},
        )
    else:
        conn.execute(
            "UPDATE payments SET status = 'failed', provider_ref = ?, method = ?, attempts = ? WHERE id = ?",
            (event.provider_ref, event.method, attempts, row["id"]),
        )
        audit.record(
            conn, row["renewal_id"], ACTOR, "payment_failed",
            {"payment_id": row["id"], "provider_ref": event.provider_ref, "amount": row["amount"], "attempt": attempts},
        )
    return {"outcome": "applied", "reason": None, "payment": get_payment(conn, row["id"])}


def renewal_scenario(conn: sqlite3.Connection, renewal_id: int) -> str | None:
    """The demo scenario of a renewal (for example ``fail_first_payment``), or None."""
    row = conn.execute("SELECT scenario FROM renewals WHERE id = ?", (renewal_id,)).fetchone()
    return row["scenario"] if row is not None else None


def stored_quote(conn: sqlite3.Connection, payment: dict[str, Any]) -> dict[str, Any] | None:
    """The stored quote this payment was made from, as a dict, or None."""
    row = conn.execute("SELECT quotes FROM quote_sets WHERE id = ?", (payment["quote_set_id"],)).fetchone()
    if row is None:
        return None
    stored = from_json(row["quotes"], [])
    items = stored.get("quotes", []) if isinstance(stored, dict) else stored
    for item in items:
        if item.get("quote_id") == payment["quote_id"]:
            return item
    return None
