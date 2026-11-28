"""The single path for every message to the owner (PRD 11.4, rules R-6 and R-13).

``send`` is the only code in the engine that calls the channel. It:

* refuses when the owner has opted out, with exactly these exceptions (PRD 4.8): the one
  confirmation of each opt-out, the fixed "messages are stopped" line in answer to an owner
  who writes again, and the receipt and policy templates of a payment that is confirmed;
  after START the owner is no longer opted out, and messages go through as before;
* refuses every message while a stop condition holds (RR-25, ``app.engine.stopguard``), except
  the opt-out confirmation and the "messages are stopped" line;
* audits ``message_out`` for a stored message;
* sends the receipt and the policy message as one combined utility message when the policy was issued
  in the same minute as the payment was confirmed (RR-96), and holds an answer so that the card that
  follows it can go in the same message (``lead_with``), where the two fit one WhatsApp message;
* turns a channel refusal (the 24-hour window, a size limit, or any other failure) into a
  result with ``ok=False`` and a ``send_refused`` audit row. It never raises for one, so a
  refused message can never undo the step that came before it.

``push_status`` is the matching path for status updates to the customer's platform.
"""

from __future__ import annotations

import itertools
import logging
import os
import sqlite3
from contextlib import contextmanager
from typing import Any, Iterator

from app import audit
from app import clock
from app.channel import get_channel, templates
from app.channel.limits import validate
from app.db import from_json, transaction
from app.engine import cards, stopguard
from app.interfaces import ChannelLimitError, ChannelRefused
from app.models import OutboundMessage, SendOutcome

log = logging.getLogger("renewals.engine")

OPT_OUT_CONFIRMATION = "opt_out_confirmation"
MESSAGES_STOPPED = "messages_stopped"
COMBINED_TEMPLATE = "payment_received_policy_issued"
PAYMENT_TEMPLATES = ("payment_received", "policy_issued", COMBINED_TEMPLATE)
"""Templates that still go to an opted-out owner, and only for a confirmed payment."""

MERGE_ANSWER_CARD_FLAG = "RENEWALS_MERGE_ANSWER_CARD"


def merge_answer_card_enabled() -> bool:
    """Is the assistant's answer sent in the same message as the prices card that follows it? Off unless the
    environment variable ``RENEWALS_MERGE_ANSWER_CARD`` is 1, true, yes or on. Read at each use, so it can change."""
    return os.environ.get(MERGE_ANSWER_CARD_FLAG, "").strip().lower() in ("1", "true", "yes", "on")


INSTANT_ISSUE_SECONDS = 60
"""A policy issued within this many seconds of the payment confirmation counts as issued at once."""

OPTED_OUT_REASON = "The owner has opted out, so no message is sent."

_ACTOR_FOR = {"model": "assistant", "simulated": "simulated_assistant", "operator": "operator", "system": "system"}
_savepoints = itertools.count(1)


@contextmanager
def savepoint(conn: sqlite3.Connection) -> Iterator[None]:
    """Run a block so that, if it fails, only its own writes are undone and the error goes on up."""
    name = f"engine_{next(_savepoints)}"
    with transaction(conn):
        conn.execute(f"SAVEPOINT {name}")
        try:
            yield
        except BaseException:
            conn.execute(f"ROLLBACK TO {name}")
            conn.execute(f"RELEASE {name}")
            raise
        conn.execute(f"RELEASE {name}")


def get_renewal(conn: sqlite3.Connection, renewal_id: int) -> dict[str, Any] | None:
    """One ``renewals`` row as a dict, or None."""
    row = conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone()
    return dict(row) if row is not None else None


def message_dict(row: Any) -> dict[str, Any]:
    """One ``messages`` row as the phone and the console read it."""
    return {
        "id": row["id"],
        "renewal_id": row["renewal_id"],
        "direction": row["direction"],
        "kind": row["kind"],
        "category": row["category"],
        "body": from_json(row["body"], {}),
        "answered_by": row["answered_by"],
        "template_name": row["template_name"],
        "tool_calls": from_json(row["tool_calls"], []),
        "sources": from_json(row["sources"], []),
        "status": row["status"],
        "at": row["at"],
    }


def get_message(conn: sqlite3.Connection, message_id: int | None) -> dict[str, Any] | None:
    """One stored message by id, or None."""
    if message_id is None:
        return None
    row = conn.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
    return message_dict(row) if row is not None else None


def outbound_after(conn: sqlite3.Connection, renewal_id: int, after_id: int) -> list[dict[str, Any]]:
    """The messages sent to the owner with an id above ``after_id``, oldest first."""
    rows = conn.execute(
        "SELECT * FROM messages WHERE renewal_id = ? AND direction = 'out' AND id > ? ORDER BY id",
        (renewal_id, after_id),
    ).fetchall()
    return [message_dict(row) for row in rows]


