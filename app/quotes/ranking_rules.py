"""The broker's ranking rule file: versioned, approved by compliance, applied by ``compare`` (RR-71, P-02).

Rules decide. ``app/data/ranking_rules.json`` is the only thing that orders insurers besides price,
and the broker's compliance team owns it (see docs/ranking-rules.md). Each version holds:

* ``rules``: a closed list of facts-only rules (``RULE_SPEC``). A key that is not on the list, or
  any word about money paid to the broker (commission, payout, brokerage ...), refuses the file;
* ``drafted_by`` and, once signed off, ``approval``: who approved it, their role, when, and the
  SHA-256 of the canonical ``rules`` text (``digest``). An edit after sign-off breaks the digest
  and the version stops being approved; nobody may approve their own draft.

The owner-facing wording (cards and assistant) states the fixed rule "your current insurer, then
the three lowest premiums". A version that changes either (``STATED_RULES``) gets the status
``not applied: ...`` naming that wording, and never comes into force, until the wording follows the file.

The version in force at a moment is the highest-numbered approved version whose effective time
(and approval time) has come. With no such version, or a file that cannot be read, the built-in
neutral order applies (version 0: the current insurer first, then premium from low to high, the
same order the product has used from the start), and the problem is reported, never hidden.

Every order and shortlist made on a stored quote set is written to the decision log
(``<var>/ranking_log.jsonl``, append-only) with the rule version, its digest, who approved it and
the reason each insurer was shown. Writing the log never stops a card.

``python -m app.quotes.ranking_rules`` prints each version, its status and its digest.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import string
import threading
import unicodedata
from collections import OrderedDict
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

from app import clock
from app.config import get_settings
from app.models import Quote, QuoteSet
from app.quotes import catalog

log = logging.getLogger(__name__)

RULES_FILE = Path(__file__).resolve().parent.parent / "data" / "ranking_rules.json"
RULES_FILE_ENV = "RENEWALS_RANKING_RULES_FILE"
LOG_FILE_NAME = "ranking_log.jsonl"

MONEY_WORDS = ("commission", "payout", "brokerage", "incentive", "reward", "margin", "override", "kickback", "fee")
"""No rule may name money paid to the broker: a key or value with one of these refuses the file."""

ORDER_REST_BY = ("premium_low_to_high",)
TIE_BREAKS = ("insurer_code",)

STATUS_APPROVED = "approved"
STATUS_DRAFT = "draft"
STATUS_DIGEST = "approval does not match the rules"
STATUS_OWN = "approved by its own author"
STATUS_INCOMPLETE = "approval is incomplete"
STATUS_UNSTATEABLE = "not applied: the owner-facing wording states a different rule"

OWNER_TEXT_RULE = "your current insurer, then the three lowest premiums"
"""What the owner is told about how the insurers on the card were picked."""

OWNER_TEXT_PLACES = (
    "app/engine/cards.py prices.footer, prices.footer_also and all.footer",
    "app/engine/cards_more.py prices.footer, prices.footer_also and all.footer (Hinglish)",
    "app/engine/cards_reprice.py prices.footer_choice",
    "app/ai/render.py (the price-card lines of the assistant)",
    "app/ai/tools.py (the show_options and compare_insurers descriptions)",
    "app/ai/prompt.py",
)
"""Where that wording lives. Until it follows the rule file, the file may not change what it states."""

STATED_RULES = {"current_insurer_first": True, "shortlist_lowest_count": 3}
"""The rules the owner-facing wording states. A version with other values is never applied."""

NEXT_BEST_LIMITATION = (
    "known limitation: when a group insurer leads and the group fills the card, the next-best non-group "
    "insurer is added as an extra row, but the card wording does not explain it yet (the footer still says "
    f"'{OWNER_TEXT_RULE}'); the reason is in the decision log only. Follow-up for the card owners: "
    "app/engine/cards.py, app/engine/cards_more.py, app/engine/cards_reprice.py."
)

BUILT_IN_VERSION = 0


class RankingRulesError(ValueError):
    """The rule file cannot be used. The message says what is wrong, in plain words."""


# --------------------------------------------------------------------------
# The rules of one version
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class RuleSet:
    """The rules of one version, checked. Defaults are the built-in neutral order."""

    current_insurer_first: bool = True
    order_rest_by: str = "premium_low_to_high"
    equal_premium_tie_break: str = "insurer_code"
    shortlist_lowest_count: int = 3
    group_insurer_codes: tuple[str, ...] = ()
    group_share_cap_percent: float = 25.0
    group_share_warn_percent: float = 20.0
    next_best_non_group: bool = True


REQUIRED_RULES = ("current_insurer_first", "order_rest_by", "equal_premium_tie_break", "shortlist_lowest_count")
OPTIONAL_RULES = ("group_insurer_codes", "group_share_cap_percent", "group_share_warn_percent", "next_best_non_group")
RULE_SPEC = REQUIRED_RULES + OPTIONAL_RULES
"""Every rule a version may hold. A new kind of rule needs a code change and a new approval."""


def digest(rules: dict[str, Any]) -> str:
    """SHA-256 of the canonical text of ``rules`` (sorted keys, no spaces): what compliance signs."""
    text = json.dumps(rules, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _money_words(node: Any, where: str) -> Iterator[str]:
    if isinstance(node, dict):
        for key, value in node.items():
            yield from _money_words(key, where)
            yield from _money_words(value, f"{where}.{key}")
    elif isinstance(node, list):
        for item in node:
            yield from _money_words(item, where)
    elif isinstance(node, str):
        words = set(re.findall(r"[a-z]+", node.lower()))
        for word in MONEY_WORDS:
            if word in words or (len(word) >= 6 and any(found.startswith(word) for found in words)):
                yield f"{where}: {node!r}"


def _percent(value: Any, name: str, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < float(value) <= 100:
        raise RankingRulesError(f"{where}: {name} must be a number above 0 and at most 100.")
    return float(value)


def parse_rules(raw: Any, where: str = "rules") -> RuleSet:
    """Check one version's ``rules`` and return them as a RuleSet. Raises RankingRulesError."""
    if not isinstance(raw, dict):
        raise RankingRulesError(f"{where} must be an object.")
    money = list(_money_words(raw, where))
    if money:
        raise RankingRulesError(
            f"{where}: a rule may not order insurers by money paid to the broker ({'; '.join(money)})."
        )
    unknown = sorted(set(raw) - set(RULE_SPEC))
    if unknown:
        raise RankingRulesError(f"{where}: unknown rule {', '.join(unknown)}. Allowed: {', '.join(RULE_SPEC)}.")
    missing = [name for name in REQUIRED_RULES if name not in raw]
    if missing:
        raise RankingRulesError(f"{where}: missing {', '.join(missing)}.")

    values: dict[str, Any] = {}
    for name in ("current_insurer_first", "next_best_non_group"):
        if name in raw:
            if not isinstance(raw[name], bool):
                raise RankingRulesError(f"{where}: {name} must be true or false.")
            values[name] = raw[name]
    if raw["order_rest_by"] not in ORDER_REST_BY:
        raise RankingRulesError(f"{where}: order_rest_by must be one of {', '.join(ORDER_REST_BY)}.")
    values["order_rest_by"] = raw["order_rest_by"]
    if raw["equal_premium_tie_break"] not in TIE_BREAKS:
        raise RankingRulesError(f"{where}: equal_premium_tie_break must be one of {', '.join(TIE_BREAKS)}.")
    values["equal_premium_tie_break"] = raw["equal_premium_tie_break"]
    count = raw["shortlist_lowest_count"]
    panel = len(catalog.insurer_codes())
    if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count < panel:
        raise RankingRulesError(f"{where}: shortlist_lowest_count must be a whole number from 1 to {panel - 1}.")
    values["shortlist_lowest_count"] = count

    if "group_insurer_codes" in raw:
        codes = raw["group_insurer_codes"]
        if not isinstance(codes, list) or not all(isinstance(code, str) for code in codes):
            raise RankingRulesError(f"{where}: group_insurer_codes must be a list of insurer codes.")
        unknown_codes = [code for code in codes if catalog.insurer(code) is None]
        if unknown_codes:
            raise RankingRulesError(f"{where}: group_insurer_codes names {', '.join(unknown_codes)}, not on the panel.")
        values["group_insurer_codes"] = tuple(dict.fromkeys(codes))
    if "group_share_cap_percent" in raw:
        values["group_share_cap_percent"] = _percent(raw["group_share_cap_percent"], "group_share_cap_percent", where)
    if "group_share_warn_percent" in raw:
        values["group_share_warn_percent"] = _percent(raw["group_share_warn_percent"], "group_share_warn_percent", where)
    rules = RuleSet(**values)
    if rules.group_share_warn_percent > rules.group_share_cap_percent:
        raise RankingRulesError(f"{where}: group_share_warn_percent must not be above group_share_cap_percent.")
    return rules


