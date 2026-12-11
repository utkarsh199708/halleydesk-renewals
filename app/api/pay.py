"""The pay page and the payment callback (FR-10 to FR-13, PRD 10 R-3 and R-13).

* ``GET /pay/{token}``           the hosted page (400 tampered, 410 expired or no longer valid, "already paid" page,
                                 and the "on hold" page with 200 while a person holds the conversation).
* ``POST /pay/{token}/submit``   the owner's button; the simulator signs an event and hands it to
                                 ``process_callback`` in this process (D-17).
* ``POST /api/payments/callback`` the same ``process_callback`` for a signed event sent over HTTP.

``process_callback`` checks the signature, applies the event in its own transaction and commits,
and only then tells the conversation engine. A failure in the engine never undoes the payment.

The page takes a payment only while its renewal is waiting for one (state ``payment_pending``).
Once the owner has closed the renewal ("Not my car", sold, renewed elsewhere) the link shows
"no longer valid" and nothing can be paid on it. While a person holds the conversation the page
shows "on hold" and takes no payment: a handoff may be about the record itself (PRD 4.8), and the
link must not carry the owner past the person, any more than a tap may. After the hand-back the
same link works again, until its price hold ends. A signed event that still arrives meanwhile is
recorded (the money has moved), but the policy waits for the hand-back; the "already paid" page
then says that a member of the team has the renewal.

A price hold ends at its stored time exactly, the same second the chat says so
(``app.payments.service.link_refusal``), and only the renewal's latest payment link is valid: an
older one is refused even while its hold lasts (FR-14).
"""

from __future__ import annotations

import importlib
import json
import logging
from typing import Any, Mapping
from urllib.parse import parse_qs

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response

from app import audit, db, security
from app.config import get_settings
from app.db import from_json
from app.models import PaymentEvent
from app.payments import get_provider, page
from app.payments.provider import CallbackRejected
from app.payments.service import apply_event, get_payment, link_refusal, renewal_scenario

log = logging.getLogger("renewals.payments")

router = APIRouter()

NO_STORE = {"Cache-Control": "no-store"}
FAIL_FIRST = "fail_first_payment"
NOT_VALID_TITLE = "This payment link is no longer valid"
EXPIRED_TITLE = "This payment link has expired"
EXPIRED_TEXT = (
    "The price is no longer held, and nothing was charged. "
    "To renew at today's prices, tap Talk to a person in the chat."
)
EXPIRED_TEXT_RESTART = (
    "The price is no longer held, and nothing was charged. "
    "To renew at today's prices, tap View policy details in the chat."
)
ON_HOLD_TITLE = "This payment is on hold"


def _expired_text() -> str:
    """The way on from an expired link: the chat's View policy details once the engine can re-price from an
    open payment (``app.engine.reprice``), else a person, as the chat says."""
    try:
        from app.engine import reprice
    except Exception:  # the page never fails because the engine cannot be loaded
        return EXPIRED_TEXT
    return EXPIRED_TEXT_RESTART if reprice.restart_after_payment_allowed() else EXPIRED_TEXT


# --------------------------------------------------------------------------
# The one path an event takes
# --------------------------------------------------------------------------


def _audit_rejection(conn: Any, raw_body: bytes, error: CallbackRejected) -> None:
    """Write a payment_event_rejected row for an event that did not verify.

    The body is not trusted, so it is only used to find which renewal the row belongs to.
    """
    renewal_id = None
    detail: dict[str, Any] = {"reason": error.code}
    try:
        payment_id = int(json.loads(raw_body)["payment_id"])
        row = get_payment(conn, payment_id)
        if row is not None:
            renewal_id = row["renewal_id"]
            detail["payment_id"] = payment_id
    except (ValueError, KeyError, TypeError):
        pass
    with db.transaction(conn):
        audit.record(conn, renewal_id, "payment_provider", "payment_event_rejected", detail)


async def _notify_engine(event: PaymentEvent) -> None:
    """Tell the conversation engine about an applied event. Skipped while the engine does not exist.

    The payment is already committed. Any failure here is logged and goes no further.
    """
    try:
        conversation = importlib.import_module("app.engine.conversation")
    except ModuleNotFoundError as error:
        if error.name and "app.engine.conversation".startswith(error.name):
            return  # the engine is not built yet
        log.exception("The conversation engine could not be loaded; payment %s stays as it is.", event.payment_id)
        return
    except Exception:
        log.exception("The conversation engine could not be loaded; payment %s stays as it is.", event.payment_id)
        return
    try:
        await conversation.handle_payment_event(event)
    except Exception:
        log.exception("The conversation engine failed after payment %s was committed. The payment stands.", event.payment_id)