# --------------------------------------------------------------------------
# The opt-out exceptions
# --------------------------------------------------------------------------


def _is_fixed_line(renewal: dict[str, Any], message: OutboundMessage, builder: Any) -> bool:
    """Is this message exactly the fixed card, in one of the languages that have a string table?"""
    return any(builder(renewal, lang).text == message.text for lang in cards.languages())


def _allowed_after_opt_out(
    conn: sqlite3.Connection, renewal: dict[str, Any], message: OutboundMessage, purpose: str | None
) -> bool:
    """The exceptions of PRD 4.8, each checked against the database, not taken on the caller's word."""
    renewal_id = renewal["id"]
    if message.meta.template_name in PAYMENT_TEMPLATES and message.category == "template":
        paid = conn.execute(
            "SELECT 1 FROM payments WHERE renewal_id = ? AND status = 'paid'", (renewal_id,)
        ).fetchone()
        return paid is not None
    if purpose == OPT_OUT_CONFIRMATION:
        if not _is_fixed_line(renewal, message, cards.opt_out_confirmation):
            return False
        # Exactly one confirmation for each opt-out. An owner who came back with START and opts out again is
        # owed a confirmation again, so only the ones since the last START count.
        restored = audit.list(conn, renewal_id, action="opted_in", limit=1, newest_first=True)
        since = restored[0]["id"] if restored else 0
        earlier = [
            row for row in audit.list(conn, renewal_id, action="message_out")
            if row["detail"].get("purpose") == OPT_OUT_CONFIRMATION and row["id"] > since
        ]
        return not earlier
    if purpose == MESSAGES_STOPPED:
        if not _is_fixed_line(renewal, message, cards.messages_stopped):
            return False
        last = conn.execute(
            "SELECT direction FROM messages WHERE renewal_id = ? ORDER BY id DESC LIMIT 1", (renewal_id,)
        ).fetchone()
        return last is not None and last["direction"] == "in"  # only in answer to the owner writing again
    return False


# --------------------------------------------------------------------------
# send
# --------------------------------------------------------------------------


def _describe(message: OutboundMessage, purpose: str | None, extra: dict[str, Any] | None) -> dict[str, Any]:
    detail: dict[str, Any] = {"kind": message.kind, "category": message.category}
    if message.meta.template_name:
        detail["template_name"] = message.meta.template_name
    if purpose:
        detail["purpose"] = purpose
    detail.update(extra or {})
    return detail


def _refuse(
    conn: sqlite3.Connection, renewal_id: int, actor: str, message: OutboundMessage, reason: str,
    purpose: str | None, extra: dict[str, Any] | None,
) -> SendOutcome:
    audit.record(conn, renewal_id, actor, "send_refused", {"reason": reason, **_describe(message, purpose, extra)})
    return SendOutcome(ok=False, reason=reason)


# --------------------------------------------------------------------------
# Fewer messages for the same words (RR-96)
# --------------------------------------------------------------------------


def _seconds_apart(first: str | None, second: str | None) -> float | None:
    a, b = clock.parse(first), clock.parse(second)
    return abs((b - a).total_seconds()) if a is not None and b is not None else None


def _combined_receipt(
    conn: sqlite3.Connection, renewal: dict[str, Any], message: OutboundMessage, detail: dict[str, Any] | None
) -> tuple[OutboundMessage, dict[str, Any]] | None:
    """The receipt and the policy message as one, when the policy of this payment was issued at once.

    ``message`` is the receipt of a confirmed payment (the engine passes its ``provider_ref``). When the
    policy exists and was issued within ``INSTANT_ISSUE_SECONDS`` of the payment, the combined template
    replaces it, and the policy message that follows is skipped (``_already_sent_combined``). A delayed
    issue, a payment held for a person and a payment with no policy keep the two messages. Returns None
    to send the receipt as it is; never raises.
    """
    reference = (detail or {}).get("provider_ref")
    if message.meta.template_name != "payment_received" or message.category != "template" or not reference:
        return None
    try:
        payment = conn.execute(
            "SELECT * FROM payments WHERE renewal_id = ? AND provider_ref = ? AND status = 'paid'",
            (renewal["id"], reference),
        ).fetchone()
        found = conn.execute("SELECT id FROM policies WHERE payment_id = ?", (payment["id"],)).fetchone() if payment else None
        if payment is None or found is None:
            return None
        from app.api.policy import pdf_link  # the signed document link, as the policy message makes it
        from app.policy.issue import get_policy

        policy = get_policy(conn, found["id"])
        apart = _seconds_apart(payment["paid_at"], policy["issued_at"] if policy else None)
        if policy is None or apart is None or apart > INSTANT_ISSUE_SECONDS:
            return None
        combined = templates.render(
            COMBINED_TEMPLATE, renewal, amount=payment["amount"], provider_ref=reference,
            insurer=policy["insurer_code"], policy_number=policy["policy_number"],
            period_start=policy["start_date"], period_end=policy["end_date"],
            document_url=str(pdf_link(policy["id"])), document_name=f"{policy['policy_number']}.pdf",
        )
        if not combined.text.startswith(message.text):  # the receipt must be there word for word
            return None
        validate(combined)
    except Exception:
        log.exception("The receipt and the policy message could not be combined for renewal %s.", renewal["id"])
        return None
    merged = {**(detail or {}), "policy_number": policy["policy_number"], "merged": ["payment_received", "policy_issued"]}
    return combined, merged


