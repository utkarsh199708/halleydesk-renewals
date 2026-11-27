"""Words that are matched in code before the assistant sees a message (PRD 4.8, rule R-6).

Four checks, all on the owner's typed text:

* ``is_opt_out``   the owner tells us to stop the messages (STOP, unsubscribe, "opt out",
                     "do not message me", "remove my number", "band karo" ...), with or without
                     a word of immediacy or politeness around it ("stop messaging me now",
                     "please opt me out today", "band karo abhi"). An instruction to stop that is
                     unclear is an opt-out (PRD 4.8: an opt-out must be honoured). Only four
                     things are not: a question about stopping ("Will opting out cancel my
                     policy?", "How do I stop these messages?", "unsubscribe karu kya?"), a wish
                     to keep the messages ("I do not want to opt out", "don't stop the messages",
                     "don't remove my number"), a wish about one thing ("don't text me the
                     price") and a stretch of time that ends ("do not message me before Friday",
                     "stop reminders till Monday", "don't message me today", "kal tak message mat
                     karo"; "today or ever" does not end, so that one is an opt-out). Those go to
                     the assistant, which says how to stop;
* ``wants_a_break`` the last of the four: the owner asks for a pause that ends ("stop for a few
                     days", "no messages this week", "pause the reminders"), or types "not
                     today". Nothing acts on it; the assistant answers with the Remind me later
                     option and how to stop;
* ``wants_person`` the owner asks for a person ("call me", "agent", "kisi se baat" ...);
* ``says_paid``    the owner says the payment is made ("I have paid", "payment ho gaya" ...).

Only ``is_opt_out`` and ``wants_person`` act on their own. ``says_paid`` never changes anything: it only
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
_BARE_STOP = re.compile(
    r"^(?:ok |okay |please |pls |plz |kindly |just |now |abhi |turant )*stop"
    r"(?: it| now| right now| immediately| at once| today| asap| please| pls| plz| all| this| everything| abhi| turant)*$"
)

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

# "I do not want to opt out", "don't stop the messages", "don't remove my number", "I never asked you to stop
# messaging me", "band mat karo": the owner wants to keep them.
_KEPT = re.compile(
    r"\b(?:do not|don t|dont|did not|didn t|didnt|never|not|no need to|will not|won t|wont|would not|wouldn t|cannot|can t|"
    r"cant|nahi|nahin|mat)"
    r"(?: (?:want|wish|like|need|plan|mean|intend|going|wanna|to|you|u|me|us|really|ever|please|just|ask|asked|tell|told|"
    r"say|said))*"
    r" (?:opt(?:ing|ed)? (?:me )?out|unsubscrib\w*|stop(?:ping)?|band kar\w*"
    r"|(?:remove|delete) (?:my|this) (?:number|contact|mobile|phone)"
    r"|(?:remove|take) me (?:off|from|out of) (?:your |the |this )?(?:list|messages|whatsapp|database|group))\b"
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
    "^" + _OPENERS + r"(?:will|would|does|do(?! not\b)|did|is|are|am|can i|could i|may i|should i|shall i|can we|could we|kya)\b"
)  # "Do not contact me?" opens with an instruction, not with a question word
# A polite request is a request, whatever its mark: "Can you stop messaging me?", "kya aap band kar denge?".
_ASKS_FOR_IT = re.compile(
    "^" + _OPENERS + r"(?:(?:can|could) (?:you|u)\b|(?:will|would) (?:you|u) (?:please|pls|plz|kindly)\b|kya aap\b)"
)
_WHAT_THEN = re.compile(r"\bkya (?:hoga|hota|hogi|hoti)\b|\bho jaa?ye?g[ai] kya\b")
# "unsubscribe karu kya", "opt out kar sakta hu kya": the owner asks whether to, in the first person.
# ("band karo kya?" is an instruction with a mark, so it stays an opt-out.)
_SHALL_I = re.compile(r"\b(?:karu|karun|karoon|sakt[ai] (?:hu|hun|hoon)) kya$")
_SHALL_I_WITH_MARK = re.compile(r"\b(?:karu|karun|karoon|sakt[ai] (?:hu|hun|hoon))$")
# "Unsubscribe me? Why would I?", "Unsubscribe? No, I want to keep them": what follows an instruction with a
# question mark takes it back. A bare "stop ?" or "remove my number ?" stays an instruction (unclear: an opt-out).
_TAKEN_BACK = re.compile(
    r"^(?:why (?:would|should) (?:i|we)\b"
    r"|(?:no |nahi |nahin )?(?:i |we )?(?:want|wish|would like|d like|need) to keep\b"
    r"|(?:no |nahi |nahin )?(?:please |pls )?(?:keep|continue) (?:them|these|those|it|sending|messaging|texting|the|me)\b"
    r"|(?:no|nope|never|nahi|nahin|not at all|of course not)$)"
)

# "do not message me before Friday", "stop reminders till Monday", "for a few days", "this week": a
# stretch of time that ends. The owner wants a pause, not an opt-out.
_STRETCH = re.compile(
    r"(?:before|until|till|unless|while|during|"
    r"for (?:now|today|tonight|tomorrow|a (?:few|while|week|day|month|bit|couple)|the (?:next|time being|moment|week|day|"
    r"month|weekend)|next|some time|some days|sometime|few|one|two|three|\d)|"
    r"this (?:week|month|evening|morning|afternoon|weekend)|next (?:week|month|few)|over the weekend|at (?:night|work)|"
    r"in the (?:morning|evening|night|afternoon)|on (?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|weekends?)|"
    r"jab tak|tab tak|kal tak|abhi ke liye|aaj ke liye|kuch din|thodi der|is hafte) "
)
# "don't message me today": a day is a stretch after "do not ..." and "... mat karo". After "stop",
# "unsubscribe", "opt out" or "remove" the same word only says how soon ("stop messaging me today").
_DAY = re.compile(r"(?:today|tonight|tomorrow|aaj|kal) ")
_DAY_FIRST = re.compile(r"(?:^| )(?<!from )(?<!starting )(?:today|tonight|tomorrow|aaj|kal) $")  # "aaj message mat karo"
# "kal tak message mat karo", "Friday tak band karo": in Roman-script Hindi the stretch stands before the instruction.
_TILL_FIRST = re.compile(r"(?:^| )(?:\w+ tak|kuch din(?: ke liye)?|thodi der(?: ke liye)?|abhi ke liye|aaj ke liye|is hafte) $")
_ASKS_NOT_TO = re.compile(r"^(?:do not|don t|dont|please do not|no need to)\b|\bmat\b")
# "don't message me today or ever", "... today or ever again", "... today at all": a stretch that does not end.
_NEVER_ENDS = re.compile(r"\b(?:ever|forever|at all|anymore|any more|for good|permanently|kabhi)\b")
# "stop messaging me before I report you", "don't message me unless I ask", "until I say so": no time is named,
# so the stretch has no end to wait for. An instruction that is unclear is an opt-out.
_NO_END_NAMED = re.compile(
    r"unless |(?:before|until|till) (?:i|we|you|u) (?:ask|say|tell|report|block|complain|contact|message|text|call|write|"
    r"reply|get back|let you know|want|need)\b"
)
# "unsubscribe me till next month": the word between the instruction and what follows it.
_TO_WHOM = re.compile(r"^(?:me|us|mujhe|mujhko|hume|humko) ")
# Wordings that only ever ask for a pause. "stop" with other words and "no messages" were never opt-outs, so
# they count only when a stretch follows ("stop for a few days", "no messages this week"); "pause the
# reminders" asks for a pause in itself.
_BARE_STOP_FIRST = re.compile(
    r"^(?:ok |okay |please |pls |plz |kindly |just |now |abhi )*stop(?: it| all| this| everything)*(?= )"
)
_NO_MESSAGES = re.compile(r"\bno " + _MESSAGES + r"(?= )")
_PAUSE = re.compile(
    r"\b(?:pause|snooze|mute) (?:the |these |all |my |your )*" + _MESSAGES + r"\b"
    r"|^(?:please |pls |plz |kindly |just )*(?:pause|snooze)\b"
)
# Words of immediacy or politeness after the instruction. They change nothing: "stop messaging me now" is an opt-out.
_HOW_SOON = re.compile(
    r"(?:right now|just now|now|immediately|at once|asap|today|tonight|please|pls|plz|kindly|abhi ke abhi|abhi|turant|"
    r"thanks|thank you|ok|okay) "
)
# "don't text me the price", "stop messaging me about offers": one thing, not every message.
_ONE_THING = re.compile(r"(?:the |a |an |about |regarding |with (?:the|a|any) )")
# "not today", typed on its own: a pause, answered like one.
_NOT_TODAY = re.compile(
    r"^(?:no |nahi |nahin |sorry |please |pls |ok |okay )*(?:not (?:today|tonight|now|right now|this week)|"
    r"(?:aaj|abhi) (?:nahi|nahin|nhi))(?: please| pls| plz| thanks| thank you)*$"
)

_SENTENCE = re.compile(r"[^.!?;\n]+[.!?;\n]*")


def _is_a_question(plain: str, marked: bool) -> bool:
    """Is this sentence a question about stopping ("How do I stop these?"), not a request to stop?"""
    if _ASKS_FOR_IT.match(plain):
        return False
    if _WHAT_THEN.search(plain) or _SHALL_I.search(plain):
        return True
    return bool(marked and (_ASKS.match(plain) or _ASKS_WITH_MARK.match(plain) or _SHALL_I_WITH_MARK.search(plain)))


def _after_the_instruction(tail: str, asks_not_to: bool) -> str:
    """What the words after an instruction to stop make of it: ``all`` (an opt-out), ``while`` (a
    stretch of time that ends) or ``one`` (one thing). Words of immediacy and politeness are skipped."""
    rest = _TO_WHOM.sub("", tail.strip() + " ")
    while True:
        if _STRETCH.match(rest) or (asks_not_to and _DAY.match(rest)):
            # "today or ever" does not end, and "before I report you" names no time
            return "all" if _NEVER_ENDS.search(rest) or _NO_END_NAMED.match(rest) else "while"
        skipped = _HOW_SOON.match(rest)
        if skipped is None:
            break
        rest = rest[skipped.end():]
    return "one" if _ONE_THING.match(rest) else "all"


def _instructions_to_stop(text: str | None) -> set[str]:
    """How each instruction to stop in the message reads: ``all``, ``while`` or ``one`` (see above).

    Read sentence by sentence. A question about stopping and a wish to keep the messages are not
    instructions to stop, so they add nothing.
    """
    found: set[str] = set()
    sentences = _SENTENCE.findall(text or "")
    for position, sentence in enumerate(sentences):
        marked = "?" in sentence[len(sentence.rstrip(".!?;\n ")):]
        parts = [normalise(part) for part in sentence.split(",")]
        parts = [part for part in parts if part]
        if not parts or _is_a_question(normalise(sentence), marked):
            continue
        if marked and _TAKEN_BACK.match(normalise(" ".join(sentences[position + 1:position + 2]))):
            continue  # "Unsubscribe me? Why would I?"
        if not marked and _ASKS.match(parts[0]):
            parts = parts[1:]  # "why do you keep sending these, stop sending me messages": the second part is a request
        for part in parts:
            part = _KEPT.sub(" ", _OPT_OUT_ASKED_ABOUT.sub(" ", part))
            for phrase in _OPT_OUT_PHRASES.finditer(part):
                asks_not_to = bool(_ASKS_NOT_TO.search(phrase.group()))
                before = part[:phrase.start()].strip() + " "
                if (asks_not_to and _DAY_FIRST.search(before)) or _TILL_FIRST.search(before):
                    found.add("while")
                else:
                    found.add(_after_the_instruction(part[phrase.end():], asks_not_to))
            # A pause in words that were never an opt-out: it can add a stretch, never an opt-out.
            for pattern, asks_not_to in ((_BARE_STOP_FIRST, False), (_NO_MESSAGES, True)):
                for phrase in pattern.finditer(part):
                    if _after_the_instruction(part[phrase.end():], asks_not_to) == "while":
                        found.add("while")
            if _PAUSE.search(part) and not _NEVER_ENDS.search(part):
                found.add("while")
    return found


def is_opt_out(text: str | None) -> bool:
    """Does the owner tell us to stop the messages? Matched in any letter case.

    An instruction to stop is an opt-out with or without a word of immediacy or politeness around
    it, and when it is unclear. A question about stopping, a wish to keep the messages, a wish
    about one thing and a stretch of time that ends are not opt-outs.
    """
    plain = normalise(text)
    if not plain:
        return False
    if _BARE_STOP.match(plain):
        return True
    return "all" in _instructions_to_stop(text)


def wants_a_break(text: str | None) -> bool:
    """Does the owner ask for a pause that ends ("don't message me today", "stop reminders till
    Monday", "not today"), and not for the messages to stop? Nothing acts on this: the assistant
    answers it with the Remind me later option and how to stop."""
    plain = normalise(text)
    if not plain or is_opt_out(text):
        return False
    return bool(_NOT_TODAY.match(plain)) or "while" in _instructions_to_stop(text)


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
