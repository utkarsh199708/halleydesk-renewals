"""The stop conditions of the pilot (RR-25; PRD 11), checked in code. Rules decide; nothing here asks a model.

PRD 11: "Stop conditions at any time: a policy issued without confirmed payment, the assistant
stating a figure that differs from the system, a message sent to an opted-out owner, or a data
incident. Any one pauses sends until fixed and reviewed."

The first three are invariants over what the tables already hold, checked after the fact:

* ``policy_without_payment``: every ``policies`` row points at a payment of the same renewal whose
  status is ``paid``, and every ``policy_issued`` audit row names such a policy.
* ``figure_mismatch``: every amount, percentage and date in a reply of the assistant
  (``answered_by`` ``model`` or ``simulated``) is backed by a tool result stored with this
  conversation up to that reply, read by the same check the assistant's drafts pass
  (``app.ai.grounding.verify``; only its figure part counts here, see ``SYSTEM_KINDS``).
* ``opted_out_message``: no message went to an owner while they were opted out, except the ones
  PRD 4.8 allows (the one confirmation, the fixed "messages are stopped" line, and the receipt and
  policy of a confirmed payment). Read from the audit trail (``opted_out``, ``opted_in`` and
  ``message_out`` in order) and from the ``messages`` table (an outbound message after the opt-out
  that the send path never audited).

The fourth, ``data_incident``, cannot be read from the tables: a person reports it from the console
(``report_incident``).

``check`` runs the three detectors and turns the pause on (``app.engine.pause``) for what they find.
It runs over the whole book before every send (``guard_send``), over the conversation again after
the message went out (``after_send``; both called by ``app.engine.send``), and over the whole book
on every scheduler tick (``tick``). Evidence a review has already closed does not pause sending
again. A detector that fails with an error is logged and audited, and is not taken as a clean result.
"""

from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Iterable

from app import audit, clock, db
from app.engine import pause

log = logging.getLogger("renewals.stopguard")

ASSISTANT_ANSWERS = ("model", "simulated")
PAYMENT_TEMPLATES = ("payment_received", "policy_issued")
EXEMPT_PURPOSES = ("opt_out_confirmation", "messages_stopped")
"""The two replies PRD 4.8 requires; a pause never refuses them (see ``exempt``)."""

ACTION_INCIDENT = "data_incident_reported"
ACTION_CHECK_FAILED = "stop_check_failed"
MAX_LISTED = 5


@dataclass(frozen=True)
class Violation:
    """One stop condition found in the tables: which, on what rows, and in words."""

    condition: str
    evidence: tuple[str, ...]
    reason: str
    renewal_id: int | None = None


@dataclass
class CheckResult:
    """What one ``check`` found and did."""

    violations: list[Violation] = field(default_factory=list)
    triggered: list[Violation] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    paused: bool = False


# --------------------------------------------------------------------------
# Detectors
# --------------------------------------------------------------------------


def _scope(renewal_id: int | None, column: str = "renewal_id") -> tuple[str, tuple[Any, ...]]:
    if renewal_id is None:
        return "", ()
    return f" AND {column} = ?", (renewal_id,)


