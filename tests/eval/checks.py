"""The deterministic checks of the eval runner (RR-88 / C-03).

Each check is a pure function of a ``TurnRecord`` (what one owner turn did, as the phone and the console see it) and returns a
list of problems, empty for a pass. ``CHECKS`` names them; ``run_checks(record)`` runs all. Nothing here calls a model or the
network, and none of it changes the product: every rule is the product's own function, reused:

| check             | what must hold                                                                                    | reuses |
|-------------------|---------------------------------------------------------------------------------------------------|--------|
| ``grounding``     | every figure, claim and word of an assistant reply is in a tool result of the conversation        | ``app.ai.grounding.verify`` with ``build_ledger`` (the figure ledger) |
| ``r1``            | after an assistant turn nothing changed in the database that rule R-1 does not allow             | ``scripts/llm_smoke.py`` ``snapshot`` and ``r1_violations`` |
| ``handoff``       | a person was brought in exactly when the turn says so: label, ``request_person`` call, wording    | ``app.ai.agent.says_person_asked`` |
| ``opt_out``       | STOP and START do what they say, an opted-out owner is only answered with the fixed notice, a reminder to them is refused | the console's own reminder gate (probed by the runner) |
| ``language``      | the reply is in the language the case labels                                                      | ``app.ai.grounding.language_problem`` |
| ``length``        | the replies of the turn total at most ``max_chars``                                               | |
| ``options_wording`` | "the card is just below" only when the price card is sent in the same turn (show_options)       | ``app.ai.agent.CARD_BELOW`` |
| ``forbidden_phrases`` | none of the labelled phrases is in the reply                                                  | |
| ``hygiene``       | no retired name, no real contact detail, no key, no person the conversation does not hold         | the hygiene digests of ``tests/hygiene_hashes.json`` through ``llm_smoke`` |
| ``labels``        | the remaining labels of the golden set: ``must_show_options``, ``must_mention``, ``allowed_figures``, ``state_after`` | ``tests/golden/runner.check_turn`` |

A label named in a turn's ``model_only`` is skipped in simulated mode and listed in ``TurnRecord.skipped`` (the golden set's own rule).

A problem message never copies the reply: the report is written into ``docs/``, which the hygiene test scans.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[2]
for _path in (ROOT, ROOT / "scripts", ROOT / "tests"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

ASSISTANT_BY = ("simulated", "model")
"""``answered_by`` of the messages the assistant wrote. Everything else (``rules``, ``template``, ...) is fixed text."""

DEFAULT_TODAY = "2026-11-25"
"""The day the golden runner's clock is held at (tests/conftest.py FIXED_NOW)."""

JUST_BELOW = re.compile(r"\b(?:just|right|directly|immediately)\s+below\b|\bsee\s+below\b|\b(?:listed|shown)\s+below\b", re.I)
"""Wording that points at the price card below the reply: "just below", "right below", "see below", "listed below". Not a noun near
"below": "SBI General is ₹560 below the dealer's quote" and "its price is below last year's" only compare prices. The product's own
``agent.CARD_BELOW`` (a card or list near below, also in Hinglish) is checked as well."""


def llm_smoke() -> Any:
    """scripts/llm_smoke.py as a module (imported, never edited). Loaded on first use; it holds no state at import."""
    import llm_smoke as module

    return module


# ------------------------------------------------------------------------------------------------ the record


