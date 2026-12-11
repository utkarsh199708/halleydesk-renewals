"""The answer library (RR-78, P-08): draft answers for the common questions, and free model text kept inside them.

**What it holds.** One file per common question in ``app/data/approved_answers/`` (``TOPICS``): who is writing / is
this a scam, commission, what a lapse means, NCB, IDV, zero dep, cashless, who handles claims, how to opt out, and
where to complain. Each file has an ``id`` (``AA-NCB``), a ``version``, the ``approver`` field, English and Hinglish
wording, the questions it answers (``asked_as``), the figures it may carry (``figures``: fields of tool results,
nothing else), optional figure lines that state the owner's own figure by reference, and its ``bounds`` (read by
``app.ai.bounds``). The grievance answer also gives the partner's own grievance contact (``contact_line``), taken from
a configured partner field (``grievance_contact``), before the Insurance Ombudsman as the escalation; the bounds treat
that contact as known and any other contact as made up. For a term the knowledge base defines, the answer starts with that term's note (``kb_note``): the
definitions are the reviewed notes in ``app/data/kb``, one text per term, as RR-93 decided, and the note's digest is
stored with the version, so a changed note is refused until the answer is reviewed again. The opt-out answer is kept
for review only and never bounds a reply (``NOT_BOUNDED``).

**Not approved.** Every entry is a draft for the compliance team to review: ``status`` is ``draft``, ``approver`` holds
the placeholder ``PENDING`` ("pending compliance review") and ``approved_on`` is empty. ``load`` refuses anything else,
so an entry cannot be marked approved, or given a person's name, by editing data alone. The name of this module is the
name of the library, not a claim about its contents; nothing here, in a reply or in an audit row says an answer is
approved.

**Where it acts.** Only behind the rules-first router (``app.ai.router``, ``RENEWALS_RULES_FIRST=on``): after the model
has answered a turn the rules did not, ``RulesFirstAssistant`` passes the reply to ``bound``. With the switch off (the
default) the router is not in place and nothing here runs, so every reply is byte-identical to before. In simulated
mode every reply is already rule-written and nothing here runs either.

**What ``bound`` does.** When the owner's message is one of the library's questions (``topic_for``; never the
opt-out question, whose path stays untouched as in RR-93: every sentence is
about that one topic, no insurer named, no figure typed, nothing near a person, consent, a break, a change to the
policy or a past claim), the model's reply is checked with ``bounds.check`` against that topic's bounds, with the
figures the topic may carry as they stand in this turn's tool results (``allowed_figures``). Inside, the reply goes out
unchanged. Outside, or when the check cannot run, it **fails closed**: the library's answer for the topic goes out
instead (``answer_text``: the wording plus the owner's own figure when this turn's tool results hold it, checked by
``grounding.verify`` like any draft). The replacement is labelled ``answered_by='simulated'`` (rule-written, never the
model's), audited as ``reply_blocked`` with the answer's id, version, status and the kinds of problem found (never the
text), and added to the model's stored history after a short note, so a later model turn knows what the owner was
told. A reply that asks for a person, a rule-written reply, and a turn with a note from a person are never touched.
Nothing in the library ever ends a turn: an error before the check leaves the model's reply as it was, and once a
reply is judged out of bounds it is never sent: a failure while building the answer sends the fixed safe line
(``render.safe_fallback``), and a failed audit write or a failed history note is logged and the library answer
still goes out. For a defined term answered from the owner's own data (``about_own_case``), only the figure check is
left out; the disclosures (zero dep: just its name) and every other bound still apply.
"""

from __future__ import annotations

import functools
import hashlib
import importlib
import json
import logging
import re
import threading
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable

from app import audit, config, db
from app.ai import bounds, claims, grounding, kb, render, simulated
from app.ai.tools import find_insurers
from app.config import get_settings
from app.engine import consent
from app.models import AssistantReply, TurnContext

log = logging.getLogger("renewals.assistant")

DATA_DIR = Path(__file__).resolve().parents[1] / "data" / "approved_answers"
TOPICS = ("identity", "commission", "lapse", "ncb", "idv", "zero_dep", "cashless", "claims_handler", "opt_out",
          "grievance")