# --------------------------------------------------------------------------
# Versions and the file
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Version:
    """One version of the rule file, checked, with its approval status."""

    version: int
    effective_from: datetime
    change_note: str
    rules: RuleSet
    raw_rules: dict[str, Any]
    sha256: str
    drafted_by: dict[str, Any]
    approval: dict[str, Any] | None
    status: str
    problems: tuple[str, ...] = ()
    known_limitations: tuple[str, ...] = ()

    @property
    def approved(self) -> bool:
        return self.status == STATUS_APPROVED

    @property
    def in_force_from(self) -> datetime:
        """The later of the effective time and the approval time."""
        approved_at = clock.parse((self.approval or {}).get("approved_at"))
        return max(self.effective_from, approved_at) if approved_at else self.effective_from

    def view(self) -> dict[str, Any]:
        """The version as the console reads it."""
        return {
            "version": self.version,
            "status": self.status,
            "effective_from": clock.iso(self.effective_from),
            "in_force_from": clock.iso(self.in_force_from) if self.approved else None,
            "change_note": self.change_note,
            "rules": dict(self.raw_rules),
            "rules_sha256": self.sha256,
            "drafted_by": dict(self.drafted_by),
            "approval": dict(self.approval) if self.approval else None,
            "problems": list(self.problems),
            "known_limitations": list(self.known_limitations),
        }


