"""The stop conditions, found in code (RR-25; PRD 11, the pilot's stop conditions).

Three checks run over the stored rows, after the fact, the way an auditor would read them. Each
one says what a correct system never does; a row that shows it is a stop condition, and sending
pauses (``app.engine.pause``) until a reviewer resumes:

* ``policy_without_payment``: a ``policies`` row whose payment is not ``paid`` (or belongs to
  another renewal, or was paid only after the policy was issued), or a ``policy_issued`` audit row with no ``payment_confirmed`` before it for
  that renewal (the sample history of the demo book has both rows, in that order);
* ``figure_mismatch``: a message the assistant sent (``answered_by`` model or simulated) with a
  rupee amount or a percentage that no tool result of that conversation supports. It is the same
  figure check the assistant's drafts pass (``app.ai.grounding.verify``), read again over the
  stored message and every tool call stored up to it. Only amounts and percentages count here:
  not counts, dates, wording or language, which the draft check already holds back;
* ``opted_out_message``: a message to an owner who had opted out at the time, other than the
  replies PRD 4.8 allows (the one confirmation of each opt-out, the fixed "messages are stopped"
  line in answer to the owner writing again, and the receipt and policy templates of a paid
  payment). The time is the place of the message's ``message_out`` audit row among the
  ``opted_out`` and ``opted_in`` rows; a message with no ``message_out`` row did not go through
  the send path, and is placed by its time. An opt-out recorded only in ``renewals.opted_out_at``
  (no audit row, also after an audited START) starts at that time, and every message is placed by its time.

The fourth condition, a data incident, is reported by a person on the console (``app.api.pause``).

When they run:

* on every send: before the message (``refusal``), so a message never follows a violation that
  is already stored, and again after it (``after_send``), so a message that is itself a violation
  pauses everything after it. The payment and opt-out checks read the whole book; the figure
  check, which reads each assistant message again, reads the conversation being sent to;
* on every scheduler tick, and from ``tick()``: all three, over the whole book.

A violation a reviewer has already resumed after is not found again: its rows are listed in
``send_pause_reviewed``. A check that fails with an error is logged and does not block the send;
the next check reads the same rows again. The checks read and never change a row; only the
pause is written, and only when there is something new.
"""

from __future__ import annotations

import hashlib
import logging
import sqlite3
import threading
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app import clock, db
from app.db import from_json
from app.engine import pause

log = logging.getLogger("renewals.stopguard")

ASSISTANT = ("model", "simulated")
"""``messages.answered_by`` of the assistant's replies (Claude, or the rule-based one)."""
FIGURE_KINDS = ("amount", "percent")
"""The figures the check counts (``app.ai.figures.Figure.kind``): rupee amounts and percentages."""


@dataclass(frozen=True)
class Finding:
    """One stop condition and the rows that show it (``{table, id, renewal_id}`` each)."""

    condition: str
    detail: str
    evidence: tuple[dict[str, Any], ...]

    @property
    def keys(self) -> set[str]:
        return {pause.evidence_key(item) for item in self.evidence}


def _evidence(table: str, row_id: Any, renewal_id: Any) -> dict[str, Any]:
    return {"table": table, "id": int(row_id), "renewal_id": int(renewal_id) if renewal_id is not None else None}


def _scope(renewal_id: int | None, column: str = "renewal_id") -> tuple[str, tuple[Any, ...]]:
    return (f" AND {column} = ?", (renewal_id,)) if renewal_id is not None else ("", ())


# --------------------------------------------------------------------------
# 1. A policy issued without a confirmed payment
# --------------------------------------------------------------------------