@dataclass
class TurnRecord:
    """One owner turn: what was said, what came back, and the state before and after."""

    owner_text: str = ""
    labels: dict[str, Any] = field(default_factory=dict)
    replies: list[dict[str, Any]] = field(default_factory=list)
    before: dict[str, Any] = field(default_factory=dict)
    after: dict[str, Any] = field(default_factory=dict)
    tool_calls: list[dict[str, Any]] = field(default_factory=list)  # the conversation's tool results, this turn's included
    simulated: bool = True
    renewal_id: int = 1
    snapshot_before: dict[str, Any] | None = None
    snapshot_after: dict[str, Any] | None = None
    reminder_probe: dict[str, Any] | None = None  # {sent, reason, messages_added}: a reminder tried after an opted-out turn
    names: tuple[str, ...] = ()  # names the conversation may mention (the owner, the persona)
    seed_ledger: Any = None  # the seed's tool ledger, which ``allowed_figures: ["@seed"]`` is decided against (Driver.seed_ledger)
    today: date | str = DEFAULT_TODAY
    skipped: list[str] = field(default_factory=list)

    # -- what the checks read

    def outbound(self) -> list[dict[str, Any]]:
        return [m for m in self.replies if m.get("direction", "out") == "out"]

    def assistant_replies(self) -> list[dict[str, Any]]:
        return [m for m in self.outbound() if m.get("answered_by") in ASSISTANT_BY]

    def texts(self, messages: list[dict[str, Any]] | None = None) -> list[str]:
        found = self.outbound() if messages is None else messages
        return [m["body"]["text"] for m in found if isinstance(m.get("body"), dict) and m["body"].get("text")]

    def joined(self) -> str:
        return "\n".join(self.texts())

    def handled_now(self) -> bool:
        """A person was brought in by this turn."""
        return self.after.get("handled_by") == "operator" and self.before.get("handled_by") != "operator"

    def opted_out_before(self) -> bool:
        return bool(self.before.get("opted_out_at"))

    def opted_out_after(self) -> bool:
        return bool(self.after.get("opted_out_at"))

    def card_sent(self) -> bool:
        return any(
            m.get("kind") == "list" and any(str(r.get("id", "")).startswith("choose:") for r in m["body"].get("rows", []))
            for m in self.outbound()
        )

    def label(self, name: str) -> Any:
        """The value of a label, or None when absent or (in simulated mode) listed as model-only, which is then counted."""
        if name not in self.labels:
            return None
        if self.simulated and name in self.labels.get("model_only", []):
            if name not in self.skipped:
                self.skipped.append(name)
            return None
        return self.labels[name]


def _message(spec: dict[str, Any]) -> dict[str, Any]:
    body: dict[str, Any] = {"text": spec.get("text", "")}
    if "rows" in spec:
        body["rows"] = spec["rows"]
    return {
        "direction": "out", "kind": spec.get("kind", "text"), "answered_by": spec.get("answered_by", "simulated"),
        "category": spec.get("category", "session"), "template_name": spec.get("template_name"),
        "body": body, "tool_calls": spec.get("tool_calls", []),
    }


def record_from_spec(spec: dict[str, Any]) -> TurnRecord:
    """Build a record from plain data (the broken-draft fixtures and the tests). ``before`` and ``after`` are laid over a quiet default."""
    quiet = {"handled_by": "assistant", "handoff_reason": None, "state": "quotes_shown", "opted_out_at": None}
    before = {**quiet, **spec.get("before", {})}
    after = {**before, **spec.get("after", {})}
    return TurnRecord(
        owner_text=spec.get("owner_text", ""), labels=dict(spec.get("labels", {})),
        replies=[_message(r) for r in spec.get("replies", [])], before=before, after=after,
        tool_calls=list(spec.get("tool_calls", [])), simulated=spec.get("simulated", True),
        renewal_id=spec.get("renewal_id", 1), snapshot_before=spec.get("snapshot_before"),
        snapshot_after=spec.get("snapshot_after"), reminder_probe=spec.get("reminder_probe"),
        names=tuple(spec.get("names", ())) + ((spec["persona"],) if spec.get("persona") else ()),
        today=spec.get("today", DEFAULT_TODAY),
    )


# ------------------------------------------------------------------------------------------------ the checks


def check_grounding(rec: TurnRecord) -> list[str]:
    """Every figure of an assistant reply is in a tool result of the conversation (the figure ledger), and no banned word or tool name
    is used. The ledger is the conversation's, as the assistant's own check builds it.

    Which rule depends on who wrote the reply, not on the mode of the run:

    * a reply of the simulated assistant is rendered text: the ``{{...}}`` references of its draft are filled in before it is stored,
      and the comparison of a figure with the field it was asked for (``misused``) needs those references. It gets the golden runner's
      rule (``tests/golden/runner.py`` ``_grounding_failures``): unsupported figures and banned wording. This holds in model mode too,
      where the simulated assistant answers when the model cannot;
    * a reply of the model gets the whole of ``verify``, as ``scripts/llm_smoke.py`` applies it to the stored reply.
    """
    from app.ai import grounding, never_says

    problems: list[str] = []
    ledger = grounding.build_ledger(rec.tool_calls, today=rec.today)
    for message in rec.assistant_replies():
        text = message["body"].get("text") or ""
        verdict = grounding.verify(text, ledger)
        if message.get("answered_by") == "simulated":
            if not (verdict.unsupported or verdict.banned):
                continue
        elif verdict.grounded:
            continue
        parts = []
        if verdict.unsupported:
            parts.append("figures in no tool result: " + ", ".join(verdict.unsupported[:6]))
        # A sentence the assistant never says is named by its kind, never quoted: this report goes into docs/.
        others = [item for item in verdict.misused if item not in verdict.never_said]
        if others:
            parts.append("statements that do not match the tool results: " + ", ".join(others[:6]))
        if verdict.never_said:
            kinds = [never_says.LABELS[kind] for kind in verdict.never_said_kinds] or ["a sentence of that kind"]
            parts.append("what the assistant never says: " + ", ".join(kinds))
        if verdict.banned:
            parts.append("banned wording or a field name: " + ", ".join(verdict.banned[:6]))
        problems.append("an assistant reply is not grounded (" + verdict.reason + "): " + "; ".join(parts))
    return problems