@dataclass(frozen=True)
class RuleBook:
    """The whole rule file: every version, oldest first."""

    path: Path
    broker: str
    versions: tuple[Version, ...]


def _person(raw: Any, where: str) -> dict[str, Any]:
    if not isinstance(raw, dict) or not isinstance(raw.get("name"), str) or not raw["name"].strip():
        raise RankingRulesError(f"{where} must name a person ({{\"name\": ..., \"role\": ...}}).")
    return {"name": raw["name"].strip(), "role": str(raw.get("role") or "")}


def _moment(raw: Any, where: str) -> datetime:
    if not isinstance(raw, str):
        raise RankingRulesError(f"{where} must be a date and time with its offset, like 2026-11-01T00:00:00+05:30.")
    try:
        moment = datetime.fromisoformat(raw)
    except ValueError as error:
        raise RankingRulesError(f"{where}: {raw!r} is not a date and time.") from error
    if moment.tzinfo is None:
        raise RankingRulesError(f"{where}: {raw!r} has no offset; write it like 2026-11-01T00:00:00+05:30.")
    return clock.to_ist(moment)


_PUNCTUATION = string.punctuation + " "


_LOOK_ALIKES = str.maketrans({
    # Greek letters that look like Latin ones.
    "\u0391": "A", "\u0392": "B", "\u0395": "E", "\u0396": "Z", "\u0397": "H", "\u0399": "I", "\u039a": "K",
    "\u039c": "M", "\u039d": "N", "\u039f": "O", "\u03a1": "P", "\u03a4": "T", "\u03a5": "Y", "\u03a7": "X",
    "\u03b1": "a", "\u03b9": "i", "\u03ba": "k", "\u03bd": "v", "\u03bf": "o", "\u03c1": "p", "\u03c5": "u",
    "\u03c7": "x",
    # Cyrillic letters that look like Latin ones.
    "\u0410": "A", "\u0412": "B", "\u0415": "E", "\u041a": "K", "\u041c": "M", "\u041d": "H", "\u041e": "O",
    "\u0420": "P", "\u0421": "C", "\u0422": "T", "\u0423": "Y", "\u0425": "X", "\u0405": "S", "\u0406": "I",
    "\u0408": "J", "\u0430": "a", "\u0435": "e", "\u043e": "o", "\u0440": "p", "\u0441": "c", "\u0443": "y",
    "\u0445": "x", "\u0455": "s", "\u0456": "i", "\u0458": "j", "\u0501": "d", "\u04bb": "h",
})
"""A typo guard, not a full confusables table: the Greek and Cyrillic letters most often mistaken for Latin."""