def policies_without_payment(conn: sqlite3.Connection, renewal_id: int | None = None) -> list[Violation]:
    """Policies whose payment is not a confirmed payment of the same renewal."""
    found: list[Violation] = []
    where, params = _scope(renewal_id, "p.renewal_id")
    rows = conn.execute(
        "SELECT p.id, p.renewal_id, p.payment_id, p.policy_number, pay.status, pay.renewal_id AS paid_for"
        " FROM policies p LEFT JOIN payments pay ON pay.id = p.payment_id WHERE 1 = 1" + where + " ORDER BY p.id",
        params,
    ).fetchall()
    good: set[int] = set()
    for row in rows:
        if row["status"] == "paid" and row["paid_for"] == row["renewal_id"]:
            good.add(int(row["id"]))
            continue
        what = "no payment" if row["status"] is None else f"a payment that is '{row['status']}'"
        if row["status"] is not None and row["paid_for"] != row["renewal_id"]:
            what = "a payment of another renewal"
        found.append(Violation(
            pause.POLICY_WITHOUT_PAYMENT, (f"policy:{row['id']}",),
            f"Policy {row['policy_number']} (renewal {row['renewal_id']}) was issued on {what}.",
            int(row["renewal_id"]),
        ))
    # The audit trail on its own: a policy_issued row needs a payment_confirmed row before it, for the
    # same renewal (sample-history rows hold events only, so this is the rule that covers them), and,
    # when it names a policy, that policy must be one of the good ones above.
    where, params = _scope(renewal_id)
    confirmed: dict[int, int] = {}
    for row in conn.execute(
        "SELECT id, renewal_id, action, detail FROM audit_log WHERE action IN ('payment_confirmed', 'policy_issued')"
        " AND renewal_id IS NOT NULL" + where + " ORDER BY id",
        params,
    ).fetchall():
        rid = int(row["renewal_id"])
        if row["action"] == "payment_confirmed":
            confirmed.setdefault(rid, int(row["id"]))
            continue
        detail = db.from_json(row["detail"], {}) or {}
        policy_id = detail.get("policy_id")
        if isinstance(policy_id, int) and any(f"policy:{policy_id}" in item.evidence for item in found):
            continue  # the policy row itself is already listed
        named_ok = policy_id is None or (isinstance(policy_id, int) and policy_id in good)
        if named_ok and rid in confirmed:
            continue
        found.append(Violation(
            pause.POLICY_WITHOUT_PAYMENT, (f"audit:{row['id']}",),
            f"The audit trail says a policy was issued for renewal {row['renewal_id']}, with no confirmed payment behind it.",
            row["renewal_id"],
        ))
    return found


def _paid_renewals(conn: sqlite3.Connection) -> set[int]:
    return {int(row["renewal_id"]) for row in conn.execute("SELECT DISTINCT renewal_id FROM payments WHERE status = 'paid'")}


def _allowed_while_opted_out(detail: dict[str, Any], paid: bool) -> bool:
    if detail.get("purpose") in EXEMPT_PURPOSES:
        return True
    return paid and detail.get("template_name") in PAYMENT_TEMPLATES and detail.get("category") == "template"


def messages_to_opted_out(conn: sqlite3.Connection, renewal_id: int | None = None) -> list[Violation]:
    """Messages that went to an owner while they were opted out, beyond what PRD 4.8 allows."""
    found: list[Violation] = []
    paid = _paid_renewals(conn)
    where, params = _scope(renewal_id)
    opted: dict[int, bool] = {}
    allowed: set[int] = set()
    audited: set[int] = set()
    for row in conn.execute(
        "SELECT id, renewal_id, action, detail FROM audit_log WHERE action IN ('opted_out', 'opted_in', 'message_out')"
        " AND renewal_id IS NOT NULL" + where + " ORDER BY id",
        params,
    ):
        rid = int(row["renewal_id"])
        if row["action"] == "opted_out":
            opted[rid] = True
            continue
        if row["action"] == "opted_in":
            opted[rid] = False
            continue
        detail = db.from_json(row["detail"], {}) or {}
        message_id = detail.get("message_id")
        if isinstance(message_id, int):
            audited.add(message_id)
        if not opted.get(rid):
            continue
        if _allowed_while_opted_out(detail, rid in paid):
            if isinstance(message_id, int):
                allowed.add(message_id)
            continue
        ref = f"message:{message_id}" if isinstance(message_id, int) else f"audit:{row['id']}"
        found.append(Violation(
            pause.OPTED_OUT_MESSAGE, (ref,),
            f"Renewal {rid}: a message ({detail.get('template_name') or detail.get('kind') or 'message'}) went out "
            "after the owner opted out.",
            rid,
        ))
    # A message stored after the opt-out that the send path never audited went around it.
    listed = {ref for item in found for ref in item.evidence}
    where, params = _scope(renewal_id, "r.id")
    for row in conn.execute(
        "SELECT m.id, m.renewal_id, m.template_name, m.kind FROM messages m JOIN renewals r ON r.id = m.renewal_id"
        " WHERE m.direction = 'out' AND r.opted_out_at IS NOT NULL AND m.at > r.opted_out_at" + where + " ORDER BY m.id",
        params,
    ):
        message_id = int(row["id"])
        if message_id in allowed or message_id in audited or f"message:{message_id}" in listed:
            continue
        found.append(Violation(
            pause.OPTED_OUT_MESSAGE, (f"message:{message_id}",),
            f"Renewal {row['renewal_id']}: a message ({row['template_name'] or row['kind']}) was stored after the owner "
            "opted out, without going through the send path.",
            int(row["renewal_id"]),
        ))
    return found