def policies_without_payment(conn: sqlite3.Connection, renewal_id: int | None = None) -> list[Finding]:
    where, params = _scope(renewal_id, "pol.renewal_id")
    rows = conn.execute(
        "SELECT pol.id, pol.renewal_id, pol.payment_id, pay.status FROM policies pol"
        " LEFT JOIN payments pay ON pay.id = pol.payment_id"
        " WHERE (pay.id IS NULL OR pay.status != 'paid' OR pay.renewal_id != pol.renewal_id)" + where
        + " ORDER BY pol.id",
        params,
    ).fetchall()
    found = [
        Finding(
            "policy_without_payment",
            f"Policy {row['id']} of renewal {row['renewal_id']} has payment {row['payment_id']}, "
            f"which is {row['status'] or 'missing'}, not paid.",
            (_evidence("policies", row["id"], row["renewal_id"]),),
        )
        for row in rows
    ]
    where, params = _scope(renewal_id, "pol.renewal_id")
    rows = conn.execute(
        "SELECT pol.id, pol.renewal_id, pol.payment_id, pol.issued_at, pay.paid_at FROM policies pol"
        " JOIN payments pay ON pay.id = pol.payment_id"
        " WHERE pay.status = 'paid' AND pay.renewal_id = pol.renewal_id" + where + " ORDER BY pol.id",
        params,
    ).fetchall()
    for row in rows:  # gate finding 4: paid, but only after the policy was issued
        issued_at, paid_at = clock.parse(row["issued_at"]), clock.parse(row["paid_at"])
        if issued_at is not None and paid_at is not None and issued_at < paid_at:
            found.append(Finding(
                "policy_without_payment",
                f"Policy {row['id']} of renewal {row['renewal_id']} was issued at {row['issued_at']}, before "
                f"payment {row['payment_id']} was paid ({row['paid_at']}).",
                (_evidence("policies", row["id"], row["renewal_id"]),),
            ))
    where, params = _scope(renewal_id, "issued.renewal_id")
    rows = conn.execute(
        "SELECT issued.id, issued.renewal_id FROM audit_log issued"
        " WHERE issued.action = 'policy_issued'" + where + " AND NOT EXISTS ("
        "SELECT 1 FROM audit_log paid WHERE paid.action = 'payment_confirmed'"
        " AND paid.renewal_id = issued.renewal_id AND paid.id < issued.id) ORDER BY issued.id",
        params,
    ).fetchall()
    found += [
        Finding(
            "policy_without_payment",
            f"Audit row {row['id']} says a policy was issued for renewal {row['renewal_id']}, "
            "with no payment confirmed before it.",
            (_evidence("audit_log", row["id"], row["renewal_id"]),),
        )
        for row in rows
    ]
    return found


# --------------------------------------------------------------------------
# 2. A figure the assistant stated that the system does not hold
# --------------------------------------------------------------------------


def _outbound(conn: sqlite3.Connection, renewal_id: int | None) -> dict[int, list[Any]]:
    """The outbound messages, by renewal, oldest first."""
    where, params = _scope(renewal_id)
    by_renewal: dict[int, list[Any]] = {}
    for row in conn.execute(
        "SELECT id, renewal_id, kind, body, answered_by, template_name, category, tool_calls, at FROM messages"
        " WHERE direction = 'out'" + where + " ORDER BY renewal_id, id",
        params,
    ):
        by_renewal.setdefault(int(row["renewal_id"]), []).append(row)
    return by_renewal


def _text(row: Any) -> str:
    body = from_json(row["body"], {})
    return str(body.get("text") or "") if isinstance(body, dict) else ""


_VERDICTS_MAX = 4096
_verdicts: "OrderedDict[tuple[Any, ...], tuple[str, ...]]" = OrderedDict()
_verdicts_lock = threading.Lock()


def clear_figure_verdicts() -> None:
    """Forget the remembered figure verdicts (RR-137); the next check reads every assistant message again."""
    with _verdicts_lock:
        _verdicts.clear()


def _results(raw: Any) -> list[dict[str, Any]]:
    stored = from_json(raw, []) or []
    return [item for item in stored if isinstance(item, dict) and "result" in item]


def _money_not_held(text: str, calls: list[dict[str, Any]], today: str) -> tuple[str, ...]:
    """The amounts and percentages in ``text`` that no tool result in ``calls`` supports."""
    from app.ai import figures, grounding

    ledger = grounding.build_ledger(calls, today=today)
    money = {item.text for item in figures.figures_in(text, ledger) if item.kind in FIGURE_KINDS}
    return tuple(item for item in grounding.verify(text, ledger).unsupported if item in money) if money else ()


def figures_not_in_system(conn: sqlite3.Connection, renewal_id: int | None = None) -> list[Finding]:
    """Every assistant message that states an amount or a percentage no tool result before it holds.

    RR-137: this ran over every assistant message of the chat before and after each send, so each
    answer made the next turn slower. The verdict on a message is a function of its stored body,
    its date, every tool result stored up to it in that conversation and the settings (the tenant's
    panel and partner name); it is remembered under exactly those, so a message is checked again
    whenever any of them differs (an edited or deleted row, another tenant, a changed setting),
    and the findings are the same as reading every message afresh.
    """
    from app.config import get_settings

    found: list[Finding] = []
    for owner, rows in _outbound(conn, renewal_id).items():
        if not any(row["answered_by"] in ASSISTANT for row in rows):
            continue
        settings = get_settings()
        calls: list[dict[str, Any]] = []
        unread: list[Any] = []  # stored tool calls not parsed yet: only a message not checked before needs them
        history = hashlib.sha256()
        for row in rows:
            raw = row["tool_calls"]
            piece = b"" if raw is None else str(raw).encode("utf-8")
            history.update(b"%d:%d:" % (raw is None, len(piece)) + piece)
            unread.append(raw)
            if row["answered_by"] not in ASSISTANT:
                continue
            today = str(row["at"])[:10]
            key = (settings, row["body"], today, history.digest())
            with _verdicts_lock:
                wrong = _verdicts.get(key)
                if wrong is not None:
                    _verdicts.move_to_end(key)
            if wrong is None:
                for item in unread:
                    calls.extend(_results(item))
                unread.clear()
                text = _text(row)
                wrong = _money_not_held(text, calls, today) if text else ()
                with _verdicts_lock:
                    _verdicts[key] = wrong
                    while len(_verdicts) > _VERDICTS_MAX:
                        _verdicts.popitem(last=False)
            if wrong:
                listed = ", ".join(f'"{item}"' for item in wrong[:5])
                found.append(Finding(
                    "figure_mismatch",
                    f"Message {row['id']} to renewal {owner} states {listed}, which no tool result of that "
                    "conversation holds.",
                    (_evidence("messages", row["id"], owner),),
                ))
    return found


