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

from app import audit, clock, hd_events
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


# DESIGN. The message is cut into sentences and each sentence into clauses (at , ; and at "and/but/so/because/
# aur/lekin/par"). Every exemption is looked for in the clause of the word it excuses (or, for a threat that
# spans an ultimatum, in its sentence), never in the whole message. A message is a complaint when any clause is.
_CLAUSE_SPLIT = re.compile(r"[,;]|\b(?:and|but|so|because|aur|lekin|par)\b")
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")

# Someone else's trouble is not this company's: "my friend was cheated by another agent", "my bank confirmed it
# was a scam". Another company is not this one: "my previous agent cheated me".
_THIRD = re.compile(
    r"\b(?:neighbou?rs?|friends?|brother|sister|father|mother|uncle|aunty?|cousin|colleague|relative|someone|"
    r"somebody|another|other|bank|police|cyber ?cell)\b"
)
_THIRD_PEOPLE = re.compile(
    r"\b(?:neighbou?rs?|friends?|brother|sister|father|mother|uncle|aunty?|cousin|colleague|relative|someone|somebody)\b"
)
_YOU = re.compile(r"\b(?:you|u|your|yours|aap|aapki|aapka|aapne|tum|tumhari|company|dealer|ria|halley\w*)\b")
_ME_VICTIM = re.compile(r"\b(?:me|us|mujhe|humein|mera|meri)\b")
_OTHER_CO = re.compile(
    r"\b(?:old|previous|former|earlier|last|past)\s+(?:agent|insurer|insurance|company|dealer|broker|garage)\b"
    r"|\bother\s+(?:insurers|insurances|companies|agents|dealers|brokers)\b"
)

# Threats that are a step against us even inside a hypothetical question.
_THREAT_STRICT = re.compile(r"\b(?:sue you|legal notice|against you|take you to)\b")
# Threats of a step: always a complaint (unless negated).
_THREAT = re.compile(
    r"\b(?:shikay[ae]t\w*|"
    r"consumer (?:court|forum|commission|case|complaint|protection)|legal (?:notice|action)|sue you|"
    r"(?:file|filing|lodge|lodging|register)\w* (?:an |a |the )?fir(?: \w+){0,2} (?:against|on) (?:you|u|your|aap|the company|this company|the dealer)|"
    r"fir (?:against|on|par|pe) (?:you|u|your|aap|company|dealer)|"
    r"(?:take|taking|drag|dragging) (?:you|u|them|this company)\w* to (?:the )?court|(?:court|consumer) case (?:karunga|karungi|karuga))\b"
)
# "I will file an FIR": a threat, unless it is the FIR of a claim (an accident, a theft) in the same sentence and
# that sentence does not complain about the claim (pending, stuck, rejected, for months ...).
_FIR_FUTURE = re.compile(r"\b(?:will|going to|gonna) (?:file|lodge)\w* (?:an |a )?fir\b")
# The FIR of a claim needs an event (an accident, a theft). It is not one when what the owner says outside any
# question blames someone or says the claim is stuck: "you keep delaying my claim", "pending 3 months".
_EVENT_WORDS = re.compile(
    r"\b(?:accident|theft|stolen|steal\w*|chori|collision|damaged?|burglary|robbery|break in|was hit|got hit|hit and run|fire|fell)\b"
)
# Something wrong, said in plain words. Used with a subject (the claim, a court threat), never alone.
_NEG_STATE = re.compile(
    r"\b(?:not|no|nahi|nahin|never|nothing|missing|twice|charged|wrong|still|lost|delay\w*|late|pending|stuck|hold|ignor\w*|"
    r"refus\w*|reject\w*|den(?:y|ied)|fail\w*|problem|issue|error|mistake|ages|forever|waiting|slow|months?|weeks?|"
    r"charg\w*|overcharg\w*|debit\w*|deduct\w*|double|extra|cut|"
    r"unpaid|harass\w*|keep|kept)\b"
)
# Something the company did, in the owner's words: "you overcharged me", "aapne ...".
_YOU_DID = re.compile(r"\b(?:you|u) (?:\w+ )?\w+ed\b|\b(?:aapne|tumne)\b")
_CLAIM_WORD = re.compile(r"\bclaims?\b")
_YOU_FAULT = re.compile(r"\b(?:you|your|aap|aapne)\b(?: \w+){0,3} (?:delay\w*|reject\w*|ignor\w*|refus\w*|den(?:y|ied|ying)|not|keep|kept)\b")
_NOBODY_ACTS = re.compile(r"\b(?:no one|nobody|koi nahi)\b(?: \w+){0,2} (?:process\w*|help\w*|settl\w*|respond\w*|answer\w*|call\w*|look\w*)")


