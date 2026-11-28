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
# Hinglish "fir" means "phir" (then, later), so FIR counts only as "file/lodge an FIR" or typed in capitals.
_STRONG = re.compile(
    r"\b(?:cheat(?:ed|ing|s)?|shikay[ae]t\w*|dhok\w*|thagi|thag(?:ne)?|thie(?:f|ves)|loot(?:ed|ere|era)?|"
    r"chor (?:company|hai|ho|log)|(?:aap|tum|ye|yeh) (?:log )?chor|ombudsman|"
    r"consumer (?:court|forum|commission|case|complaint|protection)|legal (?:notice|action)|sue you|"
    r"(?:file|filing|lodge|lodging|register) (?:an |a |the )?(?:fir|case)|fir darj|"
    r"(?:take|taking|drag|dragging) (?:you|u|them|this company)\w* to (?:the )?court|(?:go|going) to (?:the )?court|"
    r"court (?:mein|me|jaa?unga|jaa?ungi)|case (?:karunga|karungi|karuga))\b"
)
_STRONG_CASED = re.compile(r"\bFIR (?:karunga|karungi|karuga|darj|lodge)\b")
# A regulator or a person named next to a threat verb: "report you to IRDA", "will approach IRDAI".
_THREAT_VERB = r"(?:report\w*|complain\w*|approach\w*|escalat\w*|lodg\w*)"
_FUTURE = r"(?:will|ll|going to|gonna|shall|m going to)"
_THREATENS = re.compile(
    rf"\b{_THREAT_VERB}\b(?: \w+){{0,5}} irdai?\b"
    rf"|\b{_FUTURE} (?:go|write|reach|file|take)\b(?: \w+){{0,5}} irdai?\b"
    r"|\breport\w* (?:you|u|them|the company|this company|your company|the dealer)\b(?: \w+)? (?:to )?(?:the )?police\b"
)
# Complaint words and fraud words: a complaint unless negated or only asked about.
_WEAK = re.compile(r"\b(?:complain\w*|grievances?|fraud\w*|scam\w*|fake)\b")
# A negator right before the word ("no complaints", "not fake", "no cheating"). "No, this is fraud" is not one.
_NEGATED = re.compile(
    r"\b(?:no|not|without|zero|nahi|nahin|never)\b(?: (?:any|a|an|the|real|kind of))? "
    r"(?:complain\w*|grievances?|fraud\w*|scam\w*|fake|cheat\w*)"
    r"|\b(?:complain\w*|grievances?) (?:nahi|nahin)\b|\bnothing to complain\b"
    r"|\b(?:don t|dont|do not|have no) (?:have )?(?:any )?(?:complain\w*|grievances?)"
)
# A scam that happened elsewhere: "I got a scam call yesterday".
_ELSEWHERE = re.compile(
    r"\b(?:got|get|getting|received|receive|had|have|saw|heard)(?: \w+){0,2} (?:scam|fraud|fake|spam)\w* "
    r"(?:calls?|sms|messages?|emails?|mails?|links?|numbers?)\b"
)
# Questions that only ask. "Why is this a scam", "What a fraud company" and "How dare you" are not among them.
_ASKS = re.compile(
    r"^(?:is|are|am|can|could|does|do|will|would)\b"
    r"|^(?:how (?:do|can|does|to|would|should)|what (?:is|s|are|about)|where|who|which|when)\b"
    r"|^(?:kya (?:ye|yeh|is|isme|this|mera)|kaise)\b"
)
_GREETING = re.compile(r"^(?:(?:hi|hello|hey|please|pls|ok|okay) )+")
_FIRST_PERSON = re.compile(r"\b(?:i|i m|i ll|me|mujhe|we|hum)\b")


def is_complaint(text: str | None) -> bool:
    """Does the message use complaint wording (English or Hinglish)? Rules only.

    Threats and anger count, unless negated ("no cheating"). A complaint word or a fraud word counts
    unless it is negated ("no complaints"), happened elsewhere ("I got a scam call") or the message only
    asks about it ("What is the grievance process?", "Is this a scam?"); a question in which the owner
    speaks of themselves ("How do I make a complaint?") still counts. A question mark later in the
    message never switches the words off. When in doubt about a threat, it is detected.
    """
    plain = consent.normalise(text)
    if not plain:
        return False
    if _STRONG_CASED.search(text or ""):
        return True
    plain = _ELSEWHERE.sub(" ", _NEGATED.sub(" ", plain))
    if _STRONG.search(plain) or _THREATENS.search(plain):
        return True
    if _WEAK.search(plain):
        asks_only = bool(_ASKS.match(_GREETING.sub("", plain))) and not _FIRST_PERSON.search(plain)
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


def complaint_reply(renewal: Any, *, pay_link_paused: bool = False, unclear_stop: bool = False) -> OutboundMessage:
    """The one fixed reply to a complaint.

    Adds the standard "payment link paused" sentence when a link is paused. With an unclear stop it leaves out
    "Reminders to you are stopped", so it does not contradict the confirm card that follows.
    """
    from app.engine import cards

    text = grievance_line.complaint_received_line(reminders_stopped=not unclear_stop)
    if pay_link_paused:
        text = f"{text} {cards.text_for('handoff.pay_paused', cards.language_of(renewal))}"
    return OutboundMessage(kind="text", text=text)


def handle_complaint(conn: sqlite3.Connection, renewal_id: int, text: str | None) -> bool:
    """If ``text`` is a complaint: open the ticket, stop reminders, answer with the fixed line. Never commits.

    Returns True when the message was fully handled here (the assistant is then not called). Returns False,
    after the ticket is opened or noted, when the base path should go on: an owner who has opted out (the
    usual fixed "messages stopped" line, nothing else may be sent after an opt-out) and a conversation a
    person already holds under an open ticket (STOP and the confirm card still work and the text is stored,
    rule R-6). An unclear stop ("stop it, I will complain") gets the opt-out confirm card; a clear one opts out.
    """
    if not is_complaint(text):
        return False
    from app.engine import conversation  # late: conversation imports this module

    renewal = conversation._require(conn, renewal_id)
    held = renewal["handled_by"] == "operator" and conn.execute(
        "SELECT 1 FROM grievances WHERE renewal_id = ? AND status = ?", (renewal_id, OPEN)
    ).fetchone()
    open_grievance(conn, renewal_id, text or "")
    if renewal["opted_out_at"] or held:
        return False
    intent = consent.opt_out_intent(text)
    paused = conversation._open_payment(conn, renewal) is not None
    reply = complaint_reply(renewal, pay_link_paused=paused, unclear_stop=intent == consent.CONFIRM)
    conversation.raise_handoff(conn, renewal_id, REASON, actor="owner", message=reply)
    if intent == consent.STOP:
        conversation.opt_out(conn, renewal_id, text or "")
    elif intent == consent.CONFIRM and not conversation.offer_opt_out_confirm(conn, renewal_id):
        conversation.opt_out(conn, renewal_id, text or "")  # the card could not be sent: fail safe
    return True
