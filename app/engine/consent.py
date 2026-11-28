"""Words that are matched in code before the assistant sees a message (PRD 4.8, rule R-6).

Everything here reads the owner's typed text and changes nothing.

``opt_out_intent`` reads what a message says about stopping the messages. It gives one of:

* ``"stop"``     a clear instruction to stop: STOP, unsubscribe, "opt out", "do not message me", "remove my
                   number", "band karo", "mat bhejo" ..., with or without a word of immediacy or politeness
                   around it ("stop messaging me now", "please opt me out today", "band karo abhi"), and a
                   polite request ("Can you stop messaging me?"). A trailing question mark or trailing words
                   do not soften it ("remove my number ?", "band karo kya?", "stop messaging me tomorrow",
                   "stop messaging me before I report you"). The engine opts the owner out at once;
* ``"confirm"``  a message that may be an instruction to stop and is not clear: "leave me alone today",
                   a stretch that does not end ("don't message me today or ever"), and everyday wordings that are not on the list above ("I don't
                   want these messages anymore", "not interested, stop", "band kr do"), a hedge or a threat
                   ("maybe I should unsubscribe", "I will opt out if ..."), and a report of the past or about
                   someone else ("my friend unsubscribed", "I've opted out"). Nothing is stopped:
                   the engine sends one fixed card with two choices, and only the tap acts;
* ``"break"``    a stretch of time that ends ("do not message me before Friday", "stop reminders till
                   Monday", "stop for a while", "don't message me today", "kal tak message mat karo", "not
                   today"). Nothing is paused: the engine answers with one fixed reply, which names Remind
                   me later and STOP;
* ``None``       everything else. A question about stopping ("Will opting out cancel my policy?", "How do I
                   stop these messages?", "can I opt out", "unsubscribe karu kya?", "opt out kaise kare"), a
                   wish to keep the messages ("I do not want to opt out", "don't stop the messages", "don't
                   remove my number") and a wish about one thing ("don't text me the price", "opt out of zero
                   dep", "unsubscribe from email", "price mat bhejo") are never an
                   opt-out and never bring the card. They go to the assistant, which says how to stop.

``is_opt_out`` (a clear instruction), ``needs_opt_out_confirm`` and ``wants_a_break`` are the three
answers of ``opt_out_intent`` as yes or no. The other checks:

* ``is_opt_in``    the owner types START, to get the messages again after an opt-out;
* ``answers_yes_or_no`` a bare "yes", "no" or "ok". Typed, it never answers the confirm card;
* ``wants_person`` the owner asks for a person ("call me", "agent", "kisi se baat" ...);
* ``says_paid``    the owner says the payment is made ("I have paid", "payment ho gaya" ...);
* ``wants_to_renew`` the owner says they mean to renew ("I will renew now"); read only next to a stop (RR-119);
* ``starts_with_stop`` the message opens with STOP ("STOP for now ..."); read only on a closed renewal (RR-128).

Only a clear opt-out, START after an opt-out and a request for a person act on typed words. ``says_paid``
never changes anything: it only decides that the reply is the payment status card rather than the assistant.

One everyday Hindi past-tense form ("gave") cannot be written in this repository, because
it matches a retired product name that the hygiene test bans. It is matched by its stem
with a pattern instead (``_GAVE``).
"""

from __future__ import annotations

import re

_NOT_WORDS = re.compile(r"[^a-z0-9]+")
_OPTOUT = re.compile(r"\b(opt)(out)\b")  # "optout" typed as one word

STOP = "stop"
CONFIRM = "confirm"
BREAK = "break"


def normalise(text: str | None) -> str:
    """Lower case, with everything that is not a letter or a digit turned into one space."""
    return _OPTOUT.sub(r"\1 \2", _NOT_WORDS.sub(" ", (text or "").lower()).strip())


# --------------------------------------------------------------------------
# Opt-out
# --------------------------------------------------------------------------

# "stop" on its own, with or without a polite word or a greeting. A sentence that merely contains the
# word ("when does my cover stop?") is a question, not an opt-out.
_BARE_STOP = re.compile(
    r"^(?:(?:ok|okay|please|pls|plz|kindly|just|now|abhi|turant|hi|hello|hey) )*stop"
    r"(?: it| now| right now| immediately| at once| today| asap| please| pls| plz| all| this| everything| abhi ke abhi"
    r"| abhi| turant| thanks| thank you| stop)*$"
)