def _already_sent_combined(
    conn: sqlite3.Connection, renewal_id: int, message: OutboundMessage, detail: dict[str, Any] | None
) -> SendOutcome | None:
    """The policy message of the announcement is skipped when the combined message with this policy has just gone.

    "Just" is structural: the combined message must still be the last message of the chat. A policy message sent
    later (the owner asked for the document again, so the owner's message comes after it, and the caller says
    ``reason: policy_copy``) is a new request and is always sent.
    """
    number = (detail or {}).get("policy_number")
    if message.meta.template_name != "policy_issued" or not number or (detail or {}).get("reason") == "policy_copy":
        return None
    last = conn.execute("SELECT id FROM messages WHERE renewal_id = ? ORDER BY id DESC LIMIT 1", (renewal_id,)).fetchone()
    if last is None:
        return None
    for row in audit.list(conn, renewal_id, action="message_out"):
        found = row["detail"]
        if (
            found.get("template_name") == COMBINED_TEMPLATE and found.get("policy_number") == number
            and found.get("message_id") == last["id"]
        ):
            return SendOutcome(ok=True, message_id=found.get("message_id"))
    return None


_waiting: dict[int, tuple[int, OutboundMessage]] = {}
"""An answer held for the card that may follow it: ``id(conn)`` to ``(renewal_id, answer)``."""


@contextmanager
def lead_with(conn: sqlite3.Connection, renewal_id: int, lead: OutboundMessage) -> Iterator[None]:
    """Hold the answer ``lead`` for the block, so that the card sent in it can carry the answer too (RR-96).

    The first message sent in the block takes the answer in front of its own text when that message is an
    interactive card of the system (a list, buttons or a link button) and the two fit one WhatsApp message
    (``cards.merge_lead``). When they do not fit, or the message is anything else (a plain line, a card that
    goes in two messages), the answer goes first and alone, as it always did. When nothing is sent in the block the
    answer is sent when the block ends. If the block raises, the answer is not sent: the caller's
    transaction undoes the step.
    """
    key = id(conn)
    _waiting[key] = (renewal_id, lead)
    try:
        yield
    except BaseException:
        _waiting.pop(key, None)
        raise
    waiting = _waiting.pop(key, None)
    if waiting is not None:
        send(conn, renewal_id, lead)


def _take_lead(conn: sqlite3.Connection, renewal_id: int, message: OutboundMessage) -> OutboundMessage:
    """Fold a held answer into ``message`` when they fit, else send the answer now; returns what is still to be sent."""
    waiting = _waiting.get(id(conn))
    if waiting is None or waiting[0] != renewal_id:
        return message
    _waiting.pop(id(conn), None)
    lead = waiting[1]
    if message.meta.answered_by == "system" and message.kind in ("list", "buttons", "link_button"):
        merged = cards.merge_lead(lead, [message])
        if merged is not None:
            return merged[0]
    send(conn, renewal_id, lead)
    return message


def send(
    conn: sqlite3.Connection,
    renewal_id: int,
    message: OutboundMessage,
    *,
    purpose: str | None = None,
    detail: dict[str, Any] | None = None,
) -> SendOutcome:
    """Send one message to the owner through the channel. Takes ``conn`` and never commits.

    Returns ``SendOutcome(ok, message_id, reason)``. A refusal (opt-out, the 24-hour window, a
    size limit, a channel failure) is audited as ``send_refused`` and returned with ``ok=False``;
    it is never raised. ``purpose`` names one of the two fixed opt-out lines
    (``OPT_OUT_CONFIRMATION``, ``MESSAGES_STOPPED``); ``detail`` adds keys to the audit row.
    """
    renewal = get_renewal(conn, renewal_id)
    if renewal is None:
        return SendOutcome(ok=False, reason="There is no such renewal.")
    message = _take_lead(conn, renewal_id, message)
    skipped = _already_sent_combined(conn, renewal_id, message, detail)
    if skipped is not None:
        return skipped
    combined = _combined_receipt(conn, renewal, message, detail)
    if combined is not None:
        outcome = _deliver(conn, renewal, combined[0], purpose, combined[1])
        if outcome.ok:
            return outcome
        # The combined message carries the document and a button, so it can be refused when the receipt alone
        # would not be. The receipt is owed whatever else happens (R-13, FR-61): send it alone, then the policy.
    return _deliver(conn, renewal, message, purpose, detail)


