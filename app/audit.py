"""The audit trail: append-only (FR-44).

This module has two functions, ``record`` and ``list``. There is no function
that changes or removes an audit row, and none may be added. The funnel and
the turnaround times on the console are queries over these rows.
"""

from __future__ import annotations

import builtins
import sqlite3
from datetime import datetime
from typing import Any

from app import clock
from app.db import from_json, to_json

ACTORS = (
    "owner",
    "assistant",
    "simulated_assistant",
    "operator",
    "payment_provider",
    "v2_adapter",
    "system",
)

FUNNEL_ACTIONS = (
    "reminder_sent",      # detail {step, template}
    "owner_replied",      # detail {kind}
    "quotes_shown",       # detail {quote_set_id, via: "tap" or "assistant"}
    "insurer_chosen",     # detail {quote_id, insurer_code, current_insurer_code, premium}
    "payment_confirmed",  # detail {payment_id, provider_ref, amount}
    "policy_issued",      # detail {policy_id, policy_number, insurer_code}
)
"""The six actions that mark the funnel and the timeline, in order (PRD 11.5)."""

OTHER_ACTIONS = (
    "record_imported",
    "reminder_refused",
    # The scheduler's queue (app.scheduler.queue) writes these three. A reminder that goes
    # out is audited by the send path instead, so none is a funnel action.
    "reminder_queued",
    "reminder_dropped",
    "reminder_retry",  # RR-334: the channel refused a reminder for a passing reason; detail {step, tries, retry_at, reason}
    "message_in",
    "message_out",
    "send_refused",
    "unknown_tap",
    "tool_called",
    "reply_blocked",
    "assistant_fallback",
    "assistant_history_reset",
    "typed_claim_ignored",
    "opted_out",
    "handoff_raised",
    "operator_takeover",
    "operator_reply",
    "operator_release",
    "payment_link_created",
    "payment_failed",
    "payment_event_rejected",
    "v2_status_pushed",
    "v2_policy_pushed",
    "closed",
    "snoozed",
    "baseline_set",
    "demo_reset",
    # RR-17: a bulk reminder request (detail {renewal_ids, sent, refused}; each row also has its own
    # reminder_sent or reminder_refused) and a CSV download (detail {what, rows}).
    "bulk_reminder_requested",
    "export_downloaded",
    # RR-155: an outcome feed of renewals made outside Ria was imported. Detail {events, rows, and the
    # count of each outcome}; never a row of the file.
    "outcome_feed_imported",
    # Named by the engine where PRD 11.5 says a thing is audited but gives no action name.
    "transition_rejected",
    "choice_cleared",
    "v2_push_failed",
    # A payment link that was still open when its renewal was closed. Detail {payment_id, amount, reason}.
    "payment_link_cancelled",
    # A payment link that is open when a person takes the conversation: the pay page holds it until the
    # hand-back. Detail {payment_id, amount, reason}.
    "payment_link_paused",
    # Opt-out, the confirm card and START (PRD 4.8). The confirm card was sent for a message that may ask us
    # to stop and is not clear: detail {message_id, again}. The owner tapped "No, keep them": detail {}.
    "opt_out_confirm_offered",
    "opt_out_confirm_declined",
    # The owner typed START after an opt-out. Detail {source, opted_out_at, earlier_consent_at,
    # earlier_consent_source}: the consent record that the restoration replaced.
    "opted_in",
    # The stop conditions (RR-25, PRD 11; app.engine.pause). A condition was found or reported: detail
    # {condition, detail, evidence (table:id each), by}. Sending was paused: {condition, by, paused_at}. A
    # reviewer resumed sending: {reviewer, note, paused_at, paused_by, conditions, evidence}.
    "stop_condition_found",
    "sends_paused",
    "sends_resumed",
    # One assistant turn's cost (RR-100). Numbers only, never text. Detail {model, outcome, requests,
    # input_tokens, output_tokens, cache_read_tokens, cache_write_tokens}.
    "assistant_turn_cost",
    # RR-72: scripts/neutrality_export.py wrote the monthly neutrality export. Detail {month, files,
    # shown_events, placements, group_placements, decisions_logged, alert}.
    "neutrality_export_made",
    # RR-136: a WhatsApp Cloud webhook delivery failed the signature check. Detail {reason, bytes}; never the body.
    "whatsapp_webhook_rejected",
)

ACTIONS = FUNNEL_ACTIONS + OTHER_ACTIONS