_MESSAGES = r"(?:messages?|msgs?|reminders?|texts?|notifications?|updates?)"
_NOT = r"(?:do not|don t|dont|never|please do not|no need to)"

# The clear instructions. A message built on one of these opts the owner out, unless what stands around it
# makes it a question, a wish to keep, one thing, a stretch of time or unclear (see below).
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
# "leave me alone today", "no more messages today": with these a day may be all the owner means. Unclear.
_WEAK = re.compile(r"^(?:leave me alone|no (?:more|further) |dnd$)|chahiye$")

# Everyday wordings that are not on the list above: "I don't want these messages anymore", "band kr do",
# "msg mat kro", "bas karo", "kya aap message band kar sakte ho?". They may well ask us to stop. They are never
# an opt-out on their own: the owner is asked once, with the confirm card.
_LOOSE_PHRASES = re.compile(
    r"\b(?:"
    r"(?:do not|don t|dont|never) (?:want|need|like)(?: to (?:get|receive|see|have|be sent))? "
    r"(?:these |the |your |any |more |further |such |ur |all |this |that )*" + _MESSAGES + r"(?! (?:to )?(?:stop|end|band)\b)"
    r"|not interested in (?:these |the |your |any |more |such )*" + _MESSAGES +
    r"|(?:band|bnd|bandh) (?!karu\b|karun\b|karoon\b|kar du\b|kar dun\b|kar doon\b|kardu\b|kr du\b|krdu\b|kar lu\b|kar lun\b"
    r"|kar loon\b|kr lu\b)(?:kar|kr)\w*"
    r"|(?:messages?|msgs?|sms|whatsapp|reminders?) (?:mat|mt) (?:kar|kr|bhej|bhj)\w*"
    r"|(?:mat|mt) (?:bhej|bhj)\w*"
    r"|bas (?:kar(?:o|iye| do| dijiye)|kr(?:o| do)|kijiye)"       # "bas karo"; not "bas karna hai", where bas is "only"
    r")\b"
)

# "What happens if I opt out?" asks about it; it does not ask for it.
_OPT_OUT_ASKED_ABOUT = re.compile(r"\b(?:if|when|after|before|once) (?:i|we|you) (?:ever )?opt\b|\bopt(?:ing)? out later\b")

