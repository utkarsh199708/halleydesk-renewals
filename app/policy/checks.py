"""RR-73: pre-issue checks before any payment link: KYC on switch, NCB verification, PUC, break-in inspection.

Rules decide, in code; the model is never asked. Each rule is a pure function of the record, the chosen insurer
and ``today`` (injectable; it defaults to the product clock). It returns a ``CheckResult``:

* ``pass``          nothing stops the pay link;
* ``cleared``       a person cleared it (from the audit trail); nothing stops the pay link;
* ``fail``          the record shows the check failed;
* ``unverifiable``  the record cannot show it passed (missing, pending, unclear or out of date).

A check that fails or cannot be verified takes the existing person-handoff path (PM decision: no new "blocked"
outcome). The engine hook (``hold_pay_link``) raises the handoff with a plain reason, tells the owner a person will
help, and the pay link is not created until a person clears the check (``record_clearance``) and hands back.

All of it sits behind ``RENEWALS_PREISSUE_CHECKS`` (default off), so the demo journey is unchanged.

The facts come from an optional synthetic ``preissue`` block on the record (a proposed v2.0 extension)::

    "preissue": {
      "kyc":        {"insurer_code": "SBI_GENERAL", "status": "verified|pending|failed", "method": "ckyc|insurer_link"},
      "ncb":        {"declaration": "no_claim|claim_made", "verification": "match|mismatch|pending",
                     "verified_percent": 25, "checked_on": "2026-11-20"},
      "puc":        {"valid_until": "2027-03-31"},
      "inspection": {"status": "approved|pending|rejected"}
    }

Under the mock v2.0 adapter only, a record with no ``preissue`` block may carry one in its mock-only ``_demo`` block,
with day offsets instead of dates (like ``_demo.expires_in_days``), read as of the day of the check::

    "_demo": {"preissue": {
      "kyc": {"status": "verified", "method": "ckyc"},             # for the current insurer only
      "ncb": {"declaration": "no_claim", "verification": "match", "verified_percent": 25, "checked_days_ago": 1},
      "puc": {"valid_for_days": 180}
    }}

That is how the seeded demo cast passes with the flag on. A real v2.0 never sends ``_demo``.

No rule reads, returns or stores an ID number: only statuses, codes and dates are read.
"""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Mapping

from app import clock
from app.policy import checks_data as data

FLAG_ENV = "RENEWALS_PREISSUE_CHECKS"
KYC_LINK_BASE_ENV = "RENEWALS_PREISSUE_KYC_LINK_BASE"
INSPECTION_LINK_BASE_ENV = "RENEWALS_PREISSUE_INSPECTION_LINK_BASE"

PASS = "pass"
CLEARED = "cleared"
FAIL = "fail"
UNVERIFIABLE = "unverifiable"

CHECKS = ("break_in", "kyc", "ncb", "puc")
"""The checks, in the order they are run."""

CLEARED_ACTION = "preissue_check_cleared"
"""The audit action of a person's clearance. Detail {check, insurer_code}."""

_ON = {"1", "true", "on", "yes"}


@dataclass(frozen=True)
class CheckResult:
    check: str
    outcome: str
    reason: str
    link: str | None = None  # "kyc" or "inspection": the insurer link the owner needs (simulated)
    facts: tuple[tuple[str, Any], ...] = ()  # safe values for the owner text (insurer, percent, days, ...)

    @property
    def ok(self) -> bool:
        return self.outcome in (PASS, CLEARED)

    def fact(self, name: str, default: Any = None) -> Any:
        return dict(self.facts).get(name, default)


def enabled(environ: Mapping[str, str] | None = None) -> bool:
    """True when RENEWALS_PREISSUE_CHECKS is set on ("1", "true", "on", "yes"). Off by default."""
    value = (environ if environ is not None else os.environ).get(FLAG_ENV, "")
    return value.strip().lower() in _ON


# --------------------------------------------------------------------------
# Reading the record (never an ID number)
# --------------------------------------------------------------------------


