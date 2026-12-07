"""The outcome-event contract, version 1.0, as this product uses it (X-10, RR-155).

Everything here is pure: no database, no network, no settings. ``build`` makes one event;
``problems`` says what the collector would refuse in it, by field name.

No personal data goes into an event. A policy or a case is named only by a keyed hash
(``keyed_hash``): HMAC-SHA256 of the identifier under the tenant's secret, as 64 lower-case hex
characters. The identifier is taken as text, trimmed, upper-cased, with spaces and hyphens removed,
so two products that know the same policy number and the same secret give the same ``policy_key``.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import uuid
from datetime import date, datetime
from typing import Any, Callable

SCHEMA_VERSION = "1.0"
PRODUCT = "renewals"
MAX_EVENT_BYTES = 16 * 1024

NAMESPACE = uuid.UUID("6f1d0e0a-8c0b-5d0e-9b57-2f5c0d4e1a55")
"""The fixed namespace of this product's event ids. Never change it: the same fact must keep its id."""

GROUPS = ("ria", "holdout")
CHANNEL = "whatsapp"
CLOSED_BY = ("whatsapp", "voice", "customer_process")
BASIS = ("issued", "paid")
PAYMENT_CONFIRMED_BY = ("gateway", "insurer", "staff")
CLOSE_REASONS = ("opted_out", "sold", "renewed_elsewhere", "not_interested", "wrong_person", "handed_to_person")
REVERSE_REASONS = ("cancelled", "refunded", "recorded_in_error")
CASE_TYPE = "renewal_followup"
CASE_OUTCOMES = ("done", "rejected", "closed")
PERSON_ACTIONS = ("takeover", "correction", "approval", "manual_message")
SHARED_ROLES = ("administrator", "operations", "finance", "compliance", "dealer", "read-only")
REOPEN_REASONS = ("correction", "complaint", "error_found", "other")

DAYS_AFTER_END_DATE = (-400, 400)
"""The range the contract allows for ``days_after_end_date``."""

ROLE_FOR = {"admin": "administrator", "operator": "operations", "reviewer": "compliance", "viewer": "read-only"}
"""This product's console roles as the shared roles."""