def _person_key(name: str) -> str:
    """A name for comparing, so a respelling of the author is still the author.

    Compatibility forms folded (NFKC: fullwidth letters, no-break spaces), invisible format
    characters dropped (zero-width spaces and joiners, soft hyphens, byte-order marks), common
    Greek and Cyrillic look-alikes read as the Latin letter, case folded, runs of whitespace made
    one space, punctuation trimmed at both ends.
    """
    text = unicodedata.normalize("NFKC", name or "")
    text = "".join(char for char in text if unicodedata.category(char) != "Cf")
    text = text.translate(_LOOK_ALIKES)
    return re.sub(r"\s+", " ", text).casefold().strip(_PUNCTUATION)


def same_person(first: str, second: str) -> bool:
    """True when two names are the same after ``_person_key`` (so 'Ops  lead.' or 'Ops lead' with a zero-width
    space or a Cyrillic 'а' is 'ops lead')."""
    return _person_key(first) == _person_key(second)


def unstateable(rules: RuleSet) -> list[str]:
    """Why the owner-facing wording could not state these rules truthfully; empty when it can."""
    problems = []
    for name, stated in STATED_RULES.items():
        value = getattr(rules, name)
        if value != stated:
            problems.append(
                f"{name} is {json.dumps(value)}, but the card wording and the assistant tell the owner "
                f"'{OWNER_TEXT_RULE}' (so {name} must be {json.dumps(stated)}). That wording is in "
                f"{'; '.join(OWNER_TEXT_PLACES)}. Change it to follow the rule file first."
            )
    return problems


def limitations(rules: RuleSet) -> list[str]:
    """Known limitations of applying these rules (none unless the version names group insurers)."""
    return [NEXT_BEST_LIMITATION] if rules.group_insurer_codes and rules.next_best_non_group else []


def _status(raw_rules: dict[str, Any], drafted_by: dict[str, Any], approval: Any, where: str) -> str:
    if approval is None:
        return STATUS_DRAFT
    if not isinstance(approval, dict):
        raise RankingRulesError(f"{where}.approval must be an object.")
    for name in ("approved_by", "approved_at", "rules_sha256"):
        if not isinstance(approval.get(name), str) or not approval[name].strip():
            return STATUS_INCOMPLETE
    _moment(approval["approved_at"], f"{where}.approval.approved_at")
    if approval["rules_sha256"].strip().lower() != digest(raw_rules):
        return STATUS_DIGEST
    if same_person(approval["approved_by"], drafted_by["name"]):
        return STATUS_OWN
    return STATUS_APPROVED


def _parse(doc: Any, path: Path) -> RuleBook:
    if not isinstance(doc, dict) or not isinstance(doc.get("versions"), list):
        raise RankingRulesError("The rule file needs a list of versions.")
    versions: list[Version] = []
    for index, entry in enumerate(doc["versions"]):
        where = f"versions[{index}]"
        if not isinstance(entry, dict):
            raise RankingRulesError(f"{where} must be an object.")
        unknown = sorted(key for key in entry if not key.startswith("_") and key not in (
            "version", "effective_from", "change_note", "rules", "drafted_by", "approval"))
        if unknown:
            raise RankingRulesError(f"{where}: unknown field {', '.join(unknown)}.")
        number = entry.get("version")
        if isinstance(number, bool) or not isinstance(number, int) or number < 1:
            raise RankingRulesError(f"{where}: version must be a whole number from 1.")
        if versions and number <= versions[-1].version:
            raise RankingRulesError(f"{where}: version {number} must be higher than version {versions[-1].version}.")
        raw_rules = entry.get("rules")
        rules = parse_rules(raw_rules, f"{where}.rules")
        drafted_by = _person(entry.get("drafted_by"), f"{where}.drafted_by")
        approval = entry.get("approval")
        status = _status(raw_rules, drafted_by, approval, where)
        problems = unstateable(rules)
        if problems:
            status = STATUS_UNSTATEABLE
        versions.append(Version(
            version=number,
            effective_from=_moment(entry.get("effective_from"), f"{where}.effective_from"),
            change_note=str(entry.get("change_note") or ""),
            rules=rules,
            raw_rules=dict(raw_rules),
            sha256=digest(raw_rules),
            drafted_by=drafted_by,
            approval=dict(approval) if isinstance(approval, dict) else None,
            status=status,
            problems=tuple(problems),
            known_limitations=tuple(limitations(rules)),
        ))
    return RuleBook(path=path, broker=str(doc.get("broker") or ""), versions=tuple(versions))