NOT_BOUNDED = ("opt_out",)
"""Topics whose answer the library keeps for review but never uses to bound a reply. Opt-out: consent and opt-out paths
stay untouched, as in RR-93 (orchestrator decision, 28 Nov 2026)."""
BOUNDED = tuple(topic for topic in TOPICS if topic not in NOT_BOUNDED)
FIXED = ("identity", "lapse", "claims_handler", "idv", "commission", "grievance", "ncb", "zero_dep", "cashless")
"""High-risk topics that take the library's wording only (gate round 5). Five gate rounds each found a plain
rewording of a forbidden claim on these topics (a scam request, cover after a lapse, a claim promise, an IDV
promise) that the deny-list missed, so free model text is never kept on them: any reply but the library's own answer
is outside the bounds, and the library answer, with the owner's own figure where the turn's tool results hold it,
goes out instead. Commission and grievance were added after the PR #29 review found authority claims ("an
IRDA-registered broker", "government-backed") and outcome promises ("you'll get your money back") on them; NCB, zero
dep and cashless after gate round 7 found the same on them ("the insurance watchdog sets it", "any dispute will be
resolved in your favour"). Every bounded topic is fixed now: the deny-list checks still run and name what a replaced
reply did wrong in its audit row, but no free model text on a library question reaches the owner."""
LANGUAGES = ("en", "hinglish")
FIELDS = ("id", "topic", "version", "status", "approver", "approved_on", "review_note", "asked_as", "kb_note", "answer",
          "figure_line", "contact_line", "figures", "bounds")
DEMO_GRIEVANCE_CONTACT = "grievance@example.com"
"""The synthetic stand-in for the partner's grievance contact, used while ``Settings`` has no
``partner_grievance_contact`` field (``app/config.py`` is not this branch's file: see ``grievance_contact``)."""
PENDING = "pending compliance review"
"""The only value the approver field may hold: a placeholder, never a person's name."""
STATUS = "draft"
READ_TOOLS = ("get_renewal", "get_quotes", "compare_quotes", "explain_price_change", "explain_term", "get_status")

AUDIT_ACTOR = "assistant"
AUDIT_REASON = "outside the answer library's bounds"
HISTORY_NOTE = ("(Automatic check: the reply above was not sent to the owner. It went outside the bounds of the answer "
                "library for this question, so the owner was sent the library's answer that follows instead.)")

_ABOUT_A_QUOTE = re.compile("|".join((
    r"\b(?:quotes?|quoted|options?|plans?|price card|price list)\b",                       # a quote or an option
    r"\b(?:which|kaun ?(?:sa|si|se)) (?:\w+ )?(?:insurers?|ones?|policy|policies|cover)\b",  # which insurer, which one
    r"\b(?:cheapest|cheaper|lowest|costlier|expensive|sast\w*|mehng\w*)\b",                 # a price ranking
    r"\b(?:top|first|second|third|last|bottom)(?:[ -]ranked)? (?:one|ones|insurer|policy|row)\b",  # a place on the card
    r"\bbest (?:idv|ncb|price|premium|deal|cover|insurer|one|value|rate)\b",                 # best of the quotes
    r"\bcompar\w* (?:the |my |all )?(?:quotes?|options?|insurers?|prices?|premiums?|policies)\b",
    r"\b(?:premium|price|prices|cost|rate)s? (?:\w+ ){0,3}(?:up|more|higher|increased?)\b",  # a price change
    r"\b(?:went|gone|go|goes|going) up\b",
)))
"""A question about a quote, an option or a price change: answered from the quotes, never by a definition. Each
word is tied to a quote or an option ("which insurer", "the top one", "best IDV"), so "which garages are cashless?"
and "what's the best way to complain?" stay library questions."""

MAX_CHARS = 300
MAX_SENTENCES = 3
MAX_SENTENCE_WORDS = 20

assert bounds.TOPICS == TOPICS, "app.ai.bounds and app.ai.approved must list the same topics"


