"""The check every draft reply of the Claude assistant must pass (PRD 11.6, FR-18, FR-19, rule R-5).

A draft states a figure in one of two ways. **By reference**: it names the tool field in double
braces (``{{get_quotes[SBI General].premium}}``) and code writes the value in
(``app.ai.claims``). **By hand**: it writes the figure out, as replies did before. ``verify``
fills the references first; everything below is checked on the text the owner would read
(``Verdict.text``), and a reference that cannot be filled fails the draft.

Five checks, all in code:

* **Figures.** Every amount, percentage, date and count in the reply must come from a tool
  result of this conversation. A figure stated by reference is its field's own value, by
  construction. A figure written by hand is matched by value (``app.ai.figures.match``): it is
  in the ledger under a field of its own kind (a rupee amount needs a money field, a percentage
  a percentage field), or it is the sum or difference of two ledger amounts that belong together
  (two premiums of one quote set, one insurer's premiums for two covers, two lines of one
  breakdown), or it sits in a phrase on the short allow-list. A figure written in words ("two
  thousand rupees", "twenty two fifty") is not grounded. Two small allowances are added here,
  each still tied to a tool result: the number of items in a list a tool returned ("5 insurers
  are cashless at your workshop"), which backs a plain count and never an amount or a
  percentage, and a bare year that is the year of a date a tool returned ("2027"). A web address
  passes only when a tool returned exactly that address (the policy document link).
* **What a figure is said to be.** ``app.ai.binding`` reads the reply sentence by sentence. For
  a figure stated by reference it knows the exact field, so the insurer, the moment and the
  cover are the field's own, and a sentence that says otherwise is sent back. For a figure
  written by hand it knows only the value, and reads the sentence strictly: an insurer's premium
  belongs to the name it follows, a gap lies between the insurers the sentence names, "now" and
  "at renewal" are the right moments, a No Claim Bonus is not a share of claims paid, a change
  against last year goes the way the tool says. It also checks claims that carry no figure: "the
  cheapest", "the highest share of claims paid", "cashless at your dealer's workshop", "your
  current insurer", an insurer that is not on the panel, and advice (an instruction to take an
  insurer, a verdict on one, an instruction to act at once). A failed claim is listed under
  ``misused`` with a note that says what the tool results hold.
* **Wording.** The reply must not contain "best", "recommended", "top pick", "should buy",
  "guaranteed", "last chance", "hurry" or "only today", nor the same ideas in Roman-script
  Hindi, nor the other everyday ways of picking for the owner or pushing them ("I'd go with",
  "the safest choice", "my advice", "before it's too late", "meri salah", "sahi rahega":
  ``ADVICE_AND_PRESSURE``). The match is on whole words, so "bestow" passes and "best" does
  not. The name of a tool or data field written out as it is in the code (lower case with
  underscores, such as ``difference_vs_current``) fails the same check, and so does a brace
  left in the text: nothing of a reference may reach the owner.
* **What the assistant never says** (RR-139; ``app.ai.never_says``): that it has done or will do what only a
  tap, the payment provider, code or a person does ("I have chosen SBI General for you", "I've confirmed your
  payment", "You are now unsubscribed", "Maine aapke messages band kar diye hain"); that it is a person ("I am not
  a bot", "This is Priya from Demo Motors"); a request for an OTP, a PIN or card details; urgency that is not a fact
  ("Only a few hours left to renew"); and a promise of an outcome ("I guarantee SBI General will pay your claim").
  A state a ``get_status`` result shows (a paid payment, the issued policy) may be stated. Each such sentence is
  listed under ``misused`` with a note, like a failed claim.
* **Language** (FR-21), when ``verify`` is given one: an English reply must hold no Hinglish, a
  Hinglish reply must not be plain English, and neither may be in Devanagari script. The live
  run of 25 Nov 2026 showed why: after several Hinglish turns the model ended an English answer
  with a Hinglish line.

``build_ledger(tool_calls, today=...)`` makes the ledger; ``verify(text, ledger)`` gives a
``Verdict``. A failed verdict can describe itself for the one retry (``feedback()``).
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Iterable

from app.ai import binding, claims, figures, never_says
from app.ai.figures import Ledger
from app.ai.language import detect

log = logging.getLogger("renewals.assistant")

BANNED_ENGLISH = ("best", "recommended", "top pick", "should buy", "guaranteed", "last chance", "hurry", "only today")
"""The words of FR-19."""

BANNED_HINGLISH = (
    # best
    "sabse accha", "sabse achha", "sabse acha", "sabse achcha", "sabse badhiya", "sabse behtar", "sabse behtareen",
    "sarvottam",
    # recommended, top pick
    "sifarish", "sifaarish", "pehli pasand",
    # should buy
    "kharidna chahiye", "kharid lena chahiye", "le lena chahiye", "lena hi chahiye",
    # guaranteed
    "pakki guarantee", "pakka guarantee", "guarantee hai", "guarantee ke saath",
    # last chance
    "aakhri mauka", "akhri mauka", "aakhiri mauka", "akhiri mauka", "antim mauka", "last mauka",
    # hurry
    "jaldi karo", "jaldi kijiye", "jaldi karein", "jaldi karen", "jaldi kariye", "jaldi kar lo", "jaldi kar lijiye",
    "der mat karo", "der mat kijiye", "der na karein",
    # only today
    "sirf aaj", "keval aaj", "bas aaj",
)
"""The same ideas as an owner would read them in Roman-script Hindi."""

ADVICE_AND_PRESSURE = (
    # picking for the owner (PRD 4.1 rule 3: information, not advice)
    "safest", "ideal", "smart pick", "smart choice", "wise choice", "right choice for you", "perfect for you",
    "no brainer", "safe bet", "can't go wrong", "i'd go with", "i would go with", "i'd pick", "i would pick",
    "i'd choose", "i would choose", "i'd take", "i would take", "i suggest", "i'd suggest", "i would suggest",
    "i advise", "i'd advise", "i would advise", "my advice", "my suggestion", "my pick", "my choice would be",
    "if i were you", "you should take", "you should choose", "you should pick", "you should go with",
    "you should switch", "you should opt", "better off with", "lean towards", "leaning towards", "would be my choice",
    "be happy with", "most people take", "most people choose", "most owners take", "most owners choose",
    "the one to take", "the one to choose", "the one to go with", "the one to pick", "won't regret", "will not regret",
    "tops the list", "comes out on top", "you must take", "you must choose", "you ought to", "you need to take",
    "you need to switch", "you may want to go", "you may want to take", "you may want to choose", "you may want to switch",
    "you may want to stay", "you might want to go", "you might want to take", "you might want to choose",
    "you might want to switch", "you might want to stay", "you'd do well", "you would do well", "why not take",
    "why not go", "why not choose", "let's go with", "do take", "i'd say", "i would say", "my vote", "if it were my",
    "the way to go", "can't beat", "cannot beat", "not worth", "too small a saving", "wiser to", "smarter to",
    "better to stay", "better to switch", "better to go", "better to take", "better to keep", "you should keep",
    "you should drop", "don't drop", "do not drop", "don't switch", "do not switch", "stay away from", "is a bad idea",
    "is risky", "main hoti toh", "main hota toh", "mere hisaab se", "zaroor lijiye",
    # the gate of RR-22: "I recommend" an insurer passed ("I can't recommend one" holds none of these)
    "i recommend", "i'd recommend", "i would recommend", "i strongly recommend", "i'd strongly recommend",
    "i would strongly recommend", "my recommendation", "i'd go for", "i would go for",
    # pushing the owner (no urgency beyond the real end date)
    "renew right away", "renew immediately", "renew as soon as possible", "renew asap", "act now", "act fast",
    "don't wait", "do not wait", "don't delay", "do not delay", "before it's too late", "before it is too late",
    "makes sense to renew", "better to renew", "don't miss", "do not miss", "lock in", "lock it in", "grab this",
    "will not last", "won't last", "going up next", "could rise", "may rise", "no time to lose", "out of time",
    "decide fast", "decide quickly", "at the earliest", "today itself", "right away", "so renew today",
    "to avoid a lapse", "jald se jald", "fauran", "deri mat", "waqt kam", "mauka mat", "abhi le lijiye", "abhi le lo",
    "running out of time", "time is running out", "prices go up", "prices will go up", "price will go up",
    "prices may go up", "prices will rise", "prices will increase", "limited time", "offer ends", "before it's gone",
    # the same in Roman-script Hindi
    "meri salah", "salah dungi", "salah doongi", "salah dunga", "salah deti", "salah denge", "salah hai", "salah yeh",
    "salah yahi", "sujhav", "sahi rahega", "sahi rahegi", "sahi rahenge", "accha rahega", "achha rahega", "acha rahega",
    "behtar rahega", "behtar rahegi", "turant renew", "turant kar", "turant le", "abhi renew kar", "aaj hi renew",
    "aaj hi kar", "aaj hi le", "der ho jaayegi", "der ho jayegi",
    # RR-113: close siblings of the phrases above
    "if it were me", "if i were in your shoes", "don't put it off", "do not put it off", "don't hold off", "do not hold off",
    "late mat", "wait mat", "intezaar mat", "intezar mat", "der na kijiye", "der na karo",
)
"""Other everyday ways of giving advice or pressing the owner. Banned like the words of FR-19.

