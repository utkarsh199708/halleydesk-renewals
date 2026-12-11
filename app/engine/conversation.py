"""The conversation engine: what happens when the owner writes, taps or pays (PRD 4, 10 and 11.4).

Entry points open their own connection and own their transactions:

* ``handle_inbound``        one message or tap from the owner (async);
* ``handle_payment_event``  one verified event from the payment provider (async);
* ``takeover``, ``release``, ``operator_reply``  the console's actions on a conversation.

Building blocks take ``conn`` and never commit: ``raise_handoff``, ``close_renewal``, ``opt_out``,
``opt_in``, ``offer_opt_out_confirm``, ``answer_opt_out_confirm``.

The order of the checks in ``handle_inbound`` is the product's safety net (rules R-1, R-2,
R-6 and R-8): opt-out words and a request for a person are matched in code before anything
else; a tap is answered by a fixed card with no model call; typed text can bring up
information, the standard price card or a person, and there is no code path from typed text
to choosing, confirming or paying. No transaction is open while the assistant is awaited.

Opt-out, in the order it is read (PRD 4.8). An owner who has opted out gets one fixed line, and
the messages back when they type START. A clear instruction to stop, and the Stop reminders row,
opt out at once. A message that may ask us to stop and is not clear opts nobody out: it gets one
fixed card with two rows, "Yes, stop all messages" and "No, keep them", and only a tap on a row of
a card that is open acts. A typed "yes" does not. A wish for a break that ends gets one fixed
reply. None of this reaches the assistant, and the assistant can do none of it. Two cases are asked about with
the card rather than acted on (RR-119, RR-128): a stop next to a wish to renew ("dont send me reminders, I will
renew now", only while the renewal can still be renewed), which also gets the standard price card, and on a
closed renewal a break that opens with STOP. A tap counts only when its id was on the last card sent, except
Remind me later and Talk to a person (``ANY_CARD_TAPS``, RR-102), and a Choose row, View policy details,
Compare, See all and Help me choose, which need any card of this conversation; any other is refused as ``unknown_tap``.

Two more things are decided in code and never reach the assistant. While a person holds the
conversation, typed text is stored and a tap gets one fixed line (the buttons are paused, a
person will reply), so a button never looks dead; an open payment link is paused too (the pay
page holds it until the hand-back), so neither a tap nor the link carries the owner past the
person to a payment. A signed payment event that still arrives then is recorded and the receipt
is sent, but the policy waits for the hand-back (``release``), so it is never issued on a record
the person is still looking at. On a closed renewal typed text gets one fixed line with no policy details,
and so does an opt-out: after "Not my car" the number may belong to someone else.
"""

from __future__ import annotations

import asyncio
import logging
import sqlite3
import weakref
from datetime import timedelta
from typing import Any

from app import audit, clock, db, hd_events
from app.channel import templates
from app.engine import cards, consent, grievance, registry, state
from app.engine import send as outbound
from app.models import AssistantReply, InboundMessage, MessageMeta, OutboundMessage, PaymentEvent, TurnContext
from app.policy.posp import REFUSAL as NO_PERSON_REFUSAL, posp_line
from app.quotes import catalog

log = logging.getLogger("renewals.engine")

WINDOW_HOURS = 24
STOP_TAP_ID = "stop_reminders"
"""The 'Stop reminders' row. It opts out through the same code as the typed word STOP."""
CONFIRM_YES_TAP_ID = cards.OPT_OUT_YES_TAP_ID
CONFIRM_NO_TAP_ID = cards.OPT_OUT_NO_TAP_ID
"""The two rows of the confirm card. They act only while a card this conversation was sent is unanswered."""
CONFIRM_TAP_IDS = (CONFIRM_YES_TAP_ID, CONFIRM_NO_TAP_ID)
OPT_IN_SOURCE = "owner replied START on WhatsApp"
"""The consent source recorded when an owner who had opted out types START."""
CAN_SNOOZE_STATES = ("reminded", "engaged", "quotes_shown", "insurer_chosen")
"""The steps at which Remind me later still answers, so the break reply may name it. It names it only
when that list also has a snooze row to give (``handlers_more.snooze_on_offer``)."""

REASON_ASKED = "asked for a person"
REASON_TAKEOVER = "an operator took over"
REASON_ASKED_OPTED_OUT = "owner is opted out and asked for a person"
REASON_PAID_NOT_ISSUED = "payment confirmed but the policy could not be issued"
REASON_NO_PERSON = (
    "payment confirmed but the policy could not be issued: no qualified person (POSP or BQP) is named; "
    "correct it in v2.0 and on this renewal's record, then issue the policy"
)
"""Fits the 200-character handoff cap whole. The full refusal text is raised by the issue call."""
REASON_PAID_NOT_EXPECTED = "payment confirmed on a renewal that was not waiting for one"
REASON_PAID_AFTER_HOLD = "paid after the hold ended"


def _refusal_reason(refused: BaseException) -> str:
    """The handoff reason for a refused issue.

    The qualified-person refusal (RR-68) names the exact record fix an operator must make, so it is
    surfaced to the person as a short reason that fits the handoff cap; any other refusal keeps the generic reason.
    """
    return REASON_NO_PERSON if str(refused) == NO_PERSON_REFUSAL else REASON_PAID_NOT_ISSUED

_STATE_WORDS = {
    "due": "reminder not sent yet",
    "reminded": "reminded, no reply yet",
    "engaged": "replied, prices not shown yet",
    "quotes_shown": "prices shown",
    "insurer_chosen": "insurer chosen, not confirmed yet",
    "payment_pending": "payment link sent, not paid yet",
    "paid": "paid",
    "issued": "policy issued",
    "closed": "closed",
}

# One lock per renewal keeps the turns of a conversation in order. Locks belong to an event
# loop, and the seeder and the tests each run their own, so they are kept per loop.
_locks: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, dict[int, asyncio.Lock]]" = weakref.WeakKeyDictionary()


def _lock_for(renewal_id: int) -> asyncio.Lock:
    per_loop = _locks.setdefault(asyncio.get_running_loop(), {})
    return per_loop.setdefault(int(renewal_id), asyncio.Lock())


def _require(conn: sqlite3.Connection, renewal_id: int) -> dict[str, Any]:
    renewal = outbound.get_renewal(conn, renewal_id)
    if renewal is None:
        raise LookupError(f"There is no renewal {renewal_id}.")
    return renewal


def _assistant_actor(answered_by: str) -> str:
    return "assistant" if answered_by == "model" else "simulated_assistant"


# --------------------------------------------------------------------------
# Building blocks
# --------------------------------------------------------------------------


def _last_owner_text(conn: sqlite3.Connection, renewal_id: int) -> str:
    row = conn.execute(
        "SELECT kind, body FROM messages WHERE renewal_id = ? AND direction = 'in' ORDER BY id DESC LIMIT 1",
        (renewal_id,),
    ).fetchone()
    if row is None:
        return "(none)"
    body = db.from_json(row["body"], {})
    text = " ".join(str(body.get("text") or "").split())
    if row["kind"] != "text":
        text = f"(tapped) {text or body.get('id') or ''}".strip()
    return text[:200] or "(none)"


def handoff_summary(conn: sqlite3.Connection, renewal: dict[str, Any], reason: str) -> str:
    """Three lines for the person who picks the conversation up, built in code."""
    return "\n".join(
        [
            f"Where the owner is: {_STATE_WORDS.get(renewal['state'], renewal['state'])}.",
            f"Last message from the owner: {_last_owner_text(conn, renewal['id'])}",
            f"Why a person is needed: {reason.rstrip(' .')}.",
        ]
    )


def raise_handoff(
    conn: sqlite3.Connection,
    renewal_id: int,
    reason: str,
    *,
    actor: str = "system",
    message: OutboundMessage | None = None,
    notify_owner: bool = True,
) -> bool:
    """Hand the conversation to a person. Takes ``conn`` and never commits.

    Sets ``handled_by`` to ``operator`` (which silences the assistant, rule R-8), stores the
    reason and a three-line summary, audits ``handoff_raised``, pushes the status
    ``needs_person`` and sends the handoff message (``message`` replaces the standard one).
    A payment link that is open is paused (audited as ``payment_link_paused``): the pay page takes
    no payment while a person holds the conversation, and the standard message says so.
    Returns False, and does nothing, when a person already holds the conversation.
    ``notify_owner=False`` raises it on the console only and sends the owner nothing (an opted-out owner, RR-106).
    """
    renewal = _require(conn, renewal_id)
    if renewal["handled_by"] == "operator":
        return False
    reason = " ".join(str(reason or "").split())[:200] or "a person is needed"
    conn.execute(
        "UPDATE renewals SET handled_by = 'operator', handoff_reason = ?, handoff_at = ?, handoff_summary = ? WHERE id = ?",
        (reason, clock.iso(), handoff_summary(conn, renewal, reason), renewal_id),
    )
    audit.record(conn, renewal_id, actor, "handoff_raised", {"reason": reason})
    hd_events.on_handed_to_person(conn, renewal_id)  # X-10
    paused = _pause_pay_link(conn, renewal, actor, reason)
    outbound.push_status(conn, renewal_id, "needs_person", {"reason": reason})
    if not notify_owner:
        return True
    standard = cards.handoff_message(renewal, cards.language_of(renewal), pay_link_paused=paused)
    outbound.send(conn, renewal_id, message or standard)
    return True