class LibraryError(ValueError):
    """An answer file breaks a rule of the library."""


@dataclass(frozen=True)
class Answer:
    """One entry of the library, as loaded and checked from its file."""

    id: str
    topic: str
    version: int
    status: str
    approver: str
    review_note: str
    asked_as: dict[str, tuple[str, ...]]
    kb_note: str | None  # the knowledge note the answer starts with, for a term the knowledge base defines
    answer: dict[str, str]  # the full wording: the note (when there is one), then the answer's own sentences
    figure_line: tuple[dict[str, str], ...]
    contact_line: dict[str, str] | None  # the sentence that gives the partner's grievance contact, in place of
    # ``{contact_line}`` in the answer; left out when no usable contact is configured
    figures: tuple[str, ...]
    bounds: bounds.Bounds


# ------------------------------------------------------------------ loading


_REFERENCE = re.compile(r"\{\{\s*(.*?)\s*\}\}")


def _tool_of(ref: str) -> str:
    return re.split(r"[.(\[]", ref, maxsplit=1)[0]


def _languages(value: Any, where: str, *, text: bool) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != set(LANGUAGES):
        raise LibraryError(f"{where} needs exactly en and hinglish")
    for language, item in value.items():
        ok = (isinstance(item, str) and item.strip()) if text else (
            isinstance(item, list) and item and all(isinstance(words, str) and words.strip() for words in item))
        if not ok:
            raise LibraryError(f"{where} ({language}) is empty or not {'a text' if text else 'a list of texts'}")
    return value


def kb_digest(term: str) -> str:
    """The digest of a knowledge note's English and Hinglish text, stored with each answer that starts with it."""
    note = kb.load_note(term)
    return hashlib.sha256(f"{note['en']}\n{note['hinglish']}".encode("utf-8")).hexdigest()


def _kb_note(value: Any, topic: str) -> dict[str, str] | None:
    """The knowledge note an answer starts with ({term, sha256}), checked against the note as it is now."""
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != {"term", "sha256"} or not (kb.KB_DIR / f"{value['term']}.md").is_file():
        raise LibraryError(f"{topic}: kb_note must be null or {{term, sha256}} for a note in app/data/kb")
    if value["sha256"] != kb_digest(value["term"]):
        raise LibraryError(f"{topic}: the kb_note {value['term']!r} has changed since this version: review the answer, "
                           f"raise its version and store the new sha256")
    note = kb.load_note(value["term"])
    return {language: note[language] for language in LANGUAGES}


