"""The operations console API (PRD section 6, FR-34, FR-39 to FR-45, FR-57, FR-58, FR-60).

* ``GET  /api/console/summary``: everything the page polls every two seconds, in one call.
* ``POST /api/console/baseline``: the "Your process today" text (40 characters at most).
* ``GET  /api/console/renewals`` and ``/renewals/{id}``: the book and one renewal's detail.
* ``POST /api/console/renewals/{id}/remind``: send the next reminder through the gate.
* ``POST /api/console/conversations/{id}/takeover``, ``/release``, ``/reply``: a person's actions.
* ``GET  /api/console/messages/{id}``: one message with its tool calls and sources.
* ``GET  /api/console/audit``: audit rows, newest first. Read only: no route changes or deletes a row.

Mobile numbers are masked. Signed pay links and document links are cut down to their path, so no
response carries a signing token. Funnel and turnaround figures come from ``app.metrics``.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from app import ai, audit, clock, db, metrics, runtime
from app.api import health
from app.config import get_settings
from app.engine import conversation, reminders, rm_route
from app.engine import send as outbound
from app.models import parse_quote_id

router = APIRouter(prefix="/api/console", tags=["console"])

BASELINE_KEY = "baseline_tat"
BASELINE_LABEL = "entered by you, not measured"
BASELINE_MAX = 40
BOOK_SOURCE = "v2.0 adapter (mock file)"
LIVE_HINT = "Send a reminder to start the clock."
AUDIT_DEFAULT_LIMIT = 200
AUDIT_MAX_LIMIT = 1000

_PAY_LINK = re.compile(r"(/pay/)[A-Za-z0-9_\-.%]+")
_PHONE = re.compile(r"\+\d{11,14}(?!\d)")
_TOKEN_QUERY = re.compile(r"([?&])(t|token|sig)=[^&\s\"']+")


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def mask_mobile(mobile: str | None) -> str:
    """Hide the middle of a mobile number: +910000000101 becomes +91 ••••••••101."""
    plain = "".join((mobile or "").split())
    if len(plain) <= 6:
        return "•" * len(plain)
    return f"{plain[:3]} {'•' * (len(plain) - 6)}{plain[-3:]}"


def _scrub(value: Any) -> Any:
    """Cut signed links down to their path and mask mobile numbers in every string of ``value``."""
    if isinstance(value, str):
        text = _TOKEN_QUERY.sub("", _PAY_LINK.sub(r"\1(signed link hidden)", value))
        return _PHONE.sub(lambda found: mask_mobile(found.group(0)), text)
    if isinstance(value, list):
        return [_scrub(item) for item in value]
    if isinstance(value, dict):
        return {key: _scrub(item) for key, item in value.items()}
    return value


def _days_left(expiry_date: str) -> int:
    """Days from today to the policy end date (negative once it has ended)."""
    return (date.fromisoformat(expiry_date[:10]) - clock.today()).days


def _vehicle(record: dict[str, Any]) -> dict[str, str]:
    vehicle = record.get("vehicle", {})
    return {
        "vehicle": f"{vehicle.get('make', '')} {vehicle.get('model', '')} {vehicle.get('variant', '') or ''}".strip(),
        "registration": vehicle.get("registration_number", ""),
    }


def _consent(row: Any) -> dict[str, Any]:
    """The consent record of a renewal."""
    return {
        "opted_in": bool(row["consent_opted_in"]),
        "at": row["consent_at"],
        "source": row["consent_source"],
        "opted_out_at": row["opted_out_at"],
        "opt_out_text": row["opt_out_text"],
    }


def _book_row(row: Any) -> dict[str, Any]:
    """One line of the renewal book."""
    record = db.from_json(row["record"], {})
    ok, reason = reminders.can_send(row)
    dealer = record.get("dealer", {})
    return {
        "id": row["id"],
        "v2_renewal_id": row["v2_renewal_id"],
        "owner_name": row["owner_name"],
        "mobile": mask_mobile(row["mobile"]),
        **_vehicle(record),
        "dealer_code": row["dealer_code"],
        "dealer_name": dealer.get("dealer_name", row["dealer_code"]),
        "luxury": dealer.get("brand_tier") == "luxury",
        "premium": rm_route.case_view(record)["premium"],  # RR-80
        "expiry_date": row["expiry_date"],
        "days_left": _days_left(row["expiry_date"]),
        "state": row["state"],
        "closed_reason": row["closed_reason"],
        "consent": _consent(row),
        "handled_by": row["handled_by"],
        "is_sample_history": bool(row["is_sample_history"]),
        "reminders_sent": row["reminders_sent"],
        "contactable": bool(ok),
        "reason": reason,
    }


def _require(conn: Any, renewal_id: int) -> Any:
    row = conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="There is no such renewal.")
    return row


def _baseline(conn: Any) -> dict[str, Any]:
    """The "Your process today" tile: what was typed in, else the setting, else empty."""
    stored = runtime.get(conn, BASELINE_KEY)
    text = stored if stored is not None else get_settings().baseline_tat
    text = (text or "").strip()
    return {"text": text or None, "label": BASELINE_LABEL}


def _header() -> dict[str, Any]:
    """The partner name and the six modes (PRD section 6)."""
    status = ai.assistant_status()
    modes = {**health.modes(), "assistant": health.assistant_mode_text(status)}
    rows = [
        ("assistant", "Assistant"), ("channel", "Channel"), ("prices", "Prices"),
        ("payments", "Payments"), ("issuance", "Issuance"), ("adapter", "v2.0 adapter"),
    ]
    return {
        "partner": get_settings().partner_name,
        "modes": modes,
        "mode_rows": [{"key": key, "label": label, "text": modes[key][:1].upper() + modes[key][1:]} for key, label in rows],
        "assistant_status": {key: status.get(key) for key in ("mode", "last", "reason", "replies", "fallbacks")},
    }


# --------------------------------------------------------------------------
# Summary and baseline
# --------------------------------------------------------------------------


@router.get("/summary")
def summary(dealer: str | None = Query(None, max_length=40)) -> dict[str, Any]:
    """The whole console page in one call. ``dealer`` limits the funnel, TAT, handoffs and insurer mix."""
    conn = db.connect()
    try:
        now = clock.now()
        live = metrics.live_renewal(conn)
        live_block = {"active": False, "now": clock.iso(now), "hint": LIVE_HINT}
        if live is not None:
            live_block = {"active": True, "now": clock.iso(now), "hint": None, **live}
        tat = metrics.tat(conn, dealer or None)
        tat["baseline"] = _baseline(conn)
        return _scrub(
            {
                "now": clock.iso(now),
                "dealer": dealer or None,
                "header": _header(),
                "live": live_block,
                "funnel": metrics.funnel(conn, dealer or None),
                "tat": tat,
                "needs_person": metrics.needs_person(conn, dealer or None),
                "dealers": metrics.dealer_table(conn),
                "insurer_mix": metrics.insurer_mix(conn, dealer or None),
            }
        )
    finally:
        conn.close()


class BaselineBody(BaseModel):
    """What the baseline tile posts: ``{text}``."""

    model_config = ConfigDict(extra="forbid")

    text: str = Field(default="")


@router.post("/baseline")
def set_baseline(body: BaselineBody) -> dict[str, Any]:
    """Store the text of the "Your process today" tile. An empty text clears it."""
    text = " ".join(body.text.split())
    if len(text) > BASELINE_MAX:
        raise HTTPException(status_code=422, detail=f"Please keep it to {BASELINE_MAX} characters or fewer.")
    conn = db.connect()
    try:
        with db.transaction(conn):
            runtime.set(conn, BASELINE_KEY, text)  # an empty text is kept, so the tile stays empty
            audit.record(conn, None, "operator", "baseline_set", {"text": text})
        return _baseline(conn)
    finally:
        conn.close()


# --------------------------------------------------------------------------
# The book and one renewal
# --------------------------------------------------------------------------


@router.get("/renewals")
def book(dealer: str | None = Query(None, max_length=40), state: str | None = Query(None, max_length=40)) -> dict[str, Any]:
    """Every renewal with consent and contactability, filtered by dealer and state."""
    sql, params = "SELECT * FROM renewals WHERE 1 = 1", []
    if dealer:
        sql += " AND dealer_code = ?"
        params.append(dealer)
    if state:
        sql += " AND state = ?"
        params.append(state)
    conn = db.connect()
    try:
        rows = [_book_row(row) for row in conn.execute(sql + " ORDER BY is_sample_history, id", params)]
    finally:
        conn.close()
    return {"source": BOOK_SOURCE, "count": len(rows), "rows": rows}


def _masked_record(record: dict[str, Any]) -> dict[str, Any]:
    """The platform record with the mobile number masked."""
    masked = dict(record)
    customer = dict(masked.get("customer", {}))
    if "mobile_e164" in customer:
        customer["mobile_e164"] = mask_mobile(customer["mobile_e164"])
    masked["customer"] = customer
    return masked


def _owner_quote_set(conn: Any, row: Any) -> Any:
    """The quote set the owner is on: the one chosen from, else the one on the last price card, else the newest.

    The assistant's tools also store the prices they read out (third-party cover, say). Those sets
    are for information only and must not show on the console as the renewal's current prices.
    """
    renewal_id = row["id"]
    wanted: int | None = None
    chosen = parse_quote_id(row["chosen_quote_id"] or "")
    if chosen is not None:
        wanted = chosen[0]
    else:
        payment = conn.execute(
            "SELECT quote_set_id FROM payments WHERE renewal_id = ? ORDER BY id DESC LIMIT 1", (renewal_id,)
        ).fetchone()
        shown = audit.list(conn, renewal_id, action="quotes_shown", limit=1, newest_first=True)
        if payment is not None:
            wanted = payment["quote_set_id"]
        elif shown:
            wanted = shown[0]["detail"].get("quote_set_id")
    if wanted is not None:
        found = conn.execute("SELECT * FROM quote_sets WHERE id = ? AND renewal_id = ?", (wanted, renewal_id)).fetchone()
        if found is not None:
            return found
    return conn.execute("SELECT * FROM quote_sets WHERE renewal_id = ? ORDER BY id DESC LIMIT 1", (renewal_id,)).fetchone()


@router.get("/renewals/{renewal_id}")
def detail(renewal_id: int) -> dict[str, Any]:
    """One renewal: record, timeline, conversation, quotes, payment, policy, audit and the next reminder."""
    conn = db.connect()
    try:
        row = _require(conn, renewal_id)
        record = db.from_json(row["record"], {})
        messages = [
            outbound.message_dict(item)
            for item in conn.execute("SELECT * FROM messages WHERE renewal_id = ? ORDER BY id", (renewal_id,))
        ]
        quote_row = _owner_quote_set(conn, row)
        quotes = None
        if quote_row is not None:
            quotes = {
                "id": quote_row["id"],
                "inputs": db.from_json(quote_row["inputs"], {}),
                "quotes": db.from_json(quote_row["quotes"], []),
                "valid_until": quote_row["valid_until"],
                "created_at": quote_row["created_at"],
            }
        payment_row = conn.execute(
            "SELECT * FROM payments WHERE renewal_id = ? ORDER BY id DESC LIMIT 1", (renewal_id,)
        ).fetchone()
        policy_row = conn.execute("SELECT * FROM policies WHERE renewal_id = ?", (renewal_id,)).fetchone()
        policy = None
        if policy_row is not None:
            policy = {
                "id": policy_row["id"],
                "policy_number": policy_row["policy_number"],
                "issued_at": policy_row["issued_at"],
                "policy": db.from_json(policy_row["policy"], {}),
            }
        try:
            next_reminder = reminders.preview(row)
        except Exception:  # a preview is a convenience; the page still works without it
            next_reminder = None
        book_row = _book_row(row)
        renewal = {key: row[key] for key in row.keys() if key not in ("record", "llm_history", "llm_history_key", "mobile")}
        renewal["mobile"] = book_row["mobile"]
        return _scrub(
            {
                "renewal": renewal,
                "summary": book_row,
                "record": _masked_record(record),
                "consent": _consent(row),
                "timeline": metrics.timeline(conn, renewal_id),
                "conversation": messages,
                "quotes": quotes,
                "payment": dict(payment_row) if payment_row is not None else None,
                "policy": policy,
                "audit": audit.list(conn, renewal_id),
                "next_reminder": next_reminder,
                "relationship_manager": rm_route.case_view(record),  # RR-80
                "contactable": book_row["contactable"],
                "reason": book_row["reason"],
            }
        )
    finally:
        conn.close()


@router.get("/rm-notifications")
def rm_notifications() -> dict[str, Any]:
    """Premium owners whose relationship manager was notified first (RR-80)."""
    conn = db.connect()
    try:
        return _scrub({"items": rm_route.notifications(conn)})
    finally:
        conn.close()


@router.post("/renewals/{renewal_id}/remind")
def remind(renewal_id: int) -> dict[str, Any]:
    """Send the next reminder as the operator. A refusal is a normal answer: ``sent`` false with the reason."""
    conn = db.connect()
    try:
        row = _require(conn, renewal_id)
        ok, why = rm_route.can_send_automated(row)  # RR-80: a premium owner is not sent the automated reminder first
        if not ok:
            with db.transaction(conn):
                rm_route.notify_first(conn, renewal_id)
            return _scrub({"sent": False, "reason": why, "step": None, "relationship_manager": rm_route.case_view(row["record"])})
    finally:
        conn.close()
    result = reminders.send_reminder(renewal_id, "operator")
    if result.sent:
        from app import ai

        ai.request_warm_up()  # the owner's first question may follow within a minute
    return _scrub(result.model_dump(mode="json"))


# --------------------------------------------------------------------------
# A person's actions
# --------------------------------------------------------------------------


class ReplyBody(BaseModel):
    """What the reply box posts: ``{text}``."""

    model_config = ConfigDict(extra="forbid")

    text: str = Field(default="", max_length=2000)


def _require_conversation(renewal_id: int) -> None:
    conn = db.connect()
    try:
        _require(conn, renewal_id)
    finally:
        conn.close()


@router.post("/conversations/{renewal_id}/takeover")
def takeover(renewal_id: int) -> dict[str, Any]:
    """A person takes the conversation; the assistant goes silent."""
    _require_conversation(renewal_id)
    return conversation.takeover(renewal_id, "operator")


@router.post("/conversations/{renewal_id}/release")
def release(renewal_id: int) -> dict[str, Any]:
    """Hand the conversation back to the assistant."""
    _require_conversation(renewal_id)
    return conversation.release(renewal_id)


@router.post("/conversations/{renewal_id}/reply")
def reply(renewal_id: int, body: ReplyBody) -> dict[str, Any]:
    """A person's message to the owner. Reports whether it was sent, or only the follow-up template."""
    _require_conversation(renewal_id)
    return _scrub(conversation.operator_reply(renewal_id, body.text))


# --------------------------------------------------------------------------
# One message and the audit trail
# --------------------------------------------------------------------------


@router.get("/messages/{message_id}")
def message(message_id: int) -> dict[str, Any]:
    """One message with the tool calls (name, input, result) and sources behind it."""
    conn = db.connect()
    try:
        found = outbound.get_message(conn, message_id)
    finally:
        conn.close()
    if found is None:
        raise HTTPException(status_code=404, detail="There is no such message.")
    return _scrub(found)


@router.get("/audit")
def audit_rows(
    renewal_id: int | None = Query(None),
    limit: int = Query(AUDIT_DEFAULT_LIMIT, ge=1, le=AUDIT_MAX_LIMIT),
) -> dict[str, Any]:
    """Audit rows, newest first. This is the only audit route and it only reads."""
    conn = db.connect()
    try:
        rows = audit.list(conn, renewal_id, limit=limit, newest_first=True)
    finally:
        conn.close()
    return _scrub({"count": len(rows), "rows": rows})