def _open_payment(conn: sqlite3.Connection, renewal: dict[str, Any]) -> dict[str, Any] | None:
    """The unpaid payment of a renewal that is waiting for one, or None. Read only."""
    if renewal["state"] != "payment_pending":
        return None
    row = conn.execute(
        "SELECT id, amount, insurer_code, link_expires_at FROM payments WHERE renewal_id = ? AND status != 'paid'"
        " ORDER BY id DESC LIMIT 1",
        (renewal["id"],),
    ).fetchone()
    return dict(row) if row is not None else None


def _pause_pay_link(conn: sqlite3.Connection, renewal: dict[str, Any], actor: str, reason: str) -> bool:
    """Audit the pause of an open payment link when a person takes the conversation. True when there is one.

    The pause itself is the pay page's rule (``app.api.pay``): no payment while ``handled_by`` is
    ``operator``. A handoff may be about the record itself, so the link must not carry the owner
    past the person to a payment. The link works again after the hand-back, until its hold ends.
    """
    payment = _open_payment(conn, renewal)
    if payment is None:
        return False
    audit.record(
        conn, renewal["id"], actor, "payment_link_paused",
        {"payment_id": payment["id"], "amount": payment["amount"], "reason": reason},
    )
    return True


def close_renewal(conn: sqlite3.Connection, renewal_id: int, reason: str, actor: str = "owner") -> bool:
    """Close a renewal with a reason (not_my_car, sold, renewed_elsewhere). Takes ``conn`` and never commits.

    Audits ``closed``, pushes the status ``closed`` and, for the owner's own taps, sends the
    one-line reply. A payment link that was still open is cancelled (audited as
    ``payment_link_cancelled``): the pay page takes a payment only while its renewal is waiting
    for one. Returns False when the renewal cannot be closed (already paid, issued or closed).
    """
    renewal = _require(conn, renewal_id)
    if state.try_transition(conn, renewal_id, "close", actor, {"reason": reason}) is None:
        return False
    open_payments = conn.execute(
        "SELECT id, amount FROM payments WHERE renewal_id = ? AND status != 'paid' ORDER BY id", (renewal_id,)
    ).fetchall()
    for payment in open_payments:
        audit.record(
            conn, renewal_id, actor, "payment_link_cancelled",
            {"payment_id": payment["id"], "amount": payment["amount"], "reason": reason},
        )
    outbound.push_status(conn, renewal_id, "closed", {"reason": reason})
    hd_events.on_renewal_closed(conn, renewal_id, reason)  # X-10
    reply = cards.closure_message(reason, cards.language_of(renewal)) if actor == "owner" else None
    if reply is not None:
        outbound.send(conn, renewal_id, reply)
    return True


def opt_out(conn: sqlite3.Connection, renewal_id: int, text: str = "") -> bool:
    """Record the owner's opt-out and send the one confirmation. Takes ``conn`` and never commits.

    After this every send is refused by ``app.engine.send`` (rule R-6). The opt-out is audited
    and pushed to the platform. Returns False when the owner had opted out already.
    """
    renewal = _require(conn, renewal_id)
    if renewal["opted_out_at"]:
        return False
    conn.execute(
        "UPDATE renewals SET opted_out_at = ?, opt_out_text = ? WHERE id = ?",
        (clock.iso(), " ".join(str(text or "").split())[:200], renewal_id),
    )
    audit.record(conn, renewal_id, "owner", "opted_out", {})
    hd_events.on_opted_out(conn, renewal_id)  # X-10
    outbound.send(
        conn, renewal_id, cards.opt_out_confirmation(renewal, cards.language_of(renewal)),
        purpose=outbound.OPT_OUT_CONFIRMATION,
    )
    outbound.push_status(conn, renewal_id, "opted_out", {})
    return True


def opt_in(conn: sqlite3.Connection, renewal_id: int) -> bool:
    """Restore the messages for an owner who had opted out and typed START. Takes ``conn`` and never commits.

    Clears the opt-out, so the send gate and the reminder gate let messages through again, and
    writes the consent record anew: opted in, now, with the source ``OPT_IN_SOURCE`` (the owner's
    own START in this chat). The record it replaces is kept in the ``opted_in`` audit row. The
    restoration is pushed to the platform and one fixed confirmation is sent. Returns False, and
    does nothing, when the owner had not opted out.
    """
    renewal = _require(conn, renewal_id)
    if not renewal["opted_out_at"]:
        return False
    conn.execute(
        "UPDATE renewals SET opted_out_at = NULL, opt_out_text = NULL, consent_opted_in = 1, consent_at = ?,"
        " consent_source = ? WHERE id = ?",
        (clock.iso(), OPT_IN_SOURCE, renewal_id),
    )
    audit.record(
        conn, renewal_id, "owner", "opted_in",
        {
            "source": OPT_IN_SOURCE, "opted_out_at": renewal["opted_out_at"],
            "earlier_consent_at": renewal["consent_at"], "earlier_consent_source": renewal["consent_source"],
        },
    )
    outbound.send(conn, renewal_id, cards.opt_in_confirmation(renewal, cards.language_of(renewal)))
    outbound.push_status(conn, renewal_id, "opted_in", {})
    return True


_CONFIRM_STEPS = ("opt_out_confirm_offered", "opt_out_confirm_declined", "opted_out", "opted_in")


CONFIRM_CARD_TTL = timedelta(hours=24)
"""How long a confirm card stays open. A tap on an older card does nothing but ask for STOP."""


def _last_confirm_step(conn: sqlite3.Connection, renewal_id: int) -> Any:
    marks = ", ".join("?" for _ in _CONFIRM_STEPS)
    return conn.execute(
        f"SELECT action, at FROM audit_log WHERE renewal_id = ? AND action IN ({marks}) ORDER BY id DESC LIMIT 1",
        (renewal_id, *_CONFIRM_STEPS),
    ).fetchone()


def _is_stale(last: Any) -> bool:
    offered = clock.parse(last["at"])
    return offered is None or clock.now() - offered > CONFIRM_CARD_TTL


def opt_out_confirm_open(conn: sqlite3.Connection, renewal_id: int) -> bool:
    """Was this conversation sent the confirm card, and is it still unanswered? Read from the audit trail:
    the card is open from ``opt_out_confirm_offered`` until a No, an opt-out or a START, and for at most
    ``CONFIRM_CARD_TTL``."""
    last = _last_confirm_step(conn, renewal_id)
    return last is not None and last["action"] == "opt_out_confirm_offered" and not _is_stale(last)


def opt_out_confirm_expired(conn: sqlite3.Connection, renewal_id: int) -> bool:
    """Is the last confirm card unanswered but older than ``CONFIRM_CARD_TTL``?"""
    last = _last_confirm_step(conn, renewal_id)
    return last is not None and last["action"] == "opt_out_confirm_offered" and _is_stale(last)


def offer_opt_out_confirm(conn: sqlite3.Connection, renewal_id: int, *, again: bool = False) -> bool:
    """Send the confirm card for a message that may ask us to stop and is not clear. Never commits.

    Nothing is stopped. The card is audited as ``opt_out_confirm_offered``, which is what makes a
    later tap on one of its rows count. ``again`` is the wording for a typed "yes" or "no" under
    the card. Returns False when the card could not be sent; that is audited as
    ``opt_out_confirm_failed``, and the caller must then treat the message as a clear opt-out (fail safe).
    """
    renewal = _require(conn, renewal_id)
    sent = outbound.send(conn, renewal_id, cards.opt_out_confirm_card(cards.language_of(renewal), again=again))
    if not sent.ok:
        audit.record(
            conn, renewal_id, "system", "opt_out_confirm_failed",
            {"again": again, "reason": str(sent.reason or "")[:200]},
        )
        return False
    audit.record(conn, renewal_id, "system", "opt_out_confirm_offered", {"message_id": sent.message_id, "again": again})
    return True