def _answer_from(data: Any, topic: str) -> Answer:
    if not isinstance(data, dict) or set(data) != set(FIELDS):
        raise LibraryError(f"{topic}: the file needs exactly these fields: {', '.join(FIELDS)}")
    if data["topic"] != topic:
        raise LibraryError(f"{topic}: the topic field says {data['topic']!r}")
    if data["id"] != f"AA-{topic.upper()}":
        raise LibraryError(f"{topic}: the id must be AA-{topic.upper()}")
    version = data["version"]
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise LibraryError(f"{topic}: the version must be a whole number from 1")
    if data["status"] != STATUS:
        raise LibraryError(f"{topic}: the status must be {STATUS!r}: no entry is approved until compliance says so")
    if data["approver"] != PENDING:
        raise LibraryError(f"{topic}: the approver must be the placeholder {PENDING!r}, never a name")
    if data["approved_on"] is not None:
        raise LibraryError(f"{topic}: approved_on must be empty while the entry is pending review")
    review_note = data["review_note"]
    if not isinstance(review_note, str) or "compliance team" not in review_note or "not approved" not in review_note.lower():
        raise LibraryError(f"{topic}: the review_note must say it is for the compliance team and not approved")
    asked_as = _languages(data["asked_as"], f"{topic}: asked_as", text=False)
    note = _kb_note(data["kb_note"], topic)
    answer = _languages(data["answer"], f"{topic}: answer", text=True)
    for language, words in answer.items():
        if re.search(r"\d", words) or "{{" in words:
            raise LibraryError(f"{topic}: the {language} answer holds a figure; figures come only from tools")
    figures = data["figures"]
    if not isinstance(figures, list) or not all(isinstance(ref, str) and ref for ref in figures):
        raise LibraryError(f"{topic}: figures must be a list of tool fields")
    for ref in figures:
        if _tool_of(ref) not in READ_TOOLS:
            raise LibraryError(f"{topic}: the figure {ref!r} is not a field of a tool that reads")
    lines = data["figure_line"]
    if not isinstance(lines, list):
        raise LibraryError(f"{topic}: figure_line must be a list")
    for line in lines:
        _languages(line, f"{topic}: figure_line", text=True)
        for language, words in line.items():
            refs = _REFERENCE.findall(words)
            if not refs or not set(refs) <= set(figures):
                raise LibraryError(f"{topic}: a {language} figure line states a figure not listed in figures")
            if re.search(r"\d", _REFERENCE.sub("", words)):
                raise LibraryError(f"{topic}: a {language} figure line writes a figure by hand")
    contact_line = data["contact_line"]
    if contact_line is not None:
        _languages(contact_line, f"{topic}: contact_line", text=True)
        for language in LANGUAGES:
            if "{grievance_contact}" not in contact_line[language] or re.search(r"\d", contact_line[language]):
                raise LibraryError(f"{topic}: the {language} contact_line must hold {{grievance_contact}} and no figure")
            if data["answer"][language].count("{contact_line}") != 1:
                raise LibraryError(f"{topic}: the {language} answer must hold {{contact_line}} once")
    elif any("{contact_line}" in words for words in answer.values()):
        raise LibraryError(f"{topic}: the answer holds {{contact_line}} but the file has no contact_line")
    try:
        limits = bounds.Bounds.from_data(topic, data["bounds"])
    except ValueError as error:
        raise LibraryError(f"{topic}: bounds: {error}") from None
    if note is not None:
        answer = {language: f"{note[language]} {answer[language]}" for language in LANGUAGES}
    return Answer(
        id=data["id"], topic=topic, version=version, status=data["status"], approver=data["approver"],
        review_note=review_note, asked_as={k: tuple(v) for k, v in asked_as.items()},
        kb_note=data["kb_note"]["term"] if note is not None else None, answer=dict(answer),
        figure_line=tuple(dict(line) for line in lines),
        contact_line=dict(contact_line) if contact_line is not None else None, figures=tuple(figures), bounds=limits,
    )


def load(directory: Path | str = DATA_DIR) -> dict[str, Answer]:
    """Read and check every answer file of ``directory``. Raises ``LibraryError`` when any rule is broken."""
    folder = Path(directory)
    found = {path.stem: path for path in folder.glob("*.json")}
    if set(found) != set(TOPICS):
        missing, extra = sorted(set(TOPICS) - set(found)), sorted(set(found) - set(TOPICS))
        raise LibraryError(f"the library needs one file per topic: missing {missing}, unknown {extra}")
    library: dict[str, Answer] = {}
    for topic in TOPICS:
        try:
            data = json.loads(found[topic].read_text(encoding="utf-8"))
        except ValueError as error:
            raise LibraryError(f"{topic}: the file is not valid JSON ({error})") from None
        library[topic] = _answer_from(data, topic)
    return library


@functools.lru_cache(maxsize=1)
def library() -> dict[str, Answer]:
    """The library in ``DATA_DIR``, loaded once."""
    return load(DATA_DIR)


# ------------------------------------------------------------------ which question is it


_FILLER = frozenset("hi hello hey ok okay thanks thank you please pls plz ria hmm ji sir madam acha accha achha haan "
                    "so and".split())
_SENTENCE = re.compile(r"[^.?!;\n]+")
_CLAIM_WORD = r"(?<!no )(?<!no claims )\bclaims?\b(?! bonus)(?! free)"