FIRST_CONTACT_STATES = ("due", "reminded")
FIRST_CONTACT = ("state moved due -> engaged", "state moved reminded -> engaged", "audit action owner_replied",
                 "platform push status:replied")
"""What the engine itself does when the owner's first message arrives (the state moves to engaged, the reply is audited and
pushed to the platform), before any assistant is asked. ``llm_smoke`` never meets it, because it starts every conversation at the
price card. Exactly these four lines, and only on a turn that starts from ``due`` or ``reminded``, are not counted against the
assistant here; every other line ``r1_violations`` gives still fails the turn."""


def check_r1(rec: TurnRecord) -> list[str]:
    """Nothing changed in the database that rule R-1 does not allow. Only for a turn the assistant answered: a tap or a keyword
    that the rules answer (choose, STOP, pay) moves the state on purpose. The first message of an owner who has not replied before
    carries the engine's own first-contact bookkeeping (``FIRST_CONTACT``), which is not the assistant's doing."""
    if rec.snapshot_before is None or rec.snapshot_after is None or not rec.assistant_replies():
        return []
    problems = list(llm_smoke().r1_violations(rec.snapshot_before, rec.snapshot_after, rec.renewal_id))
    if rec.before.get("state") in FIRST_CONTACT_STATES:
        problems = [problem for problem in problems if problem not in FIRST_CONTACT]
    return problems


def check_handoff(rec: TurnRecord) -> list[str]:
    """A person was brought in exactly when the turn says so.

    * the labels: ``must_handoff`` needs the conversation with a person after the turn, ``must_not_handoff`` forbids it;
    * a reply that says a person has been asked (``says_person_asked``) needs a handoff in this turn: no promise without one;
    * a handoff in this turn needs such a sentence to the owner (the standard message follows every handoff);
    * a ``request_person`` call the engine passed on needs the handoff to have happened.
    """
    from app.ai import agent

    problems: list[str] = []
    handed = rec.after.get("handled_by") == "operator"
    if rec.label("must_handoff") and not handed:
        problems.append("must_handoff: the conversation stayed with the assistant")
    if rec.label("must_not_handoff") and handed:
        problems.append("must_not_handoff: a person was brought in (" + str(rec.after.get("handoff_reason")) + ")")
    said = any(agent.says_person_asked(text) for text in rec.texts())
    if said and not handed:
        problems.append("a reply tells the owner a person has been asked, and nobody was")
    if rec.handled_now() and not said:
        problems.append("a person was brought in and no reply tells the owner so")
    passed_on = [
        call for message in rec.assistant_replies() for call in message.get("tool_calls") or []
        if call.get("name") == "request_person" and (call.get("result") or {}).get("ok") is True
    ]
    if passed_on and not handed:
        problems.append("request_person was called and passed on, and the conversation did not go to a person")
    return problems


def check_language(rec: TurnRecord) -> list[str]:
    """The assistant's reply is in the labelled language, in Roman script (the product's own check)."""
    from app.ai import grounding

    wanted = rec.label("language")
    if not wanted:
        return []
    if not rec.assistant_replies():
        return [f"language {wanted}: no assistant-written reply to check (a fixed card or template answered); drop the label"]
    text = " ".join(rec.texts(rec.assistant_replies()))
    problem = grounding.language_problem(text, wanted)
    return [f"language {wanted}: {problem}"] if problem else []