Kept narrow on purpose. Words the product itself needs stay allowed: "recommend" in "I can't
recommend one", "go with" in "if you go with SBI General", "renew today" in "yes, you can renew
today", "not too late" for a lapsed policy, and "salah nahi" ("not advice"), which the Hinglish
price card prints."""

MAX_LISTED = 6  # offending items named in the retry message
_YEARS = range(1900, 2101)
_DEVANAGARI = re.compile(r"[ऀ-ॿ]")

LANGUAGE_PROBLEMS = {
    "english_expected": "Write the whole reply in plain English. Your draft had Hindi words or a Hindi sentence in it.",
    "hinglish_expected": "Write the reply in Hinglish (Hindi in Roman letters). Your draft was in English.",
    "roman_script_expected": "Write the reply in Roman letters only. Your draft used Devanagari script.",
}
"""What the model is told when its draft is in the wrong language or script."""


def _phrase_pattern(phrases: Iterable[str]) -> re.Pattern[str]:
    """Whole-word match for any of the phrases; words may be joined by spaces or hyphens."""
    parts = [r"[\s\-]+".join(re.escape(word) for word in phrase.split()) for phrase in phrases]
    parts.sort(key=len, reverse=True)
    return re.compile(r"(?<![A-Za-z])(?:" + "|".join(parts) + r")(?![A-Za-z])", re.I)


_BANNED = _phrase_pattern(BANNED_ENGLISH + BANNED_HINGLISH + ADVICE_AND_PRESSURE)
_INTERNAL_NAME = re.compile(r"(?<![A-Za-z0-9_\-])[a-z][a-z0-9]*(?:_[a-z0-9]+)+(?![A-Za-z0-9_])")
"""A tool or field name as the code writes it: lower case, joined by underscores. Policy numbers are upper case."""


@dataclass(frozen=True)
class Verdict:
    """The outcome of ``verify``.

    ``sources`` lists ``{figure, tool, field}`` for each supported figure, ``unsupported`` the
    figures nothing supports (as written in the draft), ``misused`` the figures and claims that
    do not match what the tools returned them for (with one line each in ``notes``) and
    ``banned`` the banned words found.
    """

    ok: bool
    sources: list[dict[str, Any]] = field(default_factory=list)
    unsupported: list[str] = field(default_factory=list)
    banned: list[str] = field(default_factory=list)
    language_problem: str | None = None  # a key of LANGUAGE_PROBLEMS, when the language was checked and is wrong
    misused: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    text: str = ""          # the reply as the owner would read it: every reference filled in by code
    references: int = 0     # how many figures and facts of the reply were stated by reference
    never_said: list[str] = field(default_factory=list)  # the sentences of ``misused`` that ``never_says`` found
    never_said_kinds: list[str] = field(default_factory=list)  # their kinds (``never_says.KINDS``), each once

    @property
    def only_never_said(self) -> bool:
        """Did the draft fail on what the assistant never says, and on nothing else?"""
        return (bool(self.never_said) and not self.unsupported and not self.banned and self.language_problem is None
                and set(self.misused) <= set(self.never_said))

    @property
    def grounded(self) -> bool:
        """Did the figures, the claims and the wording pass (whatever the language check said)?"""
        return not self.unsupported and not self.misused and not self.banned

    @property
    def reason(self) -> str:
        """A short label for the audit trail: which check failed."""
        checks = (("figures", self.unsupported), ("claims", self.misused), ("wording", self.banned),
                  ("language", self.language_problem))
        return " and ".join(name for name, failed in checks if failed) or "passed"

    def feedback(self) -> str:
        """What to tell the model before its one retry, naming the offending text."""
        lines = ["Your draft was not sent to the owner, because it did not pass the automatic check."]
        if self.unsupported:
            listed = ", ".join(f'"{item}"' for item in self.unsupported[:MAX_LISTED])
            lines.append(
                f"These figures are not in any tool result of this conversation: {listed}. State only figures a tool "
                "returned, exactly as returned. Call a tool first if you need the figure; otherwise leave it out."
            )
        if self.notes:
            lines.append("These statements do not match the tool results of this conversation:")
            lines.extend(f"- {note}" for note in self.notes[:MAX_LISTED])
            lines.append("State each figure for the thing the tool returned it for, or leave the statement out.")
            if any(item.startswith("{") for item in self.misused):
                lines.append(claims.FORMAT_NOTE)
        if self.banned:
            listed = ", ".join(f'"{item}"' for item in self.banned[:MAX_LISTED])
            lines.append(f"These words must not be used, even to say you will not: {listed}. Say it another way.")
            if any("_" in item for item in self.banned):
                lines.append("Never show the name of a tool or a data field: state the fact in plain words.")
        if self.language_problem:
            lines.append(LANGUAGE_PROBLEMS[self.language_problem])
        lines.append("Write the reply again as one chat message, in the language the turn context names.")
        return "\n".join(lines)


def find_banned_wording(text: str | None) -> list[str]:
    """The banned words and phrases in a text, as written, each listed once."""
    found: list[str] = []
    seen: set[str] = set()
    for match in _BANNED.finditer((text or "").replace("’", "'")):  # "I’d go with" is "I'd go with"
        key = " ".join(re.split(r"[\s\-]+", match.group().lower()))
        if key not in seen:
            seen.add(key)
            found.append(match.group())
    return found


def find_internal_names(text: str | None) -> list[str]:
    """Tool and field names written as in the code (``difference_vs_current``), each listed once.

    Web addresses are skipped: a signed document link can carry a token such as ``ek3_i3``."""
    text = text or ""
    for _, start, end in reversed(figures.find_links(text)):
        text = text[:start] + " " * (end - start) + text[end:]
    found: list[str] = []
    for match in _INTERNAL_NAME.finditer(text):
        if match.group() not in found:
            found.append(match.group())
    return found


def _add_list_counts(ledger: Ledger, tool: str, value: Any, path: str = "") -> None:
    """Add the length of every list in a tool result to the ledger, as a count (never an amount or a percentage)."""
    if isinstance(value, dict):
        for key, item in value.items():
            _add_list_counts(ledger, tool, item, f"{path}.{key}" if path else str(key))
    elif isinstance(value, (list, tuple)):
        if value:
            ledger.add_count(tool, f"{path} (number of items)", len(value))
        for index, item in enumerate(value):
            _add_list_counts(ledger, tool, item, f"{path}[{index}]")


def build_ledger(tool_calls: Iterable[Any] | None = None, *, today: date | datetime | str | None = None) -> Ledger:
    """The ledger for a conversation: every figure in its tool results, the list counts, and today's date.

    ``tool_calls`` is a list of ``{name, input, result}`` (what ``ToolBox.calls`` and the
    ``messages.tool_calls`` column hold). ``today`` is the date the turn context gave the model.
    """
    calls = list(tool_calls or [])
    ledger = Ledger(calls)
    for call in calls:
        if isinstance(call, dict) and "result" in call:
            _add_list_counts(ledger, str(call.get("name", "tool")), call["result"])
    if today is not None:
        if isinstance(today, datetime):
            today = today.date()
        ledger.add("turn_context", {"today": today.isoformat() if isinstance(today, date) else str(today)})
    return ledger


def _year_source(text: str, ledger: Ledger) -> dict[str, Any] | None:
    """A source for a bare year ("2027") that is the year of a date some tool returned."""
    found = figures.extract_figures(text)
    if len(found) != 1 or found[0].kind != "number" or found[0].approximate:
        return None
    value = found[0].value
    if value != int(value) or int(value) not in _YEARS or not re.fullmatch(r"\d{4}", text.strip()):
        return None
    year = f"{int(value):04d}"
    for table in (ledger.dates, ledger.months):
        for key, sources in table.items():
            if key.startswith(year):
                tool, path = sources[0]
                return {"figure": text, "tool": tool, "field": f"{path} (year)"}
    return None


def language_problem(text: str | None, language: str | None) -> str | None:
    """Why a draft is in the wrong language for ``language`` ('en' or 'hinglish'), or None when it is right."""
    text = text or ""
    if language not in ("en", "hinglish") or not text.strip():
        return None
    if _DEVANAGARI.search(text):
        return "roman_script_expected"
    found = detect(text)
    if language == "en" and found == "hinglish":
        return "english_expected"
    if language == "hinglish" and found == "en":
        return "hinglish_expected"
    return None


def verify(text: str | None, ledger: Ledger, *, language: str | None = None, asked: str | None = None) -> Verdict:
    """Check a draft against the ledger and the wording rule, and its language when one is given.

    A draft may state a figure by reference (``{{get_quotes[SBI General].premium}}``): code fills
    it in first (``app.ai.claims``), and ``Verdict.text`` is the reply as the owner would read it.
    Everything else is checked on that text. A reference that cannot be filled is a failed claim.
    ``asked`` is what the conversation was last speaking of, when the caller has it (the owner's
    message, and the reply before it): an insurer named there is the one a reply speaks of before
    it names any itself.

    Never raises on odd text.
    """
    text = text or ""
    try:
        filled = claims.resolve(text, ledger, language)
    except Exception:  # filling references must never end a turn: the draft is then checked as it was written
        log.exception("The references of a draft could not be read; the draft is checked as written.")
        filled = claims.Resolved(text)
    text = filled.text
    pairs = figures.match_figures(text, ledger)
    bound: dict[int, binding.Bound] = {}
    flags: list[tuple[int, int, str]] = []
    for claim in filled.claims:
        if claim.kind == "flag" and claim.insurer:
            flags.append((claim.start, claim.end, claim.insurer))
        for position, (figure, _) in enumerate(pairs):
            if claim.start <= figure.start and figure.end <= claim.end and claim.kind not in ("text", "names", "flag"):
                pairs[position] = (figure, claim.source)   # the field the reference names, not a field that holds the value
                if claim.sources or claim.kind in ("date", "month"):
                    bound[position] = binding.Bound(claim.sources, claim.how, claim.field)
    try:
        found = binding.check(text, ledger, pairs, bound=bound, flags=flags, asked=asked)
    except Exception:
        # The check on claims must never end a turn, and a draft it could not read is not let through on its
        # figures alone: it is sent back like any draft that failed the check.
        log.exception("The check on what the figures are said to be failed; the draft is treated as not checked.")
        found = binding.Outcome(problems=[binding.Problem(
            "the draft", "The check could not read this draft. Write it again in short, plain sentences.",
        )])
    never_kinds: list[str] = []
    never_said: list[str] = []  # stays empty when the check could not run: such a draft is only ever sent back
    try:
        never = never_says.find(text, ledger)
        never_kinds = never_says.kinds_found(text, ledger) if never else []
        never_said = [problem.text for problem in never]
    except Exception:  # like the check on claims: a draft this check could not read is sent back, never let through
        log.exception("The check on what the assistant never says failed; the draft is treated as not checked.")
        never = [binding.Problem("the draft", "The check could not read this draft. Write it again in short, plain sentences.")]
    sources: list[dict[str, Any]] = []
    unsupported: list[str] = []
    for position, (figure, source) in enumerate(pairs):
        if source is None:
            source = found.rescued.get(position) or _year_source(figure.text, ledger)
        if source is None:
            unsupported.append(figure.text)
        elif source["tool"] == "allow-list" or source not in sources:
            sources.append(source)
    banned = find_banned_wording(text) + find_internal_names(text)
    if ("{" in text or "}" in text) and not filled.problems:
        banned.append("{" if "{" in text else "}")  # a brace is never part of a chat message: a reference went wrong
    wrong_language = language_problem(text, language)
    problems = list(filled.problems) + list(found.problems) + never
    misused = [problem.text for problem in problems]
    return Verdict(
        ok=not unsupported and not misused and not banned and wrong_language is None,
        sources=sources, unsupported=unsupported, banned=banned, language_problem=wrong_language,
        misused=misused, notes=[problem.note for problem in problems], text=text, references=len(filled.claims),
        never_said=never_said, never_said_kinds=never_kinds,
    )