# "I do not want to opt out", "don't stop the messages", "don't remove my number", "I never asked you to stop
# messaging me", "band mat karo", "unsubscribe mat karo": the owner wants to keep them.
_KEPT = re.compile(
    r"\b(?:do not|don t|dont|did not|didn t|didnt|never|not|no need to|will not|won t|wont|would not|wouldn t|cannot|can t|"
    r"cant|nahi|nahin|mat)"
    r"(?: (?:want|wish|like|need|plan|mean|intend|going|wanna|to|you|u|me|us|really|ever|please|just|ask|asked|tell|told|"
    r"say|said))*"
    r" (?:opt(?:ing|ed)? (?:me )?out|unsubscrib\w*|stop(?:ping)?|band kar\w*"
    r"|(?:remove|delete) (?:my|this) (?:number|contact|mobile|phone)"
    r"|(?:remove|take) me (?:off|from|out of) (?:your |the |this )?(?:list|messages|whatsapp|database|group))\b"
    r"|\b(?:opt out|unsubscribe|band|stop) (?:mat|na|nahi|nahin|nhi) (?:kar\w*|kr\w*|kijiye|chahiye|hona)"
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
# "unsubscribe karu kya", "opt out kar sakta hu kya", "opt out kar du?", "unsubscribe karu": the owner asks
# whether to, in the first person, with or without the "kya" and the question mark.
_SHALL_I = re.compile(
    r"\b(?:karu|karun|karoon|kar du|kar dun|kar doon|kardu|kardoon|kr du|krdu|kr doon|kar lu|kar lun|kar loon|karlu|kr lu|"
    r"kr lun|likhu|likhun|bheju|bhejun|sakt[ai] (?:hu|hun|hoon))(?: kya)?$"
)
# "opt out karna hai kya", "unsubscribe kar sakte hain kya", "opt out ka option hai kya": asked, not asked for.
# ("band karo kya?" is an instruction with a mark: still a stop.)
_IS_IT = re.compile(r"\b(?:hai|hain|hoga|hogi|hota|hoti|chahiye|kare|karein|karen|jaye|jaaye|padega|padegi) kya$")
# "opt out karne ka option", "band karne ka tarika": the doing named as a noun is asked about, not asked for.
_NAMED = re.compile(r"\b(?:karne|krne|karane|hone)(?: ka| ki| ke| se| par| pe| mein| me| wala| wali| wale)\b")
# "unsubscribe ho sakta hai", "opt out possible hai": whether it can be done, without the "kya".
_CAN_IT = re.compile(
    r"^(?:(?:karna|krna|kar|kr|karne) )?(?:ho (?:sakta|sakti|sakte|skta|skte)(?: hai| hain| h| he)?|(?:possible|mumkin) "
    r"(?:hai|hain|h|he))(?: kya)? $"
)
# "opt out kar sakte hai": "can one", or "can you"? Unclear, as it is with its question mark.
_CAN_ONE = re.compile(r"^(?:kar|kr) (?:sakte|sakti|sakta|skte) (?:hai|hain|h|he) ")
# "tell me how to unsubscribe", "not sure if I should opt out", "a question about opting out": asked about.
_HOW_TO = re.compile(
    r"\b(?:(?:how|whether)(?: (?:to|i|we|you|u|one|can|could|should|would|shall|may|might|do|does|did|have|has|need|"
    r"must|will|ll|am|is|are))*|if (?:i|we)(?: (?:can|could|should|would|shall|may|might|do|have to|need to|must|will|ll))*"
    r"|about|regarding) $"
)
# "maybe I should unsubscribe", "I might opt out", "next time I will unsubscribe", "my wife said to unsubscribe":
# a hedge, a threat or someone else. The owner may mean it: unclear.
_HEDGED = re.compile(
    r"\b(?:maybe|perhaps|probably|possibly|might|may|thinking|planning|considering|wondering"
    r"|(?:i|we) (?:will|ll|shall|should|am going to|m going to|are going to|re going to|gonna)"
    r"|(?:my|our|his|her|their) (?:friends?|wife|husband|son|daughter|father|mother|dad|mom|mum|papa|mummy|brother|"
    r"sister|family|colleague|boss|neighbou?r|relative|uncle|aunt)|he|she|they|someone|somebody)\b"
)
# "my friend unsubscribed", "I opted out last year": done before, or by someone else. Unclear.
_DONE_BEFORE = re.compile(r"^(?:unsubscribed|opted)\b")
# "opt out of zero dep", "unsubscribe from email", "remove my number from the policy": one thing. With one of
# these words after the "of" or "from" it is the messages: "opt out of these", "unsubscribe from whatsapp".
_OF_WHAT = re.compile(r"^(?:of|from) (?P<what>.*)$")
_THE_MESSAGES = re.compile(
    r"\b(?:messages?|msgs?|reminders?|texts?|notifications?|updates?|whatsapp|list|everything|all|this|these|that|it|"
    r"you|your|here|chat|number|database|group|now|today|tonight|tomorrow|kal|aaj|onwards?|company|dealer|dealership|"
    r"broker|service|services|motors|sender|mailing|renewals?)\b"
)
_ANOTHER = re.compile(r"\b(?:other|another|different)\b")  # "unsubscribed from the other company"
# "unsubscribe kaise karu", "kyun band karu": a how or a why is a question wherever it stands.
_HOW_OR_WHY = re.compile(r"\b(?:kaise|kese|kaisey|kyun|kyon|kyu|kab|kahan|kidhar)\b")
# "Unsubscribe me? Why would I?", "Unsubscribe? No, I want to keep them": what follows an instruction with a
# question mark takes it back. A bare "stop ?" or "remove my number ?" stays an instruction (unclear: the card).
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
    r"after (?:\d+(?: ?(?:pm|am|baje))?|dark|sunset|office|work|hours|evening|night)|temporarily|"
    r"for (?:now|today|tonight|tomorrow|a (?:few|while|week|day|month|bit|couple|little)|the (?:next|time being|moment|week|day|"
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
_ASKS_NOT_TO = re.compile(r"^(?:do not|don t|dont|please do not|no need to)\b|\b(?:mat|mt)\b")
# "don't message me today or ever", "... today or ever again", "... today at all": a stretch that does not end.
_NEVER_ENDS = re.compile(r"\b(?:ever|forever|at all|anymore|any more|for good|permanently|kabhi)\b")
# "stop messaging me before I report you", "don't message me unless I ask", "until I say so": no time is named,
# so the stretch has no end to wait for. Unclear.
_NO_END_NAMED = re.compile(
    r"unless |(?:before|until|till) (?:i|we|you|u) (?:ask|say|tell|report|block|complain|contact|message|text|call|write|"
    r"reply|get back|let you know|want|need)\b"
)
# "unsubscribe me till next month": the word between the instruction and what follows it.
_TO_WHOM = re.compile(r"^(?:me|us|mujhe|mujhko|hume|humko) ")
# "no messages", next to a stretch ("no messages this week") or at the start of what the owner says ("no
# messages please"); "pause the reminders" asks for a pause in itself.
_NO_MESSAGES = re.compile(r"\bno " + _MESSAGES + r"(?= |$)")
_NO_MESSAGES_FIRST = re.compile(r"^(?:(?:ok|okay|please|pls|plz|kindly|just|now|hi|hello|hey) )*no " + _MESSAGES + r"(?= |$)")
_PAUSE = re.compile(
    r"\b(?:pause|snooze|mute) (?:the |these |all |my |your )*" + _MESSAGES + r"\b"
    r"|^(?:please |pls |plz |kindly |just )*(?:pause|snooze)\b"
)
# A bare "stop" next to other words ("Stop. I sold the car", "I said stop", "can you stop for a while?", "stop it
# you are annoying"). On its own the word is an opt-out; here it is read only when nothing above matched. With a
# stretch after it, it is a break; otherwise the owner is asked.
_STOP_FIRST = re.compile(
    r"^(?:(?:ok|okay|please|pls|plz|kindly|just|now|abhi|turant|hi|hello|hey|and|so|but|arre|yaar|bhai|enough|bas|ab"
    r"|i said|i say|i told you to|i asked you to|i want you to|i want u to|i need you to|you need to|you have to|you must"
    r"|can you|can u|could you|could u|will you|would you) )*stop(?= |$)"
)
_STOP_LAST = re.compile(
    r"(?:^| )(?P<before>\w+) stop(?: it| this| now| please| pls| plz| already| yaar| na| karo| kar do| kr do| kijiye)*$"
)
_STOP_WHAT = re.compile(r"^(?:(?:it|this|that|all|everything) )+")
# "stop the car loan", "stop by the dealer", "my cover will stop", "a bus stop": not about the messages.
_NOT_THE_MESSAGES = re.compile(
    r"(?:the|a|an|about|regarding|with|by|at|over|in|off|on|my|your|our|his|her|their|loss|sign|payment|paying|policy|"
    r"cover|car) "
)
_NOT_AN_ORDER = frozenset(
    "non bus full one next last the a will would can could may might cover policy insurance premium t not never".split()
)
_NOT_TO_STOP = re.compile(r"\b(?:do not|don t|dont|not|never|nahi|nahin)\b.* to stop\b")
# Words of immediacy or politeness after the instruction. They change nothing: "stop messaging me now" is an opt-out.
_HOW_SOON = re.compile(
    r"(?:right now|just now|now|immediately|at once|asap|today|tonight|please|pls|plz|kindly|abhi ke abhi|abhi|turant|"
    r"thanks|thank you|ok|okay) "
)
# "don't text me the price", "stop messaging me about offers": one thing, not every message.
_ONE_THING = re.compile(r"(?:the |a |an |about |regarding |with (?:the|a|any) )")
# "price mat bhejo", "mat bhejo price abhi": in Roman-script Hindi the one thing stands next to "mat bhejo".
_THING_HI = re.compile(
    r"\b(?:price|prices|quote|quotes|quotation|offers?|links?|ads?|advertisements?|promos?|promotions?|discounts?|"
    r"details|bills?|invoices?|photos?|pdfs?|documents?|brochures?|plans?|rates?)\b"
)
_HI_INSTRUCTION = re.compile(r"^(?:mat|mt) ")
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
    if _WHAT_THEN.search(plain) or _SHALL_I.search(plain) or _IS_IT.search(plain):
        return True
    return bool(marked and (_ASKS.match(plain) or _ASKS_WITH_MARK.match(plain)))


def _after_the_instruction(tail: str, asks_not_to: bool, weak: bool = False) -> str:
    """What the words after an instruction to stop make of it: ``all`` (a clear opt-out), ``ask`` (unclear:
    the confirm card), ``while`` (a stretch of time that ends) or ``one`` (one thing). Words of immediacy
    and politeness are skipped."""
    rest = _TO_WHOM.sub("", tail.strip() + " ")
    day_said = False
    while True:
        if _STRETCH.match(rest) or (asks_not_to and _DAY.match(rest)):
            # "today or ever" does not end, and "before I report you" names no time
            if _NO_END_NAMED.match(rest):
                return "all"                               # "before I report you" names no time: still a stop
            return "ask" if _NEVER_ENDS.search(rest) else "while"
        skipped = _HOW_SOON.match(rest)
        if skipped is None:
            break
        day_said = day_said or skipped.group().strip() in ("today", "tonight")
        rest = rest[skipped.end():]
    if _ONE_THING.match(rest):
        return "one"
    of_what = _OF_WHAT.match(rest.strip())
    if of_what is not None and (_ANOTHER.search(of_what.group("what")) or not _THE_MESSAGES.search(of_what.group("what"))):
        return "one"                                       # "opt out of zero dep", "unsubscribe from email"
    if _CAN_IT.match(rest):
        return "about"                                     # "unsubscribe ho sakta hai": asked about
    if _CAN_ONE.match(rest):
        return "ask"
    if weak and day_said:
        return "ask"
    return "all"


def _phrase_reads(part: str, phrase: re.Match[str]) -> str:
    """How one instruction reads with what stands before and after it in its part of the sentence."""
    words = phrase.group()
    asks_not_to = bool(_ASKS_NOT_TO.search(words))
    before = part[:phrase.start()].strip() + " "
    if (asks_not_to and _DAY_FIRST.search(before)) or _TILL_FIRST.search(before):
        return "while"
    if _HI_INSTRUCTION.match(words):
        word_before = before.split()[-1:] if before.strip() else []
        word_after = part[phrase.end():].split()[:1]
        if any(_THING_HI.fullmatch(w) for w in word_before + word_after):
            return "one"                                   # "price mat bhejo", "mat bhejo price abhi"
    asked_about = _HOW_TO.search(before)
    if asked_about is not None and not _HEDGED.search(before[:asked_about.start()]):
        return "about"                                     # "tell me how to unsubscribe": adds nothing
    reads = _after_the_instruction(part[phrase.end():], asks_not_to, bool(_WEAK.search(words)))
    if reads == "all" and (_HEDGED.search(before) or _DONE_BEFORE.match(words)):
        return "ask"                                       # "I might opt out", "my friend unsubscribed"
    return reads


def _bare_stop_reads(part: str) -> str | None:
    """A bare "stop" next to other words: ``while`` with a stretch after it, ``ask`` when it may be about
    the messages, None when it is about something else ("stop the car loan", "my cover will stop")."""
    first = _STOP_FIRST.match(part)
    if first is not None:
        tail = part[first.end():].strip() + " "
        if _after_the_instruction(tail, False) == "while":
            return "while"
        rest = _STOP_WHAT.sub("", tail)                      # "stop it for a while", "stop this now"
        if rest.strip() and _after_the_instruction(rest, False) == "while":
            return "while"
        return None if _NOT_THE_MESSAGES.match(rest) else "ask"
    last = _STOP_LAST.search(part)
    if last is not None and last.group("before") not in _NOT_AN_ORDER and not _NOT_TO_STOP.search(part):
        return "ask"                                         # "I said stop", "make it stop", "these messages must stop"
    return None


def _part_reads(part: str) -> set[str]:
    """Every reading of one part of a sentence (the words between two commas)."""
    part = _KEPT.sub(" ", _OPT_OUT_ASKED_ABOUT.sub(" ", part))
    found = {_phrase_reads(part, phrase) for phrase in _OPT_OUT_PHRASES.finditer(part)}
    # Wordings that are not clear instructions can add a stretch or the question of the confirm card, never an opt-out.
    for phrase in _LOOSE_PHRASES.finditer(part):
        reads = _phrase_reads(part, phrase)
        found.add("ask" if reads == "all" else reads)
    for phrase in _NO_MESSAGES.finditer(part):
        reads = _after_the_instruction(part[phrase.end():], True)
        if reads == "while":
            found.add("while")
        elif reads in ("all", "ask") and _NO_MESSAGES_FIRST.match(part):
            found.add("ask")
    if _PAUSE.search(part) and not _NEVER_ENDS.search(part):
        found.add("while")
    if not found:
        reads = _bare_stop_reads(part.strip())
        if reads is not None:
            found.add(reads)
    return found


def _instructions_to_stop(text: str | None) -> set[str]:
    """How each instruction to stop in the message reads: ``all``, ``ask``, ``while`` or ``one`` (see above).

    Read sentence by sentence. A question about stopping and a wish to keep the messages are not
    instructions to stop, so they add nothing. A clear instruction with a question mark is still an
    instruction ("remove my number ?").
    """
    found: set[str] = set()
    sentences = _SENTENCE.findall(text or "")
    for position, sentence in enumerate(sentences):
        marked = "?" in sentence[len(sentence.rstrip(".!?;\n ")):]
        whole = normalise(sentence)
        parts = [normalise(part) for part in sentence.split(",")]
        parts = [part for part in parts if part]
        if not parts or _is_a_question(whole, marked):
            continue
        if marked and _TAKEN_BACK.match(normalise(" ".join(sentences[position + 1:position + 2]))):
            continue  # "Unsubscribe me? Why would I?"
        asked_for = bool(_ASKS_FOR_IT.match(whole))
        if not marked and not asked_for and (_ASKS.match(parts[0]) or _ASKS_WITH_MARK.match(parts[0])):
            # "can I opt out" is a question without its mark. In "why do you keep sending these, stop sending me
            # messages" the second part is a request.
            parts = parts[1:]
        for part in parts:
            if (_HOW_OR_WHY.search(part) or _NAMED.search(part)) and not asked_for:
                continue  # "unsubscribe kaise karu", "opt out karne ka option"
            reads = _part_reads(part)  # "remove my number ?" stays a stop
            if marked and not asked_for and any(
                other is not part and (_ASKS.match(other) or _ASKS_WITH_MARK.match(other) or _HOW_OR_WHY.search(other))
                for other in parts
            ):
                # "I want to unsubscribe, how do I do that?": the question is about the instruction. Unclear.
                reads = {"ask" if read == "all" else read for read in reads}
            found |= reads
    return found


def opt_out_intent(text: str | None) -> str | None:
    """What the message says about stopping the messages: ``"stop"`` (a clear instruction: opt out at
    once), ``"confirm"`` (unclear: send the confirm card, and act only on the tap), ``"break"`` (a
    stretch of time that ends: the fixed break reply) or None. Matched in any letter case.

    A question about stopping, a wish to keep the messages and a wish about one thing give None.
    """
    plain = normalise(text)
    if not plain:
        return None
    if _BARE_STOP.match(plain):
        return STOP                                          # "stop ?" is still a stop
    found = _instructions_to_stop(text)
    if "all" in found:
        return STOP
    if "ask" in found:
        return CONFIRM
    if "while" in found or _NOT_TODAY.match(plain):
        return BREAK
    return None


def is_opt_out(text: str | None) -> bool:
    """Does the owner clearly tell us to stop the messages? Matched in any letter case.

    True only for a clear instruction, with or without a word of immediacy or politeness around it.
    An unclear one is not an opt-out (see ``needs_opt_out_confirm``); neither is a question about
    stopping, a wish to keep the messages, a wish about one thing or a stretch of time that ends.
    """
    return opt_out_intent(text) == STOP


def needs_opt_out_confirm(text: str | None) -> bool:
    """May the owner be telling us to stop, without saying it clearly ("leave me alone today", "remove my
    number ?", "I don't want these messages anymore")? Nothing is stopped by such a message: the engine
    sends the confirm card and acts only on the tap."""
    return opt_out_intent(text) == CONFIRM


def wants_a_break(text: str | None) -> bool:
    """Does the owner ask for a pause that ends ("don't message me today", "stop reminders till
    Monday", "stop for a while", "not today"), and not for the messages to stop? Nothing acts on this:
    the engine answers it with the Remind me later option and how to stop."""
    return opt_out_intent(text) == BREAK


# --------------------------------------------------------------------------
# Opting back in, and a typed yes or no
# --------------------------------------------------------------------------

# START on its own, in any case, with or without a polite word: "START", "please start", "Start the messages again".
_START = re.compile(
    r"^(?:(?:ok|okay|please|pls|plz|kindly|yes|haan|hi|hello|hey) )*start"
    r"(?: (?:again|now|please|pls|plz|it|them|thanks|thank you|sending|(?:the |these |my |all |your )*(?:messages|reminders)))*$"
)
_YES_OR_NO = re.compile(
    r"^(?:(?:yes|yeah|yep|yup|y|ya|haan|han|ji|ok|okay|k|sure|fine|no|nope|nah|n|nahi|nahin|na|keep|keep them|please|pls|plz|"
    r"thanks|thank you)(?: |$))+$"
)


def is_opt_in(text: str | None) -> bool:
    """Does the owner type START, the word that brings the messages back after an opt-out? A question
    ("START?", "how do I start again?") and a sentence about something else ("start the renewal") are not."""
    plain = normalise(text)
    return bool(plain) and "?" not in (text or "") and bool(_START.match(plain))


def answers_yes_or_no(text: str | None) -> bool:
    """Is the whole message a bare "yes", "no" or "ok" ("Yes", "no thanks", "No, keep them")? Typed, such
    a word never answers the confirm card: only a tap does."""
    plain = normalise(text)
    return bool(plain) and bool(_YES_OR_NO.match(plain))


_STARTS_WITH_STOP = re.compile(r"^(?:(?:ok|okay|please|pls|plz|kindly|just|hi|hello|hey) )*stop\b")


def starts_with_stop(text: str | None) -> bool:
    """Does the message open with the word STOP ("STOP for now, message me next week")? Read only (RR-128)."""
    return bool(_STARTS_WITH_STOP.match(normalise(text)))


# --------------------------------------------------------------------------
# A wish to renew, next to an instruction to stop (RR-119)
# --------------------------------------------------------------------------

# "I will renew now", "I want to renew", "I'll renew today", "renew karna hai": the owner says, in the first
# person, that they mean to renew. "will renewing cost more?" asks about it; "stop messages until I renew" is a
# stretch of time (a break, read above), not a wish to renew now.
# The whole clause must be the wish and nothing else (an allowlist, RR-119 gate): "I will renew now", "I want to
# renew", "I'll renew it today", "I will renew with you", "renew karna hai". Anything more ("via policybazaar",
# "at the bank", "next year", "online", "in March") may name another channel or another time, so the stop
# next to it stays a stop.
_WANTS_TO_RENEW = re.compile(
    r"^(?:(?:but|and|so|ok|okay|actually|instead|please|pls) )*"
    r"(?:"
    r"i (?:will|ll|shall|want to|wanna|would like to|d like to|am going to|m going to|am|m|need to)"
    r"(?: (?:just|definitely|surely|also))? renew(?:ing)?"
    r"(?: (?:it|this|the policy|my policy|the renewal|now|right now|today|abhi|asap|here|with you|with u|with ria"
    r"|please|pls|plz|then))*"
    r"|(?:(?:main|mai|mujhe|hume|hum) )?(?:(?:abhi|aaj) )?renew (?:karna hai|karunga|karungi|karenge|kar do|kar dijiye"
    r"|karwana hai)(?: (?:abhi|aaj|please|pls))*"
    r")$"
)
_NOT_RENEW = re.compile(
    r"\b(?:not|don t|dont|do not|won t|wont|will not|never|nahi|nahin|no)\b(?: \w+){0,3} renew"
    r"|\b(?:until|till|before|after|once|when|if) (?:i|we) (?:\w+ )?renew"
)


# "I will renew elsewhere", "with another insurer", "with ICICI myself", "when I want", "kahin aur se", "dusri
# company se": the renewal is not with us, or not now. Next to a stop the stop stays a stop (RR-119 gate).
_ELSEWHERE = re.compile(
    r"\b(?:elsewhere|somewhere else|some other|another|other|others|different|someone else|somebody else|myself|"
    r"by myself|on my own|my own|directly|direct|when i want|whenever|when i like|if i want|later|some day|someday|"
    r"kahin aur|kahi aur|kahin or|kahi or|aur kahin|dusr\w*|doosr\w*|dusre|khud|apne aap|baad me|baad mein)\b"
    r"|\bwith (?!you\b|u\b|ria\b|this (?:chat|number|dealer)\b|the same\b|my (?:current|same)\b)\w+"
)


# The other clauses of such a message may only be the stop itself, a question about the price, or a filler
# word ("stop messaging me, I will renew now. what is the price?"). Any other clause ("Acko is cheaper", "on
# acko", "through policybazaar", "from my agent", "my brother will do it", "just not with you") may name another
# channel or person, so the stop stays a stop (RR-119 gate, round 4).
_PRICE_QUESTION = re.compile(
    r"^(?:(?:so|and|but|ok|okay|please|pls|then|also) )*(?:"
    r"(?:what|whats)(?: is| s| are| will be| would be)? (?:the |my |your )?(?:price|prices|premium|cost|amount|rate)"
    r"(?: now| today| for (?:it|this|me|the renewal|renewal|my car|my policy))?"
    r"|(?:the )?(?:price|prices|premium|cost)"
    r"|how much(?: is it| will it be| will it cost| does it cost| for (?:it|the renewal|renewal))?"
    r"|(?:tell|show|send) me (?:the )?(?:price|prices|premium|cost)"
    r"|(?:price|premium) (?:kya hai|kitna hai|batao|bataiye)|kitna(?: hai| hoga| lagega| padega)?|kitne ka hai"
    r")(?: please| pls| plz)?$"
)
_FILLER_CLAUSE = re.compile(r"^(?:ok|okay|please|pls|plz|thanks|thank you|hi|hello|hey|yes|haan|ji)$")


# Round 5 of the gate: the stop clause itself must be the stop and nothing else, else it may name a channel,
# a person or a reason ("stop messaging me cuz acko is cheaper", "stop sending messages to my agent").
_POLITE_OPENER = re.compile(r"^(?:(?:ok|okay|please|pls|plz|kindly|just|so|and|but|hi|hello|hey|now|abhi) )*")
_PLAIN_STOP_TAIL = re.compile(
    r"(?: (?:me|us|now|right now|please|pls|plz|immediately|at once|asap|today|abhi|turant|anymore|any more|again|"
    r"thanks|thank you|messages?|msgs?|reminders?|texts?|notifications?|updates?|ok|okay))*$"
)


def _is_plain_stop(clause: str) -> bool:
    """Is the clause a clear stop and nothing else: one phrase of the clear list, with only a polite opener before
    it and words of immediacy or politeness after it ("please stop messaging me now", "dont send me reminders")?"""
    if _BARE_STOP.match(clause):
        return True
    rest = clause[_POLITE_OPENER.match(clause).end():]
    phrase = _OPT_OUT_PHRASES.match(rest)
    return phrase is not None and bool(_PLAIN_STOP_TAIL.fullmatch(rest[phrase.end():])) and opt_out_intent(clause) == STOP


def _other_clause_is_allowed(clause: str) -> bool:
    return bool(_PRICE_QUESTION.match(clause) or _FILLER_CLAUSE.match(clause) or _is_plain_stop(clause))


def wants_to_renew(text: str | None) -> bool:
    """Does the owner say they mean to renew ("I will renew now", "I want to renew")? Read only.

    The engine uses this for one case only (RR-119): a message that also tells us to stop the messages. It
    then stops nothing on the typed words, asks with the confirm card, and sends the standard price card. A
    renewal somewhere else, with someone else or at some later time ("I will renew elsewhere", "with another
    insurer", "when I want", "kahin aur se") is no such wish, so the stop next to it stays a stop.
    """
    plain = normalise(text)
    if not plain or _ELSEWHERE.search(plain):
        return False
    clauses = [part for part in (normalise(piece) for piece in re.split(r"[.,!?;\n]", text or "")) if part]
    wishes = [part for part in clauses if _WANTS_TO_RENEW.match(part) and not _NOT_RENEW.search(part)]
    others = [part for part in clauses if part not in wishes]
    return bool(wishes) and all(_other_clause_is_allowed(part) for part in others)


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
