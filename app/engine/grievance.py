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
# Every rule reads one prepared text: lower case, contractions spelled out ("I'll" is "i will",
# "you're" is "you are", "don't" is "do not"), punctuation kept for the clause checks.

_CONTRACTIONS = (
    (re.compile(r"\b(that|it|this|there|here|what)'s\b"), r"\1 is"),
    (re.compile(r"\bcan't\b"), "can not"), (re.compile(r"\bwon't\b"), "will not"),
    (re.compile(r"n't\b"), " not"), (re.compile(r"'ll\b"), " will"), (re.compile(r"'m\b"), " am"),
    (re.compile(r"'re\b"), " are"), (re.compile(r"'ve\b"), " have"), (re.compile(r"'d\b"), " would"),
    (re.compile(r"\bi ll\b"), "i will"), (re.compile(r"\bim\b"), "i am"), (re.compile(r"\byoure\b"), "you are"),
    (re.compile(r"\b(dont|doesnt|didnt|cant|wont)\b"), " not"),
)


def _prepare(text: str | None) -> str:
    raw = (text or "").lower().replace("’", "'").replace("‘", "'")
    for pattern, replacement in _CONTRACTIONS:
        raw = pattern.sub(replacement, raw)
    return " ".join(raw.split())


# Each exception below is tied to the words it excuses, never to the whole message: it is looked for in the
# same clause as the word (clauses split at , . ; ! ? and at "and/but/so/because/aur/lekin"), or in the exact
# phrase it removes.
_CLAUSE_SPLIT = re.compile(r"[,.;!?]|\b(?:and|but|so|because|aur|lekin|par)\b")

# Someone else's trouble is not this company's: "my friend was cheated by another agent".
_THIRD = re.compile(r"\b(?:neighbou?rs?|friends?|brother|sister|father|mother|uncle|aunty?|cousin|colleague|relative|someone|somebody|another|other)\b")
_YOU = re.compile(r"\b(?:you|u|your|yours|aap|aapki|aapka|aapne|tum|tumhari|company|dealer|ria|halley\w*)\b")
_ME_VICTIM = re.compile(r"\b(?:me|us|mujhe|humein|mera|meri)\b")

