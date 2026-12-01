"""The responsible qualified person (POSP or BQP) of a renewal (RR-68).

A renewed policy must name the person who answers for the sale. The person comes from the
v2.0 data: the ``qualified_person`` block of the renewal record; only when the record carries no
block at all, the dealer's person that v2.0 holds (``qualified_person_for`` on the platform
adapter). Nobody is ever made up: a partial or unreadable block, or no person anywhere, makes
``resolve_person`` return None and the policy is not issued.

The rule is reported to apply from 1 January 2027 (Insurance Intermediaries Amendment
Regulations 2026); the Gazette text is still to be confirmed with compliance. The demo applies
it to every policy now.

Pure helpers, except that ``resolve_person`` may ask the platform adapter (the demo's mock reads
a constant table; nothing is written).
"""

from __future__ import annotations

import json
import unicodedata
from typing import Any, Mapping

from app.models import QUALIFIED_ROLES

FIELDS = ("person_id", "name", "role")
REFUSAL = (
    "No qualified person (POSP or BQP) is named for this renewal in the v2.0 data, so the policy cannot be "
    "issued. A person must check the responsible POSP or BQP: correct it in v2.0 and on this renewal's record "
    "(a renewal already in the book is not read again from v2.0), then issue the policy."
)
MAX_PERSON_ID = 128  # a longer registration id is refused, not truncated or printed (RR-133)
MAX_NAME = 200  # a longer qualified-person name is refused (RR-133)
# Words that stand for "nobody" (also what a mishandled null becomes), compared in lower case with
# spaces and punctuation removed. A name or id that is only one of these is no person.
PLACEHOLDERS = frozenset({
    "na", "none", "null", "nil", "tbd", "tba", "unknown", "notapplicable", "nobody", "0", "x",
})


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


# Unicode Default_Ignorable_Code_Point (DerivedCoreProperties.txt): code points that render as nothing.
# Some are letters (the Hangul fillers are category Lo and pass isalnum), so the category check alone misses them.
_IGNORABLE_RANGES = (
    (0x00AD, 0x00AD), (0x034F, 0x034F), (0x061C, 0x061C), (0x115F, 0x1160), (0x17B4, 0x17B5),
    (0x180B, 0x180F), (0x200B, 0x200F), (0x202A, 0x202E), (0x2060, 0x206F), (0x3164, 0x3164),
    (0xFE00, 0xFE0F), (0xFEFF, 0xFEFF), (0xFFA0, 0xFFA0), (0xFFF0, 0xFFF8), (0x1BCA0, 0x1BCA3),
    (0x1D173, 0x1D17A), (0xE0000, 0xE0FFF),
)


def _ignorable(char: str) -> bool:
    """True for a format or control character, or any Default_Ignorable code point (renders blank)."""
    if unicodedata.category(char) in ("Cc", "Cf"):
        return True
    point = ord(char)
    return any(low <= point <= high for low, high in _IGNORABLE_RANGES)


def _visible(value: Any) -> str:
    """The text with invisible characters dropped and spaces squeezed.

    Dropped: format and control characters and every Default_Ignorable code point (zero-width
    spaces, joiners, marks, variation selectors, Hangul fillers). A control character that is a
    space (tab, line end) becomes a space.
    """
    kept = []
    for char in str(value or ""):
        if _ignorable(char):
            if char.isspace():
                kept.append(" ")
            continue
        kept.append(char)
    return " ".join("".join(kept).split())


def _readable(text: str) -> bool:
    """True when the text holds a letter or digit and is not a placeholder word such as N/A, None or TBD."""
    squeezed = "".join(char for char in text.lower() if char.isalnum())
    return bool(squeezed) and squeezed not in PLACEHOLDERS


def _scalar_text(value: Any, *, allow_number: bool = True) -> str | None:
    """A field value as text when it is a string, or a whole number if ``allow_number``; else None.

    A list, a bool, an object, a float and an integer too large to print (Python's digit limit)
    are None. The id may be a number (read as text); the name never is.
    """
    if isinstance(value, str):
        return value
    if allow_number and isinstance(value, int) and not isinstance(value, bool):
        try:
            return str(value)
        except ValueError:
            return None
    return None