class AnsweredBy:
    """RR-135: who answered, defined once. Rules decide; only text the model worded is ``model``.

    A fixed card, a tap, an opt-out line, a handoff, a refusal, the rule-based assistant and a model draft replaced
    by a rule are all ``rules``. The stored ``messages.answered_by`` column keeps its older values (system, model,
    simulated, operator) and is not changed; the pair is read from it, so old rows need no migration. Audit rows are
    read the same way, from the action and the actor. (A class, not functions: this module exposes only ``record`` and
    ``list``.)
    """

    RULES = "rules"
    MODEL = "model"
    PAIR = (RULES, MODEL)

    RULES_ACTIONS = frozenset({
        "send_refused", "reminder_refused", "reply_blocked", "typed_claim_ignored", "assistant_fallback",
        "unknown_tap", "opted_out", "opted_in", "opt_out_confirm_offered", "opt_out_confirm_declined",
        "handoff_raised", "stop_condition_found", "sends_paused", "sends_resumed", "transition_rejected",
        "choice_cleared", "reply_by_rules",
    })

    REFUSALS = frozenset({"send_refused", "reminder_refused", "transition_rejected"})

    @staticmethod
    def reply(answered_by: str | None, direction: str | None = "out") -> str | None:
        """``rules`` or ``model`` for one stored reply; None for the owner's words and a person's reply.

        A missing or unknown value (an old row) reads as ``rules``: only a recorded ``model`` shows as the model's work.
        """
        if direction == "in" or answered_by in ("owner", "operator"):
            return None
        return AnsweredBy.MODEL if answered_by == "model" else AnsweredBy.RULES

    @staticmethod
    def event(actor: str, action: str, detail: dict[str, Any] | None = None) -> str | None:
        """``rules`` or ``model`` for one audit row, or None where nobody answered (a payment, a person's reply)."""
        recorded = (detail or {}).get("answered_by")
        if recorded in AnsweredBy.PAIR:
            return recorded
        if actor == "operator":  # a person decided; only a rule's refusal of the person is the rules' doing
            return AnsweredBy.RULES if action in AnsweredBy.REFUSALS else None
        if action in AnsweredBy.RULES_ACTIONS:
            return AnsweredBy.RULES
        if action == "message_out":  # the actor says who worded it
            return {"assistant": AnsweredBy.MODEL, "simulated_assistant": AnsweredBy.RULES, "system": AnsweredBy.RULES}.get(actor)
        return None


def record(
    conn: sqlite3.Connection,
    renewal_id: int | None,
    actor: str,
    action: str,
    detail: dict[str, Any] | None = None,
    *,
    at: datetime | str | None = None,
) -> int:
    """Add one audit row and return its id. Takes ``conn`` and never commits.

    ``renewal_id`` is None for events that belong to no renewal (a demo reset,
    for example). ``at`` is only for the seeder, which writes history at past
    times; everything else leaves it out and gets the clock's current time.
    """
    if actor not in ACTORS:
        raise ValueError(f"Unknown audit actor {actor!r}. Use one of: {', '.join(ACTORS)}.")
    if not action or not isinstance(action, str):
        raise ValueError("An audit row needs an action name.")
    stamp = AnsweredBy.event(actor, action, detail)  # RR-135: new rows carry who answered; old rows are derived on read
    if stamp is not None and "answered_by" not in (detail or {}):
        detail = {**(detail or {}), "answered_by": stamp}
    cursor = conn.execute(
        "INSERT INTO audit_log (at, renewal_id, actor, action, detail) VALUES (?, ?, ?, ?, ?)",
        (clock.iso(clock.to_ist(at) if at is not None else None), renewal_id, actor, action, to_json(detail or {})),
    )
    return int(cursor.lastrowid)


def list(  # noqa: A001 - the PRD names this function
    conn: sqlite3.Connection,
    renewal_id: int | None = None,
    *,
    action: str | None = None,
    actor: str | None = None,
    dealer: str | None = None,
    limit: int | None = None,
    newest_first: bool = False,
) -> builtins.list[dict[str, Any]]:
    """Read audit rows, oldest first unless asked otherwise. ``detail`` comes back as a dict.

    ``dealer`` keeps only rows whose renewal belongs to that dealer; rows with no renewal (a reset,
    a bulk request) are not any one dealer's and are left out of a dealer-scoped read.
    """
    where: builtins.list[str] = []
    params: builtins.list[Any] = []
    if renewal_id is not None:
        where.append("renewal_id = ?")
        params.append(renewal_id)
    if dealer is not None:
        where.append("renewal_id IN (SELECT id FROM renewals WHERE dealer_code = ?)")
        params.append(dealer)
    if action is not None:
        where.append("action = ?")
        params.append(action)
    if actor is not None:
        where.append("actor = ?")
        params.append(actor)
    sql = "SELECT id, at, renewal_id, actor, action, detail FROM audit_log"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY id DESC" if newest_first else " ORDER BY id ASC"
    if limit is not None:
        sql += " LIMIT ?"
        params.append(int(limit))
    rows = []
    for row in conn.execute(sql, params):
        item = dict(row)
        item["detail"] = from_json(item["detail"], {})
        rows.append(item)
    return rows