ASKS: dict[str, re.Pattern[str]] = {topic: re.compile(pattern) for topic, pattern in {
    "identity": r"\b(?:scam|fraud|fake|genuine|legit|legitimate|dhokha|asli)\b|"
                r"\bwho (?:are you|is this|is writing|am i (?:talking|speaking|chatting) (?:to|with))\b|"
                r"\bare you (?:a |an )?(?:bot|robot|human|real|person|machine|ai)\b|\bkaun (?:ho|hai|hain|bol)\b|"
                r"\btrust (?:you|this|it|kar\w*)\b|\bis this (?:real|safe|official)\b|"
                r"\bwhich company (?:are you|is this|do you)\b|\bwhere are you (?:from|calling from|writing from)\b|"
                r"\bwho do you (?:work|write) for\b",
    "commission": r"\bcommission\w*|\bbrokerage\b",
    "lapse": r"\blaps\w*",
    "ncb": r"\bncb\b|\bno claims? bonus\b",
    "idv": r"\bidv\b|\binsured (?:declared )?value\b",
    "zero_dep": r"\bzero ?dep\w*|\bzero depreciation\b|\bnil dep\w*|\bbumper to bumper\b",
    "cashless": r"\bcashless\b",
    "claims_handler": r"^(?=.*" + _CLAIM_WORD + r")(?:.*\b(?:who|whom|kaun|kisko|kise|how (?:do|can|will|should|does)|"
                      r"how to|kaise|kese|where|kahan|kidhar|process|steps|procedure)\b|.*\bwill (?:my|the|a) claim "
                      r"(?:be|get)\b)",
    "opt_out": r"^(?=.*(?:\bopt(?:ed|ing)? out\b|\boptout\b|\bunsubscrib\w*|\bstop (?:these |the |your |all |getting "
               r"|receiving )?(?:messages?|msgs?|texts?|reminders?|notifications?)\b|\bmessages? (?:band|bandh)\b))"
               r"(?=.*\b(?:how|kaise|kese|can i|what happens|kya hoga|kya hota|what if|is there a way|way to)\b)",
    "grievance": r"\bcomplain\w*|\bgrievance\w*|\bombudsman\b|\bshikayat\w*|"
                 r"\bnot (?:happy|satisfied) with (?:the |your )?(?:service|you|this|team)\b",
}.items()}
"""What marks a sentence as asking about each topic. A message is a topic only when every sentence is that one topic."""


def _near_a_person_consent_or_change(text: str) -> bool:
    words = " ".join(text.split())
    return bool(
        consent.wants_person(text) or simulated.PERSON.search(words) or consent.is_opt_out(text)
        or consent.needs_opt_out_confirm(text) or consent.wants_a_break(text) or consent.is_opt_in(text)
        or simulated.policy_change_reason(text) or simulated.only_asks_about_a_change(text)
        or simulated.CLAIM_PAST.search(words) or simulated.BANK.search(words) or simulated.IDV_CHANGE.search(words)
        or simulated.OTHER_CHANGE.search(words)
    )


def topic_for(text: str | None, *, operator_note: str | None = None) -> str | None:
    """The library topic whose bounds apply to the model's reply to this message, or None.

    The topic the message reads as (``read_topic``), unless it is one the library never bounds (``NOT_BOUNDED``)."""
    topic = read_topic(text, operator_note=operator_note)
    return topic if topic in BOUNDED else None


def read_topic(text: str | None, *, operator_note: str | None = None) -> str | None:
    """The library topic the owner's message asks about, or None (precision first: when in doubt, None)."""
    text = text or ""
    if operator_note or not text.strip() or len(text) > MAX_CHARS or re.search(r"\d", text):
        return None
    if _near_a_person_consent_or_change(text) or find_insurers(text) or _ABOUT_A_QUOTE.search(consent.normalise(text)):
        return None
    sentences = []
    for raw in _SENTENCE.findall(text.replace("’", "'")):
        plain = consent.normalise(raw)
        words = plain.split()
        if words and not set(words) <= _FILLER:
            sentences.append(plain)
    if not sentences or len(sentences) > MAX_SENTENCES:
        return None
    found: set[str] = set()
    for plain in sentences:
        if len(plain.split()) > MAX_SENTENCE_WORDS:
            return None
        topics = {topic for topic, pattern in ASKS.items() if pattern.search(plain)}
        if len(topics) != 1:
            return None
        found |= topics
    return found.pop() if len(found) == 1 else None


