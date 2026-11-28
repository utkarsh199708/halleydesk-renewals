"""Grievances and complaints (RR-75): detection in code, a ticket with a 14-day clock, routing.

The wording is matched by rules here, never by the model. A complaint is not sent to the assistant:
it opens a grievance ticket (due 14 days after it is opened, by the product clock), hands the
conversation to a person (which stops reminders for that owner) and sends one fixed line naming the
grievance officer. If the same message is also a clear STOP, the owner is opted out as well.
"""

from __future__ import annotations

import re
import sqlite3
from datetime import timedelta
from typing import Any

from app import audit, clock
from app.channel import grievance_line
from app.engine import consent
from app.models import OutboundMessage

SLA_DAYS = grievance_line.RESPONSE_DAYS
OPEN, RESOLVED = "open", "resolved"
REASON = "The owner made a complaint. A grievance ticket is open."

# Threats and anger: a complaint even in a question. A missed grievance starts a regulatory clock.
_STRONG = re.compile(
    r"\b(?:cheat(?:ed|ing|s)?|shikay[ae]t\w*|dhok\w*|thagi|thag(?:ne)?|chor|ombudsman|"
    r"consumer (?:court|forum|commission|case|complaint|protection)|legal (?:notice|action)|sue you|"
    r"(?:file|filing|lodge|lodging|register) (?:an |a |the )?(?:fir|case)|fir (?:karunga|karungi|karuga|karenge|darj|lodge)|"
    r"court (?:mein|me|jaunga|jaungi)|case (?:karunga|karungi|karuga))\b"
)
# A body or a person named only next to a threat verb: "report you to IRDA", "irdai mein", "will go to the police".
_THREAT_VERB = r"(?:report\w*|complain\w*|approach\w*|escalat\w*|inform\w*|write|writing|go|going|file|filing|lodge|reach\w*|contact\w*|call\w*|take)"
_BODY = r"(?:irdai?|police|lawyer|advocate|vakil)"
_THREATENS = re.compile(
    rf"\b{_THREAT_VERB}\b(?: \w+){{0,5}} {_BODY}\b|\b{_BODY} (?:mein|me|ko|pe|par|se baat|notice)\b"
)
# Complaint words and fraud words: a complaint unless negated or only asked about.
_WEAK = re.compile(r"\b(?:complain\w*|grievances?|fraud\w*|scam\w*|fake)\b")
_NEGATED = re.compile(
    r"\b(?:no|not|without|zero|nahi|nothing|never|koi nahi)\b(?: \w+){0,3} (?:complain\w*|grievances?|fraud\w*|scam\w*)"
    r"|\b(?:complain\w*|grievances?) (?:nahi|nahin)\b|nothing to complain"
)
_QUESTION = re.compile(r"^(?:is|are|can|could|does|do|will|would|how|what|why|which|where|who|kya|kaise|kaun)\b")
_FIRST_PERSON = re.compile(r"\b(?:i|i m|i ll|me|mujhe|we|hum)\b")


def is_complaint(text: str | None) -> bool:
    """Does the message use complaint wording (English or Hinglish)? Rules only.

    Threats and anger always count. A complaint word or a fraud word counts unless it is negated
    ("no complaints") or the message only asks about it ("What is the grievance process?",
    "Is this a scam?"); a question in which the owner speaks of themselves ("How do I make a
    complaint?") still counts. A question mark later in the message never switches the words off.
    """
    plain = consent.normalise(text)
    if not plain:
        return False
    if _STRONG.search(plain) or _THREATENS.search(plain):
        return True
    if _WEAK.search(plain) and not _NEGATED.search(plain):
        asks_only = bool(_QUESTION.match(plain)) and not _FIRST_PERSON.search(plain)
        return not asks_only
    return False


# --------------------------------------------------------------------------
# The ticket and its clock
# --------------------------------------------------------------------------


class GrievanceConflict(ValueError):
    """The change would leave one owner with two open tickets."""


def _view(row: sqlite3.Row) -> dict[str, Any]:
    due = clock.parse(row["due_at"])
    days_left = (due.date() - clock.today()).days if due else 0
    resolved = row["status"] == RESOLVED
    return {
        "id": row["id"], "renewal_id": row["renewal_id"], "owner_name": row["owner_name"],
        "mobile": row["mobile"], "text": row["complaint_text"], "status": row["status"],
        "opened_at": row["opened_at"], "due_at": row["due_at"], "resolved_at": row["resolved_at"],
        "note": row["note"], "officer_name": row["officer_name"], "officer_email": row["officer_email"],
        "days_left": days_left, "overdue": (not resolved) and days_left < 0,
    }


_SELECT = (
    "SELECT g.*, r.owner_name AS owner_name, r.mobile AS mobile FROM grievances g "
    "JOIN renewals r ON r.id = g.renewal_id"
)


def list_grievances(conn: sqlite3.Connection, *, include_resolved: bool = False) -> list[dict[str, Any]]:
    """Open grievances, the one due first (and the most overdue) at the top, each with ``days_left``."""
    where = "" if include_resolved else f" WHERE g.status = '{OPEN}'"
    rows = conn.execute(f"{_SELECT}{where} ORDER BY g.due_at, g.id").fetchall()
    return [_view(row) for row in rows]


def get_grievance(conn: sqlite3.Connection, grievance_id: int) -> dict[str, Any] | None:
    row = conn.execute(f"{_SELECT} WHERE g.id = ?", (grievance_id,)).fetchone()
    return _view(row) if row else None