_TENANT = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")
_KEY = re.compile(r"^[0-9a-f]{64}$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_CODE = re.compile(r"^[A-Za-z0-9._:-]{1,40}$")


def normalise(identifier: Any) -> str:
    """The identifier as text, trimmed, upper-cased, with spaces and hyphens removed."""
    return str(identifier).strip().upper().replace(" ", "").replace("-", "")


def keyed_hash(secret: str, identifier: Any) -> str:
    """``HMAC-SHA256(secret, normalise(identifier))`` as 64 lower-case hex characters."""
    return hmac.new(secret.encode("utf-8"), normalise(identifier).encode("utf-8"), hashlib.sha256).hexdigest()


def event_id(tenant_id: str, event_name: str, record_id: str) -> str:
    """The id of one business fact: UUID version 5 over the fixed namespace, the tenant, the event
    name and the record's own id. The same fact always gives the same id."""
    return str(uuid.uuid5(NAMESPACE, f"{tenant_id}|{event_name}|{record_id}"))


def timestamp(moment: datetime) -> str:
    """A date and time with its offset, to the second: ``2026-11-03T10:00:00+05:30``."""
    if moment.tzinfo is None:
        raise ValueError("An event time needs an offset.")
    return moment.isoformat(timespec="seconds")


# ---------------------------------------------------------------------------------------- field rules


def _is_key(value: Any) -> bool:
    return isinstance(value, str) and _KEY.fullmatch(value) is not None


def _is_date(value: Any) -> bool:
    if not isinstance(value, str) or not _DATE.fullmatch(value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _is_timestamp(value: Any) -> bool:
    if not isinstance(value, str) or "T" not in value:
        return False
    try:
        return datetime.fromisoformat(value).tzinfo is not None
    except ValueError:
        return False


def _is_bool(value: Any) -> bool:
    return isinstance(value, bool)


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_day_count(value: Any) -> bool:
    """A whole number of days inside the contract's range."""
    return _is_int(value) and DAYS_AFTER_END_DATE[0] <= value <= DAYS_AFTER_END_DATE[1]


def _is_rupees(value: Any) -> bool:
    """Zero or more, with at most two decimals."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return value >= 0 and value == value and value != float("inf") and round(value, 2) == value


def _one_of(*allowed: str) -> Callable[[Any], bool]:
    return lambda value: isinstance(value, str) and value in allowed


def _is_code(value: Any) -> bool:
    return isinstance(value, str) and _CODE.fullmatch(value) is not None


# event name -> field -> (required, check)
FIELDS: dict[str, dict[str, tuple[bool, Callable[[Any], bool]]]] = {
    "renewal.assigned": {
        "policy_key": (True, _is_key),
        "end_date": (True, _is_date),
        "group": (True, _one_of(*GROUPS)),
        "assignment_rule_version": (True, _is_code),
    },
    "renewal.contacted": {
        "policy_key": (True, _is_key),
        "channel": (True, _one_of(CHANNEL)),
    },
    "renewal.completed": {
        "policy_key": (True, _is_key),
        "closed_by": (True, _one_of(*CLOSED_BY)),
        "completed_at": (True, _is_timestamp),
        "basis": (True, _one_of(*BASIS)),
        "person_involved": (True, _is_bool),
        "net_premium_inr": (False, _is_rupees),
        "total_premium_inr": (False, _is_rupees),
        "days_after_end_date": (False, _is_day_count),
        "payment_confirmed_by": (False, _one_of(*PAYMENT_CONFIRMED_BY)),
    },
    "renewal.closed": {
        "policy_key": (True, _is_key),
        "reason": (True, _one_of(*CLOSE_REASONS)),
    },
    "renewal.reversed": {
        "policy_key": (True, _is_key),
        "reason": (True, _one_of(*REVERSE_REASONS)),
    },
    "case.finished": {
        "case_key": (True, _is_key),
        "case_type": (True, _one_of(CASE_TYPE)),
        "finished_at": (True, _is_timestamp),
        "outcome": (True, _one_of(*CASE_OUTCOMES)),
        "person_involved": (True, _is_bool),
        "corrected": (True, _is_bool),
        "started_at": (False, _is_timestamp),
    },
    "case.person_action": {
        "case_key": (True, _is_key),
        "action": (True, _one_of(*PERSON_ACTIONS)),
        "actor_role": (True, _one_of(*SHARED_ROLES)),
    },
    "case.reopened": {
        "case_key": (True, _is_key),
        "reason": (True, _one_of(*REOPEN_REASONS)),
    },
}
"""The events this product may send and the ``data`` fields of each. Nothing else is ever put in an event."""

EVENT_NAMES = tuple(FIELDS)
ENVELOPE = ("event_id", "event_name", "schema_version", "tenant_id", "product", "occurred_at", "data")
FIELD_NAMES = frozenset(ENVELOPE) | {name for fields in FIELDS.values() for name in fields}
"""Every field name of the contract. A refusal from the collector is noted with these names only."""


def problems(event: Any) -> list[str]:
    """What is wrong with an event, as field names (``data.end_date``). An empty list means it is fit to send."""
    if not isinstance(event, dict):
        return ["event"]
    found = [name for name in ENVELOPE if name not in event]
    found += [name for name in event if name not in ENVELOPE]
    try:
        if str(uuid.UUID(str(event.get("event_id")))) != event.get("event_id"):
            found.append("event_id")
    except ValueError:
        found.append("event_id")
    name = event.get("event_name")
    if name not in FIELDS:
        found.append("event_name")
    if event.get("schema_version") != SCHEMA_VERSION:
        found.append("schema_version")
    if not isinstance(event.get("tenant_id"), str) or not _TENANT.fullmatch(event["tenant_id"]):
        found.append("tenant_id")
    if event.get("product") != PRODUCT:
        found.append("product")
    if not _is_timestamp(event.get("occurred_at")):
        found.append("occurred_at")
    data = event.get("data")
    if not isinstance(data, dict):
        found.append("data")
    elif name in FIELDS:
        rules = FIELDS[name]
        for field, (required, check) in rules.items():
            if field not in data:
                if required:
                    found.append(f"data.{field}")
            elif not check(data[field]):
                found.append(f"data.{field}")
        found += [f"data.{field}" for field in data if field not in rules]
    if not found and len(encode(event)) > MAX_EVENT_BYTES:
        found.append("event")
    return sorted(set(found))


def encode(event: dict[str, Any]) -> bytes:
    """The event as the bytes that are stored and sent. The same event always gives the same bytes."""
    return json.dumps(event, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")


def build(
    event_name: str, tenant_id: str, record_id: str, occurred_at: datetime, data: dict[str, Any]
) -> dict[str, Any]:
    """One event. ``record_id`` is the record's own id; it goes into the event id and nowhere else.

    A ``data`` value of None is left out (an optional field with nothing to say).
    """
    return {
        "event_id": event_id(tenant_id, event_name, record_id),
        "event_name": event_name,
        "schema_version": SCHEMA_VERSION,
        "tenant_id": tenant_id,
        "product": PRODUCT,
        "occurred_at": timestamp(occurred_at),
        "data": {key: value for key, value in data.items() if value is not None},
    }