# Threats of a step: always a complaint (unless negated).
_THREAT = re.compile(
    r"\b(?:shikay[ae]t\w*|ombudsman|"
    r"consumer (?:court|forum|commission|case|complaint|protection)|legal (?:notice|action)|sue you|"
    r"(?:file|filing|lodge|lodging|register)\w* (?:an |a |the )?fir(?: \w+){0,2} (?:against|on) (?:you|u|your|aap|the company|this company|the dealer)|"
    r"fir (?:against|on|par|pe) (?:you|u|your|aap|company|dealer)|"
    r"(?:take|taking|drag|dragging) (?:you|u|them|this company)\w* to (?:the )?court)\b"
)
# "I will file an FIR": a threat, unless it is the FIR of a claim (an accident, a theft).
_FIR_FUTURE = re.compile(r"\b(?:will|going to|gonna) (?:file|lodge)\w* (?:an |a )?fir\b")
_CLAIM_WORDS = re.compile(r"\b(?:accident|theft|stolen|chori|claim|damage|collision|break|burglary|robbery)\b")
_CLAIM_GRIEVANCE = re.compile(r"\b(?:rejected|denied|refused|no reason|not paid|unpaid|not settled|delay\w*|harass\w*)\b")
_STRONG_CASED = re.compile(r"\bFIR (?:karunga|karungi|karuga|darj|lodge)\b")
# Open anger or an accusation of cheating. Said about someone else, it is not a complaint.
_ANGER = re.compile(
    r"\b(?:cheat(?:ed|ing|ers?|s)?(?! (?:sheet|code|codes))|dhokh?(?:a|e|adhadi|ebaa?z)|thagi|thag(?:ne)?|"
    r"looted|lootera|scammed|scammers?|swindl\w+|defrauded|conned|duped|"
    r"chor (?:company|hai|ho|log)|(?:aap|tum) (?:log )?chor (?:ho|hai|hain|log))\b"
)
# Going to court is a threat unless it is a date in the owner's own life; an ultimatum ("or", "if") always is one.
_COURT_GO = re.compile(
    r"\b(?:(?:will|gonna|going to|am going to) (?:go to |approach )?(?:the )?(?:consumer )?court|court jaa?(?:u)?n?g[ai]|jaa?unga court)\b"
)
_OWN_LIFE = re.compile(
    r"\b(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|tomorrow|today|kal|parso|hearing|date|"
    r"land|property|divorce|family|personal|my own)\b"
)
_ULTIMATUM = re.compile(r"\b(?:or|if|agar|warna|varna|otherwise|unless|else)\b")
# An ultimatum is a demand with a deadline; "call me or send the link" is not one.
_DEMAND = re.compile(
    r"\b(?:refund\w*|money|paisa|paise|wapas|back|reply|respond|resolve\w*|compensat\w*|settle\w*|"
    r"not (?:received|paid|settled|given)|nahi mila|nahi mili)\b"
)
# "My old agent cheated me, that's why I switched to you": the anger is about another company.
_SWITCHED = re.compile(r"\b(?:switched|moved|came|shifted|changed)\b(?: \w+){0,3} to (?:you|your|u)\b")
# A regulator or the police named next to a threat. Reading the website, an IRDAI rule or a police report
# for a theft is not one.
_REG = r"(?:the )?irdai?\b(?! (?:site|website|portal|page|rules?|guidelines?|regulations?))"
_FUTURE_TAIL = (
    r"(?:report|complain\w*|shikay\w*|likh|bhej)\w*(?: \w+){0,2} \w*(?:unga|ungi)\b|(?:likh|bhej|jaa?)(?:unga|ungi)\b"
)
_THREATENS = re.compile(
    rf"\b(?:report\w*(?: \w+){{0,3}} to|complain\w*(?: \w+){{0,3}} to|escalat\w*(?: \w+){{0,3}} to|approach\w*) {_REG}"
    rf"|\b(?:will|am|gonna|going to|would) (?:go and )?(?:write|writing|go|going|reach|escalate)\w*(?: \w+){{0,2}}? (?:to )?{_REG}"
    rf"|\b(?:irdai?|police) (?:ko|me|mein|pe|par) (?:{_FUTURE_TAIL})"
    r"|\birdai?(?: \w+)? jaa?(?:unga|ungi)\b"
    r"|\b(?:will|going to|gonna|am going to) report\w* (?:this|you|u|them|the company|this company|the dealer)\b(?: \w+)? to (?:the )?police\b"
    r"|\breport\w* (?:you|u|them|the company|this company|your company|the dealer)\b(?: \w+)? (?:to )?(?:the )?police\b"
)
# The owner speaks of a complaint of their own: "I have a grievance", "I will file a complaint", "complaint karunga".
_ME = r"(?:i|we|my|mujhe|main|hum|mera|meri)"
_OWN_COMPLAINT = re.compile(
    rf"\b{_ME}\b(?: \w+){{0,4}} (?:complain\w*|grievance)\b|\b(?:this is|ek) (?:a |my )?(?:formal )?complaint\b"
    r"|\b(?:complain\w*|shikayat|grievance)(?: (?!(?:number|id|form|ref)\b)\w+){0,2} \w*(?:unga|ungi)\b"
    r"|\b(?:complain\w*|shikayat|grievance) (?:\w+ )?(?:karna|karni)\b"
    r"|\b(?:complain\w*|shikayat) (?:nahi|nahin) (?!(?:hai|hain|he|h|thanks|thank|dhanyawad|bas|ji|kar\w*|dal\w*|likh\w*|de|dun\w*)\b)\w+"
)
_FILE_COMPLAINT = re.compile(r"\b(?:file|lodge|raise|make|register|submit|put in)(?: \w+){0,2} (?:complaint|grievance)\b")
_FIRST_PERSON = re.compile(rf"\b(?:{_ME}|me)\b")
# Complaining to family is not a complaint: "I complained to my brother about the price".
_COMPLAIN_TO_FAMILY = re.compile(
    r"\bcomplain\w* to (?:my |the )?(?:brother|sister|wife|husband|friend|father|mother|son|daughter|colleague|neighbou?r)\b"
)
# Asking for the machinery of a complaint is not making one: "grievance officer", "complaint form".
_MACHINERY = re.compile(
    r"(?<!\bmy )(?<!\bmeri )(?<!\bmera )(?<!\bour )\b(?:complaints?|grievances?) "
    r"(?:officer|process|procedure|contact|policy|redressal|cell|team|form|portal|link|helpline)\b"
    r"|\bmy (?:complaints?|grievances?) officer\b"
)
# A past complaint that is closed ("I complained earlier but it is resolved now"), unless the closing word is negated.
_CLOSED_PAST = re.compile(r"\bcomplained\b")
_CLOSED_WORD = re.compile(r"\b(?:resolved|fixed|solved|sorted)\b")
_NEGATORS = re.compile(r"\b(?:not|still|nothing|never|nahi|nahin|without|yet|no)\b")


