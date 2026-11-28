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

# Phone numbers. A number is a chain of digit groups joined by single separators (a space, a dash, a dot,
# a slash or an underscore) with an optional + or a bracketed country code, and "(0)" as a group:
# 00000 00195, 000-000-0194, 00000/00195, +91 (0) 00000 00195, (+91) 00000 00191, wa.me/910000000101.
# A chain of 10 or more digits is masked wherever it stands: after a label (MOB NO-, PH-+91, WA-),
# glued to letters (ph0000000195, 0000000195pls), anywhere. The only exceptions are a rupee or other
# amount, a date or time, and the product's own ids, which are set aside first (_KEEP).
_GROUP = r"(?:\(\s?\+?\s?\d{1,4}\s?\)|\d+)"
_SEP = r"(?:[ \u00a0]*[\-\u2010-\u2015][ \u00a0]*|[./_]|[ \u00a0]+)"
_CHAIN = re.compile(rf"\+?{_GROUP}(?:{_SEP}?{_GROUP})*")
_ONE_GROUP = re.compile(_GROUP)
_MIN_PHONE_DIGITS = 10
_MAX_PHONE_DIGITS = 15
# Set aside before phone numbers are looked for: the product's own ids (policy numbers, payment refs,
# v2.0 ids, quote ids, registration numbers), then dates and times.
_KEEP = re.compile(
    r"\bDEMO-[A-Z_]+-\d{4}-\d{6}\b|\bDEMO-PAY-[0-9A-F]{6}\b|\bV2-[A-Z]{3}-\d{6}\b|\bq-\d+-[A-Z_]+\b"
    r"|\b[A-Z]{2}\d{1,2}[A-Z]{1,3}\d{4}\b"
    r"|(?<!\d)(?:\d{4}-\d{2}-\d{2}(?:[T ]\d{1,2}:\d{2}(?::\d{2})?(?:\.\d+)?(?:[+-]\d{2}:\d{2}|Z)?)?"
    r"|\d{1,2}[/.\-]\d{1,2}[/.\-]\d{4}(?:[ T]\d{1,2}:\d{2}(?::\d{2})?)?"
    r"|\d{1,2}:\d{2}(?::\d{2})?)(?!\d)"
)
# An amount: a currency sign or word right before the digits (₹1200000000, Rs. 1200000000, INR 1200000000).
_CURRENCY_BEFORE = re.compile(r"(?:[₹$€£]|(?<![A-Za-z])(?:[Rr][Ss]\.?|INR|inr))[ \u00a0]*$")
_HOLD = "\ue000"  # a private-use character: not a letter or digit, never in real text we keep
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


def _is_amount(text: str, start: int) -> bool:
    """True when the digits starting at ``text[start]`` follow a currency sign or word."""
    return bool(_CURRENCY_BEFORE.search(text[max(0, start - 8):start]))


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
    """Every phone number inside ``text`` masked to its last two digits; dates, times, amounts and our ids kept.

    Masking is the default: any chain of ten or more digits is hidden, whatever letters stand around it.
    """
    held: list[str] = []

    def hold(found: re.Match[str]) -> str:
        held.append(found.group(0))
        return _HOLD

    protected = _KEEP.sub(hold, text.replace(_HOLD, ""))
    pieces = []
    cursor = 0
    for found in _CHAIN.finditer(protected):
        chain = found.group(0)
        if sum(ch.isdigit() for ch in chain) < _MIN_PHONE_DIGITS:
            continue
        if _is_amount(protected, found.start()):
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