def _section(record: Mapping[str, Any], *path: str) -> Mapping[str, Any]:
    node: Any = record
    for key in path:
        node = node.get(key) if isinstance(node, Mapping) else None
    return node if isinstance(node, Mapping) else {}


def _from_mock_block(record: Mapping[str, Any], today: date) -> dict[str, Any]:
    """The mock-only ``_demo.preissue`` block as a ``preissue`` block, dated from ``today``. Empty unless the adapter
    in use is the mock (a real v2.0 never sends ``_demo``)."""
    block = _section(record, "_demo", "preissue")
    if not block:
        return {}
    try:
        from app import v2
        from app.v2.mock import MockAdapter

        if not isinstance(v2.get_adapter(), MockAdapter):
            return {}
    except Exception:  # no adapter to ask: never trust the mock block
        return {}
    out: dict[str, Any] = {}
    kyc = block.get("kyc")
    if isinstance(kyc, Mapping):
        out["kyc"] = {**kyc, "insurer_code": _section(record, "policy").get("insurer_code")}
    ncb = block.get("ncb")
    if isinstance(ncb, Mapping):
        out["ncb"] = {key: value for key, value in ncb.items() if key != "checked_days_ago"}
        ago = ncb.get("checked_days_ago")
        if isinstance(ago, int) and not isinstance(ago, bool):
            out["ncb"]["checked_on"] = (today - timedelta(days=ago)).isoformat()
    puc = block.get("puc")
    if isinstance(puc, Mapping):
        days = puc.get("valid_for_days")
        out["puc"] = {"valid_until": (today + timedelta(days=days)).isoformat()} if (
            isinstance(days, int) and not isinstance(days, bool)) else {}
    inspection = block.get("inspection")
    if isinstance(inspection, Mapping):
        out["inspection"] = dict(inspection)
    return out


def _preissue(record: Mapping[str, Any], name: str, today: date) -> Mapping[str, Any]:
    """One part (kyc, ncb, puc, inspection) of the record's pre-issue facts: the ``preissue`` block, else the
    mock-only ``_demo.preissue`` block (mock adapter only)."""
    if isinstance(record.get("preissue"), Mapping):
        return _section(record, "preissue", name)
    value = _from_mock_block(record, today).get(name)
    return value if isinstance(value, Mapping) else {}


def _date(value: Any) -> date | None:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _today(today: date | None) -> date:
    return today if today is not None else clock.today()


def _insurer_name(code: str) -> str:
    try:
        from app.quotes import catalog

        return catalog.insurer_name(code)
    except Exception:  # an unknown code: say the code in words, never fail a check on a name
        return code.replace("_", " ").title()


def _result(check: str, outcome: str, key: str, link: str | None = None, **facts: Any) -> CheckResult:
    return CheckResult(check, outcome, data.REASONS[key].format(**facts), link, tuple(sorted(facts.items())))


# --------------------------------------------------------------------------
# The four rules
# --------------------------------------------------------------------------


def check_kyc(record: Mapping[str, Any], chosen_insurer_code: str, today: date | None = None) -> CheckResult:
    """KYC on switch: moving to a new insurer needs that insurer's own KYC (CKYC or its link) before payment.

    The record's ``kyc.status`` "on_record" is the old insurer's and does not carry over. A record marked
    ``kyc.status`` "needed" is checked even without a switch.
    """
    current = str(_section(record, "policy").get("insurer_code") or "")
    switching = bool(chosen_insurer_code) and chosen_insurer_code != current
    needed = _section(record, "kyc").get("status") == "needed"
    name = _insurer_name(chosen_insurer_code or current)
    if not switching and not needed:
        return _result("kyc", PASS, "kyc_not_needed")
    kyc = _preissue(record, "kyc", _today(today))
    if kyc.get("insurer_code") != (chosen_insurer_code or current):
        return _result("kyc", UNVERIFIABLE, "kyc_missing", "kyc", insurer=name)
    status = kyc.get("status")
    if status in data.KYC_VERIFIED and kyc.get("method", "insurer_link") in data.KYC_METHODS:
        return _result("kyc", PASS, "kyc_verified", insurer=name)
    if status in data.KYC_FAILED:
        return _result("kyc", FAIL, "kyc_failed", insurer=name)
    return _result("kyc", UNVERIFIABLE, "kyc_missing", "kyc", insurer=name)


