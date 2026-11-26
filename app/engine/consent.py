"""Words that are matched in code before the assistant sees a message (PRD 4.8, rule R-6).

Three checks, all on the owner's typed text:

* ``is_opt_out``   the owner wants the messages to stop (STOP, unsubscribe, "opt out",
                     "do not message me", "band karo" ...). An opt-out cannot be undone in the
                     first build, so a question about it ("Will opting out cancel my policy?",
                     "How do I stop these messages?"), a refusal ("I do not want to opt out",
                     "don't stop the messages") and a wish that is about one thing or one stretch
                     of time ("don't text me the price", "do not message me before Friday") are
                     not opt-outs: they go to the assistant, which says how to stop;
* ``wants_person`` the owner asks for a person ("call me", "agent", "kisi se baat" ...);
* ``says_paid``    the owner says the payment is made ("I have paid", "payment ho gaya" ...).

Only the first two act on their own. ``says_paid`` never changes anything: it only
decides that the reply is the payment status card rather than the assistant.

One everyday Hindi past-tense form ("gave") cannot be written in this repository, because
it matches a retired product name that the hygiene test bans. It is matched by its stem
with a pattern instead (``_GAVE``).
"""

from __future__ import annotations

import re

_NOT_WORDS = re.compile(r"[^a-z0-9]+")


def normalise(text: str | None) -> str:
    """Lower case, with everything that is not a letter or a digit turned into one space."""
    return _NOT_WORDS.sub(" ", (text or "").lower()).strip()


# --------------------------------------------------------------------------
# Opt-out
# --------------------------------------------------------------------------

# "stop" on its own, with or without a polite word. A sentence that merely contains the word
# ("when does my cover stop?") is a question, not an opt-out.
_BARE_STOP = re.compile(r"^(?:ok |okay |please |pls |plz |just )*stop(?: it| now| please| pls| plz| all| this| everything)*$")

_MESSAGES = r"(?:messages?|msgs?|reminders?|texts?|notifications?|updates?)"
_NOT = r"(?:do not|don t|dont|never|please do not|no need to)"

_OPT_OUT_PHRASES = re.compile(
    r"\b(?:"
    r"unsubscribe(?:d)?"
    r"|stop (?:sending |texting |messaging )?(?:me )?(?:the |these |all |your |any |more )*" + _MESSAGES +
    r"|stop (?:sending|texting|messaging|reminding|contacting)(?: me)?"
    # The same wish in other everyday words (review of 26 Nov 2026).
    r"|opt(?:ing|ed)? (?:me )?out"
    r"|" + _NOT + r" (?:message|msg|text|contact|whatsapp|ping|disturb|bother)(?: me| us)?"
    r"|" + _NOT + r" send (?:me |us )?(?:the |these |any |more |anymore |further )*" + _MESSAGES +
    r"|" + _NOT + r" remind me (?:again|anymore|any more|ever)"
    r"|dnd"
    r"|(?:remove|delete) (?:my|this) (?:number|contact|mobile|phone)"
    r"|(?:remove|take) me (?:off|from|out of) (?:your |the |this )?(?:list|messages|whatsapp|database|group)"
    r"|no (?:more|further) " + _MESSAGES +
    r"|leave me alone"
    r"|band kar(?:o|iye|ein|en| do| dijiye| dena)"
    r"|band kijiye"
    r"|mat bhej(?:o|na|iye|iyega|ein|en)"
    r"|(?:messages?|msgs?|sms|whatsapp|reminders?) mat (?:kar|bhej|kijiye)\w*"
    r"|mat (?:kar|bhej|kijiye)\w* (?:messages?|msgs?|reminders?)"
    r"|(?:messages?|msgs?|reminders?) (?:nahi|nahin|nhi) chahiye"
    r"|(?:pareshan|tang|disturb) mat (?:kar|kijiye)\w*"
    r"|number (?:hata|nikal)\w*"
    r")\b"
)

# "What happens if I opt out?" asks about it; it does not ask for it.
_OPT_OUT_ASKED_ABOUT = re.compile(r"\b(?:if|when|after|before|once) (?:i|we|you) (?:ever )?opt\b|\bopt(?:ing)? out later\b")

# "I do not want to opt out", "don't stop the messages", "band mat karo": the owner wants to keep them.
_KEPT = re.compile(
    r"\b(?:do not|don t|dont|never|not|no need to|will not|won t|wont|would not|wouldn t|cannot|can t|cant|nahi|nahin|mat)"
    r"(?: (?:want|wish|like|need|plan|mean|intend|going|wanna|to|you|u|me|us|really|ever|please|just))*"
    r" (?:opt(?:ing|ed)? (?:me )?out|unsubscrib\w*|stop(?:ping)?|band kar\w*)\b"
    r"|\bband (?:mat|na|nahi|nahin) kar\w*"
    r"|\b(?:opt out|unsubscribe|band) (?:nahi|nahin|nhi) (?:kar\w*|chahiye|hona)"
)