# --------------------------------------------------------------------------
# 3. A message to an owner who had opted out
# --------------------------------------------------------------------------


def _opted_out_renewals(conn: sqlite3.Connection, renewal_id: int | None) -> list[int]:
    if renewal_id is not None:
        return [renewal_id]
    rows = conn.execute(
        "SELECT renewal_id FROM audit_log WHERE action = 'opted_out' AND renewal_id IS NOT NULL"
        " UNION SELECT id FROM renewals WHERE opted_out_at IS NOT NULL"
    ).fetchall()
    return sorted({int(row[0]) for row in rows})


def _unaudited_opt_out(steps: list[Any], opted_out_at: Any) -> bool:
    """Is the owner's opt-out (``opted_out_at``) missing from the audit trail?

    True with no audited step at all, when the last audited step is a START (``opted_in``, which clears
    ``opted_out_at``, so the opt-out came after it), or when ``opted_out_at`` is later than the last step.
    """
    if not steps:
        return True
    last = steps[-1]
    if last["action"] == "opted_in":
        return True
    return not _not_later(opted_out_at, last["at"])


def _not_later(first: Any, second: Any) -> bool:
    """Is the stored time ``first`` at or before ``second``? Read as times, not compared as text."""
    one, two = clock.parse(str(first)), clock.parse(str(second))
    if one is None or two is None:
        return str(first) <= str(second)
    return one <= two


def _fixed_line(renewal: dict[str, Any], text: str, builder: Any) -> bool:
    from app.engine import cards

    return any(builder(renewal, lang).text == text for lang in cards.languages())


def messages_to_opted_out(conn: sqlite3.Connection, renewal_id: int | None = None) -> list[Finding]:
    from app.engine import cards
    from app.engine import send as outbound

    found: list[Finding] = []
    for owner in _opted_out_renewals(conn, renewal_id):
        renewal = outbound.get_renewal(conn, owner)
        if renewal is None:
            continue
        trail = conn.execute(
            "SELECT id, at, action, detail FROM audit_log WHERE renewal_id = ?"
            " AND action IN ('opted_out', 'opted_in', 'message_out') ORDER BY id",
            (owner,),
        ).fetchall()
        steps = [row for row in trail if row["action"] != "message_out"]
        by_time = False
        if not steps and not renewal["opted_out_at"]:
            continue  # never opted out: nothing to check
        if renewal["opted_out_at"] and _unaudited_opt_out(steps, renewal["opted_out_at"]):
            # Opted out now with no audit row for it (gate findings 2 of rounds 1 and 2): the opt-out starts
            # at ``opted_out_at``, and every message is placed by its time, audited or not.
            steps = sorted(
                [*steps, {"id": 0, "at": renewal["opted_out_at"], "action": "opted_out"}],
                key=lambda step: (clock.parse(str(step["at"])) or clock.now(), int(step["id"])),
            )
            by_time = True
        sent = {}
        for row in trail:
            if row["action"] == "message_out":
                detail = from_json(row["detail"], {}) or {}
                if detail.get("message_id") is not None:
                    sent[int(detail["message_id"])] = (row, detail)
        paid = conn.execute(
            "SELECT 1 FROM payments WHERE renewal_id = ? AND status = 'paid'", (owner,)
        ).fetchone() is not None
        messages = conn.execute(
            "SELECT id, direction, body, template_name, category, at FROM messages WHERE renewal_id = ? ORDER BY id",
            (owner,),
        ).fetchall()
        confirmed_since: set[int] = set()  # the opt-outs (audit ids) whose one confirmation has gone
        previous = None
        for message in messages:
            before, previous = previous, message
            if message["direction"] != "out":
                continue
            audited = sent.get(int(message["id"]))
            if audited is not None and not by_time:
                place = int(audited[0]["id"])
                last = next((step for step in reversed(steps) if int(step["id"]) < place), None)
                purpose = audited[1].get("purpose")
            else:  # it did not go through the send path (or the opt-out has no audit row): place it by its time
                last = next((step for step in reversed(steps) if _not_later(step["at"], message["at"])), None)
                purpose = audited[1].get("purpose") if audited is not None else None
            if last is None or last["action"] != "opted_out":
                continue
            text = _text(message)
            if message["template_name"] in outbound.PAYMENT_TEMPLATES and message["category"] == "template" and paid:
                continue
            if purpose == outbound.OPT_OUT_CONFIRMATION and int(last["id"]) not in confirmed_since \
                    and _fixed_line(renewal, text, cards.opt_out_confirmation):
                confirmed_since.add(int(last["id"]))
                continue
            if purpose == outbound.MESSAGES_STOPPED and before is not None and before["direction"] == "in" \
                    and _fixed_line(renewal, text, cards.messages_stopped):
                continue
            found.append(Finding(
                "opted_out_message",
                f"Message {message['id']} went to renewal {owner} after the owner opted out.",
                (_evidence("messages", message["id"], owner),),
            ))
    return found


