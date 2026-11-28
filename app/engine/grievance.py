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

# What counts as a complaint is written as accusations and threats, never as bare words, so a word that
# only appears in an ordinary request ("covers fraud", "cheat sheet", "go to court tomorrow") does nothing.
# When in doubt about a threat it is detected; a plain question about the process is not.

# Threats and open anger: always a complaint (unless negated, below).
_STRONG = re.compile(
    r"\b(?:cheat(?:ed|ing|ers?)?(?! sheet)|shikay[ae]t\w*|dhokh?(?:a|e|adhadi|ebaa?z)|thagi|thag(?:ne)?|thie(?:f|ves)|"
    r"looted|lootera|chor (?:company|hai|ho|log)|(?:aap|tum) (?:log )?chor (?:ho|hai|hain|log)|ombudsman|"
    r"consumer (?:court|forum|commission|case|complaint|protection)|legal (?:notice|action)|sue you|"
    r"(?:file|filing|lodge|lodging|register) (?:an |a |the )?fir|fir darj|"
    r"(?:take|taking|drag|dragging) (?:you|u|them|this company)\w* to (?:the )?court|"
    r"(?:will|ll|gonna|going to) (?:go to|file in|approach) (?:the )?court|court jaa?u?n?g[ai]|jaa?unga court)\b"
)
_STRONG_CASED = re.compile(r"\bFIR (?:karunga|karungi|karuga|darj|lodge)\b")
# A regulator or the police named next to a threat. Reading the website or a police report for a theft is not one.
_THREAT_VERB = r"(?:report\w*|complain\w*|escalat\w*|lodg\w*|approach\w*)"
_FUTURE_TAIL = r"(?:report|complain\w*|shikayat)\w*(?: \w+)? \w*(?:unga|ungi|uga)|(?:likh|bhej|jaa?)\w*(?:unga|ungi)"
_THREATENS = re.compile(
    rf"\b{_THREAT_VERB}\b(?: \w+){{0,5}} irdai?\b"
    r"|\b(?:go|going|gonna) to (?:the )?irdai?\b(?! (?:site|website|portal|page))"
    rf"|\b(?:irdai?|police) (?:ko|me|mein|pe|par) (?:{_FUTURE_TAIL})"
    r"|\breport\w* (?:you|u|them|the company|this company|your company|the dealer)\b(?: \w+)? (?:to )?(?:the )?police\b"
)
# The owner speaks of a complaint: "I have a grievance", "I want to file a complaint", "mujhe complaint karni hai".
_ME = r"(?:i|i m|i ll|we|my|mujhe|main|hum|mera|meri)"
_OWN_COMPLAINT = re.compile(
    rf"\b{_ME}\b(?: \w+){{0,4}} (?:complain\w*|grievance)\b|\b(?:this is|ek) (?:a |my )?(?:formal )?complaint\b"
)
_FILE_COMPLAINT = re.compile(r"\b(?:file|lodge|raise|make|register|submit|put in)(?: \w+){0,2} (?:complaint|grievance)\b")
_FIRST_PERSON = re.compile(rf"\b(?:{_ME}|me)\b")
# Fraud words count as an accusation: aimed at someone, said as a clause of its own, or "fraud company".
_AIMED = re.compile(
    r"\b(?:this|it|you|u|ye|yeh|aap|tum|company|dealer|agent|insurer|service)\b(?: \w+){0,3} (?:fraud\w*|scam\w*|fake)\b"
    r"|\b(?:fraud|scam)\w* (?:company|hai|ho|hain|log|agent|dealer)\b"
)
_CLAUSE = re.compile(r"(?:^|[,.!;:\-]\s*)(?:fraud|frauds|scam|fraudsters?)\s*(?:[!.,?]|$)")
_YOU_FRAUD = re.compile(r"\b(?:you|u|aap|tum)\b(?: \w+){0,3} (?:fraud\w*|scam\w*|cheat\w*|thie\w+)")
# A negator right before the word, in the same clause: "no complaints", "not fake", "no cheating", "don't have any
# complaint". A comma or full stop in between ("Refund nahi, fraud") breaks it.
_NEGATED = re.compile(
    r"\b(?:no|not|without|zero|nahi|nahin|never)\b(?: (?:any|a|an|the|real|kind of))? "
    r"(?:complain\w*|grievances?|fraud\w*|scam\w*|fake|cheat\w*)"
    r"|\b(?:complain\w*|grievances?) (?:nahi|nahin)\b|\bnothing to complain\b"
    r"|\b(?:dont|do not|have no) (?:have )?(?:any )?(?:complain\w*|grievances?)"
)
# Questions that only ask. "Why is this a scam", "What a fraud company" and "How dare you" are not among them.
_ASKS = re.compile(
    r"^(?:is|are|am|can|could|does|do|will|would)\b"
    r"|^(?:how (?:do|can|does|to|would|should)|what (?:is|s|are|about)|where|who|which|when)\b"
    r"|^(?:kya (?:ye|yeh|is|isme|this|mera)|kaise)\b"
)
# Hinglish doubt, not accusation: "ye scam toh nahi hai?", "fraud hai kya?".
_DOUBT = re.compile(r"\b(?:scam|fraud\w*|fake)\w* (?:toh|to) nahi\b|\b(?:scam|fraud\w*|fake) (?:hai|ho) (?:kya|na)\b")
_GREETING = re.compile(r"^(?:(?:hi|hello|hey|please|pls|ok|okay) )+")
_GRIEF = re.compile(r"\b(?:took|taken|charged|stole|refund\w*|twice|wapas|paisa|lost)\b")