def _priced_with_bonus(record: Mapping[str, Any], today: date, cover_type: str | None) -> bool:
    """Is the renewal priced with a bonus? The same rule as the price (``app.quotes.pricing``): the bonus the
    renewal earns (``rules.renewal_ncb``), and none on third-party cover. A first step earned on a claim-free year
    with 0% on record counts: that bonus rests on the no-claim declaration too."""
    from app.quotes import rules

    cover = cover_type or _section(record, "policy").get("cover_type")
    if cover == "third_party":
        return False
    try:
        return rules.renewal_ncb(dict(record), today) > 0
    except Exception:  # a record the rules cannot read: check it rather than wave it through
        return True


def check_ncb(record: Mapping[str, Any], today: date | None = None, cover_type: str | None = None) -> CheckResult:
    """NCB: whenever the renewal is priced with a bonus, a no-claim declaration plus a verification result (v2.0
    field) whose percent matches the bonus on the expiring policy. ``cover_type`` is the cover being bought
    (default: the expiring policy's)."""
    now = _today(today)
    if not _priced_with_bonus(record, now, cover_type):
        return _result("ncb", PASS, "ncb_not_carried")
    percent = int(_section(record, "policy").get("ncb_percent") or 0)
    ncb = _preissue(record, "ncb", now)
    declaration, verification = ncb.get("declaration"), ncb.get("verification")
    verified, checked_on = ncb.get("verified_percent"), _date(ncb.get("checked_on"))
    if declaration == data.NCB_DECLARED_CLAIM:
        return _result("ncb", FAIL, "ncb_declared_claim", percent=percent)
    if verification == data.NCB_MISMATCH:
        return _result("ncb", FAIL, "ncb_mismatch", percent=percent)
    if declaration != data.NCB_DECLARED_NO_CLAIM or verification != data.NCB_MATCH:
        return _result("ncb", UNVERIFIABLE, "ncb_missing", percent=percent)
    if not isinstance(verified, int) or isinstance(verified, bool):
        return _result("ncb", UNVERIFIABLE, "ncb_missing", percent=percent)
    if checked_on is None or checked_on > now or (now - checked_on).days > data.NCB_CHECK_MAX_AGE_DAYS:
        return _result("ncb", UNVERIFIABLE, "ncb_missing", percent=percent)
    if verified != percent:
        return _result("ncb", FAIL, "ncb_mismatch", percent=percent)
    return _result("ncb", PASS, "ncb_verified", percent=percent)


def check_puc(record: Mapping[str, Any], today: date | None = None) -> CheckResult:
    """PUC: a valid pollution certificate date on the record. Expired fails; missing or unreadable cannot be verified."""
    vehicle = _section(record, "vehicle")
    registration = str(vehicle.get("registration_number") or "the car")
    if str(vehicle.get("fuel") or "").strip().lower() in data.NO_PUC_FUELS:
        return _result("puc", PASS, "puc_not_needed")
    until = _date(_preissue(record, "puc", _today(today)).get("valid_until"))
    if until is None:
        return _result("puc", UNVERIFIABLE, "puc_missing", registration=registration)
    if until < _today(today) + timedelta(days=data.PUC_MIN_DAYS_VALID):
        return _result("puc", FAIL, "puc_expired", until=until.isoformat(), registration=registration)
    return _result("puc", PASS, "puc_valid", until=until.isoformat())