def answer_opt_out_confirm(conn: sqlite3.Connection, renewal_id: int, tap_id: str, title: str = "") -> bool:
    """Act on a tap on the confirm card. Takes ``conn`` and never commits.

    "Yes, stop all messages" opts out through ``opt_out``, the same code as the typed word STOP.
    "No, keep them" is audited as ``opt_out_confirm_declined`` and answered in one line. Returns
    False, and does nothing, when no card is open for this conversation (a tap that was never
    offered, or one on a card that is already answered) or the id is not one of the two rows.
    """
    if tap_id not in CONFIRM_TAP_IDS:
        return False
    if opt_out_confirm_expired(conn, renewal_id):
        # An old card: nothing is stopped and it stays unanswered; the owner is asked to send STOP.
        renewal = _require(conn, renewal_id)
        audit.record(conn, renewal_id, "owner", "opt_out_confirm_expired_tap", {"tap_id": tap_id})
        outbound.send(conn, renewal_id, cards.opt_out_confirm_expired(cards.language_of(renewal)))
        return True
    if not opt_out_confirm_open(conn, renewal_id):
        return False
    if tap_id == CONFIRM_YES_TAP_ID:
        opt_out(conn, renewal_id, title or cards.text_for("row.optout_yes"))
        return True
    renewal = _require(conn, renewal_id)
    audit.record(conn, renewal_id, "owner", "opt_out_confirm_declined", {})
    outbound.send(conn, renewal_id, cards.opt_out_declined(cards.language_of(renewal)))
    return True


def _confirm_card_is_last(conn: sqlite3.Connection, renewal_id: int) -> bool:
    """Is the confirm card the last thing this owner was sent? Then a typed "yes" is about the card."""
    last = conn.execute(
        "SELECT kind, body FROM messages WHERE renewal_id = ? AND direction = 'out' ORDER BY id DESC LIMIT 1",
        (renewal_id,),
    ).fetchone()
    if last is None or last["kind"] != "list":
        return False
    return [item.get("id") for item in db.from_json(last["body"], {}).get("rows", [])] == list(CONFIRM_TAP_IDS)


# --------------------------------------------------------------------------
# An inbound message
# --------------------------------------------------------------------------


ANY_CARD_TAPS = ("remind_later", "talk_to_person")
"""The taps that act from any card this conversation was sent (RR-102). Every other tap counts only when its
id was on the last card sent: Remind me later, because PRD 4.8 outcome 4 tells the owner to tap it on the
reminder message, and Talk to a person, because the owner can reach a person at any time (PRD 4.1 rule 5, 4.5).
Stop reminders and the two rows of the confirm card are read before this, by their own rules (PRD 4.8), and a
Choose row keeps the rule PRD 4.5 gives it (it counts when its row was on a card of this conversation, checked
by the handler), so the owner can choose from the prices card after Compare or Help me choose."""
CARD_SENT_TAPS = ("remind_later",)
"""RR-140: of ``ANY_CARD_TAPS``, the ones that also need a card of this conversation to have offered them
(``offered_in_conversation``). A renewal that was never sent a card is not acted on, so the Remind me later list
(with its Sold row) cannot be reached from nothing. Talk to a person stays reachable with no card (PRD 4.1 rule 5):
a handover changes nothing the owner did not ask for, and the refusal line itself offers it."""
CHOOSE_PREFIX = "choose:"
EARLIER_CARD_TAPS = ("see_options", "compare", "see_all", "help_me_choose")
"""Taps that only show prices or a comparison. Like a Choose row, each counts when it was on any card this
conversation was sent: PRD 4.9 sends the owner back to View policy details for today's prices, and a price hold
that has ended is re-priced from View policy details, Compare or See all on an old card (``app.engine.reprice``).
A tap that closes, snoozes, re-prices a cover, confirms or hands over still needs the last card."""
RENEW_STATES = ("reminded", "engaged", "quotes_shown", "insurer_chosen")
"""Where a wish to renew can still be acted on, so a stop next to it is asked about (RR-119)."""


def _tap_ids(kind: str, body: dict[str, Any]) -> set[tuple[str, str]]:
    """The (tap kind, id) pairs one outbound message offers: its buttons as ``button``, its rows as ``list``."""
    offered = {("button", str(item.get("id"))) for item in body.get("buttons", []) if item.get("id")}
    offered |= {("list", str(item.get("id"))) for item in body.get("rows", []) if item.get("id")}
    return offered


OVERLAY_TAP_IDS = frozenset({
    CONFIRM_YES_TAP_ID, CONFIRM_NO_TAP_ID,                       # the opt-out confirm card
    "see_options", "talk_to_person",                             # the refusal line (``cards.unknown_option``)
    "renewed_elsewhere", "sold", "stop_reminders",               # the Remind me later list, with its snooze rows
})
OVERLAY_PREFIXES = ("snooze:",)


def _is_overlay(ids: set[tuple[str, str]]) -> bool:
    """Is this card one that sits over the card the owner is on (the confirm card, a refusal, the Remind me
    later list), rather than a step of the journey? Its rows count, and so does the card under it (RR-102 gate)."""
    return bool(ids) and all(tap_id in OVERLAY_TAP_IDS or tap_id.startswith(OVERLAY_PREFIXES) for _, tap_id in ids)


def last_card_taps(conn: sqlite3.Connection, renewal_id: int, before_id: int | None = None) -> set[tuple[str, str]]:
    """What the last card offered: every (tap kind, id) pair of the most recent journey card, with the
    messages sent together with it (since the owner's message before them), and of every overlay card sent
    after it. Read only.

    A card is often more than one message (a prices list and its buttons), and a typed question answered
    in plain text between the card and the tap does not replace the card. Neither does an overlay: the confirm
    card and its answer, the refusal of a stray tap, the Remind me later list (``_is_overlay``). ``before_id``
    leaves out the tap being handled (it is stored first).
    """
    limit = int(before_id) if before_id is not None else 2**62
    rows = conn.execute(
        "SELECT id, direction, kind, body FROM messages WHERE renewal_id = ? AND id < ? ORDER BY id DESC LIMIT 400",
        (renewal_id, limit),
    ).fetchall()
    offered: set[tuple[str, str]] = set()
    found_journey = False
    for row in rows:
        if row["direction"] == "in":
            if found_journey:
                break
            continue
        ids = _tap_ids(row["kind"], db.from_json(row["body"], {}))
        if not ids:
            continue
        offered |= ids
        if not _is_overlay(ids):
            found_journey = True
    return offered


def must_be_on_last_card(renewal: dict[str, Any], inbound: InboundMessage) -> bool:
    """Does this tap count only when it was on the last card? Every tap but ``ANY_CARD_TAPS``, a Choose row and
    ``EARLIER_CARD_TAPS`` (those need any card of this conversation: ``offered_in_conversation``)."""
    tap_id = str(inbound.id or "")
    return tap_id not in ANY_CARD_TAPS and tap_id not in EARLIER_CARD_TAPS and not tap_id.startswith(CHOOSE_PREFIX)


def offered_in_conversation(conn: sqlite3.Connection, renewal_id: int, tap_id: str, before_id: int) -> bool:
    """Was this id on any card this conversation was sent before the tap? Read only."""
    rows = conn.execute(
        "SELECT kind, body FROM messages WHERE renewal_id = ? AND direction = 'out' AND id < ?", (renewal_id, before_id)
    ).fetchall()
    return any(offered_id == tap_id for row in rows for _, offered_id in _tap_ids(row["kind"], db.from_json(row["body"], {})))


def tap_on_last_card(conn: sqlite3.Connection, renewal_id: int, inbound: InboundMessage, inbound_id: int) -> bool:
    """Was this tap's id on the last card sent (as a button or a list row)? The kind of a confirm-card row is
    checked on its own, before this (RR-102 finding 8)."""
    tap_id = str(inbound.id or "")
    return any(offered_id == tap_id for _, offered_id in last_card_taps(conn, renewal_id, inbound_id))


