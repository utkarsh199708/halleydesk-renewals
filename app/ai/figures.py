"""Figures in a reply and where they came from (PRD 4.1 rule 1, 11.6, FR-18, rule R-5).

* ``extract_figures(text)`` finds every rupee amount, plain number, percentage, date, month and
  clock time in a text. Indian forms are read: ``Rs 21,137``, ``₹7,50,000``, ``21137``,
  ``9.75 lakh``, ``1.2 crore``, ``35%``, ``25 Dec 2026``, ``2026-12-25``, ``26-12-2026``,
  ``31-Dec-2026``, ``March 2026``. A figure glued to letters is still a figure (``14948INR``,
  ``15000rs``, ``12pc``, ``5Dec``, ``2weeks``), and a range gives both ends (``14-16k``). An
  identifier is a token that starts with a letter and mixes letters and digits (``DL3CAB1234``,
  ``DEMO-PAY-7F3A21``): it is not a figure, and neither is a list marker at the start of a line
  (``1.``) or a web address. A figure written in words ("fifteen thousand rupees", "do hazaar",
  "ten percent", "half the premium"), read out digit by digit ("twenty two fifty") or written as
  a multiple ("2x cheaper") is found too, as kind ``words``.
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

The insured value today against the insured value at renewal is a difference of the same kind.
Two more are real arithmetic but come in great numbers, so this module only lists them
(``Ledger.line_differences``, ``Ledger.count_differences``) and ``app.ai.binding`` accepts one
when the reply itself shows what it is: the same line of two breakdowns (one insurer's
own-damage price against another's), and two counts of one kind in one result (two garage
networks).

A figure that sits in a phrase on the short allow-list (``24 hours``) is supported. A figure
written as an approximation ("about Rs 1,000", "₹2,000-ish") never is, and neither is a figure
written in words, unless a tool result holds the same words: figures are stated exactly as the
tools returned them.

A web address is supported only when a tool returned exactly that address (the policy document
link of ``get_status``); its digits are never read as figures. A token of letters and digits
that a tool result holds as it is (a model name such as ``XUV700``) is an identifier.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable, Iterator, NamedTuple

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
_MONTH_WORD = _MONTH[:-3]  # the month names without the optional full stop
_UNITS = {"lakh": 100_000, "lakhs": 100_000, "lac": 100_000, "lacs": 100_000, "l": 100_000,
          "crore": 10_000_000, "crores": 10_000_000, "cr": 10_000_000, "k": 1_000,
          "thousand": 1_000, "hazaar": 1_000, "hazar": 1_000, "hajaar": 1_000, "hajar": 1_000}
_UNIT = r"(?:lakhs|lakh|lacs|lac|crores|crore|cr|k|l|thousand|hazaar|hazar|hajaar|hajar)"
_RANGE_UNIT = r"(?:lakhs|lakh|lacs|lac|crores|crore|cr|k|thousand|hazaar|hazar|hajaar|hajar)"
_PLAIN = r"(?:\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?)"

_DATE_ISO = re.compile(r"(?<!\d)(\d{4})([-/])(\d{2})\2(\d{2})(?:T[\d:.]+(?:[+-]\d{2}:\d{2}|Z)?)?(?!\d)")
_DATE_NUMERIC = re.compile(r"(?<![\w./-])(\d{1,2})([/.-])(\d{1,2})\2(\d{4})(?![\d/-])")
_DATE_DMY = re.compile(
    rf"(?<![\w])(\d{{1,2}}){_ORD}(?:\s+of\s+|\s*[-/]?\s*){_MONTH}(?:,?\s*[-/]?\s*(\d{{4}}))?(?![\w])", re.I
)
_DATE_MDY = re.compile(rf"(?<![\w]){_MONTH}\s*-?\s*(\d{{1,2}}){_ORD}(?:,?\s*[-/]?\s*(\d{{4}}))?(?![\w])", re.I)
_MONTH_YEAR = re.compile(rf"(?<![\w]){_MONTH},?\s*[-/]?\s*(\d{{4}})(?![\w])", re.I)
_TIME = re.compile(r"(?<![\w:])(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)(?![\w])|(?<![\w:])(\d{1,2}):(\d{2})(?![\w:])", re.I)
# "14-16k", "2 to 3 lakh", "between 14 and 17 thousand": both ends carry the unit.
_RANGE = re.compile(
    rf"(?<![\w.,])(?P<low>{_PLAIN})\s*(?:-|–|—|to|se)\s*(?P<high>{_PLAIN})\s*(?P<unit>{_RANGE_UNIT})(?![A-Za-z])"
    rf"|\bbetween\s+(?P<low2>{_PLAIN})\s+and\s+(?P<high2>{_PLAIN})\s*(?P<unit2>{_RANGE_UNIT})(?![A-Za-z])",
    re.I,
)
# "2x cheaper", "1.5x more", "3 times cheaper": a multiple is worked out, never returned by a tool.
_MULTIPLE = re.compile(
    r"(?<![\w.,])\d+(?:\.\d+)?\s?[x×](?![\w])"
    r"|(?<![\w.,])\d+(?:\.\d+)?\s*(?:times|guna|guni)\s+(?:cheaper|costlier|more|less|higher|lower|as|the|sasta|sasti|"
    r"mehenga|mehnga|zyada|jyada|kam)(?![\w])",
    re.I,
)
_NUMBER = re.compile(
    r"(?P<cur>₹|\brs\.?|\binr)?\s*"
    rf"(?:(?<=₹)|(?<=rs)|(?<=rs\.)|(?<=inr)|(?<![\w.,]))(?P<num>{_PLAIN})"
    rf"(?:\s*(?P<unit>{_UNIT})(?![A-Za-z]))?"
    r"(?P<pct>\s*%|\s*(?:per\s?cent|pratishat|pc|pct)(?![A-Za-z]))?"
    r"(?P<rupees>\s*(?:rupees|rupaye|rupay|rs|inr)(?![A-Za-z]))?",
    re.I,
)
_LIST_MARKER = re.compile(r"(?m)^[ \t]*(?:[-*•][ \t]*)?\d{1,2}[.)](?=[ \t])")
_URL = re.compile(r"(?:https?://|www\.)[^\s<>\"']+", re.I)
_URL_TAIL = ".,;:!?)]}'\""
_TOKEN = re.compile(r"[A-Za-z0-9_]+(?:-[A-Za-z0-9_]+)*")
# A token that starts with a letter and is still a figure: "Rs2000", "INR2000", "Dec5", "Dec-2026".
_LETTER_FIGURE = re.compile(rf"(?:rs|inr)\.?\d[\w,.-]*|{_MONTH_WORD}-?\d[\d-]*(?:st|nd|rd|th)?", re.I)
_HEDGE = re.compile(
    r"(?:\babout|\baround|\bapprox\.?|\bapproximately|\bnearly|\broughly|\balmost|\bclose to|\bcirca|~|\blagbhag|\btakriban|"
    r"\bkareeb|\bkarib|\bqareeb)\s*(?:of\s+)?(?:₹|rs\.?|inr)?\s*$",
    re.I,
)
# The same after the figure: "₹2,000-ish", "2000 or so", "2,000 ke aas paas".
_HEDGE_AFTER = re.compile(r"\s*-?\s*(?:ish|odd|or so|or thereabouts|ke aas ?paas|ke kareeb|ke karib|ke lagbhag)(?![A-Za-z])", re.I)
# A figure written in words. Small counts ("the three lowest premiums", "one claim") are not
# figures here; a quantity is: a magnitude word, a number word before "percent" or "rupees",
# a number of weeks or months ("two weeks", "ek hafta"), or a fraction or multiple of a price.
_COUNT_WORD = (
    r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|"
    r"eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|ek|do|teen|chaa?r|paa?nch|chhe|chhah|"
    r"saat|aath|nau|das|gyarah|baa?rah|pandrah|bees|pachees|tees|chalis|pachaa?s|saath|sattar|assi|nabbe)"
)
_LOOSE_WORD = r"(?:an?|few|several|couple of|many|half|kuch|kai|kayi|dedh|dhai|adhai|aadha|aadhe|sava|saade)"
_MAGNITUDE = r"(?:hundreds?|thousands?|lakhs?|lacs?|crores?|millions?|hazaa?r|hajaa?r|sau|grand)"
_MONEY_WORD = r"(?:rupees|rupaye|rupay|rs)"
_PRICE_WORD = r"(?:price|premium|cost|amount|rate|keemat|daam)"
_PERCENT_WORD = r"(?:per\s?cent|pratishat|taka|feesadi?|fisadi?)"
# English number words read out one after another, the way a price is said aloud with no "thousand" in it:
# "twenty two fifty", "fourteen nine forty eight". At least one of them is ten or more, so "one or two" and
# "the two three options" are not figures. (Hindi number words are left out: "do" and "saath" are everyday words.)
_TENS_WORD = (
    r"(?:ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|"
    r"sixty|seventy|eighty|ninety)"
)
_SPOKEN_WORD = rf"(?:{_TENS_WORD}|one|two|three|four|five|six|seven|eight|nine|oh|zero|nought)"
_WORD_FIGURE = re.compile(
    rf"(?<![\w])(?:(?:{_COUNT_WORD}|{_LOOSE_WORD})[\s-]+(?:and[\s-]+)?(?:a[\s-]+)?)*{_MAGNITUDE}"
    rf"(?:\s+(?:{_MONEY_WORD}|{_PERCENT_WORD}))?(?![\w])"
    rf"|(?<![\w]){_COUNT_WORD}(?:[\s-]+{_COUNT_WORD})*\s+(?:{_PERCENT_WORD}|{_MONEY_WORD})(?![\w])"
    rf"|(?<![\w])(?:{_COUNT_WORD}|few|several|couple\s+of|kuch|kai|kayi)\s+(?:weeks?|haft[ae]|months?|mahin[ae])(?![\w])"
    rf"|(?<![\w])(?:half|double|twice|triple|aadha|aadhe|aadhi|dugna|dugni|dedh|dhai)\s+(?:of\s+)?"
    rf"(?:the\s+|your\s+|that\s+|this\s+|a\s+)?{_PRICE_WORD}(?![\w])"
    rf"|(?<![\w])(?=(?:{_SPOKEN_WORD}[\s-]+)*{_TENS_WORD}(?![\w]))(?:{_SPOKEN_WORD})(?:[\s-]+{_SPOKEN_WORD})+(?![\w])"
    # a number word with a hedge before it is a quantity too: "roughly fifteen", "about twenty"
    rf"|(?<![\w])(?:about|around|roughly|nearly|almost|approximately|close\s+to|lagbhag|kareeb|karib)\s+{_TENS_WORD}(?![\w])"
    # a share or a multiple the model worked out: "doubles", "has halved", "a third", "a quarter"
    r"|(?<![\w])(?:doubles?|doubled|doubling|halves|halved|halving|triples?|tripled|quadruples?|quadrupled)(?![\w])"
    r"|(?<![\w])(?:a|one|two|three)[\s-]+(?:thirds?|quarters?|fifths?|tenths?)(?![\w])"
    r"(?!\s+(?:party|option|insurer|one|time|reason|way|person|quote|choice|thing|point|of\s+the\s+(?:year|way)))",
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
    in words or as a multiple; its ``value`` is the words in lower case). Amounts, numbers and
    percents have a float ``value``. ``plain`` is true for an amount that carries no rupee mark
    and no unit: a plain number read as money from the words around it.
    """

    text: str
    kind: str
    value: Any
    start: int
    end: int
    approximate: bool = False
    plain: bool = False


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