def check_break_in(record: Mapping[str, Any], today: date | None = None) -> CheckResult:
    """Break-in: a policy lapsed beyond the threshold needs the insurer's self-inspection before any payment link."""
    expiry = _date(str(_section(record, "policy").get("expiry_date") or ""))
    if expiry is None:  # no readable expiry: the lapse cannot be ruled out
        return _result("break_in", UNVERIFIABLE, "break_in_needed", "inspection", days="an unknown number of")
    days = max(0, (_today(today) - expiry).days)
    if days <= data.BREAK_IN_THRESHOLD_DAYS:
        return _result("break_in", PASS, "break_in_none", days=days)
    status = _preissue(record, "inspection", _today(today)).get("status")
    if status == data.INSPECTION_APPROVED:
        return _result("break_in", PASS, "break_in_approved", days=days)
    if status in data.INSPECTION_REJECTED:
        return _result("break_in", FAIL, "break_in_rejected", days=days)
    return _result("break_in", UNVERIFIABLE, "break_in_needed", "inspection", days=days)


def run_all(
    record: Mapping[str, Any],
    chosen_insurer_code: str,
    today: date | None = None,
    cleared: Mapping[str, str | None] | None = None,
    cover_type: str | None = None,
) -> list[CheckResult]:
    """Every check, in the order of ``CHECKS``. ``cleared`` maps a check a person cleared to the insurer code
    it was cleared for (a KYC clearance holds only for that insurer; the others hold for any). ``cover_type`` is the
    cover being bought (default: the expiring policy's)."""
    now = _today(today)
    results = [
        check_break_in(record, now),
        check_kyc(record, chosen_insurer_code, now),
        check_ncb(record, now, cover_type),
        check_puc(record, now),
    ]
    cleared = cleared or {}
    out = []
    for result in results:
        if not result.ok and result.check in cleared:
            if result.check != "kyc" or cleared[result.check] == chosen_insurer_code:
                result = _result(result.check, CLEARED, "cleared", name=data.CHECK_NAMES[result.check])
        out.append(result)
    return out


def first_blocker(results: list[CheckResult]) -> CheckResult | None:
    """The first check that does not pass, or None."""
    return next((result for result in results if not result.ok), None)


def handoff_reason(result: CheckResult) -> str:
    """The plain reason a person sees on the console."""
    return f"{data.HANDOFF_PREFIX}: {result.reason} No payment link until a person clears it."


def link_for(kind: str, renewal_id: int, insurer_code: str, environ: Mapping[str, str] | None = None) -> str:
    """The insurer's KYC or self-inspection link: a local stub (simulated). The reference is opaque and carries
    no personal detail. The base comes from the environment variable named by KYC_LINK_BASE_ENV or
    INSPECTION_LINK_BASE_ENV, else the local stub default."""
    env = environ if environ is not None else os.environ
    if kind == "kyc":
        base = env.get(KYC_LINK_BASE_ENV) or data.DEFAULT_KYC_LINK_BASE
    elif kind == "inspection":
        base = env.get(INSPECTION_LINK_BASE_ENV) or data.DEFAULT_INSPECTION_LINK_BASE
    else:
        raise ValueError(f"no link for {kind!r}")
    slug = re.sub(r"[^a-z0-9]+", "-", insurer_code.lower()).strip("-") or "insurer"
    ref = hashlib.sha256(f"rr73:{kind}:{int(renewal_id)}:{insurer_code}".encode()).hexdigest()[:16]
    return f"{base.rstrip('/')}/{slug}/{ref}"


# --------------------------------------------------------------------------
# The owner's message (built from the result's safe facts only)
# --------------------------------------------------------------------------


def _text(key: str, lang: str, **params: Any) -> str:
    texts = data.OWNER_TEXT[key]
    template = texts.get(lang, texts["en"])
    try:
        return template.format(**params)
    except (KeyError, IndexError, ValueError):
        return texts["en"].format(**params)


def owner_message(result: CheckResult, renewal: Mapping[str, Any], lang: str, url: str | None = None) -> Any:
    """What the owner is told: the check in plain words, the insurer link when one is needed, and that a person
    will help (the standard handoff line). Never an ID number."""
    from app.config import get_settings
    from app.engine import cards
    from app.models import OutboundMessage

    record = _record_of(renewal)
    registration = str(_section(record, "vehicle").get("registration_number") or "")
    params = {
        "insurer": result.fact("insurer", ""),
        "percent": result.fact("percent", ""),
        "registration": registration,
        "days": result.fact("days", ""),
    }
    if result.check == "kyc":
        first = _text("kyc_link" if url else "kyc", lang, **params)
    elif result.check == "break_in":
        first = _text("inspection_link" if url else "break_in", lang, **params)
    else:
        first = _text(result.check, lang, **params)
    person = cards.text_for("handoff.message", lang, partner=get_settings().partner_name)
    text = f"{first} {person} {_text('after', lang)}"
    if url:
        title = data.LINK_TITLES[result.link or "kyc"]
        return OutboundMessage(kind="link_button", category="session", text=text,
                               link_title=title.get(lang, title["en"]), link_url=url)
    return OutboundMessage(kind="text", category="session", text=text)