def is_empty_block(block: Any) -> bool:
    """True when the item carries no person at all: no block, null, or every value null or blank.

    Only such an item may be filled from the dealer's person in v2.0. A block that holds anything,
    even an invisible character, was sent for this sale and is judged on its own (``clean_person``).
    """
    if block is None:
        return True
    data = _as_mapping(block)
    if data is None:
        return False  # something that is not a block at all is not "no person": refuse
    return all(value is None or str(value).strip() == "" for value in data.values())


def clean_person(block: Any) -> dict[str, str] | None:
    """``{person_id, name, role}`` with a readable id and name and the role POSP or BQP, else None.

    The name must be a string; the id may also be a whole number, which is read as text. Nothing
    else (a bool, a float, a list, an object) is ever str()-coerced into an id or name. Both must
    be readable after invisible characters are dropped, and within their length caps.
    """
    data = _as_mapping(block)
    if not data:
        return None
    raw = {key: _scalar_text(data.get(key), allow_number=key == "person_id") for key in FIELDS}
    if raw["person_id"] is None or raw["name"] is None:
        return None
    # An oversized id or name is refused on the raw text, before it is normalized, printed or written back.
    if len(raw["person_id"]) > MAX_PERSON_ID or len(raw["name"]) > MAX_NAME:
        return None
    person = {key: _visible(value) for key, value in raw.items()}
    if not _readable(person["person_id"]) or not _readable(person["name"]):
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

    # ``qualified_person_for`` is a fourth, read-only adapter call beside the three contract calls
    # (documented in docs/v2-adapter-contract.md). It is optional on purpose: an adapter that does
    # not implement it fails closed here, so every record without a block is refused, never guessed.
    lookup = getattr(get_adapter(), "qualified_person_for", None)
    return clean_person(lookup(str(dealer_code))) if callable(lookup) else None


def resolve_person(source: Any) -> dict[str, str] | None:
    """The named qualified person of a renewal record, a renewals row or an issued policy, or None.

    When the item carries a ``qualified_person`` block, that block alone decides: a partial,
    blank-named or unreadable block is no person, and the issue is refused. Only when the item
    carries no block at all (absent, null, every value blank) is the dealer's person in v2.0 asked.
    Never invents one, and never swaps a person v2.0 named for this sale for the dealer's.
    """
    data = _as_mapping(source)
    if not data:
        return None
    record = _record_of(data)
    block = record.get("qualified_person")
    if not is_empty_block(block):
        return clean_person(block)
    dealer = record.get("dealer")
    dealer_code = dealer.get("dealer_code") if isinstance(dealer, Mapping) else None
    return _from_platform(dealer_code or data.get("dealer_code"))


def person_as_printed(policy: Any) -> dict[str, str] | None:
    """The qualified person stored on an issued policy, or None when the policy names none.

    Only what is printed on the policy counts ("as printed on the policy", PRD 7.3): the dealer's
    current person in v2.0 is never substituted for a policy issued before the rule.
    """
    data = _as_mapping(policy)
    return clean_person(data.get("qualified_person")) if data else None


def posp_line(policy_or_renewal: Any) -> str | None:
    """One line naming the qualified person, for the summary card and the policy message; None when none.

    For an issued policy the person is read only from the policy itself ("as printed on the
    policy"), so a policy issued before the rule shows no line. For a renewal record or row the
    dealer's person in v2.0 fills in only when the record carries no block at all.

    For example ``Qualified person (POSP): Priya Sample (sample POSP), ID POSP-DEMO-0001``.
    """
    data = _as_mapping(policy_or_renewal)
    if not data:
        return None
    if "policy_number" in data:  # an issued policy carries its number at the top level
        person = person_as_printed(policy_or_renewal)
    else:
        person = resolve_person(policy_or_renewal)
    if person is None:
        return None
    return f"Qualified person ({person['role']}): {person['name']}, ID {person['person_id']}"