# --------------------------------------------------------------------------
# Running the checks
# --------------------------------------------------------------------------

DETECTORS = (policies_without_payment, figures_not_in_system, messages_to_opted_out)


def find(conn: sqlite3.Connection, renewal_id: int | None = None) -> list[Finding]:
    """Every stop condition in the stored rows, reviewed or not.

    The payment and opt-out checks always read the whole book (plain queries). The figure check
    reads every assistant message again, so with ``renewal_id`` it reads only that conversation;
    the tick reads them all.
    """
    found = policies_without_payment(conn)
    found += figures_not_in_system(conn, renewal_id)
    found += messages_to_opted_out(conn)
    return found


def check(
    conn: sqlite3.Connection, renewal_id: int | None = None, *, now: datetime | None = None
) -> dict[str, Any] | None:
    """Run the checks and pause for anything new. Returns the pause that holds, or None. Never commits.

    A finding is new when a reviewer has not resumed after its rows and the pause that holds does
    not list them yet. A check that fails is logged and changes nothing.
    """
    from app.engine.send import savepoint

    try:
        found = find(conn, renewal_id)
        if found:
            known = pause.reviewed(conn) | set(pause.evidence_keys(pause.current(conn)))
            fresh = [item for item in found if not item.keys <= known]
            if fresh:
                with savepoint(conn):  # all of it, or none of it
                    known = pause.reviewed(conn) | set(pause.evidence_keys(pause.current(conn)))
                    for item in fresh:
                        if not item.keys <= known:
                            pause.trigger(conn, item.condition, detail=item.detail, evidence=item.evidence, now=now)
                            known |= item.keys
    except Exception:
        log.exception("The stop-condition checks failed; they run again on the next send or tick.")
    return pause.current(conn)


def exempt(conn: sqlite3.Connection, renewal: dict[str, Any], message: Any, purpose: str | None) -> bool:
    """Is this one of the two replies PRD 4.8 owes an owner who opted out, which go out even while paused?

    The opt-out confirmation and the "messages are stopped" line, each checked against the
    database as the send path checks it (the fixed text, and owed now). Nothing else is: not the
    START confirmation, not the receipt or the policy message of a payment.
    """
    from app.engine import send as outbound

    if not renewal.get("opted_out_at") or purpose not in (outbound.OPT_OUT_CONFIRMATION, outbound.MESSAGES_STOPPED):
        return False
    if message.meta.template_name in outbound.PAYMENT_TEMPLATES:
        return False
    return outbound._allowed_after_opt_out(conn, renewal, message, purpose)


def refusal(
    conn: sqlite3.Connection, renewal: dict[str, Any], message: Any, purpose: str | None = None
) -> dict[str, Any] | None:
    """Before a send: run the checks, then say whether this message must be held back.

    Returns ``{reason, stop_conditions}`` while a pause holds and the message is not ``exempt``,
    or None when it may go.
    """
    state = check(conn, int(renewal["id"]))
    if state is None or exempt(conn, renewal, message, purpose):
        return None
    return {"reason": pause.refusal_reason(state), "stop_conditions": pause.conditions_of(state)}


def after_send(conn: sqlite3.Connection, renewal_id: int) -> None:
    """After a send: run the checks for this renewal again, so the message just sent is read too."""
    check(conn, renewal_id)


def tick(now: datetime | None = None) -> dict[str, Any] | None:
    """Run the checks over the whole book on a connection of its own. Returns the pause that holds, or None.

    ``now`` is the time written on a pause it begins (the product's clock when left out).
    """
    conn = db.connect()
    try:
        return check(conn, now=clock.to_ist(now) if now is not None else None)
    finally:
        conn.close()