# ------------------------------------------------------------------ the answer and its figures


def _language(language: str | None) -> str:
    return "hinglish" if language == "hinglish" else "en"


def grievance_contact() -> str | None:
    """The partner's own grievance contact, or None when no real one is configured (the sentence is then left out).

    Read from ``Settings.partner_grievance_contact`` when that field exists (a follow-up for the branch that owns
    ``app/config.py``). Without it, the synthetic stand-in ``DEMO_GRIEVANCE_CONTACT`` is used only in a demo run, one
    whose partner is still the demo partner (``config.DEFAULT_PARTNER_NAME``); any other deployment gets None, so no
    owner is ever sent a placeholder address."""
    settings = get_settings()
    if hasattr(settings, "partner_grievance_contact"):
        value = settings.partner_grievance_contact
    elif getattr(settings, "partner_name", None) == config.DEFAULT_PARTNER_NAME:
        value = DEMO_GRIEVANCE_CONTACT
    else:
        value = None
    return " ".join(str(value or "").split()) or None


def allowed_contacts(answer: Answer) -> frozenset[str]:
    """The contact details a free reply on this answer's topic may give: the configured grievance contact, for the
    answer that carries it; none for any other."""
    contact = grievance_contact() if answer.contact_line else None
    return frozenset({contact}) if contact else frozenset()


def _wording(answer: Answer, language: str) -> str:
    """The answer's wording with the partner's name, and the contact line when a usable contact is configured.

    The contact line must pass ``grounding.verify`` on its own (a phone number, say, has no tool result behind it):
    a line that does not is left out, and the answer stands without it."""
    partner = get_settings().partner_name
    text = answer.answer[language]
    if "{contact_line}" in text:
        line = ""
        contact = grievance_contact() if answer.contact_line else None
        if contact:
            line = answer.contact_line[language].replace("{grievance_contact}", contact)  # type: ignore[index]
            if not grounding.verify(line.replace("{partner}", partner), grounding.build_ledger([]),
                                    language=language).ok:
                line = ""
        text = " ".join(text.replace("{contact_line}", line).split())
    return text.replace("{partner}", partner)


def answer_text(answer: Answer, language: str, tool_calls: Iterable[dict[str, Any]] | None,
                today: date | datetime | str | None = None) -> tuple[str, list[dict[str, Any]]]:
    """The answer as the owner reads it, and the sources of its figures.

    The wording, with the partner's name from the settings, then the first figure line whose every reference can be
    filled from these tool results and that passes ``grounding.verify``. With no such line the answer goes out without
    a figure: it stands on its own."""
    language = _language(language)
    base = _wording(answer, language)
    calls = list(tool_calls or [])
    if calls:
        ledger = grounding.build_ledger(calls, today=today)
        for line in answer.figure_line:
            verdict = grounding.verify(f"{base} {line[language]}", ledger, language=language)
            if verdict.ok:
                return verdict.text, list(verdict.sources)
    return base, []


def allowed_figures(answer: Answer, tool_calls: Iterable[dict[str, Any]] | None,
                    today: date | datetime | str | None = None, language: str = "en") -> frozenset[str]:
    """The values of the answer's figures in these tool results, by value (see ``bounds.numbers``)."""
    calls = list(tool_calls or [])
    if not calls or not answer.figures:
        return frozenset()
    ledger = grounding.build_ledger(calls, today=today)
    values: set[str] = set()
    for ref in answer.figures:
        filled = claims.resolve("{{" + ref + "}}", ledger, _language(language))
        if not filled.problems:
            values.update(bounds.numbers(filled.text))
    return frozenset(values)