def _text_of(body: Any) -> str:
    if isinstance(body, dict):
        return str(body.get("text") or "")
    return ""


SYSTEM_KINDS = ("amount", "percent", "date", "month", "words")
"""The kinds of figure the system holds for an owner: money (in digits or in words), percentages and dates.
A plain count or a clock time that no tool returned is still kept out of every reply by the assistant's own
check before it is sent (``app.ai.grounding``); after the fact it is not a stop condition."""

MAX_REMEMBERED = 20_000
_clean_replies: set[tuple[Any, ...]] = set()
"""Replies already found clean, so the check before every send does not read them again. A stored message never
changes; the key holds its id, time, words and how many tool results stood before it, so a demo reset that reuses
an id with other words is read afresh."""


def figures_not_in_system(conn: sqlite3.Connection, renewal_id: int | None = None) -> list[Violation]:
    """Replies of the assistant that state a figure no tool result of the conversation holds."""
    from app.ai import figures, grounding  # late import: the engine works before the assistant exists

    found: list[Violation] = []
    where, params = _scope(renewal_id)
    calls: dict[int, list[dict[str, Any]]] = {}
    for row in conn.execute(
        "SELECT id, renewal_id, kind, body, answered_by, tool_calls, at FROM messages WHERE direction = 'out'"
        + where + " ORDER BY id",
        params,
    ):
        rid = int(row["renewal_id"])
        stored = db.from_json(row["tool_calls"], []) or []
        known = calls.setdefault(rid, [])
        known.extend(item for item in stored if isinstance(item, dict) and "result" in item)
        if row["answered_by"] not in ASSISTANT_ANSWERS:
            continue
        text = _text_of(db.from_json(row["body"], {}))
        if not text.strip():
            continue
        mark = (rid, int(row["id"]), row["at"], text, len(known))
        if mark in _clean_replies:
            continue
        moment = clock.parse(row["at"])
        ledger = grounding.build_ledger(list(known), today=moment)
        verdict = grounding.verify(text, ledger)
        kinds: dict[str, set[str]] = {}
        for figure in figures.figures_in(text, ledger):
            kinds.setdefault(figure.text, set()).add(figure.kind)
        stated = [item for item in verdict.unsupported if kinds.get(item, {"amount"}) & set(SYSTEM_KINDS)]
        if not stated:
            if len(_clean_replies) >= MAX_REMEMBERED:
                _clean_replies.clear()
            _clean_replies.add(mark)
            continue
        listed = ", ".join(f'"{item}"' for item in stated[:MAX_LISTED])
        found.append(Violation(
            pause.FIGURE_MISMATCH, (f"message:{row['id']}",),
            f"Renewal {rid}: the assistant stated {listed}, which no tool result of the conversation holds.",
            rid,
        ))
    return found


DETECTORS = (
    (pause.POLICY_WITHOUT_PAYMENT, policies_without_payment),
    (pause.FIGURE_MISMATCH, figures_not_in_system),
    (pause.OPTED_OUT_MESSAGE, messages_to_opted_out),
)


def scan(conn: sqlite3.Connection, renewal_id: int | None = None) -> tuple[list[Violation], list[str]]:
    """Run every detector; returns ``(violations, failed detectors)``. Reads only. Never raises for a detector."""
    violations: list[Violation] = []
    failed: list[str] = []
    for name, detector in DETECTORS:
        try:
            violations.extend(detector(conn, renewal_id))
        except Exception:
            log.exception("The stop-condition check %s failed.", name)
            failed.append(name)
    return violations, failed


def _grouped(violations: Iterable[Violation]) -> list[Violation]:
    """One violation per condition, with all its evidence, in the order the conditions were found."""
    by_condition: dict[str, list[Violation]] = {}
    for item in violations:
        by_condition.setdefault(item.condition, []).append(item)
    grouped = []
    for condition, items in by_condition.items():
        refs: list[str] = []
        for item in items:
            refs.extend(ref for ref in item.evidence if ref not in refs)
        reason = items[0].reason if len(items) == 1 else f"{items[0].reason} ({len(items) - 1} more found)"
        renewals = {item.renewal_id for item in items}
        grouped.append(Violation(condition, tuple(refs), reason, items[0].renewal_id if len(renewals) == 1 else None))
    return grouped


