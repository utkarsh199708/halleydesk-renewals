"""The operations console API (PRD section 6, FR-34, FR-39 to FR-45, FR-57, FR-58, FR-60).

* ``GET  /api/console/summary``: everything the page polls every two seconds, in one call.
* ``POST /api/console/baseline``: the "Your process today" text (40 characters at most).
* ``GET  /api/console/renewals`` and ``/renewals/{id}``: the book and one renewal's detail.
* ``POST /api/console/renewals/{id}/remind``: send the next reminder through the gate.
* ``POST /api/console/conversations/{id}/takeover``, ``/release``, ``/reply``: a person's actions.
* ``GET  /api/console/messages/{id}``: one message with its tool calls and sources.
* ``GET  /api/console/audit``: audit rows, newest first. Read only: no route changes or deletes a row.
* ``POST /api/console/reminders/bulk``: remind up to 25 selected renewals, each through the same gate.
* ``GET  /api/console/dealers``: the dealer table, sortable by an allow-listed key.
* ``GET  /api/console/renewals.csv`` and ``/audit.csv``: CSV downloads (formula-safe, mobiles masked).
  The audit export holds the newest 1000 rows at most. Each download adds an ``export_downloaded`` row.

Mobile numbers are masked. Signed pay links and document links are cut down to their path, so no
response carries a signing token. Funnel and turnaround figures come from ``app.metrics``.
"""

from __future__ import annotations

import csv
import io
import json
import re
from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Path, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from app import ai, audit, clock, db, hd_events, metrics, runtime
from app.api import health
from app.config import get_settings
from app.engine import conversation, pause, reminders, rm_route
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
SQLITE_MAX_INT = 2**63 - 1  # a larger id would overflow SQLite: refuse it as 422
RenewalId = Annotated[int, Path(ge=1, le=SQLITE_MAX_INT)]
BULK_MAX = 25  # the most renewals one bulk reminder request may name
BOOK_SORTS = ("id", "owner_name", "dealer_code", "expiry_date", "days_left", "state", "reminders_sent", "contactable")
DEALER_SORTS = ("dealer_code", "dealer_name", "due", "sent", "issued", "completion_rate", "open_handoffs", "opt_outs")
ORDERS = ("asc", "desc")
BOOK_CSV_COLUMNS = (
    "id", "v2_renewal_id", "owner_name", "mobile", "vehicle", "registration", "dealer_code", "dealer_name",
    "expiry_date", "days_left", "state", "closed_reason", "handled_by", "reminders_sent", "contactable", "reason",
)
AUDIT_CSV_COLUMNS = ("id", "at", "renewal_id", "actor", "action", "detail")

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


def _require(conn: Any, renewal_id: RenewalId) -> Any:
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
                "money": metrics.money_timing(conn, dealer or None),
                "dealers": metrics.dealer_table(conn),
                "insurer_mix": metrics.insurer_mix(conn, dealer or None),
                "cost": metrics.cost_summary(conn, dealer or None),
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


def _check_sort(sort: str | None, order: str, allowed: tuple[str, ...]) -> None:
    """Only names on the allow-list sort anything; nothing from the request reaches SQL."""
    if sort is not None and sort not in allowed:
        raise HTTPException(status_code=422, detail=f"Sort by one of: {', '.join(allowed)}.")
    if order not in ORDERS:
        raise HTTPException(status_code=422, detail="Order is asc or desc.")


def _sort_key(value: Any) -> tuple[Any, ...]:
    """A comparable key for one cell, so a column whose types mix still sorts (type tag first, then value)."""
    if isinstance(value, bool):
        return (0, 0, int(value))
    if isinstance(value, (int, float)):
        return (0, 1, value)
    if isinstance(value, str):
        return (0, 2, value.lower())
    return (0, 3, str(value))


def _sorted(rows: list[dict[str, Any]], sort: str | None, order: str) -> list[dict[str, Any]]:
    """Stable sort on one allow-listed key; empty values go last in either direction.

    Mixed types in one column sort by (type tag, value) instead of assuming one type, so a
    string next to a number never raises and the order stays deterministic.
    """
    if sort is None:
        return rows
    present = [row for row in rows if row.get(sort) is not None]
    missing = [row for row in rows if row.get(sort) is None]
    return sorted(present, key=lambda row: _sort_key(row[sort]), reverse=order == "desc") + missing


def _book_rows(dealer: str | None, state: str | None, sort: str | None, order: str) -> list[dict[str, Any]]:
    _check_sort(sort, order, BOOK_SORTS)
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
    return _sorted(rows, sort, order)