async def process_callback(headers: Mapping[str, str], raw_body: bytes) -> dict[str, Any]:
    """Verify, apply and announce one payment event.

    Returns ``{"outcome": "applied" | "duplicate" | "rejected", "reason", "payment"}``. An event
    that fails verification is audited and comes back as ``rejected`` with the reason code. The engine is
    told of an applied event, and of a paid event retried for a paid payment (RR-333, ``_paid_retry``).
    """
    provider = get_provider()
    conn = db.connect()
    try:
        try:
            event = provider.verify_callback(headers, raw_body)
        except CallbackRejected as error:
            _audit_rejection(conn, raw_body, error)
            return {"outcome": "rejected", "reason": error.code, "payment": None}
        with db.transaction(conn):
            result = apply_event(conn, event)
    finally:
        conn.close()
    if result["outcome"] == "applied" or _paid_retry(event, result):
        await _notify_engine(event)
    return result


def _paid_retry(event: PaymentEvent, result: Mapping[str, Any]) -> bool:
    """RR-333 (F-RESTART-1): a verified paid event seen before, for a payment that is paid.

    The provider retries an event when it got no answer, for example because the process died right after
    the payment was committed and before the engine was told. The engine is told again, so it can finish
    what the crash left (``app.engine.conversation._on_paid`` changes nothing when all of it is done). The
    answer to the provider stays ``duplicate``, and ``apply_event`` changed nothing: the event is never
    applied twice.
    """
    payment = result.get("payment")
    return result["outcome"] == "duplicate" and event.status == "paid" and bool(payment) and payment["status"] == "paid"


# --------------------------------------------------------------------------
# Reading the payment behind a link
# --------------------------------------------------------------------------


