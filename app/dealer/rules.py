"""The MISP / no-soliciting rule, as one pure function.

A dealer may contact only the owners it sold the car to. An owner who bought from another dealer
is not solicited on that dealer's behalf. The function reads its arguments and nothing else: no
database, no clock, no network.

It is NOT wired into the reminder path by this task (``app/engine/reminders.py`` belongs to another
branch). See docs/dealer-view.md for where it must be called.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Mapping

DID_NOT_BUY = "The owner did not buy from this dealer, so this dealer may not contact them"
NO_SELLING_DEALER = "The renewal records no selling dealer, so no dealer may contact the owner"
NO_CONTACTING_DEALER = "No contacting dealer was given, so the contact is refused"
AMBIGUOUS = "The renewal's dealer code and its record disagree, so the contact is refused"
NON_ASCII = "A dealer code with non-ASCII characters is not accepted, so the contact is refused"
OPTED_OUT = "The owner has opted out"
NO_CONSENT = "No consent is recorded for this owner"


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str | None = None


def norm_code(code: Any) -> str:
    """A dealer code as compared everywhere in the dealer view: trimmed, ASCII letters upper-cased.

    No Unicode case folding: ``str.upper()`` would turn ``ı`` into ``I`` and ``ß`` into ``SS``, so a
    look-alike code could match another dealer's. Non-ASCII characters are left as they are.
    """
    text = str(code or "").strip()
    return "".join(c.upper() if c.isascii() else c for c in text)


def _is_ascii(code: str) -> bool:
    return code.isascii()


_norm = norm_code


def _get(row: Mapping[str, Any], key: str) -> Any:
    """A field of a dict or a ``sqlite3.Row``; None when the row has no such field."""
    try:
        return row[key]
    except (KeyError, IndexError):
        return None


def _record_dealer(renewal: Mapping[str, Any]) -> str:
    record = _get(renewal, "record")
    if isinstance(record, str):
        try:
            record = json.loads(record)
        except (ValueError, RecursionError):  # bad or absurdly nested JSON: ignore the record
            record = None
    dealer = record.get("dealer") if isinstance(record, Mapping) else None
    return _norm(dealer.get("dealer_code")) if isinstance(dealer, Mapping) else ""


def selling_dealer(renewal: Mapping[str, Any]) -> str | None:
    """The selling dealer's code (normalised), or None when unknown or when the two sources disagree."""
    column, from_record = _norm(_get(renewal, "dealer_code")), _record_dealer(renewal)
    if column and from_record and column != from_record:
        return None
    seller = column or from_record
    return seller if seller and _is_ascii(seller) else None


def may_contact_owner(renewal: Mapping[str, Any], *, contacting_dealer_code: str | None) -> Decision:
    """May ``contacting_dealer_code`` contact this renewal's owner? Refuses by default.

    Allowed only when the contacting dealer is the selling dealer recorded on the renewal, the owner
    has not opted out, and consent is recorded (``consent_opted_in``, ``consent_at`` and ``consent_source`` all present, as in
    ``reminders.can_send``; a row without them is refused). Takes a dict or a ``sqlite3.Row``.

    The ``record`` field (a mapping or JSON text) is a second source for the selling dealer. A
    malformed or non-mapping ``record`` (bad JSON, a list, a number, too deeply nested) is ignored
    and the ``dealer_code`` column alone decides. Codes with non-ASCII characters are refused.
    """
    contacting = _norm(contacting_dealer_code)
    if not contacting:
        return Decision(False, NO_CONTACTING_DEALER)
    if not _is_ascii(contacting):
        return Decision(False, NON_ASCII)
    column, from_record = _norm(_get(renewal, "dealer_code")), _record_dealer(renewal)
    if column and from_record and column != from_record:
        return Decision(False, AMBIGUOUS)
    seller = column or from_record
    if not seller:
        return Decision(False, NO_SELLING_DEALER)
    if not _is_ascii(seller):
        return Decision(False, NON_ASCII)
    if seller != contacting:
        return Decision(False, DID_NOT_BUY)
    if _get(renewal, "opted_out_at"):
        return Decision(False, OPTED_OUT)
    # The same definition as reminders.can_send: all three consent fields must be present.
    if not (_get(renewal, "consent_opted_in") and _get(renewal, "consent_at") and _get(renewal, "consent_source")):
        return Decision(False, NO_CONSENT)
    return Decision(True)