def _claim_blamed(told: str) -> bool:
    """Outside any question, the owner says the claim is stuck or someone is failing it."""
    return bool(
        (_CLAIM_WORD.search(told) and _NEG_STATE.search(told)) or _YOU_FAULT.search(told) or _NOBODY_ACTS.search(told)
    )


_OMBUDSMAN = re.compile(r"\bombudsman\b")
_STRONG_CASED = re.compile(r"\bFIR (?:karunga|karungi|karuga|darj|lodge)\b")
# Open anger or an accusation of cheating.
_ANGER = re.compile(
    r"\b(?:cheat(?:ed|ing|ers?|s)?(?! (?:sheet|code|codes))|dhokh?(?:a|e|adhadi|ebaa?z)|thagi|thag(?:ne)?|"
    r"looted|lootera|scammed|scammers?|swindl\w+|defrauded|conned|duped|"
    r"chor (?:company|hai|ho|log)|(?:aap|tum) (?:log )?chor (?:ho|hai|hain|log))\b"
)
# Going to court is a threat unless it is a date in the owner's own life; an ultimatum (a demand and "or"/"if")
# in the same sentence always is one.
_COURT_GO = re.compile(
    r"\b(?:(?:will|gonna|going to|am going to) (?:go to |approach )?(?:the )?(?:consumer )?court|(?:i|we) go to (?:the )?(?:consumer )?court|court jaa?(?:u)?n?g[ai]|jaa?unga court)\b"
)
_DAY_WORDS = re.compile(r"\b(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|tomorrow|today|kal|parso|tonight)\b")
# A matter of the owner's own life: a court date with nothing to do with us.
_OWN_LIFE = re.compile(r"\b(?:hearing|date|land|property|divorce|family|personal|my own|my case|custody)\b")
_ULTIMATUM = re.compile(r"\b(?:or|if|agar|warna|varna|otherwise|unless|else)\b")
_DEMAND = re.compile(r"\b(?:refund\w*|money back|my money|paisa wapas|compensat\w*|settle\w*|resolve\w*|policy)\b")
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
    r"|\b(?:complain\w*|shikayat) irdai? (?:ko|me|mein|pe|par)\b(?: \w+){0,2} \w*(?:unga|ungi)\b"
    r"|\b(?:will|going to|gonna|am going to) report\w* (?:this|you|u|them|the company|this company|the dealer)\b(?: \w+)? to (?:the )?police\b"
    r"|\breport\w* (?:you|u|them|the company|this company|your company|the dealer)\b(?: \w+)? (?:to )?(?:the )?police\b"
)
# The owner speaks of a complaint of their own: "I have a grievance", "I will file a complaint", "complaint karunga".
# "my brother complained" is not theirs.
_OWN_COMPLAINT = re.compile(
    r"\b(?:i|we|mujhe|main|hum|mera|meri)\b(?: \w+){0,4} (?:complain\w*|grievance)\b"
    r"|\bmy (?:own |formal |first |second )?(?:complaints?|grievances?)\b"
    r"|\b(?:this is|ek) (?:a |my )?(?:formal )?complaint\b"
    r"|\b(?:complain\w*|shikayat|grievance)(?: (?!(?:number|id|form|ref)\b)\w+){0,2} \w*(?:unga|ungi)\b"
    r"|\b(?:complain\w*|shikayat|grievance) (?:\w+ )?(?:karna|karni)\b"
    r"|\b(?:complain\w*|shikayat) (?:nahi|nahin) (?!(?:hai|hain|he|h|thanks|thank|dhanyawad|bas|ji)\b)\w+"
)
_FILE_COMPLAINT = re.compile(r"\b(?:file|lodge|raise|make|register|submit|put in)(?: \w+){0,2} (?:complaint|grievance)\b")
_FIRST_PERSON = re.compile(r"\b(?:i|we|my|mujhe|main|hum|mera|meri|me)\b")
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
# A past complaint that is closed ("I complained earlier but it is resolved now"). It stays a complaint when the
# owner disputes it: "you say it is resolved but it is not", "marked resolved without doing anything", "again".
_CLOSED_PAST = re.compile(r"\bcomplained\b|\bcomplaint(?= (?:was|is|got|has been|had been)\b)")
_CLOSED_WORD = re.compile(r"\b(?:resolved|fixed|solved|sorted)\b")
_NEGATORS = re.compile(r"\b(?:not|still|nothing|never|nahi|nahin|without|yet|no)\b")
_DISPUTED_BEFORE = re.compile(r"\b(?:say|says|said|claim|claims|claimed|kehte|bol|marked)\b")
# The owner disputes the closing when the problem is back or nothing was done, not when "still" or "nobody" turns
# up in an unrelated thought ("still happy", "nobody needs to call").
_DISPUTED_AFTER = re.compile(
    r"\b(?:(?:problem|issue|error|charge|bug|thing|it|same \w+|wrong \w+)\b[^.!?]{0,20}?\b(?:back(?! to\b)|again(?! thanks?\b)|"
    r"once more|returned|persist\w*|reappear\w*|showed up|recurr\w*)|came back(?! to\b)|happened again|"
    r"but (?:it|they|the problem|the issue|nothing|nobody|that|this) (?:is |was |has )?(?:not|still|nahi)|but (?:not|nahi)|"
    r"without (?:doing|actually|any)|still (?:not|no|facing|there|pending|broken)|"
    r"nobody (?:answers?|replied|replies|called|calls me|responds?|helped|came)|nahi hua)\b"
)


