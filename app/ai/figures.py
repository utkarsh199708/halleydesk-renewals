"""Figures in a reply and where they came from (PRD 4.1 rule 1, 11.6, FR-18, rule R-5).

* ``extract_figures(text)`` finds every rupee amount, plain number, percentage, date, month and
  clock time in a text. Indian forms are read: ``Rs 21,137``, ``₹7,50,000``, ``21137``,
  ``9.75 lakh``, ``1.2 crore``, ``35%``, ``25 Dec 2026``, ``2026-12-25``, ``March 2026``.
  Identifiers that mix letters and digits (``DL3CAB1234``, ``DEMO-PAY-7F3A21``) are not figures,
  and neither is a list marker at the start of a line (``1.``). A figure written in words
  ("fifteen thousand rupees", "do hazaar", "ten percent", "half the premium") is found too, as
  kind ``words``.
* ``Ledger`` collects every number, date and time from a list of tool results, and remembers
  what kind of field each number came from: money, a percentage or a count.
* ``match(text, ledger)`` says, for each figure in the text, which tool result supports it, as
  ``{figure, tool, field}``, and lists the figures nothing supports.

A figure is supported **by a field of its own kind**:

* a rupee amount only by a money field (a premium, a breakdown line, a difference, an insured
  value), never by a count such as a garage network or the number of insurers;
* a percentage only by a percentage field (No Claim Bonus, share of claims paid);
* a plain number by any field that holds that number. A plain number written where money is
  meant ("costs 4,000 more", "save 2,000") is read as an amount.

An amount is also supported when it is the sum or difference of two ledger amounts **that belong
together**: two premium totals of one quote set, the premium totals of one insurer for two
covers (with and without an add-on), or two lines of one breakdown that go together (parts of
one whole added up, a part taken from its whole). Any other pair is not arithmetic the owner
asked for, and is not accepted.

A figure that sits in a phrase on the short allow-list (``24 hours``) is supported. A figure
written as an approximation ("about Rs 1,000") never is, and neither is a figure written in
words, unless a tool result holds the same words: figures are stated exactly as the tools
returned them.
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
# A figure written in words. Small counts ("the three lowest premiums", "one claim") are not
# figures here; a quantity is: a magnitude word, a number word before "percent" or "rupees",
# or a fraction or multiple of a price.
_COUNT_WORD = (
    r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|"
    r"eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|ek|do|teen|chaa?r|paa?nch|chhe|chhah|"
    r"saat|aath|nau|das|gyarah|baa?rah|pandrah|bees|pachees|tees|chalis|pachaa?s|saath|sattar|assi|nabbe)"
)
_LOOSE_WORD = r"(?:an?|few|several|couple of|many|half|kuch|kai|kayi|dedh|dhai|adhai|aadha|aadhe|sava|saade)"
_MAGNITUDE = r"(?:hundreds?|thousands?|lakhs?|lacs?|crores?|millions?|hazaa?r|hajaa?r|sau)"
_MONEY_WORD = r"(?:rupees|rupaye|rupay|rs)"
_PRICE_WORD = r"(?:price|premium|cost|amount|rate|keemat|daam)"
_WORD_FIGURE = re.compile(
    rf"(?<![\w])(?:(?:{_COUNT_WORD}|{_LOOSE_WORD})[\s-]+(?:and[\s-]+)?(?:a[\s-]+)?)*{_MAGNITUDE}"
    rf"(?:\s+(?:{_MONEY_WORD}|per\s?cent))?(?![\w])"
    rf"|(?<![\w]){_COUNT_WORD}(?:[\s-]+{_COUNT_WORD})*\s+(?:per\s?cent|{_MONEY_WORD})(?![\w])"
    rf"|(?<![\w])(?:half|double|twice|triple|aadha|aadhe|aadhi|dugna|dugni|dedh|dhai)\s+(?:of\s+)?"
    rf"(?:the\s+|your\s+|that\s+|this\s+|a\s+)?{_PRICE_WORD}(?![\w])",
    re.I,
)
# A plain number that is money by where it stands: "costs 4,000 more", "save 2,000", "2,000 ka discount".
_MONEY_BEFORE = re.compile(
    r"(?:\b(?:save[sd]?|saving|savings of|costs?|costing|pays?|paying|paid|charges?|charged|premium(?: of| is| was)?|"
    r"price(?: of| is| was)?|discount of|cashback of|refund of|bachat|bachega|bachenge)\s+"
    r"(?:you\s+|only\s+|just\s+|an?\s+extra\s+|an\s+additional\s+|extra\s+|an?\s+)?)$",
    re.I,
)
_MONEY_AFTER = re.compile(
    r"\s*(?:more|less|cheaper|costlier|extra|off|cashback|discount|refund|savings?|zyada|jyada|kam|sasta|sasti|mehenga|"
    r"mehnga|ka\s+(?:discount|cashback|refund|fayda)|ki\s+bachat)(?![\w])",
    re.I,
)
MONEY_CONTEXT_FROM = 100
"""A plain number below this is never read as money from its context ("5 more insurers")."""

_AMOUNT_FIELD = re.compile(
    r"(premium|total|difference|amount|price|price_before_gst|own_damage|ncb_discount|addons|third_party|gst|net|idv|"
    r"insured_value\w*|change|previous|new|zero_dep|roadside_assistance|engine_protect|consumables)$"
    r"|^difference"
)
"""Names of fields that hold rupees. A line under ``addon_lines`` is money whatever its name."""
_PERCENT_FIELD = re.compile(r"percent|claims_paid|share|(?:^|_)rate(?:$|_)")
"""Names of fields that hold a percentage (also matched on the field's parent: ``claims_paid.value``)."""
_PREMIUM_TOTAL = re.compile(r"(premium|total)$")
_BREAKDOWN = re.compile(r"^(.*?breakdown)\.")
_CHANGE_LINE = re.compile(r"^(.*?lines)\[\d+\]\.(new|previous|change)$")
_ID_FIELDS = {"quote_id", "registration_number", "policy_number", "document_link", "insurer_code", "code", "provider_ref",
              "previous_policy_number", "current_insurer_code", "key", "addon"}


@dataclass(frozen=True)
class Figure:
    """One figure found in a text.

    ``kind`` is ``amount`` (marked as rupees, written in lakh or crore, or a plain number standing
    where money is meant), ``number``, ``percent``, ``date`` (value ``YYYY-MM-DD``, or ``--MM-DD``
    with no year), ``month`` (``YYYY-MM``), ``time`` (``HH:MM``) or ``words`` (a quantity written
    in words; its ``value`` is the words in lower case). Amounts, numbers and percents have a
    float ``value``.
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
        if value >= MONEY_CONTEXT_FROM and _in_money_context(text, m.start("num"), m.end("num")):
            return "amount", value
        return "number", value

    take(_NUMBER, number_of)
    take(_WORD_FIGURE, lambda m: ("words", " ".join(re.split(r"[\s-]+", m.group().lower()))))
    return sorted(found, key=lambda f: f.start)


def _in_money_context(text: str, start: int, end: int) -> bool:
    """Is the plain number at ``text[start:end]`` money by the words around it ("costs 4,000 more")?"""
    return bool(_MONEY_BEFORE.search(text[max(0, start - 40):start]) or _MONEY_AFTER.match(text[end:end + 24]))


def _is_iso_date(text: str) -> bool:
    return bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", text))


@dataclass(frozen=True)
class Source:
    """Where one number of the ledger came from, and what kind of figure it is.

    ``kind`` is ``amount`` (a money field), ``percent`` or ``count`` (anything else: days, garages,
    insurers, a year). ``premium_set`` is set for a premium total and names its quote set;
    ``breakdown`` is set for a line of a premium breakdown and names that breakdown, with ``line``
    the name of the line (``addon`` for any one add-on). Only these two groups take part in sums
    and differences.
    """

    tool: str
    path: str
    kind: str
    premium_set: str = ""
    breakdown: str = ""
    line: str = ""
    insurer: str = ""


_ADDED_LINES = {"own_damage", "addons", "third_party", "gst"}
"""Lines of a breakdown that add up towards the total. The bonus is a discount and is never added."""
_PARTS_OF = {
    "total": {"net", "gst"},
    "net": {"own_damage", "addons", "third_party"},
    "addons": {"addon"},
    "own_damage": {"ncb_discount"},
}
"""What may be taken away from what: a part from its whole, and the bonus from the own-damage premium."""


def _lines_go_together(first: Source, second: Source, how: str) -> bool:
    """Is ``first + second`` or ``first - second`` real arithmetic on two lines of one breakdown?

    Adding is for parts of one whole: two add-ons, two of the lines that make up the total, or
    net and GST. Taking away is for a part from its whole. Adding a whole to one of its own parts
    counts the part twice and is refused. The line items of a price change (which have no line
    name) may be added or subtracted freely among themselves: they are few.
    """
    a, b = first.line, second.line
    if not a or not b:
        return a == b
    if how == "+":
        return (a == b == "addon") or (a != b and {a, b} <= _ADDED_LINES) or {a, b} == {"net", "gst"}
    return b in _PARTS_OF.get(a, ())


def _belong_together(first: Source, second: Source, how: str) -> bool:
    """May ``first + second`` (``how`` is "+") or ``first - second`` ("-") be worked out?

    Only for two premium totals of one quote set or of one insurer, or for two lines of one
    breakdown that go together (see the module notes).
    """
    if first.breakdown and first.breakdown == second.breakdown and first.path != second.path:
        if _lines_go_together(first, second, how):
            return True
    if first.premium_set and second.premium_set:
        return first.premium_set == second.premium_set or bool(first.insurer) and first.insurer == second.insurer
    return False


class Ledger:
    """Every figure in a conversation's tool results, with the tool and field it came from.

    Build it from a list of tool calls (``{name, input, result}``), of ``(name, result)`` pairs,
    or of bare result dicts; add more with ``add(tool, result)``. Numbers are kept without sign:
    a difference of -560 supports "560 less". Each number remembers the kind of field it came
    from (``Source.kind``), and a figure in a reply is matched only to a field of its own kind.
    """

    def __init__(self, results: Iterable[Any] | None = None) -> None:
        self.entries: dict[float, list[Source]] = {}
        self.dates: dict[str, list[tuple[str, str]]] = {}
        self.months: dict[str, list[tuple[str, str]]] = {}
        self.times: dict[str, list[tuple[str, str]]] = {}
        self.words: dict[str, list[tuple[str, str]]] = {}
        self._results = 0
        self._quote_set = ""
        for item in results or []:
            if isinstance(item, dict) and "result" in item:
                self.add(str(item.get("name", "tool")), item["result"])
            elif isinstance(item, (tuple, list)) and len(item) == 2:
                self.add(str(item[0]), item[1])
            else:
                self.add("tool", item)

    def __len__(self) -> int:
        return sum(len(table) for table in (self.entries, self.dates, self.months, self.times))

    # ------------------------------------------------------------------ views

    def _of_kind(self, kind: str) -> dict[float, list[tuple[str, str]]]:
        table: dict[float, list[tuple[str, str]]] = {}
        for value, sources in self.entries.items():
            hits = [(source.tool, source.path) for source in sources if source.kind == kind]
            if hits:
                table[value] = hits
        return table

    @property
    def numbers(self) -> dict[float, list[tuple[str, str]]]:
        """Every number, whatever its kind, as ``value -> [(tool, field)]``."""
        return {value: [(s.tool, s.path) for s in sources] for value, sources in self.entries.items()}

    @property
    def amounts(self) -> dict[float, list[tuple[str, str]]]:
        """The numbers that came from money fields."""
        return self._of_kind("amount")

    @property
    def percents(self) -> dict[float, list[tuple[str, str]]]:
        """The numbers that came from percentage fields."""
        return self._of_kind("percent")

    @property
    def counts(self) -> dict[float, list[tuple[str, str]]]:
        """The numbers that are neither money nor a percentage: days, garages, list lengths, years."""
        return self._of_kind("count")

    # ------------------------------------------------------------------ collecting

    def add(self, tool: str, result: Any) -> None:
        """Collect every figure in one tool result."""
        self._results += 1
        self._quote_set = f"result {self._results}"
        if isinstance(result, dict) and "cover_type" in result and isinstance(result.get("addons"), (list, tuple)):
            # Two results for the same cover and add-ons are views of one quote set.
            self._quote_set = f"{result['cover_type']}|{','.join(sorted(str(item) for item in result['addons']))}"
        self._walk(tool, result, "", "")

    def add_count(self, tool: str, path: str, value: float) -> None:
        """Add a count worked out from a tool result (the length of a list). Never money, never a percentage."""
        self._add_number(tool, path, float(value), kind="count")

    def _walk(self, tool: str, value: Any, path: str, insurer: str) -> None:
        if isinstance(value, dict):
            insurer = str(value.get("insurer_name") or value.get("insurer_code") or insurer)
            for key, item in value.items():
                self._walk(tool, item, f"{path}.{key}" if path else str(key), insurer)
        elif isinstance(value, (list, tuple)):
            for index, item in enumerate(value):
                self._walk(tool, item, f"{path}[{index}]", insurer)
        elif isinstance(value, bool) or value is None:
            return
        elif isinstance(value, (int, float)):
            self._add_number(tool, path, float(value), insurer=insurer)
        elif isinstance(value, str):
            self._add_text(tool, path, value)

    @staticmethod
    def _keys(path: str) -> list[str]:
        """The field names along a path, without list positions: ``quotes[1].garages.value`` -> quotes, garages, value."""
        return [re.sub(r"\[\d+\]", "", part) for part in path.split(".")]

    def _field_kind(self, path: str) -> str:
        """The kind of figure a numeric field holds, read from its name and its parent's name."""
        keys = self._keys(path)
        last, parent = keys[-1], keys[-2] if len(keys) > 1 else ""
        if _PERCENT_FIELD.search(last) or (last == "value" and _PERCENT_FIELD.search(parent)):
            return "percent"
        if _AMOUNT_FIELD.search(last) or parent == "addon_lines":
            return "amount"
        return "count"

    def _add_number(self, tool: str, path: str, value: float, *, kind: str | None = None, insurer: str = "") -> None:
        value = round(abs(value), 2)
        kind = kind or self._field_kind(path)
        premium_set = breakdown = line = ""
        if kind == "amount":
            keys = self._keys(path)
            last = keys[-1]
            in_breakdown, change_line = _BREAKDOWN.match(path), _CHANGE_LINE.match(path)
            if in_breakdown:
                breakdown = f"result {self._results}: {in_breakdown.group(1)}"
                line = "addon" if len(keys) > 1 and keys[-2] == "addon_lines" else last
            elif change_line:
                breakdown = f"result {self._results}: {change_line.group(1)} {change_line.group(2)}"
            if _PREMIUM_TOTAL.search(last) and (not in_breakdown or last == "total"):
                premium_set = self._quote_set
        self.entries.setdefault(value, []).append(Source(tool, path, kind, premium_set, breakdown, line, insurer))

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
        if self._keys(path)[-1] in _ID_FIELDS:
            return
        for figure in extract_figures(text):
            if figure.kind == "date" and not str(figure.value).startswith("--"):
                self._add_date(tool, path, figure.value)
            elif figure.kind == "month":
                self.months.setdefault(figure.value, []).append((tool, path))
            elif figure.kind == "time":
                self.times.setdefault(figure.value, []).append((tool, path))
            elif figure.kind == "words":
                self.words.setdefault(str(figure.value), []).append((tool, path))
            elif figure.kind in ("amount", "number", "percent"):
                # A number inside a sentence a tool returned keeps the kind it was written with.
                kind = "count" if figure.kind == "number" else figure.kind
                self._add_number(tool, path, float(figure.value), kind=kind)

    # ------------------------------------------------------------------ lookups

    def source_of(self, figure: Figure) -> dict[str, Any] | None:
        """The first ``{figure, tool, field}`` that supports this figure, or None.

        A rupee amount needs a money field, a percentage needs a percentage field, and a plain
        number may stand on any field. An amount (or a plain number from 100 up) may also be the
        sum or difference of two amounts that belong together.
        """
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
        elif figure.kind == "words":
            hit = (self.words.get(str(figure.value)) or [None])[0]
        else:
            value = round(float(figure.value), 2)
            hit = self._pick(value, figure.kind)
            if hit is None and (figure.kind == "amount" or (figure.kind == "number" and value >= 100)):
                pair = self._sum_or_difference(value)
                if pair is not None:
                    return {"figure": figure.text, "tool": pair[0], "field": pair[1]}
        if hit is None:
            return None
        return {"figure": figure.text, "tool": hit[0], "field": hit[1]}

    def _pick(self, value: float, kind: str) -> tuple[str, str] | None:
        """The field that supports a figure of this kind and value, or None.

        A rupee amount is supported only by a money field: an add-on of 3,000 rupees and a network
        of 3,000 garages are the same number, but only the first is an amount. A percentage is
        supported only by a percentage field. A plain number may stand on any field, and is shown
        against a count before a percentage or an amount.
        """
        sources = self.entries.get(value) or []
        if kind in ("amount", "percent"):
            sources = [source for source in sources if source.kind == kind]
        else:
            order = {"count": 0, "percent": 1, "amount": 2}
            sources = sorted(sources, key=lambda source: order[source.kind])
        return (sources[0].tool, sources[0].path) if sources else None

    def _sum_or_difference(self, value: float) -> tuple[str, str] | None:
        """(tools, fields) when ``value`` is a + b or a - b for two ledger amounts that belong together."""
        grouped = [
            (amount, source) for amount, sources in self.entries.items() if amount >= 1
            for source in sources if source.kind == "amount" and (source.premium_set or source.breakdown)
        ]
        for a, first in grouped:
            for b, how in ((round(value - a, 2), "+"), (round(a - value, 2), "-")):
                if b < 1:
                    continue
                for second in self.entries.get(b) or []:
                    if second.kind != "amount" or second is first or not _belong_together(first, second, how):
                        continue
                    if a == b and first.premium_set and second.premium_set:
                        continue  # the same price twice is not a sum anyone asked for
                    tools = first.tool if first.tool == second.tool else f"{first.tool}+{second.tool}"
                    return tools, f"{first.path} {how} {second.path}"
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