@router.get("/renewals")
def book(
    dealer: str | None = Query(None, max_length=40),
    state: str | None = Query(None, max_length=40),
    sort: str | None = Query(None, max_length=30),
    order: str = Query("asc", max_length=4),
) -> dict[str, Any]:
    """Every renewal with consent and contactability, filtered by dealer and state, sorted by an allow-listed key."""
    rows = _book_rows(dealer, state, sort, order)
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


def _queued_view(conn: Any, row: Any, queued_row: dict[str, Any]) -> dict[str, Any]:
    """The queued reminder and what the scheduler's tick would really do with it, in the tick's own order.

    ``state``: ``sent_since`` (the step is no longer next), ``will_be_dropped`` (the audit trail or the
    gate says it is not owed, with ``drop_reason``), ``scheduler_off``, ``paused`` (a stop condition holds),
    ``overdue`` (its time has passed and the next tick releases it), ``retrying`` (RR-334: the channel refused
    it for a passing reason and it is tried again at ``release_at``), else ``waiting``.
    ``next_release_at`` is when it really goes out: later than ``release_at`` if quiet hours are on again.
    ``retry`` is ``{tries, max_tries, retry_at, last_reason}`` for a reminder waiting for a retry, else None.
    """
    from app.scheduler import queue as reminder_queue

    settings = get_settings()
    now = clock.now()
    release = release_text = queued_row["release_at"]
    try:
        release_at = clock.parse(release_text)
    except Exception:  # a page that shows a row must not fail on a bad time
        release_at = None
    state = "waiting"
    if settings.in_quiet_hours(now):  # not released in time: the tick postpones it to the next end
        end = settings.quiet_hours_end(now)
        if end is not None:
            release = clock.iso(end)
            release_at = end
    next_step = reminders.next_step(row)
    step_is_next = next_step is not None and int(next_step["step"]) == int(queued_row["step"])
    drop_reason = reminder_queue.happened_since(conn, queued_row)
    if drop_reason is None and step_is_next:
        try:  # the gate, asked at the moment the tick would really release it
            drop_reason = reminders.blocked(row, max(now, release_at) if release_at else now)
        except Exception:
            drop_reason = None
    if not step_is_next:
        state = "sent_since"
    elif drop_reason is not None:
        state = "will_be_dropped"
    elif not settings.scheduler:
        state = "scheduler_off"
    elif pause.current(conn) is not None:  # read-only: a GET never runs the stop checks
        state = "paused"
    elif release_at is not None and release_at <= now and not settings.in_quiet_hours(now):
        state = "overdue"
    retry = reminder_queue.retry_info(conn, queued_row)
    if retry is not None and state == "waiting":
        state = "retrying"
    return {
        "state": state,
        "scheduler": bool(settings.scheduler),
        "step_is_next": step_is_next,
        "drop_reason": drop_reason,
        "step": queued_row["step"],
        "queued_at": queued_row["queued_at"],
        "release_at": release_text,
        "next_release_at": release,
        "by": queued_row["queued_by"],
        "reason": queued_row["held_reason"],
        "retry": retry,
    }


def _with_answered_by(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """RR-135: each audit row with ``answered_by`` (rules or model; None where nobody answered), read from its action."""
    return [{**row, "answered_by": audit.AnsweredBy.event(row["actor"], row["action"], row["detail"])} for row in rows]


def _connected_car_view(record: dict[str, Any]) -> dict[str, Any]:
    """RR-178: imported OEM driving score and programme OD benefit for the detail drawer."""
    from app.policy import connected_car

    return connected_car.case_view(record)


@router.get("/renewals/{renewal_id}")
def detail(renewal_id: RenewalId) -> dict[str, Any]:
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
        from app.scheduler import queue as reminder_queue

        queued_row = reminder_queue.waiting_for(conn, renewal_id)
        queued = _queued_view(conn, row, queued_row) if queued_row is not None else None
        book_row = _book_row(row)
        renewal = {key: row[key] for key in row.keys() if key not in ("record", "llm_history", "llm_history_key", "mobile")}
        renewal["mobile"] = book_row["mobile"]
        from app.quotes import ncb_rescue

        ncb_view = None
        try:
            ncb_view = ncb_rescue.facts(record, state=row["state"])
            # Prefer a stored audit outcome when the rescue has already ended.
            for entry in audit.list(conn, renewal_id, action=ncb_rescue.AUDIT_ACTION, newest_first=True):
                stored = (entry.get("detail") or {}).get("outcome")
                if stored in (ncb_rescue.OUTCOME_RENEWED, ncb_rescue.OUTCOME_RECOVERED, ncb_rescue.OUTCOME_LAPSED):
                    ncb_view = {**ncb_view, "outcome": stored, "outcome_recorded_at": entry.get("at")}
                    break
        except Exception:
            # Incomplete / synthetic records (tenancy stubs) must not break the detail page.
            ncb_view = None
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
                "audit": _with_answered_by(audit.list(conn, renewal_id)),
                "next_reminder": next_reminder,
                "queued": queued,
                "relationship_manager": rm_route.case_view(record),  # RR-80
                "connected_car": _connected_car_view(record),  # RR-178
                "ncb_rescue": ncb_view,  # RR-169
                "taken_over": bool(row["handoff_at"]) and metrics._taken_over(conn, renewal_id, row["handoff_at"]),
                "contactable": book_row["contactable"],
                "reason": book_row["reason"],
            }
        )
    finally:
        conn.close()