def _refuse_tap(conn: sqlite3.Connection, renewal: dict[str, Any], inbound: InboundMessage, reason: str) -> None:
    """A tap that may not act: audited as ``unknown_tap`` and answered with the fixed line; nothing changes."""
    audit.record(conn, renewal["id"], "owner", "unknown_tap", {"tap_id": str(inbound.id)[:120], "reason": reason})
    if renewal["state"] == "payment_pending" or renewal["state"] in state.FINISHED_STATES:
        from app.engine.handlers import not_available  # late import: handlers imports this module

        not_available(conn, renewal)  # the open link, the issued policy or the closed line
        return
    outbound.send(conn, renewal["id"], cards.unknown_option(cards.language_of(renewal), offer_options=True))


def _cancel_snooze(conn: sqlite3.Connection, renewal: dict[str, Any], reason: str) -> None:
    """Cancel a reminder the owner asked for (``snooze_until``), audited as ``snooze_cleared``. Never commits.

    A browsing owner with a snooze is the one case the reminder gate still lets a reminder through for
    (``reminders.blocked``); without it the owner's reply blocks the schedule (``OWNER_REPLIED``)."""
    if not renewal.get("snooze_until"):
        return
    conn.execute("UPDATE renewals SET snooze_until = NULL WHERE id = ?", (renewal["id"],))
    audit.record(conn, renewal["id"], "owner", "snooze_cleared", {"was": renewal["snooze_until"], "reason": reason})


def _store_inbound(conn: sqlite3.Connection, renewal_id: int, inbound: InboundMessage) -> int:
    cursor = conn.execute(
        "INSERT INTO messages (renewal_id, direction, kind, category, body, answered_by, status, at)"
        " VALUES (?, 'in', ?, NULL, ?, 'owner', 'received', ?)",
        (renewal_id, inbound.kind, db.to_json(inbound.body()), clock.iso()),
    )
    message_id = int(cursor.lastrowid)
    detail: dict[str, Any] = {"message_id": message_id, "kind": inbound.kind}
    if inbound.is_tap:
        detail["tap_id"] = inbound.id
    audit.record(conn, renewal_id, "owner", "message_in", detail)
    return message_id


def _snooze_on_offer(renewal: dict[str, Any]) -> bool:
    """Has the Remind me later list a snooze row to give? In the policy's last day it has none (RR-16),
    and the break reply must not point the owner to a choice that is not there.

    This fails open on purpose. The only thing it decides is whether the break reply names
    "Remind me later" as a button; it never touches consent or state. If working it out raises,
    naming the choice is therefore the safe answer (as before RR-16).
    """
    try:
        from app.engine import handlers_more  # late import: handlers_more imports this module

        return bool(handlers_more.snooze_on_offer(renewal))
    except Exception:
        log.exception("Whether a snooze is on offer could not be worked out for renewal %s.", renewal.get("id"))
        return True  # as before RR-16: the reply names Remind me later


def _operator_note(conn: sqlite3.Connection, renewal_id: int) -> str | None:
    """What a person told the owner since the assistant last spoke, or None."""
    last = conn.execute(
        "SELECT COALESCE(MAX(id), 0) FROM messages WHERE renewal_id = ? AND direction = 'out'"
        " AND answered_by IN ('model', 'simulated')",
        (renewal_id,),
    ).fetchone()[0]
    rows = conn.execute(
        "SELECT kind, body, template_name FROM messages WHERE renewal_id = ? AND direction = 'out'"
        " AND answered_by = 'operator' AND id > ? ORDER BY id",
        (renewal_id, last),
    ).fetchall()
    said = [str(db.from_json(row["body"], {}).get("text") or "").strip() for row in rows]
    said = [text for text in said if text]
    return "\n".join(said)[:2000] if said else None


