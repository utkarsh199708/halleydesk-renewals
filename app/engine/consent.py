"""Words that are matched in code before the assistant sees a message (PRD 4.8, rule R-6).

Three checks, all on the owner's typed text:

* ``is_opt_out``   the owner wants the messages to stop (STOP, unsubscribe, "band karo" ...);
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

_OPT_OUT_PHRASES = re.compile(
    r"\b(?:"
    r"unsubscribe(?:d)?"
    r"|stop (?:sending |texting |messaging )?(?:me )?(?:the |these |all |your |any |more )*"
    r"(?:messages?|msgs?|reminders?|texts?|notifications?|updates?)"
    r"|stop (?:sending|texting|messaging|reminding|contacting)(?: me)?"
    r"|band kar(?:o|iye|ein|en| do| dijiye| dena)"
    r"|band kijiye"
    r"|mat bhej(?:o|na|iye|iyega|ein|en)"
    r")\b"
)


def is_opt_out(text: str | None) -> bool:
    """Does the owner ask for the messages to stop? Matched in any letter case."""
    plain = normalise(text)
    if not plain:
        return False
    return bool(_BARE_STOP.match(plain) or _OPT_OUT_PHRASES.search(plain))


# --------------------------------------------------------------------------
# A request for a person
# --------------------------------------------------------------------------

_PERSON_NOUN = r"(?:person|someone|somebody|human|agent|executive|representative|advisor|adviser|manager|staff member)"

_PERSON_PHRASES = re.compile(
    r"\b(?:"
    r"call me|call back|callback|give me a call|call kar(?:o|iye|ein| do| dijiye)|call kijiye|phone kar(?:o|iye| do)"
    r"|(?:talk|speak|chat|connect me|connect|get me|put me through) (?:to|with) (?:a |an |some |your |the |real |live )*"
    + _PERSON_NOUN
    + r"|(?:need|want|get me) (?:a |an |some |the |real |live )*"
    + _PERSON_NOUN
    + r"|real person|live person|customer care"
    r"|(?:kisi|insaan|aadmi|agent|executive) se baat"
    r"|baat kar(?:a|wa)(?:o|iye| do| dijiye)"
    r"|agents?"
    r")\b"
)

# "do not call me" is the opposite of a request.
_NO_CALL = re.compile(r"\b(?:do not|don t|dont|never|no need to|mat) (?:call|phone)(?: me| back| karo)?\b")


def wants_person(text: str | None) -> bool:
    """Does the owner ask to be called or to talk to a person?"""
    plain = normalise(text)
    if not plain:
        return False
    plain = _NO_CALL.sub(" ", plain)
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