def _html(markup: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(markup, status_code=status, headers=NO_STORE)


def _bad_link(error: Exception) -> HTMLResponse:
    if isinstance(error, security.TokenExpired):
        # Nothing can be paid on a price hold that has ended (PRD 4.9, FR-14): say what the chat says.
        return _html(page.problem_page(EXPIRED_TITLE, _expired_text()), 410)
    return _html(page.problem_page("This link is not valid", "Please use the link from the chat."), 400)


class _OnHoldPage(HTMLResponse):
    """The "on hold" page, so that a press of Pay can tell it from the other pages ``_load`` returns."""


def _on_hold_page(status: int) -> HTMLResponse:
    """The page while a person holds the conversation: no payment details and no Pay button.

    Opening the link gets it with 200: the hold is an expected state, not a client error, and the browser
    logs nothing (RR-125). A press on a page held open from before the hold is a refused action: 409.
    """
    partner = get_settings().partner_name
    markup = page.problem_page(
        ON_HOLD_TITLE,
        f"A member of the {partner} team is helping with this renewal, so payment is paused. "
        "Nothing was charged. They will reply in the chat.",
    )
    return _OnHoldPage(markup, status_code=status, headers=NO_STORE)


def _load(token: str) -> tuple[dict[str, Any], dict[str, Any]] | HTMLResponse:
    """The payment and the page view for a token, or the page to return instead."""
    payment_id = security.row_id((security.peek_token(token) or {}).get("payment_id"))  # only to find the row
    if payment_id is None:
        return _bad_link(security.TokenInvalid("This link is not valid."))
    conn = db.connect()
    try:
        payment = get_payment(conn, payment_id)
    finally:
        conn.close()
    try:
        if payment is None:
            security.verify_token(token)
        else:
            # A link opens its own row only (RR-101). The link of a PAID payment keeps opening the "already paid"
            # page after its time: the money moved, and "expired, nothing was charged" would be untrue (RR-105).
            security.verify_row_token(token, payment["created_at"], ignore_expiry=payment["status"] == "paid")
    except (security.TokenInvalid, security.TokenExpired) as error:
        return _bad_link(error)
    conn = db.connect()
    try:
        renewal = None
        issued = late = False
        if payment is not None:
            renewal = conn.execute(
                "SELECT record, state, handled_by FROM renewals WHERE id = ?", (payment["renewal_id"],)
            ).fetchone()
            issued = conn.execute(
                "SELECT 1 FROM policies WHERE renewal_id = ?", (payment["renewal_id"],)
            ).fetchone() is not None
            late = payment["status"] == "paid" and not issued and any(
                item["detail"].get("payment_id") == payment["id"]
                for item in audit.list(conn, payment["renewal_id"], action="paid_after_hold")
            )
    finally:
        conn.close()
    if payment is None or renewal is None:
        return _html(page.problem_page("Payment not found", "We could not find this payment."), 404)
    if payment["status"] != "paid":
        # An unpaid link works only while its renewal is waiting for the payment.
        if renewal["state"] == "closed":
            return _html(page.problem_page(NOT_VALID_TITLE, "This renewal is closed. Nothing was charged."), 410)
        if renewal["state"] != "payment_pending":
            return _html(page.problem_page(NOT_VALID_TITLE, "Please use the latest payment link in the chat."), 410)
    refusal = None
    if payment["status"] != "paid":
        conn = db.connect()
        try:
            refusal = link_refusal(conn, payment)  # the price hold rule the chat uses, to the second (FR-14)
        finally:
            conn.close()
    if refusal == "expired":
        return _bad_link(security.TokenExpired("This link has expired."))
    if refusal == "superseded":
        return _html(page.problem_page(NOT_VALID_TITLE, "Please use the latest payment link in the chat."), 410)
    if payment["status"] != "paid" and renewal["handled_by"] == "operator":
        return _on_hold_page(200)
    vehicle = (from_json(renewal["record"], {}) or {}).get("vehicle", {})
    view = {
        "insurer": page.insurer_name(payment["insurer_code"]),
        "vehicle": " ".join(part for part in (vehicle.get("make"), vehicle.get("model")) if part) or "Your vehicle",
        "registration": page.mask_registration(vehicle.get("registration_number", "")),
        "amount": payment["amount"],
        "reference": payment["provider_ref"] or "",
        "failed_before": payment["status"] == "failed",
        "policy_issued": issued,
        "paid_after_hold": late,
        "policy_held": payment["status"] == "paid" and not issued and renewal["state"] == "paid",
        "renewal_state": renewal["state"],  # RR-333: "closed first" only when it was closed
        "partner": get_settings().partner_name,
    }
    return payment, view


# --------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------


@router.get("/pay/{token}")
def pay_page(token: str) -> HTMLResponse:
    """The payment page: amount, insurer and vehicle come from the database."""
    loaded = _load(token)
    if isinstance(loaded, HTMLResponse):
        return loaded
    payment, view = loaded
    if payment["status"] == "paid":
        return _html(page.already_paid_page(view))
    return _html(page.payment_page(view, token, get_settings().partner_name))


@router.post("/pay/{token}/submit")
async def pay_submit(token: str, request: Request) -> HTMLResponse:
    """The owner pressed a button. The simulator signs the event and the same code as the callback handles it."""
    loaded = _load(token)
    if isinstance(loaded, _OnHoldPage):
        return _on_hold_page(409)  # the press is refused; nothing is charged
    if isinstance(loaded, HTMLResponse):
        return loaded
    payment, view = loaded
    if payment["status"] == "paid":
        return _html(page.already_paid_page(view))

    form = parse_qs((await request.body()).decode("utf-8", "replace"))
    outcome = (form.get("outcome") or ["paid"])[0]
    if outcome not in ("paid", "failed"):
        return _html(page.problem_page("Something is wrong", "Please go back and use one of the two buttons."), 400)

    conn = db.connect()
    try:
        scenario = renewal_scenario(conn, payment["renewal_id"])
    finally:
        conn.close()
    if scenario == FAIL_FIRST and payment["attempts"] == 0:
        outcome = "failed"  # this owner's first attempt always fails (FR-13)

    headers, raw_body = get_provider().build_event(payment, outcome)
    result = await process_callback(headers, raw_body)

    conn = db.connect()
    try:
        latest = get_payment(conn, payment["id"])
    finally:
        conn.close()
    if latest is None:
        return _html(page.problem_page("Something went wrong", "Your payment was not recorded. Please try again."), 500)
    view = {**view, "reference": latest["provider_ref"] or ""}
    if latest["status"] == "paid":
        # Paid is paid, whichever request got there first. A second press of Pay (a double click) is
        # refused as "already paid" by the payment rules; the owner must still see that it went through.
        return _html(page.success_page(view) if result["outcome"] != "rejected" else page.already_paid_page(view))
    if result["outcome"] == "rejected":
        return _html(page.problem_page("Something went wrong", "Your payment was not recorded. Please try again."), 500)
    return _html(page.failed_page(view, token))


@router.post("/api/payments/callback")
async def payments_callback(request: Request) -> Response:
    """A signed payment event sent over HTTP. 400 when it does not verify or is refused."""
    result = await process_callback(request.headers, await request.body())
    if result["outcome"] == "rejected":
        return JSONResponse({"accepted": False, "reason": result["reason"]}, status_code=400, headers=NO_STORE)
    return JSONResponse({"accepted": True, "outcome": result["outcome"]}, headers=NO_STORE)