def _closed_for_real(plain: str) -> bool:
    for found in _CLOSED_WORD.finditer(plain):
        before = " ".join(plain[:found.start()].split()[-4:])
        if not (_NEGATORS.search(before) or _DISPUTED_BEFORE.search(before) or _DISPUTED_AFTER.search(plain)):
            return True
    return False


# Fraud words count as an accusation: aimed at someone, an intensified noun, or said as a clause of its own. A
# fraud call, alert, message or protection add-on is a product or a third party, not an accusation.
_FW = r"(?:fraud\w*|scam\w*|fake)"
# A fraud call, alert, message or protection add-on is a product or a third party, not an accusation. Said to us
# ("your fake message", "you sent me a fake link") it still is one.
_PRODUCT_PHRASE = re.compile(
    r"\b(?:fraud\w*|scam\w*|fake) (?:call|calls|alert|alerts|sms|message|messages|link|links|protection|cover\w*|"
    r"add on|insurance|detection|number|numbers)\b"
)
_AIMED = re.compile(
    rf"\b(?:you|u|ye|yeh|aap|aapne|tum|tumne|company|dealer|agent|insurer|service)\b(?: \w+){{0,3}} {_FW}\b"
    rf"|\b(?:this|that|it)\b(?: \w+){{0,4}} (?:is|are|was|seems|looks|hai) (?:a |an |the |total |pure )?{_FW}\b"
    rf"|\b(?:this|that|it) (?:(?:is |was )?(?:a |an |the |total |pure )?){_FW}\b"
    r"|\b(?:fraud|scam)\w* (?:company|hai|ho|hain|log|agent|dealer|kiya|kia|kar d[i]ya)\b"
    r"|\b(?:total|pure|complete|utter|absolute|big|real|such a|what a)\s+(?:fraud|scam|fraudsters?|cheat\w*)\b"
)
_NOUNS = r"(?:fraud|frauds|fraudsters?|scam|scams|scammers?|cheats|cheaters?|thieves|thief|crooks?)"
_CLAUSE_NOUN = re.compile(rf"^\s*{_NOUNS}\s*[!.?]*\s*$")
_YOU_FRAUD = re.compile(r"\b(?:you|u|aap|tum)\b(?: \w+){0,3} (?:fraud\w*|scam\w*|cheat\w*|thie\w+|crooks?)")
# A doubt the owner holds, or has taken back in the same sentence ("I was worried it is a scam but the policy arrived").
_SUSPECT = re.compile(r"\b(?:worried|thought|feared|afraid|suspected|doubt\w*|wondered|knew)(?: \w+){0,4} (?:scam|fraud|fake)\w*")
_CONFIRMED = re.compile(r"\b(?:was right|were right|turned out|confirmed|now i know|knew it|proved)\b")
_RETRACTED = re.compile(r"\b(?:arrived|came|got it|genuine|relieved|all good|my bad|i was wrong|please renew)\b")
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
)
# "complaint nahi karni": the owner will not complain. "aap meri complaint nahi dal rahe": the company is not taking it.
_OWN_NO_COMPLAINT = re.compile(
    r"\b(?:complain\w*|shikay[ae]t\w*|grievances?) (?:nahi|nahin) (?:kar\w*|dal\w*|likh\w*|de\b|dun\w*)"
)
_COMPANY_ACTS = re.compile(r"\b(?:aap|aapne|tum|tumne|log)\b")


