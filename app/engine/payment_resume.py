"""Finishing a confirmed payment that a crash left unfinished (RR-333, drill finding F-RESTART-1).

``app.api.pay.process_callback`` commits the payment first and only then tells the engine (R-13: nothing
after the commit can undo the payment). A process that dies in between leaves one of two states behind:

* **paid, no policy**: the payment is ``paid`` and the renewal is still ``payment_pending`` (the engine was
  never told, or its paid-issue-issued transaction rolled back with the crash);
* **issued, never announced**: the policy is committed, but the receipt, the policy message, the statuses and
  the renewed-policy push never went out (``_announce_issue`` was never reached).

Three ways out, each running the engine's own code and each safe to repeat:

1. **The provider's retry.** A paid event seen before, for a payment that is paid, still answers
   ``duplicate`` to the provider, and is also passed to the engine (``app.api.pay._paid_retry``), whose
   ``_on_paid`` finishes a "paid, no policy" renewal and changes nothing once it is done.
2. **The start-up pass** (``run_start_up_pass``, called by ``app.main`` at every start-up, before the app
   serves a request and whether or not ``RENEWALS_SCHEDULER`` is on). It runs ``START_UP_STEPS`` in order,
   once per tenant book.
3. **The owner writes** while a confirmed payment has no policy: never "I do not see a payment". The renewal
   moves to ``paid`` and is held for a person exactly as a payment confirmed during a handoff is
   (``policy_issue_held``): the receipt goes out, the owner is told the truth, and the hand-back issues the
   policy (``hold_for_a_person``).

What is *not* resumed: a payment the engine already answered without a policy (the renewal was closed, the
hold had ended, a person holds it or the issue was refused: a person has each of those), and a receipt or
policy message that was sent and refused by the channel. That last one is RR-335 (plan item A3, F-FAIL-2):
it adds its own step to ``START_UP_STEPS``; a step is a ``(name, function)`` pair, the function takes no
argument, opens its own connection and returns how many renewals it acted on.

Nothing here can issue a policy without a confirmed payment (R-13): every path goes through ``_on_paid`` or
``_issue_held_policy``, which issue only on a ``paid`` payment row, and the ``policy_without_payment`` stop
condition reads the result like any other.
"""

from __future__ import annotations

import importlib
import logging
import sqlite3
from typing import Any, Callable

from app import audit, db

log = logging.getLogger("renewals.engine")

REASON_NOT_FINISHED = "payment confirmed but the policy was never issued (the payment was not finished)"
"""The handoff reason when the owner writes while a confirmed payment has no policy (``hold_for_a_person``)."""

RECEIPT_TEMPLATES = ("payment_received", "payment_received_policy_issued")
POLICY_TEMPLATES = ("policy_issued", "payment_received_policy_issued")


def _conversation() -> Any:
    return importlib.import_module("app.engine.conversation")  # late: the engine imports this module lazily too


# --------------------------------------------------------------------------
# What a crash leaves behind, read only
# --------------------------------------------------------------------------


def _confirmation(conn: sqlite3.Connection, renewal_id: int, payment_id: int) -> dict[str, Any] | None:
    """The ``payment_confirmed`` audit row of this payment (written in the payment's own commit), or None."""
    for row in audit.list(conn, renewal_id, action="payment_confirmed"):
        if row["detail"].get("payment_id") == payment_id:
            return row
    return None


def confirmed_at(conn: sqlite3.Connection, renewal_id: int, payment: dict[str, Any]) -> Any:
    """When the payment was confirmed and committed, or None when no row says so (then: now).

    The price hold (RR-105, ``paid_after_hold``) is judged at this moment, not when the engine gets to it: a
    payment made in time and finished after a restart a day later was still made in time.
    """
    from app import clock

    row = _confirmation(conn, renewal_id, int(payment["id"]))
    return clock.parse(row["at"]) if row is not None else None


def already_answered(conn: sqlite3.Connection, renewal_id: int, payment: dict[str, Any]) -> bool:
    """Has the engine already answered this paid payment without a policy? Read only.

    It has when, for this payment, a ``paid_after_hold`` or ``policy_issue_held`` row exists, or when a move to
    ``paid`` was refused after the payment was confirmed (a payment on a renewal that was not waiting for
    one: ``_on_paid`` writes that row in the transaction that tells the payer and brings in a person). Those
    answers are a person's to finish, and are never repeated.
    """
    payment_id = int(payment["id"])
    for action in ("paid_after_hold", "policy_issue_held"):
        if any(row["detail"].get("payment_id") == payment_id for row in audit.list(conn, renewal_id, action=action)):
            return True
    confirmed = _confirmation(conn, renewal_id, payment_id)
    after = confirmed["id"] if confirmed is not None else 0
    return any(
        row["id"] > after and row["detail"].get("event") == "paid"
        for row in audit.list(conn, renewal_id, action="transition_rejected")
    )