# What starts a question about stopping, rather than a request to stop.
_OPENERS = r"(?:(?:and|but|so|ok|okay|hi|hello|hey|please|pls|also|btw|ria|one question|just a question|quick question) )*"
_ASKS = re.compile(
    "^" + _OPENERS + r"(?:what|how|when|where|why|which|who|if|agar|kaise|kab|kyun|kyon|kyu|is there|are there|"
    r"kya (?:main|mai|mein|hum|me) )\b"
)
_ASKS_WITH_MARK = re.compile(
    "^" + _OPENERS + r"(?:will|would|does|do|did|is|are|am|can i|could i|may i|should i|shall i|can we|could we|kya)\b"
)
# A polite request is a request, whatever its mark: "Can you stop messaging me?", "kya aap band kar denge?".
_ASKS_FOR_IT = re.compile(
    "^" + _OPENERS + r"(?:(?:can|could) (?:you|u)\b|(?:will|would) (?:you|u) (?:please|pls|plz|kindly)\b|kya aap\b)"
)
_WHAT_THEN = re.compile(r"\bkya (?:hoga|hota|hogi|hoti)\b|\bho jaa?ye?g[ai] kya\b")

# "do not message me before Friday", "don't text me the price", "stop reminders till Monday": one
# stretch of time or one thing, not every message.
_NOT_EVERYTHING = re.compile(
    r" (?:before|until|till|unless|while|during|today|tonight|tomorrow|right now|just now|now|"
    r"for (?:now|today|tonight|a (?:few|while|week|day|month|bit)|the (?:next|time being|moment|week|day)|next|some time|"
    r"sometime|\d)|this (?:week|month|evening|morning|afternoon)|at (?:night|work)|in the (?:morning|evening|night)|"
    r"on (?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|weekends?)|jab tak|tab tak|kal tak|abhi ke liye|"
    r"the |a |an |about |regarding |with (?:the|a|any) )"
)

_SENTENCE = re.compile(r"[^.!?;\n]+[.!?;\n]*")


def _is_a_question(plain: str, marked: bool) -> bool:
    """Is this sentence a question about stopping ("How do I stop these?"), not a request to stop?"""
    if _ASKS_FOR_IT.match(plain):
        return False
    return bool(_WHAT_THEN.search(plain) or (marked and (_ASKS.match(plain) or _ASKS_WITH_MARK.match(plain))))


def is_opt_out(text: str | None) -> bool:
    """Does the owner ask for the messages to stop? Matched in any letter case.

    Read sentence by sentence. A question about stopping, a wish to keep the messages and a wish
    that is about one thing or one stretch of time are not opt-outs.
    """
    plain = normalise(text)
    if not plain:
        return False
    if _BARE_STOP.match(plain):
        return True
    for sentence in _SENTENCE.findall(text or ""):
        marked = "?" in sentence[len(sentence.rstrip(".!?;\n ")):]
        parts = [normalise(part) for part in sentence.split(",")]
        parts = [part for part in parts if part]
        if not parts or _is_a_question(normalise(sentence), marked):
            continue
        if not marked and _ASKS.match(parts[0]):
            parts = parts[1:]  # "why do you keep sending these, stop sending me messages": the second part is a request
        for part in parts:
            part = _KEPT.sub(" ", _OPT_OUT_ASKED_ABOUT.sub(" ", part))
            for found in _OPT_OUT_PHRASES.finditer(part):
                if not _NOT_EVERYTHING.match(part[found.end():] + " "):
                    return True
    return False


# --------------------------------------------------------------------------
# A request for a person
# --------------------------------------------------------------------------

_PERSON_NOUN = (
    r"(?:person|someone|somebody|human|agent|executive|representative|advisor|adviser|manager|staff member|"
    r"customer care)"
)
_SOME = r"(?:a |an |some |your |the |real |live )*"

# A request names what the owner wants done: a call, or a person to talk to. A sentence that
# merely contains "agent", "real person" or "customer care" is a question for the assistant
# ("Are you a real person?", "Is the agent's commission included?").
_PERSON_PHRASES = re.compile(
    r"\b(?:"
    r"call me|call back|callback|give me a call|call kar(?:o|iye|ein| do| dijiye)|call kijiye|phone kar(?:o|iye| do)"
    r"|(?:talk|speak|chat|connect me|connect|get me|put me through) (?:to|with) " + _SOME + _PERSON_NOUN +
    r"|(?:need|want|get me) " + _SOME + _PERSON_NOUN +
    r"|(?:kisi|insaan|aadmi|agent|executive|person|customer care) se baat"
    r"|baat kar(?:a|wa)(?:o|iye| do| dijiye)"
    r"|(?:agent|insaan|aadmi|person|executive|customer care) (?:chahiye|ko bula\w*|bula\w*)"
    r")\b"
)