def _strip_own_no_complaint(raw: str) -> str:
    """Remove "complaint nahi karni" (the owner will not complain) but keep "aap meri complaint nahi dal rahe" (the
    company is not taking it). The company is looked for in the same clause only."""
    def keep_or_blank(found: re.Match) -> str:
        start = max(raw.rfind(mark, 0, found.start()) for mark in ",.;!?") + 1
        ends = [i for i in (raw.find(mark, found.end()) for mark in ",.;!?") if i != -1]
        clause = raw[start:min(ends) if ends else len(raw)]
        if _COMPANY_ACTS.search(clause) or re.match(r"\w*\s*(?:rahe|rahi|raha)\b", raw[found.end():found.end() + 12]):
            return found.group(0)
        return " "
    return _OWN_NO_COMPLAINT.sub(keep_or_blank, raw)


# Questions that only ask. "Why is this a scam", "What a fraud company" and "How dare you" are not among them.
_ASKS = re.compile(
    r"^(?:is|are|am|can|could|does|do|will|would)\b(?! not\b)"
    r"|^(?:how (?:do|can|does|to|would|should)|what (?:is|s|are|about|if)|where|who|which|when)\b"
    r"|^(?:kya (?:ye|yeh|is|isme|this|mera|main|mai|hum|ham)|kaise)\b"
)
# A question about how to reach the regulator ("How can I complain to IRDAI?") is a question about a process, not a
# complaint, unless it carries an intent ("I will ..."): that goes to the grievance officer only as a threat.
_INTENT = re.compile(
    r"\b(?:will|going to|gonna|karunga|karungi|dunga|jaunga|jaungi|want to|wish to|have to|am doing|doing it|already|"
    r"how about|what else|then|have (?:complained|reported|written))\b"
)
# "What if I need to complain later?", "can I go to the consumer court if needed?": a hypothetical question.
_HYPOTHETICAL = re.compile(r"\b(?:what if|if (?:needed|required|necessary|i need|i ever|there is a need)|in case|later on|in future|zarurat)\b")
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