def inside(answer: Answer, text: str, language: str, tool_calls: Iterable[dict[str, Any]] | None,
           today: date | datetime | str | None = None) -> bounds.Verdict:
    """Does ``text``, a free reply to a question on ``answer.topic``, stay inside the answer's bounds?"""
    calls = list(tool_calls or [])
    verdict = bounds.check(answer.bounds, text, language=_language(language),
                           allowed_figures=allowed_figures(answer, calls, today, language),
                           allowed_contacts=allowed_contacts(answer), own_case=about_own_case(answer, calls))
    if answer.topic in FIXED:
        own = answer_text(answer, language, calls, today)[0]
        if bounds.normalise(text) != bounds.normalise(own):
            return bounds.Verdict(False, ("fixed: this topic takes the library's wording only",
                                          *verdict.problems))
    return verdict


def about_own_case(answer: Answer, tool_calls: Iterable[dict[str, Any]] | None) -> bool:
    """Did the model answer a definition question from the owner's own data beyond the topic's own figures?

    True for an answer about a term the knowledge base defines (``kb_note``) when the model called a tool none of the
    topic's figures comes from (their quotes, their policy): "does my policy have zero dep?" answered from
    ``get_quotes``. Such a reply is then checked without the figure check (``bounds.check(own_case=True)``): it
    carries the owner's figures, which grounding has checked. The disclosures still apply (``own_case_must_say`` where
    the topic gives one: zero dep needs only its name there), and a promise, a contact, a forbidden claim or another
    topic still fails it. A lapse reply must still say the car is not insured, whatever tool the model called."""
    if answer.kb_note is None:
        return False
    own = {_tool_of(ref) for ref in answer.figures}
    return any(call.get("name") not in own for call in tool_calls or [] if isinstance(call, dict))


# ------------------------------------------------------------------ the hook behind the router


def takes_every_reply(ctx: TurnContext) -> bool:
    """Will ``bound`` replace whatever free text the model writes on this turn with the library's answer?

    True only behind the rules-first router, on a turn with no note from a person, when the owner's message is a
    question on a fixed topic whose answer has loaded: there any reply but the library's own wording is outside the
    bounds. The Claude assistant asks this before it sends back a draft that failed only on what the assistant never
    says (RR-139): such a draft goes to ``bound``, which sends the library's answer in its place, as it did before that
    check existed, instead of a retry that ends in "didn't follow" or a hand-over. Never raises: False when unsure."""
    try:
        from app.ai import router  # late import: the router imports this module

        if not router.enabled() or ctx.operator_note:
            return False
        topic = topic_for(ctx.text, operator_note=ctx.operator_note)
        return topic in FIXED and topic in BOUNDED and topic in library()
    except Exception:
        return False


def bound(ctx: TurnContext, reply: AssistantReply) -> AssistantReply:
    """The reply to send for this turn: ``reply`` itself, or the library's answer when ``reply`` left its bounds.

    Called by ``app.ai.router.RulesFirstAssistant`` with the model's reply. Never raises."""
    try:
        if reply.answered_by != "model" or reply.handoff_reason is not None or ctx.operator_note:
            return reply
        topic = topic_for(ctx.text, operator_note=ctx.operator_note)
        if topic is None:
            return reply
        answer = library()[topic]
    except Exception as error:  # the library must never end a turn: the model's reply stands
        log.warning("answer library not used: renewal=%s error=%s", ctx.renewal_id, type(error).__name__)
        return reply
    language = _language(ctx.language)
    try:
        verdict = inside(answer, reply.text, language, reply.tool_calls, ctx.now)
    except Exception as error:  # a check that cannot run fails closed
        verdict = bounds.Verdict(False, (f"check_failed: {type(error).__name__}",))
    _count(answer, verdict.ok)
    kinds = sorted({problem.split(":", 1)[0] for problem in verdict.problems})
    log.info("answer library: renewal=%s topic=%s answer=%s version=%s inside=%s problems=%s", ctx.renewal_id, topic,
             answer.id, answer.version, verdict.ok, ",".join(kinds) or "-")
    if verdict.ok:
        return reply
    # From here on the model's reply is never sent: it was judged out of bounds.
    try:
        return _replace(ctx, reply, answer, language, kinds)
    except Exception as error:
        log.warning("answer library sent the safe line: renewal=%s answer=%s error=%s", ctx.renewal_id, answer.id,
                    type(error).__name__)
        return AssistantReply(text=render.safe_fallback(language), language=language, answered_by="simulated")


