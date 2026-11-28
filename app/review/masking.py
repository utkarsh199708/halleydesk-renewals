"""Masking for anything that leaves the review tools: phone numbers, signed links, keys, CSV formulas.

* ``mask_phone``: every digit but the last two becomes a dot (``+910000000101`` -> ``+••••••••••01``).
* ``scrub_text`` / ``scrub``: masks phone numbers inside text however they are grouped (5-5, 3-3-4,
  dashes, dots, 91 / +91 / 0 / 00 / (0) prefixes, wa.me and tel: links), cuts signed pay links down to their path,
  drops token query values and replaces key-shaped strings.
* ``csv_cell``: a cell a spreadsheet would run as a formula gets a leading apostrophe.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

MASK = "•"

# Phone numbers. A number is a chain of digit groups joined by up to four separator characters: any
# horizontal whitespace (space, tab, no-break, thin, narrow, em space), any dash or minus, a dot, a middle
# dot, a slash, an underscore, or a bracket. It may start with + or a bracket. So 00000 00195,
# 000-000-0194, 00-00-00-0195, 00000/00195, 00000 / 00195, 00000<tab>00195, (01582) 123456,
# (00000) 00195, +91 (0) 00000 00195 and (+91) 00000 00191 are all one number each.
# A chain of 10 or more digits is masked wherever it stands: after a label (MOB NO-, PH-+91, WA-),
# glued to letters (ph0000000195, 0000000195pls), anywhere. The only exceptions are an amount, a real
# date or time standing on its own, and the product's own ids, which are set aside first.
_HSPACE = r"[^\S\r\n\x0b\x0c\x1c-\x1f\x85\u2028\u2029]"
_PUNCT = r"[\-\u2010-\u2015\u2212\ufe58\ufe63\uff0d./\u2215\uff0f_\u00b7\u2219\u2027\u30fb()\[\]\uff08\uff09]"
_SEP_CHAR = rf"(?:{_HSPACE}|{_PUNCT})"
_SEP_ONE = re.compile(_SEP_CHAR)
# Between two digit groups: a run of whitespace, or up to six punctuation separators with any whitespace
# around each. The two forms never overlap and every repeat is possessive (Python 3.11+), so the engine
# never tries the ways of splitting a run of spaces: the time is linear in the length of the text.
_MAX_PUNCT_SEPARATORS = 6
_SEP = rf"(?:{_HSPACE}*+(?:{_PUNCT}{_HSPACE}*+){{1,{_MAX_PUNCT_SEPARATORS}}}+|{_HSPACE}++)"
_CHAIN = re.compile(rf"(?:[+(\[\uff08]{{1,3}}+)?\d++(?:{_SEP}\d++)*+")
# Invisible characters: every format character (Unicode category Cf: zero-width space and joiners,
# directional marks and isolates, word joiner, byte-order mark, soft hyphen, tags, ...) and a few code
# points that draw nothing (combining grapheme joiner, Hangul fillers, braille blank, variation selectors).
# Web pages put them inside phone numbers to stop auto-linking, and copy-paste keeps them. Where they
# stand between digits or separators they are dropped before phone numbers are looked for, so they can
# neither split a number nor hide it; between letters (a Hindi conjunct joiner, an emoji sequence) they stay.
_BLANK_EXTRA = frozenset("\u034f\u115f\u1160\u17b4\u17b5\u180b\u180c\u180d\u180f\u2800\u3164\uffa0")
_NUMBERISH_START = frozenset("+([\uff08")
_ONE_GROUP = re.compile(r"\d+")
_MIN_PHONE_DIGITS = 10
_MAX_PHONE_DIGITS = 15
# The product's own ids (policy numbers, payment refs, v2.0 ids, quote ids, registrations): always kept.
_OWN_IDS = re.compile(
    r"\bDEMO-[A-Z_]+-\d{4}-\d{6}\b|\bDEMO-PAY-[0-9A-F]{6}\b|\bV2-[A-Z]{3}-\d{6}\b|\bq-\d+-[A-Z_]+\b"
    r"|\b[A-Z]{2}\d{1,2}[A-Z]{1,3}\d{4}\b"
)
# Real dates (day 1-31, month 1-12, year 19xx or 20xx) and times. Kept only when they stand on their own:
# a date shape right after a digit and a separator is the tail of a longer number (98-12-11-2026).
_TIME = r"(?:[T ](?:[01]?\d|2[0-3]):[0-5]\d(?::[0-5]\d)?(?:\.\d+)?(?:[+-]\d{2}:\d{2}|Z)?)?"
_DATES = re.compile(
    r"(?<!\d)(?:(?:19|20)\d{2}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])" + _TIME
    + r"|(?:0?[1-9]|[12]\d|3[01])([/.\-])(?:0?[1-9]|1[0-2])\1(?:19|20)\d{2}" + _TIME
    + r"|(?:[01]?\d|2[0-3]):[0-5]\d(?::[0-5]\d)?)(?![\d])(?![\-./]\d)"
)
# An amount: a currency sign or word right before the digits (₹1200000000, Rs. 1200000000, INR 1200000000).
# Lower-case "rs" is not taken as a currency word: rs0000000195 is masked.
_CURRENCY_BEFORE = re.compile(rf"(?:[₹$€£]|(?<![A-Za-z])(?:Rs\.?|RS\.?|INR)){_HSPACE}*$")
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


def _invisible(ch: str) -> bool:
    code = ord(ch)
    if code < 0xAD:
        return False
    return (unicodedata.category(ch) == "Cf" or ch in _BLANK_EXTRA
            or 0xFE00 <= code <= 0xFE0F or 0xE0100 <= code <= 0xE01EF)


def _numberish(ch: str) -> bool:
    return bool(ch) and (ch.isdigit() or ch in _NUMBERISH_START or bool(_SEP_ONE.fullmatch(ch)))


def _droppable(ch: str) -> bool:
    """Invisible, or a combining mark (Mn, Me) that floats on whatever stands before it."""
    return _invisible(ch) or (ord(ch) >= 0x300 and unicodedata.category(ch) in ("Mn", "Me"))


def drop_invisible_in_numbers(text: str) -> str:
    """``text`` without the invisible characters and floating combining marks that stand between digits,
    separators or a leading +. On a letter (an accent, a Devanagari vowel sign or virama) they stay."""
    if not any(_droppable(ch) for ch in text):
        return text
    out: list[str] = []
    index, size = 0, len(text)
    while index < size:
        if not _droppable(text[index]):
            out.append(text[index])
            index += 1
            continue
        end = index
        while end < size and _droppable(text[end]):
            end += 1
        before = out[-1] if out else ""
        after = text[end] if end < size else ""
        if not (_numberish(before) and _numberish(after)):
            out.append(text[index:end])  # between letters, or at an edge: leave it
        index = end
    return "".join(out)


def mask_phones_in(text: str) -> str:
    """Every phone number inside ``text`` masked to its last two digits; dates, times, amounts and our ids kept.

    Masking is the default: any chain of ten or more digits is hidden, whatever letters stand around it.
    """
    held: list[str] = []

    def hold(found: re.Match[str]) -> str:
        held.append(found.group(0))
        return _HOLD

    def hold_date(found: re.Match[str]) -> str:
        text_ = found.string
        before = text_[found.start() - 1] if found.start() > 0 else ""
        before2 = text_[found.start() - 2] if found.start() > 1 else ""
        if before and before2.isdigit() and _SEP_ONE.fullmatch(before):
            return found.group(0)  # the tail of a longer number, not a date
        return hold(found)

    protected = _OWN_IDS.sub(hold, drop_invisible_in_numbers(text.replace(_HOLD, "")))
    protected = _DATES.sub(hold_date, protected)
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