def _before_the_assistant(
    conn: sqlite3.Connection, renewal_id: int, inbound: InboundMessage
) -> tuple[int, dict[str, Any] | None]:
    """Everything that is decided in code. Returns the inbound message id and, when the
    assistant should answer, the facts for its turn (otherwise None)."""
    renewal = _require(conn, renewal_id)
    inbound_id = _store_inbound(conn, renewal_id, inbound)
    text = inbound.text if inbound.kind == "text" else ""

    window = clock.now() + timedelta(hours=WINDOW_HOURS)
    conn.execute("UPDATE renewals SET window_expires_at = ? WHERE id = ?", (clock.iso(window), renewal_id))
    language = renewal["language"]
    if inbound.kind == "text":
        from app import i18n
        from app.ai.language import detect

        language = detect(text)
        if not i18n.is_locked(conn, renewal_id):  # RR-74: a language the owner picked is not overwritten by detection
            conn.execute("UPDATE renewals SET language = ? WHERE id = ?", (language, renewal_id))

    # The first message from the owner: the T1 mark, and the renewal becomes engaged.
    if state.can(renewal["state"], "inbound"):
        state.transition(conn, renewal_id, "inbound", "owner", {"kind": inbound.kind})
        outbound.push_status(conn, renewal_id, "replied", {"kind": inbound.kind})

    renewal = _require(conn, renewal_id)
    lang = cards.language_of(renewal)

    # A complaint (rules in code, RR-75): a grievance ticket, reminders stop, one fixed line. No assistant.
    if inbound.kind == "text" and grievance.handle_complaint(conn, renewal_id, text):
        return inbound_id, None

    # Opt-out comes first and never reaches the assistant (rule R-6).
    if renewal["opted_out_at"]:
        if inbound.kind == "text" and consent.is_opt_in(text):
            opt_in(conn, renewal_id)  # START: the one typed word that brings the messages back
        else:
            if (inbound.kind == "text" and consent.wants_person(text)) or (inbound.is_tap and inbound.id == "talk_to_person"):
                # RR-106: a person sees the request on the console. The owner gets only the one stopped line
                # (it names the dealer); a person already holding the conversation means no second handoff.
                raise_handoff(conn, renewal_id, REASON_ASKED_OPTED_OUT, actor="owner", notify_owner=False)
            outbound.send(conn, renewal_id, cards.messages_stopped(renewal, lang), purpose=outbound.MESSAGES_STOPPED)
        return inbound_id, None
    intent = consent.opt_out_intent(text) if inbound.kind == "text" else None
    if intent == consent.STOP and renewal["state"] in RENEW_STATES and consent.wants_to_renew(text):
        # "dont send me reminders, I will renew now. what is the price?" (RR-119): two wishes in one message.
        # Nothing is stopped on the typed words: the confirm card asks about the stop (its tap acts), and the
        # wish to renew gets the standard price card, built in code, so the answer does not depend on how an
        # assistant reads the stop clause. A plain STOP never gets here, nor a renewal "elsewhere".
        # The reminder part of the stop is honoured in code at once (review of PR #41): a reminder the owner had
        # asked for (Remind me later) is cancelled, so the reply blocks the schedule as any reply does.
        _cancel_snooze(conn, renewal, "the owner asked for no more reminders")
        if not offer_opt_out_confirm(conn, renewal_id):
            opt_out(conn, renewal_id, text)  # the card could not be sent: fail safe, the owner is opted out
        elif renewal["handled_by"] != "operator":
            # The owner's step comes again: the summary once an insurer is chosen (Confirm and pay stays on the
            # last card), else the standard price card.
            from app.engine.handlers import show_current_step  # late import: handlers imports this module

            show_current_step(conn, renewal_id, via="mixed_stop_and_renew")
        return inbound_id, None
    elif intent == consent.STOP or (inbound.is_tap and inbound.id == STOP_TAP_ID):
        opt_out(conn, renewal_id, text or inbound.id or "")
        return inbound_id, None
    # The confirm card: an unclear message is asked about, and only a tap on a card that is open acts.
    # Like STOP it works while a person holds the conversation: the owner can stop at any time.
    if inbound.is_tap and inbound.id in CONFIRM_TAP_IDS and inbound.kind != "list":
        # The card's two choices are list rows; the same id sent as a button was never offered (RR-102).
        _refuse_tap(conn, renewal, inbound, "a confirm-card row tapped as a button")
        return inbound_id, None
    if inbound.is_tap and inbound.id in CONFIRM_TAP_IDS and answer_opt_out_confirm(conn, renewal_id, inbound.id, inbound.text):
        return inbound_id, None
    if intent == consent.CONFIRM:
        if not offer_opt_out_confirm(conn, renewal_id):
            opt_out(conn, renewal_id, text)  # the card could not be sent: fail safe, the owner is opted out
        return inbound_id, None
    if (
        inbound.kind == "text" and consent.answers_yes_or_no(text)
        and opt_out_confirm_open(conn, renewal_id) and _confirm_card_is_last(conn, renewal_id)
    ):
        offer_opt_out_confirm(conn, renewal_id, again=True)  # a typed "yes" neither opts out nor closes the question
        return inbound_id, None

    # RR-168: an open Section II campaign offer — typed YES creates the SolutionAI endorsement
    # with the endorsement date and time (insurer premium only; Halley does not price).
    # Runs before the person-holding gate so a YES still lands the endorsement.
    if inbound.kind == "text":
        from app.engine import addon_campaign

        if addon_campaign.handle_yes_no_text(conn, renewal_id, text):
            return inbound_id, None

    # While a person holds the conversation the assistant is not called (rule R-8). Typed text is
    # stored for the person to read. A tap gets one fixed line, so a button never looks dead; the
    # journey waits until the person hands back, because the handoff may be about the record itself.
    if renewal["handled_by"] == "operator":
        if inbound.is_tap:
            # Section II Yes/No taps still act (registered handlers) while a person holds the chat.
            from app.engine import addon_campaign as _sii

            if inbound.id in (_sii.YES_TAP, _sii.NO_TAP):
                handler = registry.dispatch(inbound.id)
                if handler is not None:
                    handler(conn, renewal_id, str(inbound.id))
                    return inbound_id, None
            outbound.send(conn, renewal_id, cards.with_a_person(lang))
        return inbound_id, None

    if inbound.kind == "text" and consent.wants_person(text):
        raise_handoff(conn, renewal_id, REASON_ASKED, actor="owner")
        return inbound_id, None

    if inbound.kind == "text":  # RR-74: "hindi", "marathi", "language", "bhasha" show the choose-language card
        from app.engine import cards_lang

        if cards_lang.handle_typed_request(conn, renewal_id, text):
            return inbound_id, None

    # A tap is answered by a fixed card. No model is called.
    if inbound.is_tap:
        handler = registry.dispatch(inbound.id)
        if handler is None:
            audit.record(conn, renewal_id, "owner", "unknown_tap", {"tap_id": inbound.id})
            offer = renewal["state"] not in state.FINISHED_STATES
            outbound.send(conn, renewal_id, cards.unknown_option(lang, offer_options=offer))
        elif must_be_on_last_card(renewal, inbound) and not tap_on_last_card(conn, renewal_id, inbound, inbound_id):
            _refuse_tap(conn, renewal, inbound, "not on the last card")
        elif (inbound.id in EARLIER_CARD_TAPS or inbound.id in CARD_SENT_TAPS) and not offered_in_conversation(
            conn, renewal_id, inbound.id, inbound_id
        ):
            _refuse_tap(conn, renewal, inbound, "never offered in this conversation")
        else:
            handler(conn, renewal_id, str(inbound.id))
        return inbound_id, None

    # RR-85: a typed request for the policy copy or a rating, answered by a fixed line (after issue only).
    if inbound.kind == "text" and renewal["state"] == "issued":
        from app.engine import self_service  # late import: self_service imports this module

        if self_service.handle_typed(conn, renewal_id, text):
            return inbound_id, None

    # A closed renewal gets one fixed line and no assistant. After "Not my car" the number may have
    # changed hands, so nothing about the policy is read or repeated (PRD 4.9).
    if renewal["state"] == "closed":
        if intent == consent.BREAK and consent.starts_with_stop(text):
            # "STOP for now, message me next week" (RR-128): the break reply would name the policy, and the
            # closed line would swallow the STOP. The confirm card asks, with no policy details; only its tap acts.
            # Other breaks ("not today") keep the closed line.
            if not offer_opt_out_confirm(conn, renewal_id):
                opt_out(conn, renewal_id, text)  # the card could not be sent: fail safe, the owner is opted out
            return inbound_id, None
        outbound.send(conn, renewal_id, cards.closed_text(lang))
        return inbound_id, None

    # "I have paid" is a status check and nothing else. Only the payment provider confirms a payment.
    # RR-105: a payment confirmed after its hold ended waits for a person's decision. No typed turn goes to the
    # assistant, which would read "paid" and promise the policy; the facts are repeated instead.
    if inbound.kind == "text" and renewal["state"] == "payment_pending" and answer_late_paid(conn, renewal_id):
        audit.record(conn, renewal_id, "owner", "typed_claim_ignored", {"state": renewal["state"]})
        return inbound_id, None
    # RR-333: a payment the provider confirmed and nothing finished (a crash): the truth, the receipt and a person.
    if inbound.kind == "text" and renewal["state"] == "payment_pending":
        from app.engine import payment_resume

        if payment_resume.hold_for_a_person(conn, renewal_id):
            audit.record(conn, renewal_id, "owner", "typed_claim_ignored", {"state": renewal["state"]})
            return inbound_id, None

    if renewal["state"] == "payment_pending" and consent.says_paid(text):
        payment = _open_payment(conn, renewal)
        expires = clock.parse(payment["link_expires_at"]) if payment is not None else None
        if payment is not None and expires is not None and expires <= clock.now():
            # Never tell the owner to wait for a link that has run out with its price hold (PRD 4.9).
            name = catalog.insurer_name(payment["insurer_code"])
            outbound.send_all(conn, renewal_id, cards.payment_expired_not_seen(payment["amount"], name, lang))
        else:
            outbound.send_all(conn, renewal_id, cards.payment_not_seen(lang))
        audit.record(conn, renewal_id, "owner", "typed_claim_ignored", {"state": renewal["state"]})
        return inbound_id, None

    # A wish for a break that ends ("don't message me today", "stop for a while"): one fixed reply, built in
    # code, so it reads the same with any assistant and with none. Nothing is paused or stopped.
    if intent == consent.BREAK:
        can_snooze = renewal["state"] in CAN_SNOOZE_STATES and _snooze_on_offer(renewal)
        outbound.send(conn, renewal_id, cards.break_reply(renewal, lang, can_snooze=can_snooze))
        return inbound_id, None
    # START from an owner who has not opted out: nothing to restore, and nothing changes.
    if consent.is_opt_in(text):
        outbound.send(conn, renewal_id, cards.messages_already_on(lang))
        return inbound_id, None

    return inbound_id, {
        "text": text,
        "language": language if language in ("en", "hinglish") else "en",
        "state": renewal["state"],
        "operator_note": _operator_note(conn, renewal_id),
    }


def _record_outcome(assistant: Any, reply: AssistantReply | None) -> None:
    """Record how the turn went for /healthz (PRD 11.6, truthful status). Never raises.

    The Claude assistant records its own outcome (ok, fallback or blocked), so the engine
    records only what nobody else does: an ``ok`` for a turn the simulated assistant answered
    directly, and a ``fallback`` when there was no reply at all.
    """
    try:
        from app import ai
        from app.ai.simulated import SimulatedAssistant

        if reply is None:
            ai.record_outcome("fallback", "no assistant reply")
        elif isinstance(assistant, SimulatedAssistant):
            ai.record_outcome("ok")
    except Exception:
        log.exception("The assistant outcome could not be recorded.")


async def _ask_assistant(assistant: Any, ctx: TurnContext) -> AssistantReply | None:
    """One reply from the assistant, or None when there is none to be had. Never raises."""
    reply: AssistantReply | None = None
    try:
        if assistant is None:
            from app.ai import get_assistant  # late import: the engine works before the assistant exists

            assistant = get_assistant()
        if assistant is not None:
            answer = await assistant.reply(ctx)
            reply = answer if isinstance(answer, AssistantReply) else AssistantReply.model_validate(answer)
    except Exception:
        log.exception("The assistant gave no reply for renewal %s.", ctx.renewal_id)
        reply = None
    _record_outcome(assistant, reply)
    return reply


def _after_the_assistant(conn: sqlite3.Connection, renewal_id: int, text: str, reply: AssistantReply | None) -> None:
    """Send the assistant's reply and act on its two requests, through the same code as the taps."""
    renewal = _require(conn, renewal_id)
    lang = cards.language_of(renewal)
    if reply is None:
        audit.record(conn, renewal_id, "system", "assistant_fallback", {"reason": "no assistant reply"})
        offer = renewal["state"] not in state.FINISHED_STATES
        outbound.send(conn, renewal_id, cards.no_assistant(lang, offer_options=offer))
        return
    actor = _assistant_actor(reply.answered_by)
    if renewal["handled_by"] == "operator":
        # A person took the conversation over while the assistant was thinking: stay quiet.
        audit.record(conn, renewal_id, actor, "reply_blocked", {"reason": "a person holds the conversation"})
        return

    for index, piece in enumerate(cards.split_text(reply.text)):
        meta = MessageMeta(
            answered_by=reply.answered_by,
            tool_calls=reply.tool_calls if index == 0 else [],
            sources=reply.sources if index == 0 else [],
        )
        outbound.send(conn, renewal_id, OutboundMessage(kind="text", category="session", text=piece, meta=meta))

    # The only two things the assistant can ask for (rule R-1).
    if reply.handoff_reason:
        raise_handoff(conn, renewal_id, reply.handoff_reason, actor=actor)
    elif reply.show_options:
        _show_price_card(conn, renewal_id, via="assistant", actor=actor, also=catalog.insurer_by_alias(text))


