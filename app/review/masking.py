"""Masking for anything that leaves the review tools: phone numbers, signed links, keys, CSV formulas.

* ``mask_phone``: every digit but the last two becomes a dot (``+910000000101`` -> ``+••••••••••01``).
* ``scrub_text`` / ``scrub``: masks phone numbers inside text however they are grouped (5-5, 3-3-4,
  dashes, dots, 91 / +91 / 0 / 00 / (0) prefixes, wa.me and tel: links), cuts signed pay links down to their path,
  drops token query values and replaces key-shaped strings.
* ``csv_cell``: a cell a spreadsheet would run as a formula gets a leading apostrophe.
"""

from __future__ import annotations

import re
from typing import Any

MASK = "•"

# Phone numbers. A number is a chain of digit groups joined by single separators (a space, a dash, a dot)
# with an optional + or a bracketed country code, and "(0)" as a group: 00000 00195, 000-000-0194,
# +91 (0) 00000 00195, (+91) 00000 00191, wa.me/910000000101. A chain of 10 or more digits is masked.
_GROUP = r"(?:\(\s?\+?\s?\d{1,4}\s?\)|\d+)"
_SEP = r"(?:[ \u00a0]*[\-\u2010-\u2015][ \u00a0]*|\.|[ \u00a0]+)"
_CHAIN = re.compile(rf"\+?{_GROUP}(?:{_SEP}?{_GROUP})*")
_ONE_GROUP = re.compile(_GROUP)
_MIN_PHONE_DIGITS = 10
_MAX_PHONE_DIGITS = 15
# Dates and times are set aside first, so they are never read as part of a phone number.
_DATE_TIME = re.compile(
    r"(?<!\d)(?:\d{4}-\d{2}-\d{2}(?:[T ]\d{1,2}:\d{2}(?::\d{2})?(?:\.\d+)?(?:[+-]\d{2}:\d{2}|Z)?)?"
    r"|\d{1,2}[/.\-]\d{1,2}[/.\-]\d{4}(?:[ T]\d{1,2}:\d{2}(?::\d{2})?)?"
    r"|\d{1,2}:\d{2}(?::\d{2})?)(?!\d)"
)
_HOLD = "\ue000"  # a private-use character: not a letter or digit, never in real text we keep
_CURRENCY = "₹$€£"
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
    return mask_phones_in(text)


def _is_word(ch: str) -> bool:
    return ch.isalnum() or ch == "_"


def _part_of_something_else(text: str, start: int, end: int) -> bool:
    """True when the digits at ``text[start:end]`` belong to an id, an amount or a decimal, not a phone."""
    before = text[start - 1] if start > 0 else ""
    before2 = text[start - 2] if start > 1 else ""
    after = text[end] if end < len(text) else ""
    after2 = text[end + 1] if end + 1 < len(text) else ""
    if before and (_is_word(before) or before in _CURRENCY):
        return True  # glued to a word (HR26DM0404) or an amount (₹1200000000)
    if before and before in ".," and before2.isdigit():
        return True  # the end of an amount or a decimal
    if before and before in "-_" and (before2.isdigit() or before2.isupper() or before2 == "_"):
        return True  # the tail of an id such as DEMO-HDFC_ERGO-2025-100101
    if after and _is_word(after):
        return True
    return bool(after) and after in ".," and after2.isdigit()


def _mask_chain(chain: str) -> str:
    """One chain of digit groups, masked: every digit but the last two of each phone-sized run is hidden."""
    groups = [(m.start(), m.end(), sum(ch.isdigit() for ch in m.group(0))) for m in _ONE_GROUP.finditer(chain)]
    total = sum(count for _, _, count in groups)
    windows: list[list[tuple[int, int, int]]] = []
    if total <= _MAX_PHONE_DIGITS:
        windows = [groups]
    else:  # several numbers in a row: cut into runs of at least ten digits
        current: list[tuple[int, int, int]] = []
        for group in groups:
            current.append(group)
            if sum(count for _, _, count in current) >= _MIN_PHONE_DIGITS:
                windows.append(current)
                current = []
        if current:
            if windows:
                windows[-1].extend(current)
            else:
                windows.append(current)
    out = []
    cursor = 0
    for index, window in enumerate(windows):
        start = 0 if index == 0 else window[0][0]
        end = window[-1][1]
        out.append(chain[cursor:start])  # the separator between two numbers stays
        out.append(mask_phone(chain[start:end]))
        cursor = end
    out.append(chain[cursor:])
    return "".join(out)


def mask_phones_in(text: str) -> str:
    """Every phone number inside ``text`` masked to its last two digits; dates, times, amounts and ids kept."""
    held: list[str] = []

    def hold(found: re.Match[str]) -> str:
        held.append(found.group(0))
        return _HOLD

    protected = _DATE_TIME.sub(hold, text.replace(_HOLD, ""))
    pieces = []
    cursor = 0
    for found in _CHAIN.finditer(protected):
        chain = found.group(0)
        if sum(ch.isdigit() for ch in chain) < _MIN_PHONE_DIGITS:
            continue
        if _part_of_something_else(protected, found.start(), found.end()):
            continue
        pieces.append(protected[cursor:found.start()])
        pieces.append(_mask_chain(chain))
        cursor = found.end()
    pieces.append(protected[cursor:])
    masked = "".join(pieces)
    restore = iter(held)
    return re.sub(_HOLD, lambda _: next(restore), masked)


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