def open_grievance(conn: sqlite3.Connection, renewal_id: int, text: str = "") -> int:
    """Open a ticket for a renewal and return its id. Takes ``conn`` and never commits.

    An owner has one open ticket at a time: a second complaint is audited and the open ticket's id returned.
    """
    existing = conn.execute(
        "SELECT id FROM grievances WHERE renewal_id = ? AND status = ?", (renewal_id, OPEN)
    ).fetchone()
    snippet = " ".join(str(text or "").split())[:300]
    if existing:
        audit.record(conn, renewal_id, "owner", "grievance_repeated", {"grievance_id": existing["id"]})
        return int(existing["id"])
    opened = clock.now()
    who = grievance_line.officer()
    cursor = conn.execute(
        "INSERT INTO grievances (renewal_id, complaint_text, status, opened_at, due_at, officer_name, officer_email)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (renewal_id, snippet, OPEN, clock.iso(opened), clock.iso(opened + timedelta(days=SLA_DAYS)),
         who["name"], who["email"]),
    )
    gid = int(cursor.lastrowid)
    audit.record(conn, renewal_id, "owner", "grievance_opened",
                 {"grievance_id": gid, "due_at": clock.iso(opened + timedelta(days=SLA_DAYS)), "officer": who["name"]})
    return gid


def update_grievance(
    conn: sqlite3.Connection, grievance_id: int, *, status: str | None = None, note: str | None = None,
    actor: str = "operator",
) -> bool:
    """Resolve or reopen a ticket and/or set its note. False when there is no such ticket."""
    row = conn.execute("SELECT * FROM grievances WHERE id = ?", (grievance_id,)).fetchone()
    if row is None:
        return False
    if status is not None and status not in (OPEN, RESOLVED):
        raise ValueError("status must be open or resolved")
    new_status = status or row["status"]
    if new_status == OPEN and row["status"] != OPEN and conn.execute(
        "SELECT 1 FROM grievances WHERE renewal_id = ? AND status = ? AND id != ?", (row["renewal_id"], OPEN, grievance_id)
    ).fetchone():
        raise GrievanceConflict("This owner already has another open grievance.")
    new_note = " ".join(note.split())[:500] if note is not None else row["note"]
    resolved_at = clock.iso() if new_status == RESOLVED and row["status"] != RESOLVED else (
        None if new_status == OPEN else row["resolved_at"])
    conn.execute("UPDATE grievances SET status = ?, note = ?, resolved_at = ? WHERE id = ?",
                 (new_status, new_note, resolved_at, grievance_id))
    audit.record(conn, row["renewal_id"], actor, "grievance_updated", {"grievance_id": grievance_id, "status": new_status})
    return True


# --------------------------------------------------------------------------
# The hook the conversation calls
# --------------------------------------------------------------------------


def complaint_reply(renewal: Any, *, pay_link_paused: bool = False) -> OutboundMessage:
    """The one fixed reply to a complaint. Adds the standard "payment link paused" sentence when a link is paused."""
    from app.engine import cards

    text = grievance_line.complaint_received_line()
    if pay_link_paused:
        text = f"{text} {cards.text_for('handoff.pay_paused', cards.language_of(renewal))}"
    return OutboundMessage(kind="text", text=text)


def handle_complaint(conn: sqlite3.Connection, renewal_id: int, text: str | None) -> bool:
    """If ``text`` is a complaint: open the ticket, stop reminders, answer with the fixed line. Never commits.

    Returns True when the message was a complaint (the assistant is then not called). While a person
    already holds the conversation under an open ticket, a further complaint is only audited and stored.
    An unclear stop ("stop it, I will complain") still gets the opt-out confirm card; a clear one opts out.
    An owner who has opted out gets the usual fixed "messages stopped" line (nothing else may be sent after
    an opt-out), and the ticket still opens for the officer.
    """
    if not is_complaint(text):
        return False
    from app.engine import cards, conversation, send as outbound  # late: conversation imports this module

    renewal = conversation._require(conn, renewal_id)
    held = renewal["handled_by"] == "operator" and conn.execute(
        "SELECT 1 FROM grievances WHERE renewal_id = ? AND status = ?", (renewal_id, OPEN)
    ).fetchone()
    open_grievance(conn, renewal_id, text or "")
    intent = consent.opt_out_intent(text)
    if renewal["opted_out_at"]:
        outbound.send(conn, renewal_id, cards.messages_stopped(renewal, cards.language_of(renewal)),
                      purpose=outbound.MESSAGES_STOPPED)
        conversation.raise_handoff(conn, renewal_id, REASON, actor="owner", message=complaint_reply(renewal))
        return True
    if held:
        return True
    paused = conversation._open_payment(conn, renewal) is not None
    reply = complaint_reply(renewal, pay_link_paused=paused)
    if not conversation.raise_handoff(conn, renewal_id, REASON, actor="owner", message=reply):
        outbound.send(conn, renewal_id, reply)  # a person already holds the conversation
    if intent == consent.STOP:
        conversation.opt_out(conn, renewal_id, text or "")
    elif intent == consent.CONFIRM and not conversation.offer_opt_out_confirm(conn, renewal_id):
        conversation.opt_out(conn, renewal_id, text or "")  # the card could not be sent: fail safe
    return True
