"""Strict checks of the v2.0 contract (docs/v2-adapter-contract.md), in both directions (RR-19).

The pydantic models in ``app.models`` are lenient on purpose: they turn ``"450000"`` into 450000 and
``450000.0`` into 450000, and accept ``20261225`` as a date. A real platform must not be read that way. This
module checks the raw JSON first, field by field, against the tables of the contract:

* dates are ``YYYY-MM-DD`` calendar dates, times are ISO date-times **with** an offset;
* money is whole rupees written as a JSON integer (no paise, no decimals, no text, no booleans);
* the consent record is complete: ``customer.whatsapp_opt_in`` is a boolean, and when it is true
  ``customer.opt_in_at`` and ``customer.opt_in_source`` are there;
* unknown extra fields are **accepted, kept and listed** (``Report.extra_fields``), never refused.

A problem names the field and the reason, never the value, so a report can be logged and shown.
``assumed_fields()`` is the list behind the "Open items" section of the contract document.
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Iterable

from pydantic import ValidationError

from app.models import RenewalDue

STR, INT, MONEY, BOOL, DATE, DATETIME, STRLIST, OBJECT, FREE, ANY = (
    "string", "integer", "money", "boolean", "date", "datetime", "string[]", "object", "free object",
    "any shape, judged at issue",
)

_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DATETIME = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d{1,6})?)?(Z|[+-]\d{2}:\d{2})$")

COVER_TYPES = ("comprehensive", "own_damage", "third_party")
EVENTS = ("reminded", "replied", "quote_viewed", "insurer_chosen", "payment_pending", "paid", "issued",
          "opted_out", "opted_in", "needs_person", "closed")
ACK_CODES = ("DUPLICATE", "VALIDATION", "UNKNOWN_RENEWAL")

# Problem codes.
MISSING, TYPE, BAD_DATE, BAD_DATETIME, NOT_WHOLE_RUPEES, BAD_VALUE, CONSENT, ORDER = (
    "missing", "type", "bad_date", "bad_datetime", "not_whole_rupees", "bad_value", "consent", "order",
)
_REASONS = {
    MISSING: "is required and missing",
    TYPE: "has the wrong type",
    BAD_DATE: "is not an ISO calendar date (YYYY-MM-DD)",
    BAD_DATETIME: "is not an ISO date-time with an offset",
    NOT_WHOLE_RUPEES: "is not whole rupees written as an integer",
    BAD_VALUE: "is not one of the allowed values or is out of range",
    CONSENT: "is needed for the consent record",
    ORDER: "comes before the date it must follow",
}


@dataclass(frozen=True)
class FieldSpec:
    """What the adapter assumes about one field."""

    type: str
    required: bool = False
    enum: tuple[str, ...] | None = None
    minimum: int | None = None
    maximum: int | None = None
    pattern: str | None = None
    shape: str | None = None  # the pattern in words, for the document
    allow_empty: bool = False
    consent: bool = False  # a missing or wrong value is reported as a consent problem

    def describe(self) -> str:
        """The assumption in a few words, for the contract document."""
        words = [self.type]
        if self.enum:
            words.append("one of " + ", ".join(f"`{value}`" for value in self.enum))
        if self.type == MONEY:
            words.append("whole rupees" + ("" if self.minimum is None else ", not negative"))
        elif self.minimum is not None or self.maximum is not None:
            words.append(f"{self.minimum if self.minimum is not None else ''} to "
                         f"{self.maximum if self.maximum is not None else ''}".strip())
        if self.shape:
            words.append(self.shape)
        if self.required:
            words.append("required")
        else:
            words.append("required when `customer.whatsapp_opt_in` is true" if self.consent else "optional")
        return ", ".join(words)


def _s(type_: str, required: bool = False, **rules: Any) -> FieldSpec:
    if type_ == MONEY and "minimum" not in rules:
        rules["minimum"] = 0
    return FieldSpec(type_, required, **rules)


R = True  # required, for readability of the tables below

RENEWAL_DUE: dict[str, FieldSpec] = {
    "renewal_id": _s(STR, R),
    "policy": _s(OBJECT, R),
    "policy.policy_number": _s(STR, R),
    "policy.insurer_code": _s(STR, R),
    "policy.cover_type": _s(STR, R, enum=COVER_TYPES),
    "policy.start_date": _s(DATE, R),
    "policy.expiry_date": _s(DATE, R),
    "policy.idv": _s(MONEY, R),
    "policy.premium_total": _s(MONEY),
    "policy.premium_breakdown": _s(OBJECT),
    "policy.premium_breakdown.own_damage": _s(MONEY),
    "policy.premium_breakdown.ncb_discount": _s(MONEY),  # a positive amount taken off, never a negative line
    "policy.premium_breakdown.addons": _s(MONEY),
    "policy.premium_breakdown.third_party": _s(MONEY),
    "policy.premium_breakdown.gst": _s(MONEY),
    "policy.ncb_percent": _s(INT, R, minimum=0, maximum=100),
    "policy.addons": _s(STRLIST, R),
    "policy.claims_in_term": _s(INT, R, minimum=0),
    "policy.last_claim_month": _s(STR, pattern=r"^\d{4}-(0[1-9]|1[0-2])$", shape="`YYYY-MM`"),
    "policy.financier": _s(STR),
    "vehicle": _s(OBJECT, R),
    "vehicle.registration_number": _s(STR, R),
    "vehicle.make": _s(STR, R),
    "vehicle.model": _s(STR, R),
    "vehicle.variant": _s(STR, R),
    "vehicle.fuel": _s(STR, R),
    "vehicle.cubic_capacity": _s(INT, R, minimum=0),
    "vehicle.manufacture_year": _s(INT, R, minimum=1950, maximum=2100),
    "vehicle.registration_date": _s(DATE, R),
    "vehicle.rto_code": _s(STR, R),
    "vehicle.ex_showroom_price": _s(MONEY),
    "customer": _s(OBJECT, R),
    "customer.customer_id": _s(STR, R),
    "customer.full_name": _s(STR, R),
    "customer.mobile_e164": _s(STR, R, pattern=r"^\+[0-9]{8,15}$", shape="`+` and 8 to 15 numerals"),
    "customer.email": _s(STR),
    "customer.preferred_language": _s(STR, enum=("en", "hi")),
    "customer.whatsapp_opt_in": _s(BOOL, R, consent=True),
    "customer.opt_in_at": _s(DATETIME, consent=True),  # required when whatsapp_opt_in is true
    "customer.opt_in_source": _s(STR, consent=True),  # required when whatsapp_opt_in is true
    "dealer": _s(OBJECT, R),
    "dealer.dealer_code": _s(STR, R),
    "dealer.dealer_name": _s(STR, R),
    "dealer.city": _s(STR, R),
    "dealer.brand_tier": _s(STR, enum=("passenger", "luxury")),
    "dealer.workshop_cashless_insurers": _s(STRLIST),
    "kyc": _s(OBJECT),
    "kyc.status": _s(STR, enum=("on_record", "needed")),
    # RR-68: the responsible POSP or BQP. Any shape is kept and never stops the import; the policy is
    # refused at issue (fail closed, app.policy.posp) when no complete, readable person is found.
    "qualified_person": _s(ANY),
    "qualified_person.person_id": _s(ANY),
    "qualified_person.name": _s(ANY),
    "qualified_person.role": _s(ANY),
    # RR-80: the named relationship manager and the VIP flag. Any shape is kept and never stops the import;
    # app.engine.rm_route reads only a text name and an E.164 phone, and only a real true makes an owner VIP.
    "customer.vip": _s(ANY),
    "relationship_manager": _s(ANY),
    "relationship_manager.name": _s(ANY),
    "relationship_manager.phone_e164": _s(ANY),
}

PAGE: dict[str, FieldSpec] = {
    "items": _s("list of RenewalDue", R),
    "next_cursor": _s(STR, shape="null on the last page, and the key is always there"),
}

STATUS_UPDATE: dict[str, FieldSpec] = {
    "renewal_id": _s(STR, R),
    "event": _s(STR, R, enum=EVENTS),
    "occurred_at": _s(DATETIME, R),
    "channel": _s(STR, R, enum=("whatsapp",)),
    "detail": _s(FREE),
    "idempotency_key": _s(STR, R),
}

_PREMIUM_LINES = ("own_damage", "ncb_discount", "addons", "third_party", "net", "gst", "total")

RENEWED_POLICY: dict[str, FieldSpec] = {
    "renewal_id": _s(STR, R),
    "idempotency_key": _s(STR, R),
    "previous_policy_number": _s(STR, R),
    "dealer_code": _s(STR, R),
    # RR-68: every renewed policy names its responsible person; one without a complete person never leaves.
    "qualified_person": _s(OBJECT, R),
    "qualified_person.person_id": _s(STR, R),
    "qualified_person.name": _s(STR, R),
    "qualified_person.role": _s(STR, R, enum=("POSP", "BQP")),
    "new_policy": _s(OBJECT, R),
    "new_policy.policy_number": _s(STR, R),
    "new_policy.insurer_code": _s(STR, R),
    "new_policy.cover_type": _s(STR, R, enum=COVER_TYPES),
    "new_policy.start_date": _s(DATE, R),
    "new_policy.end_date": _s(DATE, R),
    "new_policy.idv": _s(MONEY, R),
    "new_policy.ncb_percent": _s(INT, R, minimum=0, maximum=100),
    "new_policy.addons": _s(STRLIST),
    "new_policy.premium": _s(OBJECT, R),
    **{
        f"new_policy.premium.{line}": _s(MONEY, R)  # ncb_discount too: a positive amount taken off
        for line in _PREMIUM_LINES
    },
    "payment": _s(OBJECT, R),
    "payment.provider_ref": _s(STR, R),
    "payment.amount": _s(MONEY, R),
    "payment.paid_at": _s(DATETIME, R),
    "payment.method": _s(STR, R),
    "documents": _s(OBJECT),
    "documents.policy_pdf_url": _s(STR, allow_empty=True),
    "documents.url_expires_at": _s(DATETIME),
    "journey": _s(OBJECT, R),
    "journey.first_reminder_at": _s(DATETIME),
    "journey.first_reply_at": _s(DATETIME),
    "journey.issued_at": _s(DATETIME, R),
    "journey.tat_seconds": _s(INT),
    "journey.engaged_tat_seconds": _s(INT),
    "journey.assisted_by_person": _s(BOOL, R),
}

ACK: dict[str, FieldSpec] = {
    "accepted": _s(BOOL, R),
    "v2_reference": _s(STR),
    "received_at": _s(DATETIME),
    "code": _s(STR, enum=ACK_CODES),
    "message": _s(STR, allow_empty=True),
}

SPECS: dict[str, dict[str, FieldSpec]] = {
    "RenewalDue": RENEWAL_DUE,
    "Page": PAGE,
    "StatusUpdate": STATUS_UPDATE,
    "RenewedPolicy": RENEWED_POLICY,
    "Ack": ACK,
}


def assumed_fields() -> list[tuple[str, str, FieldSpec]]:
    """Every field the adapter assumes, as (record, dotted path, spec), in contract order."""
    return [(kind, path, spec) for kind, table in SPECS.items() for path, spec in table.items()]


# --------------------------------------------------------------------------
# Reports
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Problem:
    path: str
    code: str
    message: str

    def as_dict(self) -> dict[str, str]:
        """Path and code only: what travels in a rejection list."""
        return {"path": self.path, "code": self.code}


@dataclass
class Report:
    """The outcome of one check. ``extra_fields`` are dotted paths the contract does not name."""

    kind: str
    problems: list[Problem] = field(default_factory=list)
    extra_fields: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems

    def summary(self) -> str:
        """One plain sentence naming the fields (never their values)."""
        if self.ok:
            return f"The {self.kind} matches the contract."
        names = "; ".join(problem.message for problem in self.problems[:5])
        more = f" and {len(self.problems) - 5} more" if len(self.problems) > 5 else ""
        return f"The {self.kind} does not match the contract: {names}{more}."

    def problem_list(self) -> list[dict[str, str]]:
        return [problem.as_dict() for problem in self.problems]


class ContractError(ValueError):
    """Raised by the ``parse_*`` helpers; ``report`` says what is wrong."""

    def __init__(self, report: Report) -> None:
        super().__init__(report.summary())
        self.report = report


# --------------------------------------------------------------------------
# The walk
# --------------------------------------------------------------------------

_ABSENT = object()


def _get(raw: dict[str, Any], path: str) -> Any:
    node: Any = raw
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            return _ABSENT
        node = node[part]
    return node


def _parent_ok(raw: dict[str, Any], path: str) -> bool:
    if "." not in path:
        return True
    parent = _get(raw, path.rsplit(".", 1)[0])
    return isinstance(parent, dict)


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _type_problem(spec: FieldSpec, value: Any) -> str | None:
    """The problem code for a present, non-null value, or None when it is fine."""
    kind = spec.type
    if kind == ANY:
        return None
    if kind == MONEY:
        if not _is_int(value):
            return NOT_WHOLE_RUPEES
    elif kind == INT:
        if not _is_int(value):
            return TYPE
    elif kind == BOOL:
        if not isinstance(value, bool):
            return TYPE
    elif kind == STR:
        if not isinstance(value, str):
            return TYPE
        if not value.strip() and not spec.allow_empty:
            return MISSING
    elif kind == DATE:
        if not isinstance(value, str) or not _DATE.match(value):
            return BAD_DATE
        try:
            date.fromisoformat(value)
        except ValueError:
            return BAD_DATE
    elif kind == DATETIME:
        if not isinstance(value, str) or not _DATETIME.match(value):
            return BAD_DATETIME
        try:
            datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return BAD_DATETIME
    elif kind == STRLIST:
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            return TYPE
    elif kind in (OBJECT, FREE):
        if not isinstance(value, dict):
            return TYPE
    elif kind.startswith("list"):
        if not isinstance(value, list):
            return TYPE
    if spec.enum is not None and value not in spec.enum:
        return BAD_VALUE
    if spec.pattern is not None and not re.fullmatch(spec.pattern, value):  # no trailing newline slips past `$`
        return BAD_VALUE
    if _is_int(value) and kind in (INT, MONEY):
        if spec.minimum is not None and value < spec.minimum:
            return BAD_VALUE
        if spec.maximum is not None and value > spec.maximum:
            return BAD_VALUE
    return None


def _problem(path: str, code: str) -> Problem:
    return Problem(path, code, f"{path} {_REASONS[code]}")


def _extras(node: Any, table: dict[str, FieldSpec], prefix: str = "") -> list[str]:
    """Dotted paths of keys the contract does not name, inside the objects it does name."""
    if not isinstance(node, dict):
        return []
    found = []
    for key, value in node.items():
        path = f"{prefix}{key}"
        spec = table.get(path)
        if spec is None:
            found.append(path)
        elif spec.type == OBJECT or (spec.type == ANY and isinstance(value, dict) and _has_children(table, path)):
            found += _extras(value, table, path + ".")  # an ANY block (the qualified person) is looked into too
    return found


def _has_children(table: dict[str, FieldSpec], path: str) -> bool:
    return any(name.startswith(path + ".") for name in table)


def _check(kind: str, raw: Any, table: dict[str, FieldSpec]) -> Report:
    report = Report(kind)
    if not isinstance(raw, dict):
        report.problems.append(Problem("(record)", TYPE, f"The {kind} is not a JSON object"))
        return report
    for path, spec in table.items():
        if not _parent_ok(raw, path):
            continue
        value = _get(raw, path)
        if value is _ABSENT or value is None:
            if spec.required:
                report.problems.append(_problem(path, CONSENT if spec.consent else MISSING))
            continue
        code = _type_problem(spec, value)
        if code is not None:
            if spec.consent and code in (TYPE, MISSING):
                code = CONSENT
            report.problems.append(_problem(path, code))
    report.extra_fields = sorted(_extras(raw, table))
    return report


def _date_order(report: Report, raw: dict[str, Any], earlier: str, later: str) -> None:
    """``later`` must come after ``earlier`` when both are good dates."""
    bad = {problem.path for problem in report.problems}
    first, second = _get(raw, earlier), _get(raw, later)
    if earlier in bad or later in bad or not isinstance(first, str) or not isinstance(second, str):
        return
    if date.fromisoformat(second) <= date.fromisoformat(first):
        report.problems.append(_problem(later, ORDER))


def _sorted(report: Report) -> Report:
    report.problems.sort(key=lambda problem: (problem.path, problem.code))
    return report


# --------------------------------------------------------------------------
# The checks
# --------------------------------------------------------------------------


def check_renewal_due(raw: Any) -> Report:
    """One ``RenewalDue`` as v2.0 sent it."""
    report = _check("RenewalDue", raw, RENEWAL_DUE)
    if not isinstance(raw, dict):
        return report
    _date_order(report, raw, "policy.start_date", "policy.expiry_date")
    customer = raw.get("customer")
    if isinstance(customer, dict) and customer.get("whatsapp_opt_in") is True:
        flagged = {problem.path for problem in report.problems}
        for name in ("opt_in_at", "opt_in_source"):
            path = f"customer.{name}"
            if path not in flagged and customer.get(name) in (None, ""):
                report.problems.append(_problem(path, CONSENT))
    return _sorted(report)


def check_page(raw: Any) -> Report:
    """The envelope of one page: ``{"items": [...], "next_cursor": str or null}``. Items are checked one by one."""
    report = _check("page", raw, PAGE)
    if isinstance(raw, dict) and "next_cursor" not in raw:
        report.problems.append(_problem("next_cursor", MISSING))
    return _sorted(report)


def check_status_update(raw: Any) -> Report:
    """A ``StatusUpdate`` before it leaves."""
    return _sorted(_check("StatusUpdate", raw, STATUS_UPDATE))


def check_renewed_policy(raw: Any) -> Report:
    """A ``RenewedPolicy`` before it leaves."""
    report = _check("RenewedPolicy", raw, RENEWED_POLICY)
    if isinstance(raw, dict):
        _date_order(report, raw, "new_policy.start_date", "new_policy.end_date")
    return _sorted(report)


def check_ack(raw: Any) -> Report:
    """v2.0's answer to a push."""
    return _sorted(_check("Ack", raw, ACK))