def _only_asks(raw: str, plain: str) -> bool:
    """A single question about the thing ("Is this a scam?"). A later sentence that airs a grief ("you took my money") ends it."""
    if _DOUBT.search(plain):
        return True
    if _YOU_FRAUD.search(plain):
        return False
    if not _ASKS.match(_GREETING.sub("", plain)):
        return False
    first_end = re.search(r"[.!?]\s+(?=\S)", raw)
    return not (first_end and _GRIEF.search(raw[first_end.end():]))


def is_complaint(text: str | None) -> bool:
    """Does the message use complaint wording (English or Hinglish)? Rules only.

    Threats and anger count; so does an owner who speaks of their own complaint or grievance, and a fraud
    or scam word that is aimed at someone ("this is a scam", "you are frauds", "Refund nahi, fraud"). Nothing
    counts when negated ("no complaints", "not fake"), and a plain question about the process or a product
    ("What is the grievance process?", "Fraud protection add-on available?", "covers fraud and theft") is not
    a complaint. A question mark later in the message never switches the words off.
    """
    raw = " ".join((text or "").lower().replace("'", "").split())
    plain = consent.normalise(text)
    if not plain:
        return False
    if _STRONG_CASED.search(text or ""):
        return True
    raw_clean = _NEGATED.sub(" ", raw)  # the negator is looked for with punctuation kept
    plain = consent.normalise(raw_clean)
    if _STRONG.search(plain) or _THREATENS.search(plain):
        return True
    own = _OWN_COMPLAINT.search(plain) or (_FILE_COMPLAINT.search(plain) and _FIRST_PERSON.search(plain))
    if own:
        return True
    if _AIMED.search(plain) or _CLAUSE.search(raw_clean) or _YOU_FRAUD.search(plain):
        return not _only_asks(raw_clean, plain)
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
    if not conversation.raise_handoff(conn, renewal_id, REASON, actor="owner", message=reply):
        # A person already holds the conversation for another reason: the owner still gets the fixed line.
        from app.engine import send as outbound

        outbound.send(conn, renewal_id, reply)
    if intent == consent.STOP:
        conversation.opt_out(conn, renewal_id, text or "")
    elif intent == consent.CONFIRM and not conversation.offer_opt_out_confirm(conn, renewal_id):
        conversation.opt_out(conn, renewal_id, text or "")  # the card could not be sent: fail safe
    return True