def rules_path() -> Path:
    """The rule file in use: RENEWALS_RANKING_RULES_FILE when set, else app/data/ranking_rules.json."""
    override = (os.environ.get(RULES_FILE_ENV) or "").strip()
    return Path(override) if override else RULES_FILE


_cache_lock = threading.Lock()
_cache: dict[str, tuple[tuple[int, int], RuleBook | RankingRulesError]] = {}


def load(path: Path | None = None) -> RuleBook:
    """Read and check the rule file. Raises RankingRulesError. Re-read whenever the file changes."""
    target = Path(path) if path is not None else rules_path()
    try:
        stat = target.stat()
    except OSError as error:
        raise RankingRulesError(f"The rule file {target.name} cannot be read ({error.strerror}).") from error
    stamp = (stat.st_mtime_ns, stat.st_size)
    with _cache_lock:
        cached = _cache.get(str(target))
    if cached is not None and cached[0] == stamp:
        result = cached[1]
    else:
        try:
            doc = json.loads(target.read_text(encoding="utf-8"))
            result = _parse(doc, target)
        except RankingRulesError as error:
            result = error
        except (OSError, ValueError) as error:
            result = RankingRulesError(f"The rule file {target.name} is not valid JSON ({error}).")
        if isinstance(result, RankingRulesError):
            log.error("Ranking rule file %s refused: %s The built-in neutral order applies.", target, result)
        with _cache_lock:
            _cache[str(target)] = (stamp, result)
    if isinstance(result, RankingRulesError):
        raise result
    return result


# --------------------------------------------------------------------------
# The version in force
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class ActiveRules:
    """The rules in force at a moment, with where they came from."""

    version: int
    rules: RuleSet
    sha256: str | None
    approved: bool
    approved_by: str | None = None
    approval_role: str | None = None
    approved_at: str | None = None
    in_force_from: str | None = None
    problem: str | None = None

    def view(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "approved": self.approved,
            "rules_sha256": self.sha256,
            "approved_by": self.approved_by,
            "approval_role": self.approval_role,
            "approved_at": self.approved_at,
            "in_force_from": self.in_force_from,
            "problem": self.problem,
            "built_in": self.version == BUILT_IN_VERSION,
        }


def built_in(problem: str) -> ActiveRules:
    """The neutral order the product used before the rule file: current insurer first, then premium."""
    return ActiveRules(version=BUILT_IN_VERSION, rules=RuleSet(), sha256=None, approved=False, problem=problem)


def in_force(book: RuleBook, at: datetime | None = None) -> Version | None:
    """The highest approved version in force at ``at`` (now by default), or None."""
    moment = clock.to_ist(at) if at is not None else clock.now()
    ready = [entry for entry in book.versions if entry.approved and entry.in_force_from <= moment]
    return max(ready, key=lambda entry: entry.version) if ready else None


def active(at: datetime | None = None) -> ActiveRules:
    """The rules that order insurers at ``at``. Never raises: a problem gives the built-in order."""
    try:
        book = load()
    except RankingRulesError as error:
        return built_in(f"The rule file was refused: {error}")
    chosen = in_force(book, at)
    if chosen is None:
        return built_in("The rule file has no approved version in force; the built-in neutral order applies.")
    approval = chosen.approval or {}
    return ActiveRules(
        version=chosen.version,
        rules=chosen.rules,
        sha256=chosen.sha256,
        approved=True,
        approved_by=approval.get("approved_by"),
        approval_role=approval.get("role"),
        approved_at=approval.get("approved_at"),
        in_force_from=clock.iso(chosen.in_force_from),
    )


# --------------------------------------------------------------------------
# Decisions: which insurers, in which order, and why
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Reason:
    code: str
    text: str


@dataclass(frozen=True)
class Row:
    quote: Quote
    reasons: tuple[Reason, ...]


