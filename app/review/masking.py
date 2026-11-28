"""Masking for anything that leaves the review tools: phone numbers, signed links, keys, CSV formulas.

* ``mask_phone``: every digit but the last two becomes a dot (``+910000000101`` -> ``+••••••••••01``).
* ``scrub_text`` / ``scrub``: masks phone numbers inside text, cuts signed pay links down to their path,
  drops token query values and replaces key-shaped strings.
* ``csv_cell``: a cell a spreadsheet would run as a formula gets a leading apostrophe.
"""

from __future__ import annotations

import re
from typing import Any

MASK = "•"

# A phone number written with a country code (+91 00000 00101, +910000000101), or ten to thirteen bare digits.
_PLUS_PHONE = re.compile(r"(?<![\w+])\+\d{1,3}(?:[ -]?\d){8,12}(?![\d])")
_BARE_PHONE = re.compile(r"(?<![\w.,₹/-])\d{10,13}(?![\d.,]?\d)")
_PAY_LINK = re.compile(r"(/pay/)[A-Za-z0-9_\-.%]+")
_TOKEN_QUERY = re.compile(r"([?&])(t|token|sig|signature|key)=[^&\s\"']*")
_KEYS = (
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----.*?(?:-----END (?:[A-Z]+ )*PRIVATE KEY-----|$)", re.DOTALL),
)
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r", "\n")


def mask_phone(value: str | None) -> str:
    """A phone number with all but its last two digits hidden. A leading + is kept."""
    plain = "".join(ch for ch in (value or "") if ch.isdigit() or ch == "+")
    digits = [ch for ch in plain if ch.isdigit()]
    if not digits:
        return ""
    prefix = "+" if plain.startswith("+") else ""
    if len(digits) <= 2:
        return prefix + MASK * len(digits)
    return prefix + MASK * (len(digits) - 2) + "".join(digits[-2:])


def scrub_text(text: str) -> str:
    """Text safe to show a reviewer: phones masked, signed links cut, key-shaped strings replaced."""
    for pattern in _KEYS:
        text = pattern.sub("(key hidden)", text)
    text = _PAY_LINK.sub(r"\1(signed link hidden)", text)
    text = _TOKEN_QUERY.sub("", text)
    text = _PLUS_PHONE.sub(lambda found: mask_phone(found.group(0)), text)
    return _BARE_PHONE.sub(lambda found: mask_phone(found.group(0)), text)


def scrub(value: Any) -> Any:
    """``scrub_text`` applied to every string inside ``value`` (dicts and lists are walked)."""
    if isinstance(value, str):
        return scrub_text(value)
    if isinstance(value, list):
        return [scrub(item) for item in value]
    if isinstance(value, dict):
        return {key: scrub(item) for key, item in value.items()}
    return value


def csv_cell(value: Any) -> str:
    """A CSV cell that a spreadsheet shows as text and never runs (CSV formula injection).

    A value that starts with = + - @ or a tab, carriage return or newline, even after spaces,
    gets a leading apostrophe.
    """
    if value is None:
        return ""
    text = value if isinstance(value, str) else str(value)
    stripped = text.lstrip("  　")
    if stripped.startswith(_FORMULA_START) or (stripped and stripped[0] in "＝＋－＠"):
        return "'" + text
    return text