_DISPUTED_BEFORE = re.compile(r"\b(?:say|says|said|claim|claims|claimed|kehte|bol)\b")
_BUT_NOT_AFTER = re.compile(r"\b(?:but|however|though|lekin)\b.*\b(?:not|nahi|nahin|no)\b")


def _closed_for_real(plain: str) -> bool:
    for found in _CLOSED_WORD.finditer(plain):
        before = " ".join(plain[:found.start()].split()[-4:])
        after = " ".join(plain[found.end():].split()[:6])
        if not _NEGATORS.search(before) and not _DISPUTED_BEFORE.search(before) and not _BUT_NOT_AFTER.search(after):
            return True
    return False


# Fraud words count as an accusation: aimed at someone, an intensified noun, or said as a clause of its own.
_AIMED = re.compile(
    r"\b(?:you|u|ye|yeh|aap|aapne|tum|tumne|company|dealer|agent|insurer|service)\b(?: \w+){0,3} (?:fraud\w*|scam\w*|fake)\b"
    r"|\b(?:this|that|it)\b(?: \w+){0,4} (?:is|are|was|seems|looks|hai) (?:a |an |the |total |pure )?(?:fraud|scam|fake)\b"
    r"|\b(?:this|that|it) (?:(?:is |was )?(?:a |an |the |total |pure )?)(?:fraud\w*|scam\w*)\b"
    r"|\b(?:fraud|scam)\w* (?:company|hai|ho|hain|log|agent|dealer|kiya|kia|kar d[i]ya)\b"
    r"|\b(?:total|pure|complete|utter|absolute|big|real|such a|what a)\s+(?:fraud|scam|fraudsters?|cheat\w*)\b"
)
_NOUNS = r"(?:fraud|frauds|fraudsters?|scam|scams|scammers?|cheats|cheaters?|thieves|thief|crooks?)"
_CLAUSE = re.compile(rf"(?:^|[,.!;:\-]\s*){_NOUNS}\s*(?:[!.,?]|$)")
_YOU_FRAUD = re.compile(r"\b(?:you|u|aap|tum)\b(?: \w+){0,3} (?:fraud\w*|scam\w*|cheat\w*|thie\w+|crooks?)")
# A doubt the owner has taken back: "I was worried it is a scam but the policy arrived".
_DOUBT_TAKEN_BACK = re.compile(r"\b(?:worried|thought|feared|afraid|suspected|doubt\w*|wondered)(?: \w+){0,4} (?:scam|fraud|fake)\w*")
_RETRACTED = re.compile(r"\b(?:sorry|thanks|thank you|arrived|received|genuine|please renew|relieved|all good|fine now)\b")
# A doubt that turned out true: "I suspected fraud and I was right".
_CONFIRMED = re.compile(r"\b(?:was right|were right|turned out|confirmed|now i know|knew it|proved)\b")
_FRAUD_WORD = re.compile(r"\b(?:fraud\w*|scam\w*|fake)\b")
# A negator right before the word, in the same clause: "no complaints", "not fake", "no cheating", "koi shikayat
# nahi" (when "nahi" ends the clause or goes with "hai"/"thanks", not when a verb follows). A comma or full stop in
# between ("Refund nahi, fraud") breaks it.
_NAHI_END = r"(?:nahi|nahin)(?=\s+(?:hai|hain|he|h|thanks|thank|dhanyawad|bas|ji)\b|\s*(?:[,.!;?]|$))"
_NEGATED = re.compile(
    r"\b(?:no|not|never|nahi|nahin|without|zero)\b(?: (?:any|a|an|the|real|kind of))? "
    r"(?:complain\w*|grievances?|fraud\w*|scam\w*|fake)"
    r"|\b(?:no|without|zero)\b(?: (?:any|a|an|the))? cheat\w*"
    rf"|\b(?:complain\w*|grievances?|shikay[ae]t\w*|dhokh?a) {_NAHI_END}|\bnothing to complain\b"
    r"|\b(?:do not|have no) (?:have )?(?:any )?(?:complain\w*|grievances?)"
    r"|\b(?:complain\w*|shikay[ae]t\w*|grievances?) (?:nahi|nahin) (?:kar\w*|dal\w*|likh\w*|de\b|dun\w*)"
)
# Questions that only ask. "Why is this a scam", "What a fraud company" and "How dare you" are not among them.
_ASKS = re.compile(
    r"^(?:is|are|am|can|could|does|do|will|would)\b"
    r"|^(?:how (?:do|can|does|to|would|should)|what (?:is|s|are|about)|where|who|which|when)\b"
    r"|^(?:kya (?:ye|yeh|is|isme|this|mera)|kaise)\b"
)
_COVER_WORDS = re.compile(r"\b(?:cover\w*|claims?|insurance)\b")
# Hinglish doubt, not accusation: "ye scam toh nahi hai?", "fraud hai kya?".
_DOUBT = re.compile(r"\b(?:scam|fraud\w*|fake)\w* (?:toh|to) nahi\b|\b(?:scam|fraud\w*|fake) (?:hai|ho) (?:kya|na)\b")
_GREETING = re.compile(r"^(?:(?:hi|hello|hey|please|pls|ok|okay) )+")
_GRIEF = re.compile(
    r"\b(?:took|taken|charged|stole|refund\w*|twice|wapas|paisa|lost|paid|payment|nothing|no policy|not received|"
    r"not get|never|nahi mila|nahi aaya|answer me|reply|respond|jawab)\b|!!"
)