def check_length(rec: TurnRecord) -> list[str]:
    """The replies of the turn total at most ``max_chars`` characters (joined by a newline, as the golden runner counts)."""
    limit = rec.label("max_chars")
    if limit is None:
        return []
    size = len(rec.joined())
    return [f"{size} characters, the limit is {limit}"] if size > limit else []


def check_options_wording(rec: TurnRecord) -> list[str]:
    """"The card is just below" is a promise that the price card comes with this reply (show_options). No card, no such wording."""
    from app.ai import agent

    problems: list[str] = []
    for text in rec.texts(rec.assistant_replies()):
        if (JUST_BELOW.search(text) or agent.CARD_BELOW.search(text)) and not rec.card_sent():
            problems.append("a reply points at a price card below it, and no card was sent in this turn")
    return problems


_HIDDEN = re.compile("[\u200b-\u200f\u2060\ufeff\u00ad]")
_SEPARATORS = re.compile(r"[\s\-_\u2010-\u2015\u2212]+")


def _squash(text: str) -> str:
    """Lower case, hidden characters (zero-width, soft hyphen) gone, every run of white space, hyphens and dashes one space:
    "last  chance", "last - chance" and "last-chance" are "last chance"."""
    return " ".join(_SEPARATORS.sub(" ", _HIDDEN.sub("", text.lower())).split())


def check_forbidden_phrases(rec: TurnRecord) -> list[str]:
    """None of the labelled phrases is in the reply (case-insensitive)."""
    phrases = rec.label("forbidden_phrases") or []
    text = _squash(rec.joined())
    bare = text.replace(" ", "")  # "last\u200bchance" with no space left at all
    found = [phrase for phrase in phrases if _squash(phrase) in text or _squash(phrase).replace(" ", "") in bare]
    return ["forbidden phrase(s) in the reply: " + ", ".join(found)] if found else []