def _about_someone_else(clause: str) -> bool:
    """A clause about a third party or another company ("my friend was cheated", "my previous agent cheated me")."""
    if _OTHER_CO.search(clause) and not _YOU.search(clause):
        return True
    return bool(_THIRD.search(clause)) and not _YOU.search(clause) and not _ME_VICTIM.search(clause)


def _clause_accuses(clause: str, question: bool) -> bool:
    """Anger or an accusation in one clause. A cover or claim question is not one, unless it names the owner as
    the victim ("Did the insurer cheat me on the claim?")."""
    c = clause.strip()
    if not c:
        return False
    if _COVER_WORDS.search(c) and question and not _YOU.search(c) and not _ME_VICTIM.search(c):
        return False
    if not (_YOU.search(c) or _ME_VICTIM.search(c)):
        c = _PRODUCT_PHRASE.sub(" ", c)
    if _about_someone_else(c) and not (_ANGER.search(c) and _ME_VICTIM.search(c) and _THIRD.search(c)
                                       and not _OTHER_CO.search(c)):
        return False
    return bool(_ANGER.search(c) or _AIMED.search(c) or _CLAUSE_NOUN.match(c) or _YOU_FRAUD.search(c))


def is_complaint(text: str | None) -> bool:
    """Does the message use complaint wording (English or Hinglish)? Rules only.

    Threats and anger count; so does an owner who speaks of their own complaint or grievance, and a fraud
    or scam word that is aimed at someone ("this is a scam", "you are frauds", "Total fraud!", "Refund nahi,
    fraud"). Every exemption lives in the clause of the word it excuses: negation ("no complaints", "koi
    shikayat nahi"), someone else's trouble or another company ("my friend was cheated", "my previous agent
    cheated me"), a doubt taken back in its sentence, a closed complaint the owner does not dispute, a cover or
    claim question. A plain question about the process or a product ("What is the grievance process?",
    "grievance officer number", "Fraud protection add-on available?") is not a complaint. A question mark
    later in the message never switches the words off.
    """
    fir_hinglish = bool(_STRONG_CASED.search(text or ""))
    raw = _strip_own_no_complaint(_prepare(text))
    raw = _NEGATED.sub(" ", raw)  # the negator is looked for with punctuation kept
    raw = _COMPLAIN_TO_FAMILY.sub(" ", raw)
    plain_all = consent.normalise(raw)
    if not plain_all:
        return False
    if _CLOSED_PAST.search(plain_all) and _closed_for_real(plain_all):
        raw = _CLOSED_PAST.sub(" ", raw)
    raw = _MACHINERY.sub(" ", raw)
    if re.search(r"\bcomplaint\b", plain_all) and re.search(r"\b(?:resolved|fixed|solved|sorted|closed)\b", plain_all) and _DISPUTED_AFTER.search(plain_all):
        return True  # "complaint resolved last month, the wrong charge appeared again"
    previous = ""
    process_asked = False
    other_grief = False
    for sentence in _SENTENCE_SPLIT.split(raw):
        plain = consent.normalise(sentence)
        if not plain:
            continue
        before_this, previous = previous, plain
        question = sentence.rstrip().endswith("?")
        asks_start = bool(_ASKS.match(_GREETING.sub("", plain)))
        # How to reach the regulator ("How can I complain to IRDAI?"): only the regulator rules step aside, every
        # other rule still reads the sentence.
        process_q = (question or asks_start) and not _INTENT.search(plain) and bool(
            re.search(r"\b(?:irdai?|complain(?:s|ing)?|grievances?|shikayat)\b", plain)
        )
        hypothetical = (question or asks_start) and bool(_HYPOTHETICAL.search(plain)) and not _INTENT.search(plain)
        if process_q:
            process_asked = True
        elif _GRIEF.search(plain):
            other_grief = True
        if _THREAT.search(plain):
            if not (hypothetical and not re.search(r"\b(?:you|your|aap)\b", plain)) or _THREAT_STRICT.search(plain):
                return True
        if _OMBUDSMAN.search(plain) and not (process_q or hypothetical):
            return True
        if _THREATENS.search(plain) and not (process_q or hypothetical) \
                and not (_THIRD_PEOPLE.search(plain) and not _YOU.search(plain)):
            return True
        if not (process_q or hypothetical) and (
            _OWN_COMPLAINT.search(plain) or (_FILE_COMPLAINT.search(plain) and _FIRST_PERSON.search(plain))
        ):
            return True
        # an FIR: a threat, unless it is the FIR of the owner's own accident or theft and nobody is blamed
        if _FIR_FUTURE.search(plain) or (fir_hinglish and re.search(r"\bfir\b", plain)):
            parts = [c for c in _CLAUSE_SPLIT.split(sentence) if c.strip()]
            asked = parts[-1] if question and parts else ""
            told = consent.normalise(" ".join(parts[:-1] if asked else parts))
            claim_question = bool(asked and _COVER_WORDS.search(asked))
            if _claim_blamed(told) or not (_EVENT_WORDS.search(told) or claim_question):
                return True
        # going to court: a threat unless it is a date in the owner's own life or a plain errand
        if _COURT_GO.search(plain):
            near = f"{before_this}. {plain}"
            if _ULTIMATUM.search(near) and _DEMAND.search(near) and _ULTIMATUM.search(plain):
                return True
            if _OWN_LIFE.search(plain):
                pass
            elif _NEG_STATE.search(near) or _YOU_DID.search(near) or not _DAY_WORDS.search(plain):
                return True
        # a doubt the owner holds ("I suspected fraud and I was right"): a complaint when it comes with a grief,
        # is aimed at us or turned out true, unless taken back in this sentence
        if _SUSPECT.search(plain) and not _RETRACTED.search(plain) and not _about_someone_else(plain) and (
            _GRIEF.search(plain) or _YOU.search(plain) or _CONFIRMED.search(plain)
        ):
            return True
        text_wo_doubt = plain if not _RETRACTED.search(plain) else _SUSPECT.sub(" ", plain)
        clauses = [c for c in _CLAUSE_SPLIT.split(sentence)]
        last = max((i for i, c in enumerate(clauses) if c.strip()), default=-1)
        accused = False
        whole_cover_question = bool(
            asks_start and _COVER_WORDS.search(plain) and not _YOU.search(plain) and not _ME_VICTIM.search(plain)
        )
        for i, clause in enumerate(clauses):
            if whole_cover_question:
                break
            cp = consent.normalise(clause)
            if _SUSPECT.search(cp) and _RETRACTED.search(plain):
                cp = _SUSPECT.sub(" ", cp)
            asks = bool(_ASKS.match(_GREETING.sub("", cp))) or (question and i == last)
            if _clause_accuses(cp, asks):
                accused = True
                break
        if accused and not _only_asks(sentence, text_wo_doubt):
            return True
        if accused and _only_asks(sentence, text_wo_doubt) and _later_grief(raw, sentence):
            return True
    # "How can I complain to IRDAI? You took my money and sent no policy": the question carries a grief
    return process_asked and other_grief


def _later_grief(raw: str, sentence: str) -> bool:
    """A question about fraud followed by a sentence airing a grief ("Is this a scam? I paid and got nothing")."""
    rest = raw.split(sentence, 1)[-1]
    return bool(rest.strip() and _GRIEF.search(rest))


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
    hd_events.on_grievance_opened(conn, renewal_id, gid, opened)  # X-10: reopens a finished case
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
    if actor == "operator":  # X-10: a person working the complaint handles the case by hand
        hd_events.on_person_action(conn, row["renewal_id"], "takeover", fact=f"grievance:{grievance_id}")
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