def _show_price_card(conn: sqlite3.Connection, renewal_id: int, **keywords: Any) -> bool:
    """The standard price card, the one thing typed text may bring up besides information and a person (R-1)."""
    from app.engine import handlers  # late import: handlers imports this module

    return handlers.show_options(conn, renewal_id, **keywords)


async def _in_worker(func: Any, *args: Any) -> Any:
    """Run one blocking step of a turn on a worker thread, with this context (the tenant), and return its result.

    RR-137: the step runs whole, as it did on the event loop: when the waiting request is cancelled,
    the step is still waited for before the cancellation goes on, so its connection is never closed
    while the step is using it.
    """
    task = asyncio.ensure_future(asyncio.to_thread(func, *args))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        while not task.done():
            try:
                await asyncio.wait({task})
            except asyncio.CancelledError:
                continue
        raise


async def handle_inbound(
    renewal_id: int, inbound: InboundMessage, *, assistant: Any = None
) -> list[dict[str, Any]]:
    """Handle one message or tap from the owner and return the messages sent in answer.

    ``assistant`` replaces ``app.ai.get_assistant()`` (tests and the seeder pass their own).
    Raises LookupError when there is no such renewal.
    """
    async with _lock_for(renewal_id):
        # RR-137: the database work of a turn (and the checks each send runs) is done on a worker
        # thread, one step at a time, so a long turn never holds up /healthz, the console or another chat.
        conn = await _in_worker(db.connect)
        try:

            def before() -> tuple[int, dict[str, Any] | None]:
                from app.engine import addon_campaign as section_ii

                section_ii._clear_pending()
                with db.transaction(conn):
                    inbound_id, turn = _before_the_assistant(conn, renewal_id, inbound)
                # RR-168: SolutionAI delivery runs outside the inbound write lock (PRD 11.4).
                pending_sii = section_ii.take_pending_accept()
                if pending_sii is not None:
                    # Prefer a prior local case; HTTP/mock delivery runs only when needed,
                    # still outside the inbound write lock (PRD 11.4).
                    result = section_ii.resolve_pending_accept_delivery(conn, pending_sii)
                    with db.transaction(conn):
                        section_ii.complete_accept(conn, pending_sii, result)
                return inbound_id, turn

            inbound_id, turn = await _in_worker(before)
            if turn is not None:
                # No transaction is open across this await (PRD 11.4).
                ctx = TurnContext(
                    renewal_id=renewal_id, text=turn["text"], language=turn["language"], state=turn["state"],
                    now=clock.now(), operator_note=turn["operator_note"], conn=conn,
                )
                reply = await _ask_assistant(assistant, ctx)

                def after() -> None:
                    if conn.in_transaction:  # an assistant must not leave one open; never keep its writes half done
                        conn.execute("ROLLBACK")
                    with db.transaction(conn):
                        _after_the_assistant(conn, renewal_id, turn["text"], reply)

                await _in_worker(after)
            return await _in_worker(outbound.outbound_after, conn, renewal_id, inbound_id)
        finally:
            conn.close()


# --------------------------------------------------------------------------
# A payment event
# --------------------------------------------------------------------------


def _guarded(conn: sqlite3.Connection, renewal_id: int, what: str, action: Any) -> None:
    """Run one step that follows a committed payment. Whatever goes wrong is audited and goes no further (R-13)."""
    try:
        with db.transaction(conn):
            action()
    except Exception as error:
        log.exception("After a confirmed payment, '%s' failed for renewal %s. The payment stands.", what, renewal_id)
        try:
            with db.transaction(conn):
                audit.record(
                    conn, renewal_id, "system", "send_refused",
                    {"reason": f"{what} failed ({type(error).__name__})", "template_name": what},
                )
        except Exception:
            log.exception("The failure of '%s' could not be audited for renewal %s.", what, renewal_id)


def _document_link(policy_id: int) -> str | None:
    """A signed link to the policy PDF, or None when the document route is not available."""
    try:
        from app.api.policy import pdf_link

        return str(pdf_link(policy_id))
    except Exception:
        log.exception("No document link could be made for policy %s.", policy_id)
        return None


def _send_receipt(conn: sqlite3.Connection, renewal_id: int, payment: dict[str, Any]) -> None:
    """The receipt for a confirmed payment. It is owed whatever else happens (R-13, FR-61), so it is guarded."""

    def receipt() -> None:
        renewal = _require(conn, renewal_id)
        message = templates.render(
            "payment_received", renewal, amount=payment["amount"], provider_ref=payment["provider_ref"]
        )
        outbound.send(conn, renewal_id, message, detail={"provider_ref": payment["provider_ref"]})

    _guarded(conn, renewal_id, "payment_received", receipt)


def _announce_issue(
    conn: sqlite3.Connection, renewal_id: int, payment: dict[str, Any], policy: dict[str, Any], *, held: bool = False
) -> None:
    """After the payment and the policy are committed: the two templates, the statuses, the renewed policy.

    ``held`` is for a policy issued at the hand-back: the receipt and the status ``paid`` went out
    when the payment was confirmed, so only the policy message and what follows it are sent.
    """

    from app.engine import self_service  # RR-85: next year's renewal, data only, never raises
    from app.quotes import ncb_rescue, rules as quote_rules

    _guarded(conn, renewal_id, "next renewal", lambda: self_service.record_next_renewal(conn, renewal_id, policy))

    def policy_message() -> None:
        renewal = _require(conn, renewal_id)
        message = templates.render(
            "policy_issued", renewal, insurer=policy["insurer_code"], policy_number=policy["policy_number"],
            period_start=policy["start_date"], period_end=policy["end_date"],
            document_url=_document_link(policy["id"]), document_name=f"{policy['policy_number']}.pdf",
            person_line=posp_line(policy),
        )
        outbound.send(conn, renewal_id, message, detail={"policy_number": policy["policy_number"]})

    def rescue_outcome() -> None:
        # RR-169: track renewed vs recovered (issued after lapse while NCB still keepable).
        renewal = _require(conn, renewal_id)
        record = db.from_json(renewal["record"], {})
        was_lapsed = quote_rules.is_lapsed(record)
        ncb_rescue.record_issue_outcome(conn, renewal_id, record, was_lapsed=was_lapsed)

    paid_detail = {"payment_id": payment["id"], "provider_ref": payment["provider_ref"], "amount": payment["amount"]}
    issued_detail = {"policy_number": policy["policy_number"], "insurer_code": policy["insurer_code"]}
    if not held:
        _send_receipt(conn, renewal_id, payment)
    _guarded(conn, renewal_id, "policy_issued", policy_message)
    _guarded(conn, renewal_id, "ncb rescue outcome", rescue_outcome)
    if not held:
        _guarded(conn, renewal_id, "status paid", lambda: outbound.push_status(conn, renewal_id, "paid", paid_detail))
    _guarded(conn, renewal_id, "status issued", lambda: outbound.push_status(conn, renewal_id, "issued", issued_detail))
    _guarded(conn, renewal_id, "renewed policy", lambda: outbound.push_renewed_policy(conn, renewal_id))
    _guarded(conn, renewal_id, "rating offer", lambda: self_service.offer_rating_after_issue(conn, renewal_id))  # RR-85, on by default


def _already_told_of_failure(conn: sqlite3.Connection, renewal_id: int, provider_ref: str) -> bool:
    for action in ("message_out", "send_refused"):
        for row in audit.list(conn, renewal_id, action=action):
            detail = row["detail"]
            if detail.get("template_name") == "payment_failed" and detail.get("provider_ref") == provider_ref:
                return True
    return False


def _has_policy(conn: sqlite3.Connection, renewal_id: int) -> bool:
    return conn.execute("SELECT 1 FROM policies WHERE renewal_id = ?", (renewal_id,)).fetchone() is not None


