"""The responsible qualified person (POSP or BQP) of a renewal (RR-68).

A renewed policy must name the person who answers for the sale. The person comes from the
v2.0 data: the ``qualified_person`` block of the renewal record, else the dealer's person that
v2.0 holds (``qualified_person_for`` on the platform adapter). Nobody is ever made up: when
neither names a person, ``resolve_person`` returns None and the policy is not issued.

The rule is reported to apply from 1 January 2027 (Insurance Intermediaries Amendment
Regulations 2026); the Gazette text is still to be confirmed with compliance. The demo applies
it to every policy now.

Pure helpers, except that ``resolve_person`` may ask the platform adapter (the demo's mock reads
a constant table; nothing is written).
"""

from __future__ import annotations

import json
from typing import Any, Mapping

from app.models import QUALIFIED_ROLES

FIELDS = ("person_id", "name", "role")
REFUSAL = (
    "No qualified person (POSP or BQP) is named for this renewal in the v2.0 data, so the policy cannot be "
    "issued. A person must add the responsible POSP or BQP in v2.0 first."
)


def _as_mapping(value: Any) -> Mapping[str, Any] | None:
    """A dict view of a record, a policy, a renewals row or a pydantic model; None for anything else."""
    if value is None:
        return None
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json", by_alias=True)
    if isinstance(value, Mapping):
        return value
    try:  # a sqlite3.Row
        return {key: value[key] for key in value.keys()}
    except (AttributeError, TypeError):
        return None


def clean_person(block: Any) -> dict[str, str] | None:
    """``{person_id, name, role}`` with every field filled and the role POSP or BQP, else None."""
    data = _as_mapping(block)
    if not data:
        return None
    person = {key: " ".join(str(data.get(key) or "").split()) for key in FIELDS}
    if not person["person_id"] or not person["name"]:
        return None
    person["role"] = person["role"].upper()
    if person["role"] not in QUALIFIED_ROLES:
        return None
    return person


def _record_of(source: Mapping[str, Any]) -> Mapping[str, Any]:
    """The renewal record inside a renewals row (its ``record`` column), else the mapping itself."""
    record = source.get("record")
    if isinstance(record, str):
        try:
            record = json.loads(record)
        except ValueError:
            record = None
    return record if isinstance(record, Mapping) else source


def _from_platform(dealer_code: Any) -> dict[str, str] | None:
    """The dealer's qualified person as the platform holds it, or None (also when it cannot say)."""
    if not dealer_code:
        return None
    from app.v2 import get_adapter

    lookup = getattr(get_adapter(), "qualified_person_for", None)
    return clean_person(lookup(str(dealer_code))) if callable(lookup) else None


def resolve_person(source: Any) -> dict[str, str] | None:
    """The named qualified person of a renewal record, a renewals row or an issued policy, or None.

    Order: the ``qualified_person`` block, when it names someone; else the dealer's person in
    v2.0. A blank or partial block is no person. Never invents one.
    """
    data = _as_mapping(source)
    if not data:
        return None
    record = _record_of(data)
    found = clean_person(record.get("qualified_person"))
    if found:
        return found
    dealer = record.get("dealer")
    dealer_code = dealer.get("dealer_code") if isinstance(dealer, Mapping) else None
    return _from_platform(dealer_code or data.get("dealer_code"))


def posp_line(policy_or_renewal: Any) -> str | None:
    """One line naming the qualified person, for the summary card and the policy message; None when none.

    For example ``Qualified person (POSP): Priya Sample (sample POSP), ID POSP-DEMO-0001``.
    """
    person = resolve_person(policy_or_renewal)
    if person is None:
        return None
    return f"Qualified person ({person['role']}): {person['name']}, ID {person['person_id']}"