def _notify_if_held(renewal_id: int, reason: str | None) -> None:
    """RR-80: a reminder refused by the premium hold makes the manager's console entry (once). Other refusals make none."""
    if reason != rm_route.HELD:
        return
    conn = db.connect()
    try:
        with db.transaction(conn):
            rm_route.notify_first(conn, renewal_id)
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
def remind(renewal_id: RenewalId, request: Request) -> dict[str, Any]:
    """Send the next reminder as the operator. A refusal is a normal answer: ``sent`` false with the reason."""
    conn = db.connect()
    try:
        _require(conn, renewal_id)
    finally:
        conn.close()
    with hd_events.acting_as(_acting_role(request)):  # X-10: a reminder sent by a person is that person's action
        result = reminders.send_reminder(renewal_id, "operator")
    _notify_if_held(renewal_id, result.reason)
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


def _acting_role(request: Request) -> str | None:
    """The console role of the signed-in user, or None while sign-in is off (X-10)."""
    return getattr(getattr(request.state, "auth_user", None), "role", None)


def _require_conversation(renewal_id: RenewalId) -> None:
    conn = db.connect()
    try:
        _require(conn, renewal_id)
    finally:
        conn.close()


@router.post("/conversations/{renewal_id}/takeover")
def takeover(renewal_id: RenewalId, request: Request) -> dict[str, Any]:
    """A person takes the conversation; the assistant goes silent."""
    _require_conversation(renewal_id)
    with hd_events.acting_as(_acting_role(request)):  # X-10
        return conversation.takeover(renewal_id, "operator")


@router.post("/conversations/{renewal_id}/release")
def release(renewal_id: RenewalId, request: Request) -> dict[str, Any]:
    """Hand the conversation back to the assistant."""
    _require_conversation(renewal_id)
    with hd_events.acting_as(_acting_role(request)):  # X-10
        return conversation.release(renewal_id)


@router.post("/conversations/{renewal_id}/reply")
def reply(renewal_id: RenewalId, body: ReplyBody, request: Request) -> dict[str, Any]:
    """A person's message to the owner. Reports whether it was sent, or only the follow-up template."""
    _require_conversation(renewal_id)
    with hd_events.acting_as(_acting_role(request)):  # X-10
        return _scrub(conversation.operator_reply(renewal_id, body.text))


# --------------------------------------------------------------------------
# One message and the audit trail
# --------------------------------------------------------------------------


@router.get("/messages/{message_id}")
def message(message_id: Annotated[int, Path(ge=1, le=SQLITE_MAX_INT)]) -> dict[str, Any]:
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
    renewal_id: int | None = Query(None, ge=1, le=SQLITE_MAX_INT),
    limit: int = Query(AUDIT_DEFAULT_LIMIT, ge=1, le=AUDIT_MAX_LIMIT),
) -> dict[str, Any]:
    """Audit rows, newest first. Nothing here changes or deletes a row (``/audit.csv`` is the CSV form of this)."""
    conn = db.connect()
    try:
        rows = audit.list(conn, renewal_id, limit=limit, newest_first=True)
    finally:
        conn.close()
    return _scrub({"count": len(rows), "rows": _with_answered_by(rows)})


# --------------------------------------------------------------------------
# Bulk reminders, the dealer table and CSV exports
# --------------------------------------------------------------------------


class BulkRemindBody(BaseModel):
    """What the bulk bar posts: ``{renewal_ids}``, at most ``BULK_MAX`` of them."""

    model_config = ConfigDict(extra="forbid")

    renewal_ids: list[Annotated[int, Field(strict=True, ge=1, le=SQLITE_MAX_INT)]] = Field(min_length=1, max_length=BULK_MAX)