@dataclass(frozen=True)
class Decision:
    """The insurers one rule application put in front of the owner, in order, each with its reasons."""

    purpose: str  # "order" or "shortlist"
    rules: ActiveRules
    quote_set: QuoteSet
    current_insurer_code: str | None
    rows: tuple[Row, ...]
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def quotes(self) -> list[Quote]:
        return [row.quote for row in self.rows]

    def with_rows(self, rows: list[Row], **extra: Any) -> "Decision":
        return replace(self, rows=tuple(rows), extra={**self.extra, **extra})

    def to_log(self) -> dict[str, Any]:
        quote_set = self.quote_set
        return {
            "at": clock.iso(),
            "renewal_id": quote_set.renewal_id,
            "quote_set_id": quote_set.id,
            "quote_set_created_at": clock.iso(quote_set.created_at) if quote_set.created_at else None,
            "purpose": self.purpose,
            "current_insurer_code": self.current_insurer_code,
            "rule_version": self.rules.version,
            "rule_sha256": self.rules.sha256,
            "rules_approved": self.rules.approved,
            "approved_by": self.rules.approved_by,
            "rule_problem": self.rules.problem,
            "shown": [
                {
                    "position": position,
                    "insurer_code": row.quote.insurer_code,
                    "insurer_name": row.quote.insurer_name,
                    "premium": _total(row.quote),
                    "group_insurer": row.quote.insurer_code in self.rules.rules.group_insurer_codes,
                    "reasons": [{"code": reason.code, "text": reason.text} for reason in row.reasons],
                }
                for position, row in enumerate(self.rows, start=1)
            ],
            **self.extra,
        }


def _total(quote: Quote) -> int:
    return int(quote.premium.total or 0)


def by_price(quotes: list[Quote]) -> list[Quote]:
    """Lowest premium first; equal premiums by insurer code, so the order never changes between runs."""
    return sorted(quotes, key=lambda quote: (_total(quote), quote.insurer_code))


CURRENT = Reason("current_insurer", "the owner's current insurer; the rule file puts it first")
ASKED = Reason("asked_by_owner", "the owner named this insurer")


def decide_order(quote_set: QuoteSet, current_insurer_code: str | None, rules: ActiveRules | None = None) -> Decision:
    """Every insurer that answered, in the order of the rules in force."""
    rules = rules or active()
    quotes = list(quote_set.quotes)
    rows: list[Row] = []
    if rules.rules.current_insurer_first:
        rows += [Row(q, (CURRENT,)) for q in quotes if q.insurer_code == current_insurer_code]
        quotes = [q for q in quotes if q.insurer_code != current_insurer_code]
    listed = Reason("answered", "gave a price; every insurer that answered is listed, lowest premium first")
    rows += [Row(q, (listed,)) for q in by_price(quotes)]
    return Decision("order", rules, quote_set, current_insurer_code, tuple(rows))


def _named(also: str | None) -> str | None:
    if not also:
        return None
    return also if catalog.insurer(also) else catalog.insurer_by_alias(also)


def decide_shortlist(
    quote_set: QuoteSet, current_insurer_code: str | None, also: str | None = None, rules: ActiveRules | None = None
) -> Decision:
    """The insurers shown first: by default the current insurer, then the lowest premiums of the rest.

    ``also`` (an insurer code, or a name the owner typed) appends that insurer when it answered and is
    not already there.
    """
    rules = rules or active()
    count = rules.rules.shortlist_lowest_count
    quotes = list(quote_set.quotes)
    rows: list[Row] = []
    if rules.rules.current_insurer_first:
        rows += [Row(q, (CURRENT,)) for q in quotes if q.insurer_code == current_insurer_code]
        quotes = [q for q in quotes if q.insurer_code != current_insurer_code]
        lowest = Reason("lowest_premium", f"one of the {count} lowest premiums of the other insurers")
    else:
        lowest = Reason("lowest_premium", f"one of the {count} lowest premiums")
    rows += [Row(q, (lowest,)) for q in by_price(quotes)[:count]]
    code = _named(also)
    extra = next((q for q in quote_set.quotes if q.insurer_code == code), None)
    if extra is not None and all(row.quote.insurer_code != code for row in rows):
        rows.append(Row(extra, (ASKED,)))
    return Decision("shortlist", rules, quote_set, current_insurer_code, tuple(rows))


# --------------------------------------------------------------------------
# The decision log
# --------------------------------------------------------------------------


def log_path() -> Path:
    """The append-only decision log, beside the database."""
    return get_settings().var_dir / LOG_FILE_NAME


_log_lock = threading.Lock()
_logged: OrderedDict[tuple[Any, ...], None] = OrderedDict()
_LOGGED_MAX = 4096
_created: dict[tuple[str, Any], Any] = {}
"""(log path, quote set id) -> the created_at of that quote set when it was last logged."""