def _is_mixed(word: str) -> bool:
    return any(c.isdigit() for c in word) and any(c.isalpha() for c in word)


def is_identifier(word: str) -> bool:
    """Is this token an identifier (a registration or policy number), not a figure?

    An identifier mixes letters and digits and starts with a letter: ``DL3CAB1234``,
    ``DEMO-PAY-7F3A21``. A token that starts with a digit is a figure with something glued to it
    (``15000rs``, ``14-16k``, ``5Dec``), and so is a currency or month word glued to a number
    (``INR2000``, ``Dec5``).
    """
    return _is_mixed(word) and word[0].isalpha() and not _LETTER_FIGURE.fullmatch(word)


def find_links(text: str | None) -> list[tuple[str, int, int]]:
    """Every web address in the text as ``(address, start, end)``, without the punctuation that ends a sentence."""
    found = []
    for m in _URL.finditer(text or ""):
        address = m.group().rstrip(_URL_TAIL)
        if address:
            found.append((address, m.start(), m.start() + len(address)))
    return found


def extract_figures(text: str | None, *, identifiers: Iterable[str] = ()) -> list[Figure]:
    """Every figure in the text, in order. See the module notes for the forms read.

    ``identifiers`` are tokens (lower case) that are known to be names, not figures: ``match``
    passes the letter-and-digit tokens the tool results hold as they are.
    """
    text = text or ""
    lowered = text.lower()
    known = set(identifiers)
    skip = [m.span() for m in _LIST_MARKER.finditer(text)]
    skip += [(start, end) for _, start, end in find_links(text)]
    for token in _TOKEN.finditer(text):
        word = token.group()
        if is_identifier(word) or (known and _is_mixed(word) and word.lower() in known):
            skip.append(token.span())
    work = _mask(text, skip)
    found: list[Figure] = []

    def hedged(start: int, end: int) -> bool:
        return bool(_HEDGE.search(lowered[max(0, start - 24):start]) or _HEDGE_AFTER.match(lowered[end:end + 20]))

    def add(kind: str, value: Any, start: int, end: int, *, plain: bool = False) -> None:
        while start < end and work[start].isspace():
            start += 1
        found.append(Figure(text[start:end], kind, value, start, end, hedged(start, end), plain))

    def take(pattern: re.Pattern[str], build) -> None:
        nonlocal work
        spans = []
        for m in pattern.finditer(work):
            made = build(m)
            if made is None:
                continue
            kind, value = made[0], made[1]
            add(kind, value, m.start(), m.end(), plain=len(made) > 2 and bool(made[2]))
            spans.append(m.span())
        work = _mask(work, spans)

    def date_of(year: str | None, month: str | int, day: str) -> tuple[str, str] | None:
        number = month if isinstance(month, int) else (_MONTHS[month.lower().rstrip(".")] if not month.isdigit() else int(month))
        value = _date_value(year, number, int(day))
        return ("date", value) if value else None

    take(_DATE_ISO, lambda m: date_of(m.group(1), m.group(3), m.group(4)))
    take(_DATE_NUMERIC, lambda m: date_of(m.group(4), m.group(3), m.group(1)))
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

    # A range with one unit ("14-16k"): both ends are amounts in that unit.
    spans = []
    for m in _RANGE.finditer(work):
        low, high, unit = (("low", "high", "unit") if m.group("low") is not None else ("low2", "high2", "unit2"))
        factor = _UNITS[m.group(unit).lower()]
        add("amount", round(_number(m.group(low)) * factor, 2), m.start(), m.end())
        add("amount", round(_number(m.group(high)) * factor, 2), m.start(high), m.end())
        spans.append(m.span())
    work = _mask(work, spans)

    take(_MULTIPLE, lambda m: ("words", " ".join(m.group().lower().split())))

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
            return "amount", value, True
        return "number", value

    take(_NUMBER, number_of)
    take(_WORD_FIGURE, lambda m: ("words", " ".join(re.split(r"[\s-]+", m.group().lower()))))
    return sorted(found, key=lambda f: (f.start, f.end))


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
    the name of the line (``addon`` for any one add-on). ``quote_set`` names the quote set of the
    result the number came from, ``result`` is the position of that result in the conversation,
    ``sign`` is the sign the tool gave the number (the ledger keeps numbers without it) and
    ``from_text`` is true for a number read out of a sentence a tool returned.
    """

    tool: str
    path: str
    kind: str
    premium_set: str = ""
    breakdown: str = ""
    line: str = ""
    insurer: str = ""
    quote_set: str = ""
    result: int = 0
    sign: int = 0
    from_text: bool = False

    @property
    def keys(self) -> list[str]:
        """The field names along the path, without list positions."""
        return [re.sub(r"\[\d+\]", "", part) for part in self.path.split(".")]

    @property
    def field(self) -> str:
        """The name of the field: ``garages`` for ``quotes[1].garages.value``."""
        keys = self.keys
        return keys[-2] if keys[-1] == "value" and len(keys) > 1 else keys[-1]

    @property
    def topic(self) -> str:
        """What the number is about, where the field name says so: ``ncb``, ``idv``, ``claims_paid``,
        ``addon_price`` (an add-on before GST), ``difference`` (a gap between two premiums) or
        ``change`` (this year against last year). Empty for anything else."""
        if self.from_text:
            return ""
        field, keys = self.field, self.keys
        if "ncb_percent" in field:
            return "ncb"
        if field in _IDV_FIELDS:
            return "idv"
        if field == "claims_paid":
            return "claims_paid"
        if field == "price_before_gst" or (len(keys) > 1 and keys[-2] == "addon_lines"):
            return "addon_price"
        if field.startswith("difference_") or (len(keys) > 1 and keys[-2] == "difference_between_the_two"):
            return "difference"
        if self.tool == "explain_price_change" and field in ("difference", "change"):
            return "change"
        return ""

    @property
    def when(self) -> str:
        """``now`` for a field of the expiring policy, ``renewal`` for one of the renewal, else empty."""
        field = self.field
        if self.topic not in ("ncb", "idv"):
            return ""
        if field.endswith("_now") or field.startswith("previous_"):
            return "now"
        return "renewal"


_IDV_FIELDS = {"idv", "insured_value_now", "insured_value_at_renewal", "previous_idv", "new_idv"}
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


def _same_line_elsewhere(first: Source, second: Source) -> bool:
    """The same line of two breakdowns: two insurers in one quote set, or one insurer for two covers."""
    if not first.line or first.line != second.line or first.line == "addon" or first.breakdown == second.breakdown:
        return False
    same_set = bool(first.quote_set) and first.quote_set == second.quote_set
    same_insurer = bool(first.insurer) and first.insurer == second.insurer
    return same_set or same_insurer


def _belong_together(first: Source, second: Source, how: str) -> bool:
    """May ``first + second`` (``how`` is "+") or ``first - second`` ("-") be worked out?

    Only for two premium totals of one quote set or of one insurer, for two lines of one
    breakdown that go together, and, as a difference only, for the insured value today against
    the one at renewal (see the module notes).
    """
    if first.breakdown and first.breakdown == second.breakdown and first.path != second.path:
        if _lines_go_together(first, second, how):
            return True
    if how == "-" and first.topic == "idv" and second.topic == "idv" and first.when != second.when:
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
    ``results`` keeps the tool results themselves, in order, as ``(tool, result)``, and ``inputs`` the
    input of each call. ``source_at(position, path)`` gives the one source a reference names.
    """

    def __init__(self, results: Iterable[Any] | None = None) -> None:
        self.entries: dict[float, list[Source]] = {}
        self.dates: dict[str, list[tuple[str, str]]] = {}
        self.months: dict[str, list[tuple[str, str]]] = {}
        self.times: dict[str, list[tuple[str, str]]] = {}
        self.words: dict[str, list[tuple[str, str]]] = {}
        self.links: dict[str, list[tuple[str, str]]] = {}
        self.identifiers: set[str] = set()
        self.results: list[tuple[str, Any]] = []
        self.inputs: list[Any] = []  # the input of each call, in step with ``results`` (None when not known)
        self._results = 0
        self._quote_set = ""
        for item in results or []:
            if isinstance(item, dict) and "result" in item:
                self.add(str(item.get("name", "tool")), item["result"], item.get("input"))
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

    def source_at(self, result: int, path: str) -> Source | None:
        """The source of the number at ``path`` in the tool result at position ``result`` (counted from 1)."""
        for sources in self.entries.values():
            for source in sources:
                if source.result == result and source.path == path and not source.from_text:
                    return source
        return None

    def sources_for(self, value: float, kind: str | None = None) -> list[Source]:
        """The ledger's sources for a number (of one kind, when a kind is given)."""
        sources = self.entries.get(round(abs(float(value)), 2)) or []
        return [source for source in sources if kind is None or source.kind == kind]

    # ------------------------------------------------------------------ collecting

    def add(self, tool: str, result: Any, given: Any = None) -> None:
        """Collect every figure in one tool result. ``given`` is the input the tool was called with."""
        self._results += 1
        self.inputs.append(given)
        self._quote_set = f"result {self._results}"
        if isinstance(result, dict) and "cover_type" in result and isinstance(result.get("addons"), (list, tuple)):
            # Two results for the same cover and add-ons are views of one quote set.
            self._quote_set = f"{result['cover_type']}|{','.join(sorted(str(item) for item in result['addons']))}"
        self.results.append((tool, result))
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

    def _add_number(self, tool: str, path: str, value: float, *, kind: str | None = None, insurer: str = "",
                    from_text: bool = False) -> None:
        sign = (value > 0) - (value < 0)
        value = round(abs(value), 2)
        kind = kind or self._field_kind(path)
        premium_set = breakdown = line = ""
        if kind == "amount" and not from_text:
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
        self.entries.setdefault(value, []).append(Source(
            tool, path, kind, premium_set, breakdown, line, insurer, self._quote_set, self._results, sign, from_text,
        ))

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
        if _URL.fullmatch(stripped):
            # A link a tool returned (the policy document). It may be repeated exactly; its digits are not figures.
            self.links.setdefault(stripped, []).append((tool, path))
            return
        for token in _TOKEN.finditer(text):
            if _is_mixed(token.group()):
                self.identifiers.add(token.group().lower())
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
                self._add_number(tool, path, float(figure.value), kind=kind, from_text=True)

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

    def derivations(self, value: float) -> Iterator[tuple[Source, Source, str]]:
        """Every ``(first, second, how)`` with ``first + second`` or ``first - second`` equal to ``value``,
        for two ledger amounts that belong together."""
        value = round(abs(float(value)), 2)
        grouped = [
            (amount, source) for amount, sources in self.entries.items() if amount >= 1
            for source in sources
            if source.kind == "amount" and (source.premium_set or source.breakdown or source.topic == "idv")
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
                    yield first, second, how

    def _sum_or_difference(self, value: float) -> tuple[str, str] | None:
        """(tools, fields) when ``value`` is a + b or a - b for two ledger amounts that belong together."""
        for first, second, how in self.derivations(value):
            tools = first.tool if first.tool == second.tool else f"{first.tool}+{second.tool}"
            return tools, f"{first.path} {how} {second.path}"
        return None

    def line_differences(self, value: float) -> Iterator[tuple[float, Source, float, Source]]:
        """Every ``(a, first, b, second)`` with ``a - b`` equal to ``value`` for the same line of two
        breakdowns: two insurers in one quote set (own damage against own damage), or one insurer for two covers.

        There are many such pairs, so ``source_of`` does not accept them on the number alone: the
        check on what a figure is said to be (``app.ai.binding``) accepts one only when the reply
        names the insurers or states both lines.
        """
        value = round(abs(float(value)), 2)
        if value < 1:
            return
        for a, sources in self.entries.items():
            for first in sources:
                if first.kind != "amount" or not first.breakdown:
                    continue
                b = round(a - value, 2)
                for second in self.entries.get(b) or []:
                    if second.kind == "amount" and second.breakdown and _same_line_elsewhere(first, second):
                        yield a, first, b, second

    def count_differences(self, value: float) -> Iterator[tuple[float, Source, float, Source]]:
        """Every ``(a, first, b, second)`` with ``a - b`` equal to ``value`` for two counts of one kind
        in one result (two garage networks). Accepted like ``line_differences``, never on the number alone."""
        value = round(abs(float(value)), 2)
        if value < 1:
            return
        for a, sources in self.entries.items():
            for first in sources:
                if first.kind != "count" or first.from_text or first.keys[-1] != "value":
                    continue
                b = round(a - value, 2)
                for second in self.entries.get(b) or []:
                    same_kind = second.kind == "count" and not second.from_text and second.keys == first.keys
                    if same_kind and second.result == first.result and second.path != first.path:
                        yield a, first, b, second


def _allowed_spans(text: str) -> list[tuple[int, int]]:
    lowered = text.lower()
    spans = []
    for phrase in ALLOWED_PHRASES:
        start = lowered.find(phrase)
        while start >= 0:
            spans.append((start, start + len(phrase)))
            start = lowered.find(phrase, start + 1)
    return spans


def figures_in(text: str | None, ledger: Ledger) -> list[Figure]:
    """The figures of a reply as ``match`` reads them: the tool results' own names are not figures."""
    return extract_figures(text, identifiers=ledger.identifiers)


def match_figures(text: str | None, ledger: Ledger) -> list[tuple[Figure, dict[str, Any] | None]]:
    """Every figure of ``text`` with the ``{figure, tool, field}`` that supports it, or None.

    A web address comes back as a figure of kind ``link``: it is supported only when a tool
    returned exactly that address.
    """
    text = text or ""
    allowed = _allowed_spans(text)
    found: list[tuple[Figure, dict[str, Any] | None]] = []
    for address, start, end in find_links(text):
        known = ledger.links.get(address)
        source = {"figure": address, "tool": known[0][0], "field": known[0][1]} if known else None
        found.append((Figure(address, "link", address, start, end), source))
    for figure in figures_in(text, ledger):
        if any(start <= figure.start and figure.end <= end for start, end in allowed):
            found.append((figure, {"figure": figure.text, "tool": "allow-list", "field": "allowed phrase"}))
        else:
            found.append((figure, ledger.source_of(figure)))
    return found


def match(text: str | None, ledger: Ledger) -> Match:
    """Sources of the supported figures in ``text`` and the list of unsupported figure texts."""
    sources: list[dict[str, Any]] = []
    unsupported: list[str] = []
    for figure, source in match_figures(text, ledger):
        if source is None:
            unsupported.append(figure.text)
        elif source["tool"] == "allow-list" or source not in sources:
            sources.append(source)
    return Match(sources, unsupported)