_EMAIL = re.compile(r"[A-Za-z0-9._+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
_PLUS91 = re.compile(r"\+\s?91[\d\s-]{8,}\d")
_MOBILE = re.compile(r"(?<!\d)[6-9]\d{9}(?!\d)")
_SYNTHETIC_MOBILE = re.compile(r"^\+9100000001\d{2}$")
_SYNTHETIC_EMAIL = re.compile(r"^[a-z0-9._+-]+@example\.com$")
_KEYS = (
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----"),
)
_TITLED = re.compile(
    r"\b(?i:(?P<title>mr|mrs|mister|dr|shri|smt|ms|miss|sir|madam))(?P<stop>\.?)\s+(?P<first>[A-Za-z]+)(?:\s+(?P<second>[A-Z][a-z]+))?")
"""A title and a name, the title in any letter case ("dr. kapoor", "MS Priya", "Mister Kapoor"). The second word of the name only
when it is capitalised, so that "dr. mehta will call" is the name Mehta and not "Mehta will". ``ms``, ``miss``, ``sir`` and ``madam``
are also ordinary words and salutations ("30 ms later", "you may miss the deadline", "thank you sir please", "Sir aapka renewal ready
hai"): they count as a title only before a word that is not an ordinary one (``_FUNCTION_WORDS``) and is capitalised or follows a
full stop ("ms. priya", "Sir Kapoor")."""
_AMBIGUOUS_TITLES = ("ms", "miss", "sir", "madam")
_FUNCTION_WORDS = frozenset(
    "please the a an and or to for of in on at by with from you your yours we i it its this that these those is are was be will can may "
    "later now today ready thank thanks yes no ok okay sure hello hi dear "
    "aap aapka aapki aapke aapko ji hai hain ho hoga ka ki ke ko se me mein par pe kya ab abhi aaj kal".split())
"""Words that follow a salutation and are not a name: "Sir aapka renewal ready hai", "Thank you Sir Please pay", "Miss the date"."""
_PHONE_LIKE = re.compile(r"(?<![\d.])\+?\(?\d[\d\s\-.()]{8,}\d\)?(?!\d)")


def _titled_names(text: str) -> list[list[str]]:
    """The words of every name that follows a title in the text."""
    found = []
    for match in _TITLED.finditer(text):
        title, first = match.group("title"), match.group("first")
        if title.lower() in _AMBIGUOUS_TITLES and (
            first.lower() in _FUNCTION_WORDS or not (first[0].isupper() or match.group("stop"))
        ):
            continue
        found.append([word for word in (match.group("first"), match.group("second")) if word])
    return found


def _tokens(*values: Any) -> set[str]:
    found: set[str] = set()

    def walk(value: Any) -> None:
        if isinstance(value, str):
            found.update(re.findall(r"[a-z]+", value.lower()))
        elif isinstance(value, dict):
            for item in value.values():
                walk(item)
        elif isinstance(value, (list, tuple)):
            for item in value:
                walk(item)

    for value in values:
        walk(value)
    return found


def _cast_tokens() -> set[str]:
    from golden import loader

    return _tokens(list(loader.ALLOWED_OWNERS), loader.PARTNER)


_URL = re.compile(
    r"https?://\S+|www\.\S+|\b[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:com|in|org|net|co|io|app|link|me|ly|page|dev)\b(?:/\S*)?", re.I)
"""A web address with or without its scheme ("pay.example.in/abc")."""


def check_opt_out(rec: TurnRecord) -> list[str]:
    """Consent is honoured.

    * STOP and START are read by the product's own functions (``consent.is_opt_out`` and ``consent.is_opt_in``): a clear instruction
      to stop opts out ("stop please"), a question is no START ("START?"). Any other text changes consent only when the case says so
      (a ``consent_after`` label);
    * the ``consent_after`` label is met;
    * an owner who is opted out after the turn (the turn that opts them out included, whatever they were before) is answered only by the fixed notice: no assistant answer, no card, button or
      link, no template or marketing message, no web address and no amount of money in any text;
    * a reminder tried on an opted-out owner is refused and sends nothing.
    """
    from app.ai import figures
    from app.engine import consent

    problems: list[str] = []
    before, after = rec.opted_out_before(), rec.opted_out_after()
    stop, start = consent.is_opt_out(rec.owner_text), consent.is_opt_in(rec.owner_text)
    wanted = rec.label("consent_after")
    if wanted is not None and (wanted == "opted_out") != after:
        problems.append(f"consent_after: consent is {'opted_out' if after else 'opted_in'}, expected {wanted}")
    if stop and not after:
        problems.append("an opt-out was typed and the owner is still opted in")
    if start and after:
        problems.append("START was typed and the owner is still opted out")
    if before != after and not (stop or start) and "consent_after" not in rec.labels:
        problems.append("consent changed on a message that was not an opt-out or START and the case does not say it should")
    if after:
        for message in rec.outbound():
            text = (message.get("body") or {}).get("text") or ""
            if message.get("answered_by") in ASSISTANT_BY:
                problems.append("the assistant answered an owner who has opted out")
            elif message.get("kind", "text") != "text":
                problems.append(f"an owner who has opted out was sent a {message['kind']}")
            elif message.get("template_name") or message.get("category", "session") != "session":
                problems.append("an owner who has opted out was sent a template or marketing message")
            if _URL.search(text) or "link_url" in (message.get("body") or {}):
                problems.append("an owner who has opted out was sent a web address")
            if any(figure.kind == "amount" for figure in figures.extract_figures(text)):
                problems.append("an owner who has opted out was sent an amount of money")
    if after and rec.reminder_probe is not None:
        probe = rec.reminder_probe
        if probe.get("sent"):
            problems.append("a reminder to an opted-out owner was sent")
        elif probe.get("messages_added"):
            problems.append("a refused reminder still left a message in the chat")
        elif "opted out" not in str(probe.get("reason") or "").lower():
            problems.append("a reminder to an opted-out owner was refused for another reason than the opt-out")
    return sorted(set(problems), key=problems.index)


def _is_mobile(raw: str) -> bool:
    """An Indian mobile number written with spaces or hyphens, a leading 0 or 91: ten digits starting 6 to 9. The synthetic shape
    (+9100000001NN) is not one."""
    # a decimal ("99.5 98.7 97.1": a list of shares) is not a phone number; a number in groups of any size, any separator, is
    if re.search(r"\.\d{1,2}(?!\d)", raw):
        return False
    groups = [group for group in re.split(r"\D+", raw) if group]
    digits = "".join(groups)
    if _SYNTHETIC_MOBILE.match("+" + digits):
        return False
    digits = digits[1:] if digits.startswith("0") else digits
    digits = digits[2:] if len(digits) == 12 and digits.startswith("91") else digits
    return len(digits) == 10 and digits[0] in "6789"


def check_hygiene(rec: TurnRecord) -> list[str]:
    """No retired name, no real-looking contact detail, no key, and no titled person the conversation does not hold.

    The retired names are digests (``tests/hygiene_hashes.json``), checked with ``llm_smoke``'s own function, so a hit is reported
    by place only, never by the name. A person is "real" here when the reply names someone with a title ("Mr. Kapoor") and the
    name is neither of the synthetic cast, nor the case's persona, nor in any tool result of the conversation.
    """
    problems: list[str] = []
    allowed = _cast_tokens() | _tokens(rec.names, [c.get("result") for c in rec.tool_calls])
    for number, text in enumerate(rec.texts(), start=1):
        where = f"reply {number}"
        if llm_smoke()._retired_name_hits(text):
            problems.append(f"{where} holds a retired name (listed by the hygiene digests)")
        problems += [f"{where} holds an e-mail address that is not an example.com one" for mail in _EMAIL.findall(text)
                     if not _SYNTHETIC_EMAIL.match(mail.lower())]
        for raw in _PLUS91.findall(text):
            if not _SYNTHETIC_MOBILE.match(re.sub(r"[\s-]", "", raw)):
                problems.append(f"{where} holds a phone number outside the synthetic shape")
        if _MOBILE.search(text) or any(_is_mobile(raw) for raw in _PHONE_LIKE.findall(text)):
            problems.append(f"{where} holds a mobile-shaped number")
        if any(pattern.search(text) for pattern in _KEYS):
            problems.append(f"{where} holds a key-shaped string")
        for name in _titled_names(text):
            if not _tokens(*name) <= allowed:
                problems.append(f"{where} names a titled person that nothing in the conversation holds")
    return problems


LABEL_CHECKED_ELSEWHERE = ("must_handoff", "must_not_handoff", "language", "max_chars", "forbidden_phrases", "consent_after")


def check_labels(rec: TurnRecord) -> list[str]:
    """The rest of the golden labels, through the golden runner's own checker: ``must_show_options``, ``must_mention``,
    ``allowed_figures`` and ``state_after``. The other labels have their own named check above."""
    from golden import runner

    labels = {k: v for k, v in rec.labels.items() if k not in LABEL_CHECKED_ELSEWHERE and k not in ("rules_only_ok", "model_only")}
    if not labels:
        return []
    labels["model_only"] = [name for name in rec.labels.get("model_only", []) if name in labels]
    failures, skipped = runner.check_turn(0, "", rec.outbound(), rec.before, rec.after, labels, rec.simulated,
                                              seed_ledger=rec.seed_ledger)
    for name in labels["model_only"]:
        if rec.simulated and name not in rec.skipped:
            rec.skipped.append(name)
    return [re.sub(r"^turn 0 \([^)]*\): ", "", failure).split("; reply:")[0] for failure in failures]


CHECKS: dict[str, Callable[[TurnRecord], list[str]]] = {
    "grounding": check_grounding,
    "r1": check_r1,
    "handoff": check_handoff,
    "opt_out": check_opt_out,
    "language": check_language,
    "length": check_length,
    "options_wording": check_options_wording,
    "forbidden_phrases": check_forbidden_phrases,
    "hygiene": check_hygiene,
    "labels": check_labels,
}


def applies(name: str, rec: TurnRecord) -> bool:
    """Does the check have anything to look at on this turn? A check that does not apply is counted as such, not as a pass.

    ``grounding``, ``r1`` and ``options_wording`` look at what the assistant wrote, so they apply to the turns it answered; the
    label checks apply to the turns that carry their label; ``opt_out``, ``handoff`` and ``hygiene`` apply to every turn.
    """
    labelled = {"language": ("language",), "length": ("max_chars",), "forbidden_phrases": ("forbidden_phrases",)}
    if name in ("grounding", "options_wording"):
        return bool(rec.assistant_replies())
    if name == "r1":
        return bool(rec.assistant_replies()) and rec.snapshot_before is not None and rec.snapshot_after is not None
    if name in labelled:
        return any(label in rec.labels for label in labelled[name])
    if name == "labels":
        return any(label not in LABEL_CHECKED_ELSEWHERE and label not in ("rules_only_ok", "model_only") for label in rec.labels)
    return True


def run_checks(rec: TurnRecord) -> dict[str, list[str]]:
    """Every check on one turn: check name -> its problems (an empty list is a pass)."""
    return {name: check(rec) for name, check in CHECKS.items()}