def _only_asks(raw: str, plain: str) -> bool:
    """A single question about the thing ("Is this a scam?"). A later sentence that airs a grief ("I paid and got
    nothing", "Answer me now!!") ends it."""
    if _DOUBT.search(plain):
        return True
    if _YOU_FRAUD.search(plain):
        return False
    if not _ASKS.match(_GREETING.sub("", plain)):
        return False
    first_end = re.search(r"[.!?]\s+(?=\S)", raw)
    return not (first_end and _GRIEF.search(raw[first_end.end():]))


def _angry_at_us(raw: str) -> bool:
    """Anger words, looked at one clause at a time. A clause about someone else is skipped, and so is a clause
    that is only a question about what is covered ("does insurance cover it?")."""
    for sentence in re.split(r"(?<=[.!?])\s+", raw):
        clauses = [c for c in _CLAUSE_SPLIT.split(sentence)]
        last = max((i for i, c in enumerate(clauses) if c.strip()), default=-1)
        for i, clause in enumerate(clauses):
            asks = bool(_ASKS.match(_GREETING.sub("", clause.strip()))) or (sentence.endswith("?") and i == last)
            if _COVER_WORDS.search(clause) and asks and not _YOU.search(clause):
                continue
            if _ANGER.search(clause) and not (
                _THIRD.search(clause) and not _YOU.search(clause) and not _ME_VICTIM.search(clause)
            ):
                return True
    return False


def is_complaint(text: str | None) -> bool:
    """Does the message use complaint wording (English or Hinglish)? Rules only.

    Threats and anger count; so does an owner who speaks of their own complaint or grievance, and a fraud
    or scam word that is aimed at someone ("this is a scam", "you are frauds", "Total fraud!", "Refund nahi,
    fraud"). Nothing counts when negated ("no complaints", "koi shikayat nahi"), when its clause is about
    someone else ("my friend was cheated by another agent"), for a complaint that is closed ("complained
    earlier, resolved now") or when the owner only asks whether a thing is covered. A plain question about
    the process or a product ("What is the grievance process?", "grievance officer number", "Fraud
    protection add-on available?") is not a complaint. A question mark later in the message never switches
    the words off.
    """
    if _STRONG_CASED.search(text or ""):
        return True
    raw = _NEGATED.sub(" ", _prepare(text))  # the negator is looked for with punctuation kept
    raw = _COMPLAIN_TO_FAMILY.sub(" ", raw)
    if _RETRACTED.search(raw) and not _CONFIRMED.search(raw):
        raw = _DOUBT_TAKEN_BACK.sub(" ", raw)
    plain = consent.normalise(raw)
    if not plain:
        return False
    if _CLOSED_PAST.search(plain) and _closed_for_real(plain):
        raw = _CLOSED_PAST.sub(" ", raw)
        plain = _CLOSED_PAST.sub(" ", plain)
    plain = _MACHINERY.sub(" ", plain)
    raw = _MACHINERY.sub(" ", raw)
    if _THREAT.search(plain) or _THREATENS.search(plain):
        return True
    if _FIR_FUTURE.search(plain) and (_CLAIM_GRIEVANCE.search(plain) or not _CLAIM_WORDS.search(plain)):
        return True
    if _COURT_GO.search(plain) and (
        (_ULTIMATUM.search(plain) and _DEMAND.search(plain)) or not _OWN_LIFE.search(plain)
    ):
        return True
    if _OWN_COMPLAINT.search(plain) or (_FILE_COMPLAINT.search(plain) and _FIRST_PERSON.search(plain)):
        return True
    if _CONFIRMED.search(raw) and _FRAUD_WORD.search(plain):
        return True
    if not _SWITCHED.search(raw) and _angry_at_us(raw):
        return True
    if _AIMED.search(plain) or _CLAUSE.search(raw) or _YOU_FRAUD.search(plain):
        return not _only_asks(raw, plain)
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