def unfinished_payment(conn: sqlite3.Connection, renewal_id: int) -> dict[str, Any] | None:
    """The paid payment of a renewal with no policy that the engine never answered, or None. Read only.

    A renewal at ``paid`` with no policy is not unfinished: a person holds it (or the issue was refused), and the
    hand-back issues it (``_issue_held_policy``).
    """
    if conn.execute("SELECT 1 FROM policies WHERE renewal_id = ?", (renewal_id,)).fetchone() is not None:
        return None
    renewal = conn.execute("SELECT state FROM renewals WHERE id = ?", (renewal_id,)).fetchone()
    if renewal is None or renewal["state"] == "paid":
        return None
    found = conn.execute(
        "SELECT * FROM payments WHERE renewal_id = ? AND status = 'paid' ORDER BY id DESC LIMIT 1", (renewal_id,)
    ).fetchone()
    if found is None:
        return None
    payment = dict(found)
    return None if already_answered(conn, renewal_id, payment) else payment


def _attempted(conn: sqlite3.Connection, renewal_id: int, templates: tuple[str, ...]) -> bool:
    """Was a message of one of these templates stored, or sent or refused by the send path?"""
    marks = ", ".join("?" for _ in templates)
    stored = conn.execute(
        f"SELECT 1 FROM messages WHERE renewal_id = ? AND template_name IN ({marks}) LIMIT 1", (renewal_id, *templates)
    ).fetchone()
    if stored is not None:
        return True
    for action in ("message_out", "send_refused"):
        if any(row["detail"].get("template_name") in templates for row in audit.list(conn, renewal_id, action=action)):
            return True
    return False


def unannounced_issue(conn: sqlite3.Connection, renewal_id: int) -> tuple[dict[str, Any], dict[str, Any], bool] | None:
    """``(payment, policy, receipt_attempted)`` for an issued policy whose policy message was never attempted.

    "Never attempted": neither stored nor refused. A message the channel refused is owed, and resending it is
    RR-335's step, not this one. The policy must belong to a paid payment of this renewal (R-13). Read only.
    """
    renewal = conn.execute("SELECT state FROM renewals WHERE id = ?", (renewal_id,)).fetchone()
    if renewal is None or renewal["state"] != "issued":
        return None
    found = conn.execute(
        "SELECT p.id AS policy_id, pay.* FROM policies p JOIN payments pay ON pay.id = p.payment_id"
        " WHERE p.renewal_id = ? AND pay.renewal_id = p.renewal_id AND pay.status = 'paid' ORDER BY p.id DESC LIMIT 1",
        (renewal_id,),
    ).fetchone()
    if found is None or _attempted(conn, renewal_id, POLICY_TEMPLATES):
        return None
    from app.policy.issue import get_policy

    payment = dict(found)
    policy = get_policy(conn, int(payment.pop("policy_id")))
    if policy is None:
        return None
    return payment, policy, _attempted(conn, renewal_id, RECEIPT_TEMPLATES)


# --------------------------------------------------------------------------
# The start-up pass
# --------------------------------------------------------------------------


def _candidates(conn: sqlite3.Connection, sql: str) -> list[int]:
    return [int(row[0]) for row in conn.execute(sql).fetchall()]


def _record(conn: sqlite3.Connection, renewal_id: int, detail: dict[str, Any]) -> None:
    try:
        with db.transaction(conn):
            audit.record(conn, renewal_id, "system", "payment_resumed", detail)
    except Exception:
        log.exception("The resume of renewal %s could not be audited.", renewal_id)


def finish_unfinished_payments() -> int:
    """Step 1: every renewal with a paid payment, no policy and no answer from the engine goes through
    ``_on_paid``, as if the engine had been told at the time: issued, or stopped at ``paid`` with the receipt
    and a person (the issue refused; a person holding the conversation: ``policy_issue_held``). Returns how
    many it acted on. Each is audited ``payment_resumed`` with what was done."""
    conversation = _conversation()
    conn = db.connect()
    done = 0
    try:
        ids = _candidates(conn, "SELECT DISTINCT p.renewal_id FROM payments p WHERE p.status = 'paid' AND NOT EXISTS"
                                " (SELECT 1 FROM policies x WHERE x.renewal_id = p.renewal_id) ORDER BY p.renewal_id")
        for renewal_id in ids:
            try:
                payment = unfinished_payment(conn, renewal_id)
                if payment is None:
                    continue
                outcome = conversation._on_paid(conn, renewal_id, payment)
            except Exception:
                log.exception("Renewal %s has a confirmed payment and no policy; it could not be finished.", renewal_id)
                continue
            done += 1
            log.warning("Renewal %s had a confirmed payment and no policy; finished at start-up: %s.", renewal_id, outcome)
            _record(conn, renewal_id, {"payment_id": payment["id"], "provider_ref": payment["provider_ref"],
                                       "outcome": outcome, "step": "finish"})
    finally:
        conn.close()
    return done