def _on_paid(conn: sqlite3.Connection, renewal_id: int, payment: dict[str, Any]) -> str:
    """Move a renewal with a confirmed payment to ``issued``. Returns what was done.

    While a person holds the conversation the renewal stops at ``paid``: the payment is final
    (R-13) and the receipt goes out, but the policy waits for the hand-back (``release``). A
    handoff may be about the record itself (PRD 4.8), which is why the pay page is on hold; a
    signed event that still arrives must not issue a policy on that record either. When the issue
    is refused (no qualified person, say) the renewal also stops at ``paid`` — never stranded at
    ``payment_pending`` — so the hand-back can issue it once the record is fixed, and the refusal
    reason is surfaced to the person, not only logged.
    """
    from app.engine.payment_resume import already_answered, confirmed_at
    from app.payments.service import paid_after_hold
    from app.policy.issue import PolicyRefused, issue_policy

    policy: dict[str, Any] | None = None
    held = False
    current = state.get_state(conn, renewal_id)
    if current == "paid" and not _has_policy(conn, renewal_id):
        return "held for a person"  # a second event for a held payment changes nothing
    if current in ("paid", "issued"):
        return "already issued"  # a second event for the same payment changes nothing
    if not state.can(current, "paid"):
        # The payment stands, but the renewal was not waiting for one (it was closed, say). The pay
        # page refuses such a payment, so this is an event that was already on its way. The refused
        # move is audited, the payer is told plainly and gets the receipt, and a person sorts it out.
        with db.transaction(conn):
            if already_answered(conn, renewal_id, payment):  # RR-333: a retried event; the payer was told once
                return "needs a person"
            state.try_transition(conn, renewal_id, "paid", "payment_provider")
            renewal = _require(conn, renewal_id)
            # RR-104: one approved template, the receipt that says no policy follows, so it goes out with the
            # 24-hour window closed too; the plain receipt would read like a normal purchase.
            told = templates.render(
                "payment_received_no_policy", renewal, amount=payment["amount"], provider_ref=payment["provider_ref"]
            )
            _needs_person_after_payment(conn, renewal_id, REASON_PAID_NOT_EXPECTED, message=told)
        return "needs a person"
    if paid_after_hold(payment, confirmed_at(conn, renewal_id, payment)):  # RR-333: judged when it was confirmed
        # RR-105: the money moved after the price hold ended. The payment stands, nothing is issued at the
        # expired price, and a person decides whether to honour it or refund. The payer gets one template
        # (the receipt that says no policy follows), so it goes out with the 24-hour window closed too.
        with db.transaction(conn):
            if already_answered(conn, renewal_id, payment):  # RR-333: a retried event; the payer was told once
                return "needs a person"
            audit.record(conn, renewal_id, "payment_provider", "paid_after_hold", {
                "payment_id": payment["id"], "provider_ref": payment["provider_ref"], "amount": payment["amount"],
                "link_expires_at": payment["link_expires_at"]})
            _needs_person_after_payment(
                conn, renewal_id, REASON_PAID_AFTER_HOLD, message=_hold_ended_receipt(conn, renewal_id, payment)
            )
        return "needs a person"

    paid_detail = {"payment_id": payment["id"], "provider_ref": payment["provider_ref"], "amount": payment["amount"]}
    try:
        with db.transaction(conn):
            # One transaction: paid, the policy, issued. Committed before any message goes out (R-13).
            # Who holds the conversation is read in the same transaction, so a hand-back either
            # comes before it (and the policy is issued here) or after it (and ``release`` issues it).
            if state.get_state(conn, renewal_id) != current:  # RR-333: another delivery of this event got here first
                return "nothing to do"
            state.transition(conn, renewal_id, "paid", "payment_provider")
            renewal = _require(conn, renewal_id)
            if renewal["handled_by"] == "operator":
                held = True
                audit.record(
                    conn, renewal_id, "system", "policy_issue_held",
                    {"payment_id": payment["id"], "provider_ref": payment["provider_ref"], "amount": payment["amount"],
                     "reason": renewal["handoff_reason"]},
                )
            else:
                policy = issue_policy(conn, payment["id"])
                state.transition(conn, renewal_id, "issued", "system")
    except PolicyRefused as refused:
        # The transaction rolled the move to "paid" back; re-commit it so the renewal is not stuck
        # at payment_pending with a paid payment, and hand it to a person with the reason why.
        log.warning("The policy was refused for renewal %s: %s. The payment stands.", renewal_id, refused)
        with db.transaction(conn):
            state.transition(conn, renewal_id, "paid", "payment_provider")
            _needs_person_after_payment(conn, renewal_id, _refusal_reason(refused))
    except Exception:
        log.exception("The policy could not be issued for renewal %s. The payment stands.", renewal_id)
        with db.transaction(conn):
            state.transition(conn, renewal_id, "paid", "payment_provider")
            _needs_person_after_payment(conn, renewal_id, REASON_PAID_NOT_ISSUED)
    else:
        if held:
            _send_receipt(conn, renewal_id, payment)
            _guarded(conn, renewal_id, "status paid", lambda: outbound.push_status(conn, renewal_id, "paid", paid_detail))
            return "held for a person"
        _announce_issue(conn, renewal_id, payment, policy)
        return "issued"

    # The payment stands and a person has it; the receipt and the "paid" status still go out (R-13).
    _send_receipt(conn, renewal_id, payment)
    _guarded(conn, renewal_id, "status paid", lambda: outbound.push_status(conn, renewal_id, "paid", paid_detail))
    return "needs a person"


def _hold_ended_receipt(conn: sqlite3.Connection, renewal_id: int, payment: dict[str, Any]) -> OutboundMessage:
    """RR-105: the one message for a payment confirmed after its price hold ended."""
    return templates.render(
        "payment_received_hold_ended", _require(conn, renewal_id),
        amount=payment["amount"], provider_ref=payment["provider_ref"],
    )


def answer_late_paid(conn: sqlite3.Connection, renewal_id: int) -> bool:
    """For "I have paid" and Check again: when the payment arrived after the hold ended (RR-105), repeat what
    it means instead of "I do not see a payment". The renewal stays where it is. True when it was answered."""
    from app.payments.service import late_paid_payment

    payment = late_paid_payment(conn, renewal_id)
    if payment is None:
        return False
    outbound.send(conn, renewal_id, _hold_ended_receipt(conn, renewal_id, payment))
    return True


def _issue_held_policy(conn: sqlite3.Connection, renewal_id: int) -> str | None:
    """At the hand-back, issue the policy of a payment that was confirmed while a person held the conversation.

    Returns None when there is nothing held (the renewal is not at ``paid``, or has its policy), else
    what was done. A failure brings the person back in; the payment stands.
    """
    from app.policy.issue import PolicyRefused, issue_policy

    try:
        with db.transaction(conn):
            if state.get_state(conn, renewal_id) != "paid" or _has_policy(conn, renewal_id):
                return None
            found = conn.execute(
                "SELECT * FROM payments WHERE renewal_id = ? AND status = 'paid' ORDER BY id DESC LIMIT 1", (renewal_id,)
            ).fetchone()
            if found is None:
                return None
            payment = dict(found)
            policy = issue_policy(conn, payment["id"])
            state.transition(conn, renewal_id, "issued", "system")
    except PolicyRefused as refused:
        log.warning("The held policy was refused for renewal %s: %s. The payment stands.", renewal_id, refused)
        with db.transaction(conn):
            _needs_person_after_payment(conn, renewal_id, _refusal_reason(refused))
        return "needs a person"
    except Exception:
        log.exception("The held policy could not be issued for renewal %s. The payment stands.", renewal_id)
        with db.transaction(conn):
            _needs_person_after_payment(conn, renewal_id, REASON_PAID_NOT_ISSUED)
        return "needs a person"
    _announce_issue(conn, renewal_id, payment, policy, held=True)
    return "issued"


def _needs_person_after_payment(
    conn: sqlite3.Connection, renewal_id: int, reason: str, *, message: OutboundMessage | None = None
) -> None:
    """Bring in a person for a confirmed payment the engine could not finish; always leaves an audit row.

    ``message`` replaces the standard handoff message. When a person already holds the
    conversation the flag stays as it is and ``message`` is still sent, because it is about money.
    """
    if not raise_handoff(conn, renewal_id, reason, message=message):
        audit.record(conn, renewal_id, "system", "handoff_raised", {"reason": reason, "already_with_a_person": True})
        if message is not None:
            outbound.send(conn, renewal_id, message)