CHECKS = {"status": check_status_update, "renewed_policy": check_renewed_policy}


BREAKDOWN = "policy.premium_breakdown"
BREAKDOWN_EXTRA = "premium_breakdown_extra"  # where unknown premium lines are kept, beside the breakdown


def _set_aside_unknown_premium_lines(raw: dict[str, Any]) -> dict[str, Any]:
    """A copy of the record with unknown lines of ``policy.premium_breakdown`` moved to
    ``policy.premium_breakdown_extra``.

    The breakdown model has a fixed set of lines and refuses others, and the stored record is read back with
    that model when quotes are made. So an unknown line (a cess, a cover we do not price) is kept beside the
    breakdown, where the open ``policy`` object holds it, and is listed under its own path by the check.
    """
    policy = raw.get("policy")
    breakdown = policy.get("premium_breakdown") if isinstance(policy, dict) else None
    if not isinstance(breakdown, dict):
        return raw
    unknown = [key for key in breakdown if f"{BREAKDOWN}.{key}" not in RENEWAL_DUE]
    target = policy.get(BREAKDOWN_EXTRA, {})
    if not unknown or not isinstance(target, dict):
        return raw
    result = copy.deepcopy(raw)
    moved = result["policy"]["premium_breakdown"]
    kept = result["policy"].setdefault(BREAKDOWN_EXTRA, {})
    for key in unknown:
        value = moved.pop(key)
        kept.setdefault(key, value)
    return result