def _replace(ctx: TurnContext, reply: AssistantReply, answer: Answer, language: str,
             kinds: list[str]) -> AssistantReply:
    """The library's answer in place of ``reply`` (the fixed safe line when the wording cannot be built), then the
    audit row and the history note. Neither of those can stop the replacement: a failure is logged."""
    try:
        text, sources = answer_text(answer, language, reply.tool_calls, ctx.now)
    except Exception as error:
        log.warning("answer library wording failed, safe line sent: renewal=%s answer=%s error=%s", ctx.renewal_id,
                    answer.id, type(error).__name__)
        text, sources = render.safe_fallback(language), []
    replacement = AssistantReply(text=text, language=language, answered_by="simulated", tool_calls=reply.tool_calls,
                                 sources=sources, show_options=reply.show_options, handoff_reason=None)
    detail = {"reason": AUDIT_REASON, "topic": answer.topic, "answer_id": answer.id, "version": answer.version,
              "status": answer.status, "approver": answer.approver, "problems": kinds}
    own = ctx.conn is None
    try:
        conn = db.connect() if own else ctx.conn
    except Exception as error:
        log.warning("answer library replacement not audited: renewal=%s answer=%s error=%s", ctx.renewal_id,
                    answer.id, type(error).__name__)
        return replacement
    try:
        try:
            with db.transaction(conn):
                audit.record(conn, int(ctx.renewal_id), AUDIT_ACTOR, "reply_blocked", detail)
        except Exception as error:
            log.warning("answer library replacement not audited: renewal=%s answer=%s error=%s", ctx.renewal_id,
                        answer.id, type(error).__name__)
        try:
            _note_in_history(conn, int(ctx.renewal_id), text)
        except Exception as error:  # the answer is sent all the same
            log.warning("answer library turn not added to the history: renewal=%s error=%s", ctx.renewal_id,
                        type(error).__name__)
    finally:
        if own:
            conn.close()
    return replacement


def _note_in_history(conn: Any, renewal_id: int, text: str) -> bool:
    """Tell the model's stored history what the owner was told instead of its reply. Never raises."""
    try:
        agent = importlib.import_module("app.ai.agent")
        prompt = importlib.import_module("app.ai.prompt")
        key = prompt.history_key()
        history, stored_key, readable = agent._load_history(conn, renewal_id)
        if not readable or not history or stored_key != key:
            return False
        told = {"role": "assistant", "content": [{"type": "text", "text": text}]}
        added = [{"role": "user", "content": HISTORY_NOTE}, told] if history[-1].get("role") == "assistant" else [told]
        with db.transaction(conn):
            agent._save_history(conn, renewal_id, history + added, key)
        return True
    except Exception as error:  # the answer is sent all the same
        log.warning("answer library turn not added to the history: renewal=%s error=%s", renewal_id,
                    type(error).__name__)
        return False


# ------------------------------------------------------------------ counts


_lock = threading.Lock()
_status: dict[str, Any] = {"checked": 0, "inside": 0, "replaced": 0, "by_topic": {}, "last": None}


def _count(answer: Answer, ok: bool) -> None:
    with _lock:
        _status["checked"] += 1
        _status["inside" if ok else "replaced"] += 1
        topic = _status["by_topic"].setdefault(answer.topic, {"inside": 0, "replaced": 0})
        topic["inside" if ok else "replaced"] += 1
        _status["last"] = {"topic": answer.topic, "answer_id": answer.id, "inside": ok}


def library_status() -> dict[str, Any]:
    """``{checked, inside, replaced, by_topic, last}``: model replies checked against the library since the start."""
    with _lock:
        return {**_status, "by_topic": {k: dict(v) for k, v in _status["by_topic"].items()},
                "last": dict(_status["last"]) if _status["last"] else None}


def reset_library_status() -> None:
    """Forget the counts (tests)."""
    with _lock:
        _status.update({"checked": 0, "inside": 0, "replaced": 0, "by_topic": {}, "last": None})