def _on_failed(conn: sqlite3.Connection, renewal_id: int, payment: dict[str, Any]) -> str:
    """Tell the owner that the payment did not go through. The same link stays usable (FR-13)."""
    from app.payments import get_provider

    provider_ref = payment["provider_ref"]

    def tell() -> None:
        renewal = _require(conn, renewal_id)
        if renewal["state"] != "payment_pending" or _already_told_of_failure(conn, renewal_id, provider_ref):
            return
        state.transition(conn, renewal_id, "failed", "payment_provider")  # stays payment_pending
        message = templates.render("payment_failed", renewal, pay_url=get_provider().create_link(payment["id"]))
        outbound.send(conn, renewal_id, message, detail={"provider_ref": provider_ref})

    _guarded(conn, renewal_id, "payment_failed", tell)
    return "failure announced"


async def handle_payment_event(event: PaymentEvent) -> dict[str, Any]:
    """Act on a verified event from the payment provider. Only this can end in an issued policy.

    The event is applied with ``app.payments.service.apply_event`` (which changes nothing when
    the payment route has applied it already, and rejects a wrong amount or an unknown payment).
    On ``paid``: one transaction moves the renewal to ``paid``, issues the policy and moves it to
    ``issued``; only after the commit are the receipt and the policy sent and the statuses and
    the renewed policy pushed. While a person holds the conversation the renewal stops at ``paid``
    and only the receipt goes out; ``release`` issues the policy. A send or push that fails is
    audited and changes nothing. A second
    event for a payment already handled does nothing. On ``failed`` the payment_failed template
    is sent. Returns ``{"outcome", "renewal_id"}``.
    """
    from app.payments.service import apply_event, get_payment

    conn = db.connect()
    try:
        known = get_payment(conn, event.payment_id)
        if known is None:
            with db.transaction(conn):
                apply_event(conn, event)  # audits the rejection
            return {"outcome": "rejected", "renewal_id": None}
        renewal_id = int(known["renewal_id"])
        async with _lock_for(renewal_id):
            with db.transaction(conn):
                result = apply_event(conn, event)
            payment = result.get("payment")
            if result["outcome"] == "rejected" or payment is None:
                return {"outcome": "rejected", "renewal_id": renewal_id}
            if payment["provider_ref"] != event.provider_ref:  # an old event, replayed after a newer one
                return {"outcome": "nothing to do", "renewal_id": renewal_id}
            if event.status == "paid" and payment["status"] == "paid":
                return {"outcome": _on_paid(conn, renewal_id, payment), "renewal_id": renewal_id}
            if event.status == "failed" and payment["status"] == "failed":
                return {"outcome": _on_failed(conn, renewal_id, payment), "renewal_id": renewal_id}
            return {"outcome": "nothing to do", "renewal_id": renewal_id}
    finally:
        conn.close()


# --------------------------------------------------------------------------
# The console's actions
# --------------------------------------------------------------------------


def takeover(renewal_id: int, operator: str = "operator") -> dict[str, Any]:
    """A person takes the conversation: the assistant goes silent until ``release`` (FR-34)."""
    conn = db.connect()
    try:
        with db.transaction(conn):
            renewal = outbound.get_renewal(conn, renewal_id)
            if renewal is None:
                return {"ok": False, "reason": "There is no such conversation."}
            already = renewal["handled_by"] == "operator"
            if not already:
                conn.execute(
                    "UPDATE renewals SET handled_by = 'operator', handoff_reason = ?, handoff_at = ?, handoff_summary = ?"
                    " WHERE id = ?",
                    (REASON_TAKEOVER, clock.iso(), handoff_summary(conn, renewal, REASON_TAKEOVER), renewal_id),
                )
                _pause_pay_link(conn, renewal, "operator", REASON_TAKEOVER)
                outbound.push_status(conn, renewal_id, "needs_person", {"reason": REASON_TAKEOVER})
                hd_events.on_handed_to_person(conn, renewal_id)  # X-10
            audit.record(conn, renewal_id, "operator", "operator_takeover", {"operator": str(operator or "operator")[:80]})
            hd_events.on_person_action(conn, renewal_id, "takeover")  # X-10
            return {"ok": True, "renewal_id": renewal_id, "handled_by": "operator", "was_already_with_a_person": already}
    finally:
        conn.close()


def release(renewal_id: int) -> dict[str, Any]:
    """The person hands the conversation back: the assistant answers again.

    A payment confirmed while the person held the conversation left the renewal at ``paid`` with
    no policy; the hand-back issues it now and sends the policy message. The result then carries
    ``policy`` ("issued", or "needs a person" when it could not be issued).
    """
    conn = db.connect()
    try:
        with db.transaction(conn):
            renewal = outbound.get_renewal(conn, renewal_id)
            if renewal is None:
                return {"ok": False, "reason": "There is no such conversation."}
            conn.execute(
                "UPDATE renewals SET handled_by = 'assistant', handoff_reason = NULL, handoff_at = NULL,"
                " handoff_summary = NULL WHERE id = ?",
                (renewal_id,),
            )
            audit.record(conn, renewal_id, "operator", "operator_release", {"reason": renewal["handoff_reason"]})
            hd_events.on_person_action(conn, renewal_id, "approval")  # X-10: a person handed it back
        result: dict[str, Any] = {"ok": True, "renewal_id": renewal_id, "handled_by": "assistant"}
        issued = _issue_held_policy(conn, renewal_id)
        if issued is not None:
            result["policy"] = issued
            if issued != "issued":
                result["handled_by"] = "operator"
        return result
    finally:
        conn.close()


def _window_open(renewal: dict[str, Any]) -> bool:
    expires = clock.parse(renewal["window_expires_at"])
    return expires is not None and expires > clock.now()


def operator_reply(renewal_id: int, text: str) -> dict[str, Any]:
    """A person's message to the owner, from the console. Returns what happened, in plain words.

    * The owner opted out: refused, nothing is sent (``sent`` false).
    * The 24-hour window is closed: the ``person_followup`` template goes out and the person's
      own text is not sent (``sent`` true, ``text_sent`` false).
    * Otherwise the text is sent, marked as from a person (``answered_by`` operator).

    A reply also takes the conversation over, so the assistant does not answer alongside the person.
    """
    text = (text or "").strip()
    result: dict[str, Any] = {
        "sent": False, "text_sent": False, "reason": None, "template_name": None, "message_id": None, "message": None,
    }
    if not text:
        return {**result, "reason": "Please type a message first."}
    conn = db.connect()
    try:
        with db.transaction(conn):
            renewal = outbound.get_renewal(conn, renewal_id)
            if renewal is None:
                return {**result, "reason": "There is no such conversation."}
            if renewal["opted_out_at"]:
                reason = "The owner has opted out of messages, so nothing was sent."
                audit.record(conn, renewal_id, "operator", "send_refused", {"reason": reason, "kind": "text"})
                return {**result, "reason": reason}

            if renewal["handled_by"] != "operator":
                conn.execute(
                    "UPDATE renewals SET handled_by = 'operator', handoff_reason = ?, handoff_at = ?, handoff_summary = ?"
                    " WHERE id = ?",
                    (REASON_TAKEOVER, clock.iso(), handoff_summary(conn, renewal, REASON_TAKEOVER), renewal_id),
                )
                audit.record(conn, renewal_id, "operator", "operator_takeover", {"operator": "operator", "by": "reply"})
                hd_events.on_handed_to_person(conn, renewal_id)  # X-10
                hd_events.on_person_action(conn, renewal_id, "takeover")  # X-10
                _pause_pay_link(conn, renewal, "operator", REASON_TAKEOVER)
                outbound.push_status(conn, renewal_id, "needs_person", {"reason": REASON_TAKEOVER})

            if _window_open(renewal):
                message = OutboundMessage(
                    kind="text", category="session", text=text, meta=MessageMeta(answered_by="operator")
                )
                text_sent, template_name = True, None
            else:
                message = templates.render("person_followup", renewal)
                message.meta.answered_by = "operator"
                text_sent, template_name = False, "person_followup"

            outcome = outbound.send(conn, renewal_id, message)
            if not outcome.ok:
                return {**result, "reason": outcome.reason, "template_name": template_name}
            audit.record(
                conn, renewal_id, "operator", "operator_reply",
                {"message_id": outcome.message_id, "text_sent": text_sent, "template_name": template_name},
            )
            hd_events.on_person_action(conn, renewal_id, "manual_message")  # X-10
            reason = None
            if not text_sent:
                reason = (
                    "The 24-hour window is closed, so your text was not sent. "
                    "The follow-up template was sent in its place; you can write once the owner replies."
                )
            return {
                "sent": True, "text_sent": text_sent, "reason": reason, "template_name": template_name,
                "message_id": outcome.message_id, "message": outbound.get_message(conn, outcome.message_id),
            }
    finally:
        conn.close()