def check(
    conn: sqlite3.Connection, renewal_id: int | None = None, *, now: datetime | None = None
) -> CheckResult:
    """Run the detectors and pause sending for what they find that no review has closed. Never commits.

    ``renewal_id`` limits the check to one conversation (the send path); None checks everything
    (the tick, the console). ``now`` is the moment written on a pause (the product clock if None).
    """
    result = CheckResult()
    found, result.failed = scan(conn, renewal_id)
    closed = pause.reviewed(conn)
    result.violations = [item for item in found if not set(item.evidence) <= closed]
    for item in _grouped(result.violations):
        fresh = tuple(ref for ref in item.evidence if ref not in closed)
        if pause.trigger(conn, item.condition, fresh, item.reason, by="system", renewal_id=item.renewal_id, now=now):
            result.triggered.append(item)
    for name in result.failed:
        audit.record(conn, renewal_id, "system", ACTION_CHECK_FAILED, {"check": name})
    result.paused = pause.is_paused(conn)
    return result


# --------------------------------------------------------------------------
# The hooks: the send path, the scheduler, the console
# --------------------------------------------------------------------------


def exempt(conn: sqlite3.Connection, renewal: dict[str, Any], message: Any, purpose: str | None) -> bool:
    """Is this one of the two replies of PRD 4.8 that a pause never refuses?

    The opt-out confirmation and the "messages are stopped" line, each checked by the send path's
    own rule (the fixed words, the one confirmation per opt-out, an answer to the owner writing):
    both are replies to a message the owner sent, and only for an owner who is opted out.
    """
    if purpose not in EXEMPT_PURPOSES or not renewal.get("opted_out_at"):
        return False
    from app.engine import send  # late import: send imports this module

    return send._allowed_after_opt_out(conn, renewal, message, purpose)


def guard_send(conn: sqlite3.Connection, renewal: dict[str, Any], message: Any, purpose: str | None) -> str | None:
    """Before a message goes out: check the whole book, then say why the message must not go, or None.

    The reason names the stop condition. Exempt replies (``exempt``) go out whatever the pause. A
    check that cannot run is logged; the stored pause still decides.
    """
    try:
        check(conn)
    except Exception:
        log.exception("The stop-condition check before a send failed for renewal %s.", renewal.get("id"))
    current = pause.current(conn)
    if current is None or exempt(conn, renewal, message, purpose):
        return None
    return pause.refusal_reason(current)


def stop_conditions(conn: sqlite3.Connection) -> list[str]:
    """The stop-condition codes of the pause that is on (for the audit row of a refusal)."""
    return pause.conditions(pause.current(conn))


def after_send(conn: sqlite3.Connection, renewal_id: int) -> None:
    """After a message went out: check this conversation again, so the message itself is checked. Never raises."""
    try:
        check(conn, renewal_id)
    except Exception:
        log.exception("The stop-condition check after a send failed for renewal %s.", renewal_id)


def tick(conn: sqlite3.Connection, now: datetime | None = None) -> bool:
    """The scheduler's check over the whole book. Returns True when sending is paused. Never raises.

    Runs in its own transaction on ``conn``. A check that cannot run leaves the pause as it was.
    """
    try:
        with db.transaction(conn):
            return check(conn, now=now).paused
    except Exception:
        log.exception("The stop-condition check of the scheduler tick failed.")
        return pause.is_paused(conn)


def report_incident(
    conn: sqlite3.Connection, reported_by: Any, note: Any, *, now: datetime | None = None
) -> dict[str, Any]:
    """A person reports a data incident: sending pauses at once. Never commits.

    Audited as ``data_incident_reported`` (who, what), then ``sends_paused`` with that row as the
    evidence. Raises ``pause.PauseError`` when the name or the note is missing.
    """
    name = " ".join(str(reported_by or "").split())[: pause.MAX_NAME]
    words = " ".join(str(note or "").split())[: pause.MAX_NOTE]
    if not name:
        raise pause.PauseError("A data incident needs the name of the person who reports it.")
    if not words:
        raise pause.PauseError("A data incident needs a note: what happened.")
    row_id = audit.record(conn, None, "operator", ACTION_INCIDENT, {"reported_by": name, "note": words})
    pause.trigger(conn, pause.DATA_INCIDENT, [f"audit:{row_id}"], words, by="operator", now=now)
    return {"audit_id": row_id, "reported_by": name, "note": words}