def _deliver(
    conn: sqlite3.Connection, renewal: dict[str, Any], message: OutboundMessage, purpose: str | None,
    detail: dict[str, Any] | None,
) -> SendOutcome:
    """The opt-out check, the channel, the audit row: one message, one result."""
    renewal_id = renewal["id"]
    actor = _ACTOR_FOR.get(message.meta.answered_by, "system")
    if renewal["opted_out_at"] and not _allowed_after_opt_out(conn, renewal, message, purpose):
        return _refuse(conn, renewal_id, actor, message, OPTED_OUT_REASON, purpose, detail)
    # RR-25: while a stop condition holds, nothing goes out but the two opt-out replies of PRD 4.8 (checked above).
    held = stopguard.refusal(conn, renewal, message, purpose)
    if held is not None:
        return _refuse(conn, renewal_id, actor, message, held["reason"], purpose, {**(detail or {}), "stop_conditions": held["stop_conditions"]})

    try:
        with savepoint(conn):
            message_id = get_channel().send(conn, renewal_id, message)
    except ChannelRefused as error:
        return _refuse(conn, renewal_id, actor, message, getattr(error, "reason", None) or str(error), purpose, detail)
    except ChannelLimitError as error:
        return _refuse(conn, renewal_id, actor, message, str(error), purpose, detail)
    except Exception as error:  # a channel that breaks must not break the step that called it (R-13)
        log.exception("The channel failed for renewal %s.", renewal_id)
        reason = f"The channel failed ({type(error).__name__})."
        return _refuse(conn, renewal_id, actor, message, reason, purpose, detail)

    audit.record(
        conn, renewal_id, actor, "message_out", {"message_id": message_id, **_describe(message, purpose, detail)}
    )
    stopguard.after_send(conn, renewal_id)  # RR-25: the checks read the message just sent, too
    return SendOutcome(ok=True, message_id=int(message_id))


def send_all(conn: sqlite3.Connection, renewal_id: int, messages: Any, **keywords: Any) -> list[SendOutcome]:
    """Send one message or a list of them, in order. Stops at the first refusal."""
    if isinstance(messages, OutboundMessage):
        messages = [messages]
    outcomes: list[SendOutcome] = []
    for message in messages:
        outcomes.append(send(conn, renewal_id, message, **keywords))
        if not outcomes[-1].ok:
            break
    return outcomes


# --------------------------------------------------------------------------
# Status updates to the platform
# --------------------------------------------------------------------------


def push_status(
    conn: sqlite3.Connection, renewal_id: int, event: str, detail: dict[str, Any] | None = None
) -> bool:
    """Push one status to the customer's platform through the adapter (FR-50). Never commits.

    A push that fails is audited as ``v2_push_failed`` and returns False; it never raises, so it
    cannot undo the step it reports.
    """
    from app.v2 import get_adapter
    from app.v2.builders import build_status

    renewal = get_renewal(conn, renewal_id)
    if renewal is None:
        return False
    try:
        with savepoint(conn):
            ack = get_adapter().push_status(conn, build_status(renewal, event, detail, conn=conn))
    except Exception as error:
        log.exception("The status '%s' could not be pushed for renewal %s.", event, renewal_id)
        audit.record(conn, renewal_id, "system", "v2_push_failed", {"kind": "status", "event": event, "reason": type(error).__name__})
        return False
    if not ack.accepted:
        audit.record(
            conn, renewal_id, "system", "v2_push_failed",
            {"kind": "status", "event": event, "reason": ack.code or "not accepted"},
        )
        return False
    return True


def push_renewed_policy(conn: sqlite3.Connection, renewal_id: int) -> bool:
    """Push the renewed policy, with the dealer code and the journey times, to the platform. Never raises."""
    from app.v2 import get_adapter
    from app.v2.builders import build_renewed_policy

    try:
        with savepoint(conn):
            ack = get_adapter().push_renewed_policy(conn, build_renewed_policy(conn, renewal_id))
    except Exception as error:
        log.exception("The renewed policy could not be pushed for renewal %s.", renewal_id)
        audit.record(conn, renewal_id, "system", "v2_push_failed", {"kind": "renewed_policy", "reason": type(error).__name__})
        return False
    if not ack.accepted:
        audit.record(
            conn, renewal_id, "system", "v2_push_failed", {"kind": "renewed_policy", "reason": ack.code or "not accepted"}
        )
        return False
    return True