def _record_of(renewal: Mapping[str, Any]) -> dict[str, Any]:
    from app import db

    raw = renewal.get("record") if isinstance(renewal, Mapping) else None
    value = db.from_json(raw, {}) if isinstance(raw, str) else raw
    return value if isinstance(value, dict) else {}


# --------------------------------------------------------------------------
# The engine hook (impure: reads the audit trail, raises the existing handoff)
# --------------------------------------------------------------------------


def cleared_checks(conn: Any, renewal_id: int) -> dict[str, str | None]:
    """The checks a person cleared on this renewal, read from the audit trail: {check: insurer_code}."""
    from app import audit

    found: dict[str, str | None] = {}
    for item in audit.list(conn, renewal_id, action=CLEARED_ACTION):
        detail = item.get("detail") or {}
        if item.get("actor") == "operator" and detail.get("check") in CHECKS:
            found[detail["check"]] = detail.get("insurer_code")
    return found


def record_clearance(
    conn: Any, renewal_id: int, check: str, *, insurer_code: str | None = None, operator: str = "operator"
) -> int:
    """A person clears one check (after checking it themselves). Audited; takes ``conn`` and never commits.

    A KYC clearance names the insurer it was done for. This is for the console's person, never the assistant.
    """
    from app import audit

    if check not in CHECKS:
        raise ValueError(f"Unknown check {check!r}. Use one of: {', '.join(CHECKS)}.")
    if check == "kyc" and not insurer_code:
        raise ValueError("A KYC clearance names the insurer it was done for.")
    return audit.record(conn, renewal_id, "operator", CLEARED_ACTION, {"check": check, "insurer_code": insurer_code})


def _raise(conn: Any, renewal: Mapping[str, Any], result: CheckResult, insurer_code: str, lang: str) -> bool:
    from app.engine import conversation

    url = link_for(result.link, int(renewal["id"]), insurer_code) if result.link and result.outcome == UNVERIFIABLE else None
    message = owner_message(result, renewal, lang, url)
    return conversation.raise_handoff(conn, int(renewal["id"]), handoff_reason(result), message=message)


def hold_pay_link(
    conn: Any, renewal: Mapping[str, Any], insurer_code: str, lang: str, cover_type: str | None = None
) -> bool:
    """At "Confirm and pay", before any payment exists: True when a check holds the pay link (a person is brought
    in through the existing handoff). False, and nothing happens, when the flag is off or every check passes."""
    if not enabled():
        return False
    results = run_all(
        _record_of(renewal), insurer_code, cleared=cleared_checks(conn, int(renewal["id"])), cover_type=cover_type
    )
    blocker = first_blocker(results)
    if blocker is None:
        return False
    _raise(conn, renewal, blocker, insurer_code, lang)
    return True


def lapsed_handoff(conn: Any, renewal: Mapping[str, Any], lang: str) -> bool:
    """For a lapsed policy: True when the break-in check sent the self-inspection link with the handoff (or a plain
    break-in handoff). False when the flag is off or the lapse is within the threshold: the standard lapsed handoff
    then runs unchanged. A lapsed policy always gets a person; this never shows a price."""
    if not enabled():
        return False
    record = _record_of(renewal)
    if "break_in" in cleared_checks(conn, int(renewal["id"])):
        return False
    result = check_break_in(record)
    if result.ok:
        return False
    insurer = str(_section(record, "policy").get("insurer_code") or "")
    _raise(conn, renewal, result, insurer, lang)
    return True