@router.post("/reminders/bulk")
def remind_bulk(body: BulkRemindBody, request: Request) -> dict[str, Any]:
    """Send the next reminder to each selected renewal, one at a time, each through the same gate as a single send.

    A refusal is a normal per-row answer (``sent`` false with the reason). Nothing here skips opt-out,
    consent, stop rules or contactability: every row calls ``reminders.send_reminder``, which audits it.
    """
    ids = list(dict.fromkeys(body.renewal_ids))  # a repeated id is sent once
    results: list[dict[str, Any]] = []
    for renewal_id in ids:
        conn = db.connect()
        try:
            found = conn.execute("SELECT owner_name FROM renewals WHERE id = ?", (renewal_id,)).fetchone()
        finally:
            conn.close()
        if found is None:
            results.append({"renewal_id": renewal_id, "owner_name": None, "sent": False, "reason": "There is no such renewal."})
            continue
        with hd_events.acting_as(_acting_role(request)):  # X-10
            outcome = reminders.send_reminder(renewal_id, "operator")
        _notify_if_held(renewal_id, outcome.reason)
        results.append(
            {"renewal_id": renewal_id, "owner_name": found["owner_name"], "sent": bool(outcome.sent), "reason": outcome.reason}
        )
    sent = sum(1 for row in results if row["sent"])
    conn = db.connect()
    try:
        with db.transaction(conn):
            audit.record(conn, None, "operator", "bulk_reminder_requested",
                         {"renewal_ids": ids, "sent": sent, "refused": len(results) - sent})
    finally:
        conn.close()
    if sent:
        ai.request_warm_up()
    return _scrub({"requested": len(ids), "sent": sent, "refused": len(results) - sent, "results": results})


@router.get("/dealers")
def dealers(sort: str | None = Query(None, max_length=30), order: str = Query("asc", max_length=4)) -> dict[str, Any]:
    """The dealer table, sorted by an allow-listed key."""
    _check_sort(sort, order, DEALER_SORTS)
    conn = db.connect()
    try:
        rows = metrics.dealer_table(conn)
    finally:
        conn.close()
    return {"count": len(rows), "rows": _sorted(rows, sort, order)}


def csv_cell(value: Any) -> Any:
    """One CSV cell. A text cell that a spreadsheet could read as a formula (= + - @, or a leading tab or
    carriage return) gets a leading apostrophe. Real numbers are written as they are."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (int, float)):
        return value
    text = str(value)
    if text[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


def _csv_response(name: str, header: tuple[str, ...], rows: list[list[Any]]) -> Response:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(header)
    for row in rows:
        writer.writerow([csv_cell(cell) for cell in row])
    return Response(
        content="\ufeff" + out.getvalue(),  # UTF-8 BOM: Excel would garble bullets and Devanagari without it
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"},
    )


def _audit_export(what: str, count: int) -> None:
    conn = db.connect()
    try:
        with db.transaction(conn):
            audit.record(conn, None, "operator", "export_downloaded", {"what": what, "rows": count})
    finally:
        conn.close()


@router.get("/renewals.csv")
def book_csv(
    dealer: str | None = Query(None, max_length=40),
    state: str | None = Query(None, max_length=40),
    sort: str | None = Query(None, max_length=30),
    order: str = Query("asc", max_length=4),
) -> Response:
    """The renewal book as CSV: the columns the console shows, mobile numbers masked as on the page."""
    rows = _scrub(_book_rows(dealer, state, sort, order))
    _audit_export("book", len(rows))
    return _csv_response("renewal-book-demo.csv", BOOK_CSV_COLUMNS, [[row[name] for name in BOOK_CSV_COLUMNS] for row in rows])


@router.get("/audit.csv")
def audit_csv(
    limit: int = Query(AUDIT_MAX_LIMIT, ge=1, le=AUDIT_MAX_LIMIT),
    renewal_id: int | None = Query(None, ge=1, le=SQLITE_MAX_INT),
    dealer: str | None = Query(None, max_length=40),
) -> Response:
    """The audit trail as CSV, newest first. The detail is JSON text with phone numbers masked and links cut down.

    ``dealer`` follows the console's dealer filter: only rows tied to that dealer's renewals are exported.
    """
    conn = db.connect()
    try:
        found = _scrub(audit.list(conn, renewal_id, limit=limit, newest_first=True, dealer=dealer))
    finally:
        conn.close()
    _audit_export("audit", len(found))
    table = [
        [row["id"], row["at"], row["renewal_id"], row["actor"], row["action"], json.dumps(row["detail"], sort_keys=True),
         audit.AnsweredBy.event(row["actor"], row["action"], row["detail"]) or ""]
        for row in found
    ]
    response = _csv_response("audit-trail-demo.csv", (*AUDIT_CSV_COLUMNS, "answered_by"), table)
    response.headers["X-Export-Note"] = f"Newest rows first, capped at the newest {AUDIT_MAX_LIMIT} rows; older rows are not in this file."
    return response