def announce_unannounced_issues() -> int:
    """Step 2: every issued policy whose policy message was never attempted gets what ``_announce_issue`` sends
    after the issue: the receipt (unless it was attempted when the payment was confirmed), the policy message,
    the statuses and the renewed-policy push. Returns how many it acted on; each is audited ``payment_resumed``."""
    conversation = _conversation()
    conn = db.connect()
    done = 0
    try:
        ids = _candidates(conn, "SELECT DISTINCT r.id FROM renewals r JOIN policies p ON p.renewal_id = r.id"
                                " WHERE r.state = 'issued' ORDER BY r.id")
        for renewal_id in ids:
            try:
                found = unannounced_issue(conn, renewal_id)
                if found is None:
                    continue
                payment, policy, receipt_attempted = found
                conversation._announce_issue(conn, renewal_id, payment, policy, held=receipt_attempted)
            except Exception:
                log.exception("Renewal %s has an issued policy that was never announced; it could not be sent.", renewal_id)
                continue
            done += 1
            log.warning("Renewal %s had an issued policy that was never announced; sent at start-up.", renewal_id)
            _record(conn, renewal_id, {"payment_id": payment["id"], "provider_ref": payment["provider_ref"],
                                       "policy_number": policy["policy_number"], "outcome": "announced", "step": "announce"})
    finally:
        conn.close()
    return done


START_UP_STEPS: list[tuple[str, Callable[[], int]]] = [
    ("finished", finish_unfinished_payments),
    ("announced", announce_unannounced_issues),
    # RR-335 (plan item A3) adds its step here: resend a receipt or policy message the channel refused.
]
"""The steps of the start-up pass, in order. Finishing comes first, so a renewal it issues is announced by
``_on_paid`` itself and is not found again by the second step."""


def book_exists() -> bool:
    """Does the current tenant have a book to look at? An external database (RR-21) always counts; a SQLite
    file that does not exist yet is not opened, because opening it would create it."""
    import os

    from app.config import get_settings

    if os.environ.get("RENEWALS_DATABASE_URL", "").strip():
        return True
    return get_settings().db_path.is_file()


def run_start_up_pass() -> dict[str, int]:
    """Run every step of ``START_UP_STEPS`` once on the current tenant's book. Returns ``{step: count}``.

    A step that fails is logged and the next one still runs; each step guards each renewal on its own, so one
    bad row stops nothing else. Safe to run again: a finished renewal is never found twice.
    """
    done: dict[str, int] = {}
    for name, step in START_UP_STEPS:
        try:
            done[name] = step()
        except Exception:
            log.exception("The start-up step '%s' failed.", name)
            done[name] = 0
    return done


# --------------------------------------------------------------------------
# The owner writes while a confirmed payment has no policy
# --------------------------------------------------------------------------


def hold_for_a_person(conn: sqlite3.Connection, renewal_id: int) -> bool:
    """Answer the owner truthfully when a confirmed payment has no policy and nothing has answered it yet.

    Takes ``conn`` inside the caller's transaction and never commits. The renewal moves to ``paid`` and the
    payment is held for a person the way a payment confirmed during a handoff is (``policy_issue_held``): the
    receipt (owed whatever else happens, R-13), the status ``paid``, a person brought in, and one line that says
    the payment is confirmed and the policy is not issued yet. The hand-back (``release``) issues the policy.
    Returns False, and does nothing, when there is no such payment.
    """
    from app.engine import cards, state
    from app.engine import send as outbound

    payment = unfinished_payment(conn, renewal_id)
    if payment is None or not state.can(state.get_state(conn, renewal_id), "paid"):
        return False
    conversation = _conversation()
    state.transition(conn, renewal_id, "paid", "payment_provider")
    audit.record(
        conn, renewal_id, "system", "policy_issue_held",
        {"payment_id": payment["id"], "provider_ref": payment["provider_ref"], "amount": payment["amount"],
         "reason": REASON_NOT_FINISHED},
    )
    if not _attempted(conn, renewal_id, RECEIPT_TEMPLATES):
        conversation._send_receipt(conn, renewal_id, payment)
    paid_detail = {"payment_id": payment["id"], "provider_ref": payment["provider_ref"], "amount": payment["amount"]}
    outbound.push_status(conn, renewal_id, "paid", paid_detail)
    renewal = outbound.get_renewal(conn, renewal_id) or {}
    told = cards.paid_not_issued(int(payment["amount"]), cards.language_of(renewal))
    conversation._needs_person_after_payment(conn, renewal_id, REASON_NOT_FINISHED, message=told)
    return True