def forget_logged() -> None:
    """Forget which decisions were written, so the next of each is written again (for a demo reset)."""
    with _log_lock:
        _logged.clear()
        _created.clear()


def logged_count(path: Path | None = None) -> int:
    """How many decisions this process remembers having written to the log in use (for tests and checks)."""
    target = str(Path(path) if path is not None else log_path())
    with _log_lock:
        return sum(1 for key in _logged if key[0] == target)


def _forget_path(path: str) -> None:
    """Drop the remembered decisions of one log. Call with ``_log_lock`` held."""
    for key in [key for key in _logged if key[0] == path]:
        del _logged[key]
    for key in [key for key in _created if key[0] == path]:
        del _created[key]


def record_decision(decision: Decision) -> bool:
    """Append the decision to the log once. Returns True when a line was written.

    A quote set that was never stored (no id) was never shown, so it is not logged. A failure to
    write is logged as a warning and never raised: the card goes out either way.

    "Once" is per quote set *as created*: the key holds the quote set's ``created_at``, so a demo
    reset that rebuilds the database in the same process and reuses quote-set ids is written again.
    A known id arriving with a new ``created_at`` means the database was rebuilt, and everything
    remembered for that log is forgotten.
    """
    if decision.quote_set.id is None:
        return False
    try:
        path = log_path()
        line = decision.to_log()
        created = line["quote_set_created_at"]
        key = (
            str(path), line["renewal_id"], line["quote_set_id"], created, line["purpose"], line["rule_version"],
            line["rule_sha256"], tuple((row["insurer_code"], tuple(r["code"] for r in row["reasons"])) for row in line["shown"]),
        )
        with _log_lock:
            seen = _created.get((str(path), line["quote_set_id"]), created)
            if seen != created:  # the same id for a newer quote set: the database was rebuilt
                _forget_path(str(path))
            _created[(str(path), line["quote_set_id"])] = created
            if key in _logged:
                return False
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(line, ensure_ascii=False, sort_keys=True) + "\n")
            _logged[key] = None
            while len(_logged) > _LOGGED_MAX:
                _logged.popitem(last=False)
        return True
    except Exception:  # noqa: BLE001 - the log must never stop a card
        log.warning("The ranking decision could not be written to the log.", exc_info=True)
        return False


def read_log(path: Path | None = None) -> list[dict[str, Any]]:
    """Every line of the decision log, oldest first. Lines that are not JSON are skipped."""
    target = Path(path) if path is not None else log_path()
    if not target.exists():
        return []
    lines: list[dict[str, Any]] = []
    with target.open(encoding="utf-8") as handle:
        for text in handle:
            if not text.strip():
                continue
            try:
                item = json.loads(text)
            except ValueError:
                continue
            if isinstance(item, dict):
                lines.append(item)
    return lines


# --------------------------------------------------------------------------
# The console's approval record
# --------------------------------------------------------------------------


def approval_record(at: datetime | None = None) -> dict[str, Any]:
    """Who approved which version, which one is in force, and any problem with the file."""
    current = active(at)
    try:
        book = load()
    except RankingRulesError as error:
        return {
            "active": current.view(), "versions": [], "broker": None, "problem": str(error),
            "file": rules_path().name, "known_limitations": [],
        }
    chosen = in_force(book, at)
    versions = []
    for entry in book.versions:
        item = entry.view()
        item["in_force"] = chosen is not None and entry.version == chosen.version
        versions.append(item)
    return {
        "active": current.view(),
        "versions": versions,
        "broker": book.broker,
        "problem": current.problem,
        "file": book.path.name,
        "known_limitations": list(chosen.known_limitations) if chosen is not None else [],
    }


def main() -> int:
    """Print each version, its status and the digest compliance signs."""
    try:
        book = load()
    except RankingRulesError as error:
        print(f"Refused: {error}")
        return 1
    chosen = in_force(book)
    for entry in book.versions:
        marker = " (in force)" if chosen is not None and entry.version == chosen.version else ""
        print(f"version {entry.version}: {entry.status}{marker}")
        print(f"  effective from {clock.iso(entry.effective_from)}; rules_sha256 {entry.sha256}")
        for problem in entry.problems:
            print(f"  not applied: {problem}")
        for limitation in entry.known_limitations:
            print(f"  {limitation}")
    if chosen is None:
        print("No approved version is in force: the built-in neutral order applies.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