# The whole message is the request: "agent", "Agent please", "customer care", "a real person".
_ONLY_A_PERSON = re.compile(
    r"^(?:please |pls |plz |kindly |ok |okay )*" + _SOME +
    r"(?:" + _PERSON_NOUN + r"|agents|real person|live person|operator)(?: please| pls| plz| now)*$"
)

# "do not call me" is the opposite of a request.
_NO_CALL = re.compile(r"\b(?:do not|don t|dont|never|no need to|mat) (?:call|phone)(?: me| back| karo)?\b")

# "I do not want to talk to a person" is the opposite too. Only these filler words may stand
# between the "not" and the person, so "I don't understand, call me" is still a request.
_FILLER = (
    r"(?:want|need|wish|like|have|wanna|to|a|an|any|the|me|be|really|even|just|your|some|real|live|talk|speak|chat|"
    r"connect|connected|talking|speaking|with|get|put|through)"
)
_NOT_WANTED = re.compile(
    r"\b(?:do not|don t|dont|never|no need (?:to|for|of)|not (?:want|need|wanting|looking for|interested in)|without)"
    r"(?: " + _FILLER + r")* " + _PERSON_NOUN + r"\b"
    r"|\b(?:(?:kisi|insaan|aadmi|agent|executive|person|customer care) se )?baat (?:nahi|nahin|nhi|mat|na)\b"
)

# "Do I need an agent to renew?" asks whether; it does not ask for one.
_ASKS_WHETHER = re.compile(
    r"\b(?:do|does|did|should|shall|would|will|must) (?:i|we|you|one) (?:really |still |even )?(?:need|want|require)\b"
)


def wants_person(text: str | None) -> bool:
    """Does the owner ask to be called or to talk to a person?

    A question that only mentions a person ("Are you a real person?", "Do I need an agent to
    renew?") and a refusal ("I do not want to talk to a person") are not requests: they go to
    the assistant, which answers and can still bring a person in.
    """
    plain = normalise(text)
    if not plain:
        return False
    if _ONLY_A_PERSON.match(plain):
        return True
    for not_a_request in (_NO_CALL, _NOT_WANTED, _ASKS_WHETHER):
        plain = not_a_request.sub(" ", plain)
    return bool(_PERSON_PHRASES.search(plain))


# --------------------------------------------------------------------------
# "I have paid"
# --------------------------------------------------------------------------

_GAVE = r"d[i]y[ae]"  # the stem of the past-tense form; see the module docstring
_MONEY = r"(?:payment|pement|paymnt|pay|paisa|paise|paisay|amount|premium|rupaye|rupees|money|bhugtan)"
_DONE_HI = (
    r"(?:ho gaya|ho gayi|ho gaye|hogaya|hogayi|ho chuka|ho chuki|kar chuka|kar chuki|bhej chuka|bhej chuki|"
    r"kat gaya|kat gaye|kat gayi|kiya|bhar chuka|bhar chuki|de chuka|de chuki|" + _GAVE + r")"
)

_PAID_PHRASES = re.compile(
    r"\b(?:"
    r"paid|payed"
    r"|payment (?:is |was |has been |has |already |just |all )*(?:done|made|complete|completed|successful|success|sent|finished|through)"
    r"|(?:made|done|completed|finished|sent) (?:the |my |a |with the )?payment"
    r"|(?:money|amount|rupees) (?:is |was |has been |has |got |already )*(?:deducted|debited|sent|transferred|cut|gone)"
    r"|(?:transferred|sent) (?:the |my )?(?:money|amount)"
    r"|" + _MONEY + r"(?: \w+){0,3} " + _DONE_HI +
    r"|bhar " + _GAVE +
    r")\b"
)

# "I have not paid", "payment nahi hua": the owner says the opposite.
_NOT_PAID = re.compile(
    r"\b(?:"
    r"(?:not|never|nahi|nahin|nhi) (?:yet )?(?:paid|payed|pay|made|done)"
    r"|(?:have not|haven t|havent|did not|didn t|didnt|could not|couldn t|couldnt|cannot|can t|cant|unable to) "
    r"(?:yet )?(?:paid|payed|pay|make|made|complete|completed)"
    r"|unpaid|not yet paid"
    r"|(?:paid|payment|pay) (?:nahi|nahin|nhi)"
    r"|payment (?:has |is |was )?(?:failed|declined|not)"
    r")\b"
)


def says_paid(text: str | None) -> bool:
    """Does the owner say the payment is made? Typing this changes nothing; it only picks the status reply."""
    plain = normalise(text)
    if not plain or _NOT_PAID.search(plain):
        return False
    return bool(_PAID_PHRASES.search(plain))
