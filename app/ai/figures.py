"""Figures in a reply and where they came from (PRD 4.1 rule 1, 11.6, FR-18, rule R-5).

* ``extract_figures(text)`` finds every rupee amount, plain number, percentage, date, month and
  clock time in a text. Indian forms are read: ``Rs 21,137``, ``₹7,50,000``, ``21137``,
  ``9.75 lakh``, ``1.2 crore``, ``35%``, ``25 Dec 2026``, ``2026-12-25``, ``March 2026``.
  Identifiers that mix letters and digits (``DL3CAB1234``, ``DEMO-PAY-7F3A21``) are not figures,
  and neither is a list marker at the start of a line (``1.``).
* ``Ledger`` collects every number, date and time from a list of tool results.
* ``match(text, ledger)`` says, for each figure in the text, which tool result supports it, as
  ``{figure, tool, field}``, and lists the figures nothing supports. A figure is supported when it
  is in the ledger, when it is the sum or difference of two ledger amounts, or when it sits in a
  phrase on the short allow-list (``24 hours``). A figure written as an approximation ("about
  Rs 1,000") is never supported: figures are stated exactly as the tools returned them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable, NamedTuple

ALLOWED_PHRASES = (
    "24 hours",
    "24-hour",
    "9:30 am",
    "6:30 pm",
    "5 minutes",
    "1 year",
    "12 months",
)
"""Phrases a reply may use although no tool returned them (fixed facts of the service)."""

_MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3, "apr": 4, "april": 4, "may": 5,
    "jun": 6, "june": 6, "jul": 7, "july": 7, "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}
_MONTH = r"(january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sept|sep|oct|nov|dec)\.?"
_ORD = r"(?:st|nd|rd|th)?"
_UNITS = {"lakh": 100_000, "lakhs": 100_000, "lac": 100_000, "lacs": 100_000, "l": 100_000,
          "crore": 10_000_000, "crores": 10_000_000, "cr": 10_000_000, "k": 1_000}

_DATE_ISO = re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?:T[\d:.]+(?:[+-]\d{2}:\d{2}|Z)?)?(?!\d)")
_DATE_SLASH = re.compile(r"(?<!\d)(\d{1,2})/(\d{1,2})/(\d{4})(?!\d)")
_DATE_DMY = re.compile(rf"(?<![\w])(\d{{1,2}}){_ORD}\s+(?:of\s+)?{_MONTH},?(?:\s+(\d{{4}}))?(?![\w])", re.I)
_DATE_MDY = re.compile(rf"(?<![\w]){_MONTH}\s+(\d{{1,2}}){_ORD}(?:,?\s+(\d{{4}}))?(?![\w])", re.I)
_MONTH_YEAR = re.compile(rf"(?<![\w]){_MONTH},?\s+(\d{{4}})(?![\w])", re.I)
_TIME = re.compile(r"(?<![\w:])(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)(?![\w])|(?<![\w:])(\d{1,2}):(\d{2})(?![\w:])", re.I)
_NUMBER = re.compile(
    r"(?P<cur>₹|\brs\.?|\binr\b)?\s*"
    r"(?:(?<=₹)|(?<=rs)|(?<=rs\.)|(?<![\w.,]))(?P<num>\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
    r"(?:\s*(?P<unit>lakhs|lakh|lacs|lac|crores|crore|cr|k|l)(?![A-Za-z]))?"
    r"(?P<pct>\s*%|\s*per\s?cent(?![A-Za-z]))?"
    r"(?P<rupees>\s*(?:rupees|rupaye|rupay|rs)(?![A-Za-z]))?",
    re.I,
)
_LIST_MARKER = re.compile(r"(?m)^[ \t]*(?:[-*•][ \t]*)?\d{1,2}[.)](?=[ \t])")
_TOKEN = re.compile(r"[A-Za-z0-9_]+(?:-[A-Za-z0-9_]+)*")
_NUMERIC_TOKEN = re.compile(
    r"(?:rs|inr)?\.?\d[\d,]*(?:\.\d+)?(?:k|l|lakhs?|lacs?|cr|crores?|st|nd|rd|th|am|pm|hrs?|hours?|days?|yrs?|years?|"
    r"months?|mins?|minutes?|percent)?|\d{4}-\d{2}-\d{2}",
    re.I,
)
_HEDGE = re.compile(
    r"(?:\babout|\baround|\bapprox\.?|\bapproximately|\bnearly|\broughly|\balmost|\bclose to|\bcirca|~|\blagbhag|\btakriban|"
    r"\bkareeb|\bkarib|\bqareeb)\s*(?:of\s+)?(?:₹|rs\.?|inr)?\s*$",
    re.I,
)
_AMOUNT_FIELD = re.compile(
    r"(premium|total|difference|amount|price|price_before_gst|own_damage|ncb_discount|addons|third_party|gst|net|idv|"
    r"insured_value\w*|change|previous|new|zero_dep|roadside_assistance|engine_protect|consumables)$"
)
_PERCENT_FIELD = re.compile(r"(percent|claims_paid|share|rate)")
_ID_FIELDS = {"quote_id", "registration_number", "policy_number", "document_link", "insurer_code", "code", "provider_ref",
              "previous_policy_number", "current_insurer_code", "key", "addon"}


@dataclass(frozen=True)
class Figure:
    """One figure found in a text.

    ``kind`` is ``amount`` (marked as rupees or written in lakh or crore), ``number``, ``percent``,
    ``date`` (value ``YYYY-MM-DD``, or ``--MM-DD`` with no year), ``month`` (``YYYY-MM``) or ``time``
    (``HH:MM``). Amounts, numbers and percents have a float ``value``.
    """

    text: str
    kind: str
    value: Any
    start: int
    end: int
    approximate: bool = False


class Match(NamedTuple):
    """The outcome of ``match``: ``sources`` for supported figures, ``unsupported`` figure texts."""

    sources: list[dict[str, Any]]
    unsupported: list[str]


def _mask(text: str, spans: Iterable[tuple[int, int]]) -> str:
    chars = list(text)
    for start, end in spans:
        for i in range(start, end):
            if chars[i] != "\n":
                chars[i] = " "
    return "".join(chars)


def _number(raw: str) -> float:
    return round(float(raw.replace(",", "")), 2)


def _date_value(year: str | None, month: int, day: int) -> str | None:
    if not 1 <= month <= 12 or not 1 <= day <= 31:
        return None
    return f"{int(year):04d}-{month:02d}-{day:02d}" if year else f"--{month:02d}-{day:02d}"


def _time_value(hour: int, minute: int, half: str | None) -> str | None:
    if half:
        half = half.lower().replace(".", "")
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if half == "pm" else 0)
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return f"{hour:02d}:{minute:02d}"


def extract_figures(text: str | None) -> list[Figure]:
    """Every figure in the text, in order. See the module notes for the forms read."""
    text = text or ""
    lowered = text.lower()
    skip = [m.span() for m in _LIST_MARKER.finditer(text)]
    for token in _TOKEN.finditer(text):
        word = token.group()
        if any(c.isdigit() for c in word) and any(c.isalpha() for c in word) and not _NUMERIC_TOKEN.fullmatch(word):
            skip.append(token.span())
    work = _mask(text, skip)
    found: list[Figure] = []

    def take(pattern: re.Pattern[str], build) -> None:
        nonlocal work
        spans = []
        for m in pattern.finditer(work):
            made = build(m)
            if made is None:
                continue
            kind, value = made
            start, end = m.span()
            while start < end and work[start].isspace():
                start += 1
            found.append(Figure(text[start:end], kind, value, start, end, bool(_HEDGE.search(lowered[max(0, start - 24):start]))))
            spans.append((start, end))
        work = _mask(work, spans)

    def date_of(year: str | None, month: str | int, day: str) -> tuple[str, str] | None:
        number = month if isinstance(month, int) else (_MONTHS[month.lower().rstrip(".")] if not month.isdigit() else int(month))
        value = _date_value(year, number, int(day))
        return ("date", value) if value else None

    take(_DATE_ISO, lambda m: date_of(m.group(1), m.group(2), m.group(3)))
    take(_DATE_SLASH, lambda m: date_of(m.group(3), m.group(2), m.group(1)))
    take(_DATE_DMY, lambda m: date_of(m.group(3), m.group(2), m.group(1)))
    take(_DATE_MDY, lambda m: date_of(m.group(3), m.group(1), m.group(2)))
    take(_MONTH_YEAR, lambda m: ("month", f"{int(m.group(2)):04d}-{_MONTHS[m.group(1).lower().rstrip('.')]:02d}"))

    def time_of(m: re.Match[str]):
        if m.group(1) is not None:
            value = _time_value(int(m.group(1)), int(m.group(2) or 0), m.group(3))
        else:
            value = _time_value(int(m.group(4)), int(m.group(5)), None)
        return ("time", value) if value else None

    take(_TIME, time_of)

    def number_of(m: re.Match[str]):
        value = _number(m.group("num"))
        unit = (m.group("unit") or "").lower()
        if unit:
            value = round(value * _UNITS[unit], 2)
        if m.group("pct"):
            return "percent", value
        if m.group("cur") or unit or m.group("rupees"):
            return "amount", value
        return "number", value

    take(_NUMBER, number_of)
    return sorted(found, key=lambda f: f.start)


def _is_iso_date(text: str) -> bool:
    return bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", text))


class Ledger:
    """Every figure in a conversation's tool results, with the tool and field it came from.

    Build it from a list of tool calls (``{name, input, result}``), of ``(name, result)`` pairs,
    or of bare result dicts; add more with ``add(tool, result)``. Numbers are kept without sign:
    a difference of -560 supports "560 less".
    """

    def __init__(self, results: Iterable[Any] | None = None) -> None:
        self.numbers: dict[float, list[tuple[str, str]]] = {}
        self.amounts: dict[float, list[tuple[str, str]]] = {}
        self.dates: dict[str, list[tuple[str, str]]] = {}
        self.months: dict[str, list[tuple[str, str]]] = {}
        self.times: dict[str, list[tuple[str, str]]] = {}
        for item in results or []:
            if isinstance(item, dict) and "result" in item:
                self.add(str(item.get("name", "tool")), item["result"])
            elif isinstance(item, (tuple, list)) and len(item) == 2:
                self.add(str(item[0]), item[1])
            else:
                self.add("tool", item)

    def __len__(self) -> int:
        return sum(len(table) for table in (self.numbers, self.dates, self.months, self.times))

    def add(self, tool: str, result: Any, path: str = "") -> None:
        """Collect every figure under ``result``."""
        if isinstance(result, dict):
            for key, value in result.items():
                self.add(tool, value, f"{path}.{key}" if path else str(key))
        elif isinstance(result, (list, tuple)):
            for index, value in enumerate(result):
                self.add(tool, value, f"{path}[{index}]")
        elif isinstance(result, bool) or result is None:
            return
        elif isinstance(result, (int, float)):
            self._add_number(tool, path, float(result))
        elif isinstance(result, str):
            self._add_text(tool, path, result)

    def _last_key(self, path: str) -> str:
        return re.sub(r"\[\d+\]$", "", path.rsplit(".", 1)[-1])

    def _add_number(self, tool: str, path: str, value: float, *, amount: bool | None = None) -> None:
        value = round(abs(value), 2)
        self.numbers.setdefault(value, []).append((tool, path))
        if amount is None:
            amount = bool(_AMOUNT_FIELD.search(self._last_key(path)))
        if amount and value >= 1:
            self.amounts.setdefault(value, []).append((tool, path))

    def _add_date(self, tool: str, path: str, iso_date: str) -> None:
        self.dates.setdefault(iso_date, []).append((tool, path))
        self.months.setdefault(iso_date[:7], []).append((tool, path))

    def _add_text(self, tool: str, path: str, text: str) -> None:
        stripped = text.strip()
        if _is_iso_date(stripped):
            self._add_date(tool, path, stripped)
            return
        stamp = re.fullmatch(r"(\d{4}-\d{2}-\d{2})T(\d{2}):(\d{2})(?::\d{2}(?:\.\d+)?)?(?:[+-]\d{2}:\d{2}|Z)?", stripped)
        if stamp:
            self._add_date(tool, path, stamp.group(1))
            self.times.setdefault(f"{stamp.group(2)}:{stamp.group(3)}", []).append((tool, path))
            return
        if re.fullmatch(r"\d{4}-\d{2}", stripped):
            self.months.setdefault(stripped, []).append((tool, path))
            return
        if self._last_key(path) in _ID_FIELDS:
            return
        for figure in extract_figures(text):
            if figure.kind == "date" and not str(figure.value).startswith("--"):
                self._add_date(tool, path, figure.value)
            elif figure.kind == "month":
                self.months.setdefault(figure.value, []).append((tool, path))
            elif figure.kind == "time":
                self.times.setdefault(figure.value, []).append((tool, path))
            elif figure.kind in ("amount", "number", "percent"):
                self._add_number(tool, path, float(figure.value), amount=figure.kind == "amount")

    # ------------------------------------------------------------------ lookups

    def source_of(self, figure: Figure) -> dict[str, Any] | None:
        """The first ``{figure, tool, field}`` that supports this figure, or None."""
        if figure.approximate:
            return None
        hit: tuple[str, str] | None = None
        if figure.kind == "date":
            value = str(figure.value)
            if value.startswith("--"):
                hit = next((srcs[0] for iso, srcs in self.dates.items() if iso[4:] == value[1:]), None)
            else:
                hit = (self.dates.get(value) or [None])[0]
        elif figure.kind == "month":
            hit = (self.months.get(str(figure.value)) or [None])[0]
        elif figure.kind == "time":
            hit = (self.times.get(str(figure.value)) or [None])[0]
        else:
            value = round(float(figure.value), 2)
            if value in self.numbers:
                hit = self._pick(value, figure.kind)
            elif figure.kind == "amount" or (figure.kind == "number" and value >= 100):
                pair = self._sum_or_difference(value)
                if pair is not None:
                    return {"figure": figure.text, "tool": pair[0], "field": pair[1]}
        if hit is None:
            return None
        return {"figure": figure.text, "tool": hit[0], "field": hit[1]}

    def _pick(self, value: float, kind: str) -> tuple[str, str]:
        """Among the fields that hold this value, the one that reads like this kind of figure.

        A rupee amount is matched to a money field before a count (an add-on of 3,000 rupees and a
        network of 3,000 garages are the same number), and a percentage to a share before either.
        Which figures are supported does not change: only which source the console shows.
        """
        sources = self.numbers[value]
        money = self.amounts.get(value) or []
        if kind == "amount":
            return (money or sources)[0]
        plain = [source for source in sources if source not in money]
        if kind == "percent":
            shares = [source for source in sources if _PERCENT_FIELD.search(source[1])]
            return (shares or plain or sources)[0]
        return (plain or sources)[0]

    def _sum_or_difference(self, value: float) -> tuple[str, str] | None:
        """(tools, fields) when ``value`` is a + b or a - b for two ledger amounts."""
        for a, a_sources in self.amounts.items():
            for b, how in ((round(value - a, 2), "+"), (round(a - value, 2), "-")):
                b_sources = self.amounts.get(b)
                if not b_sources:
                    continue
                if b == a and len(a_sources) < 2:
                    continue
                first = a_sources[0]
                second = b_sources[1] if b == a else b_sources[0]
                tools = first[0] if first[0] == second[0] else f"{first[0]}+{second[0]}"
                return tools, f"{first[1]} {how} {second[1]}"
        return None


def _allowed_spans(text: str) -> list[tuple[int, int]]:
    lowered = text.lower()
    spans = []
    for phrase in ALLOWED_PHRASES:
        start = lowered.find(phrase)
        while start >= 0:
            spans.append((start, start + len(phrase)))
            start = lowered.find(phrase, start + 1)
    return spans


def match(text: str | None, ledger: Ledger) -> Match:
    """Sources of the supported figures in ``text`` and the list of unsupported figure texts."""
    text = text or ""
    allowed = _allowed_spans(text)
    sources: list[dict[str, Any]] = []
    unsupported: list[str] = []
    for figure in extract_figures(text):
        if any(start <= figure.start and figure.end <= end for start, end in allowed):
            sources.append({"figure": figure.text, "tool": "allow-list", "field": "allowed phrase"})
            continue
        source = ledger.source_of(figure)
        if source is None:
            unsupported.append(figure.text)
        elif source not in sources:
            sources.append(source)
    return Match(sources, unsupported)
