"""The premium segment (RR-80): who is sent to a named relationship manager first.

A renewal is premium when v2.0 says the owner is a VIP (``customer.vip`` is true) or the vehicle's make is
in ``PREMIUM_MAKES`` or its make and model are in ``PREMIUM_MODELS``. The lists are configuration, not
code: change them here, or with ``RENEWALS_PREMIUM_MAKES`` (comma separated) in the environment.
Rules decide: nothing here asks a model.
"""

from __future__ import annotations

import os
from typing import Any, Mapping

PREMIUM_MAKES: tuple[str, ...] = ("Land Rover", "Jaguar")
"""Makes whose owners go to a relationship manager (the demo's synthetic list)."""

PREMIUM_MODELS: tuple[tuple[str, str], ...] = ()
"""(make, model) pairs for a premium model of an otherwise ordinary make."""

VIP_REASON = "VIP owner"


def _norm(value: Any) -> str:
    return " ".join(str(value or "").split()).casefold()


def _makes() -> set[str]:
    extra = os.environ.get("RENEWALS_PREMIUM_MAKES", "")
    return {_norm(m) for m in (*PREMIUM_MAKES, *extra.split(",")) if _norm(m)}


def _section(record: Any, name: str) -> Mapping[str, Any]:
    value = record.get(name) if isinstance(record, Mapping) else None
    return value if isinstance(value, Mapping) else {}


def reason(record: Any) -> str | None:
    """Why this record is premium, in a few words (the make, or ``VIP owner``), or None."""
    if _section(record, "customer").get("vip") is True:
        return VIP_REASON
    vehicle = _section(record, "vehicle")
    make = _norm(vehicle.get("make"))
    if make and make in _makes():
        return " ".join(str(vehicle["make"]).split())
    model = _norm(vehicle.get("model"))
    for listed_make, listed_model in PREMIUM_MODELS:
        if make and make == _norm(listed_make) and model == _norm(listed_model):
            return f"{' '.join(str(vehicle['make']).split())} {' '.join(str(vehicle['model']).split())}"
    return None


def is_premium(record: Any) -> bool:
    """True when the renewal record belongs to the premium segment."""
    return reason(record) is not None