def parse_renewal_due(raw: Any) -> tuple[RenewalDue, Report]:
    """The strict check, then the model. Extra fields are kept on the model. Raises ContractError.

    A failure of a model rule the table does not have names each field it is about, never its value.
    """
    report = check_renewal_due(raw)
    if not report.ok:
        raise ContractError(report)
    try:
        return RenewalDue.model_validate(_set_aside_unknown_premium_lines(raw)), report
    except ValidationError as error:
        paths = sorted({".".join(str(part) for part in item["loc"]) or "(record)" for item in error.errors()})
        report.problems += [Problem(path, BAD_VALUE, f"{path} fails a rule of the record model") for path in paths]
    except ValueError:
        report.problems.append(Problem("(record)", BAD_VALUE, "The RenewalDue fails a rule of the record model"))
    raise ContractError(_sorted(report))


def list_paths(reports: Iterable[Report]) -> list[str]:
    """The union of the extra fields of several reports, sorted."""
    return sorted({path for report in reports for path in report.extra_fields})


__all__ = [
    "ACK", "CHECKS", "PAGE", "RENEWAL_DUE", "RENEWED_POLICY", "SPECS", "STATUS_UPDATE", "ContractError", "FieldSpec",
    "Problem", "Report", "assumed_fields", "check_ack", "check_page", "check_renewal_due", "check_renewed_policy",
    "check_status_update", "list_paths", "parse_renewal_due",
]
