"""What a figure or a claim in a draft is said to be (PRD 4.1 rules 1 and 3, 11.6, FR-18, rule R-5).

``app.ai.figures`` answers "did a tool return this number?". This module answers the next
question, sentence by sentence: "is the number used for the thing the tool returned it for?",
and it checks a few claims that carry no number at all. Everything is read from the tool
results of the conversation (``Ledger.results``); nothing here knows a price of its own.

A sentence is checked only where its wording ties the figure or the claim to an insurer or a
time without guessing: "HDFC ERGO's premium is ₹14,948", "₹9,849 with SBI General", "Bajaj
Allianz is ₹154 cheaper than HDFC ERGO", "SBI General is cashless at your dealer's workshop".
A sentence in another shape passes, so a true reply is not sent back because of how it was
worded. What this leaves unchecked is listed in docs/KNOWN_ISSUES.md.

Figures:

* **Whose figure.** A rupee amount that stands right beside an insurer's name, and that the
  tools returned for insurers, must be that insurer's ("HDFC ERGO's premium is ₹14,948" fails
  when ₹14,948 is SBI General's). An amount called an insurer's premium must be one of the
  premiums the tools returned for it, not one of its lines and not a number worked out.
* **A gap between two insurers.** "A is ₹x cheaper than B", "A B se ₹x sasta hai", "the gap
  between A and B is ₹x": x must be the difference between premiums of A and B in one quote
  set (or between the same line of their two breakdowns, when the sentence names the line).
* **The same line of two breakdowns, and two garage networks.** ``figures`` does not accept
  these differences on the number alone. They are accepted here when the sentence names the
  insurers or states both numbers.
* **No Claim Bonus and insured value.** A percentage called a No Claim Bonus must come from a
  bonus field, not from a share of claims paid. A bonus or an insured value said to be the one
  "at renewal" must not be the one on the expiring policy. (The reverse is not checked: "your
  bonus is now 35%" is how people say what it has become.)
* **An add-on as a saving.** The price of an add-on before GST is not what the premium falls by.
* **Up or down.** A change against last year is stated in the direction the tool gave it.
* **Start and end.** A date said to be when the policy ends must not be a start date only.
* **A length of time.** "2 weeks", "10 days": the number must come from a field that holds
  that unit (or from a sentence a tool returned), not from a count of something else.

Claims without a figure:

* **Rankings.** "A is the cheapest", "A has the highest share of claims paid", "the largest
  garage network: A", "A sabse sasta hai": A must hold that place in the tool results for
  today's cover. "Second highest" and the like are never accepted: the tools rank nothing
  below the first place.
* **Cashless at the dealer's workshop**, said of a named insurer ("A is cashless...", "A is
  not cashless...", "Cashless at your dealer's workshop: A and B"), must match the dealer
  record the tools returned. A sentence that says it in a roundabout way ("with A you lose
  cashless", "neither A nor B") is not read.
* **The current insurer**, when named, must be the one on the record.
* **An insurer that is not on the panel** ("Reliance General") is not named at all. A name is read
  as an insurer when it ends like one ("... General", "... Assurance") or stands in the insurer's
  place of a comparison in English ("Northstar has the lowest premium", "Kite is cheaper than
  SBI General", "cheaper than Kite").
* **Advice in three plain shapes** (PRD 4.1 rule 3): an instruction that opens the sentence ("Go
  with SBI General."), a verdict ("SBI General is the better choice.") and the Hinglish
  instruction ("SBI General hi lijiye."). A condition keeps a sentence information ("if you go
  with SBI General", "Go with SBI General if you want the lowest premium"). So does a sentence
  that says HOW to do it: it names a tap, a button or the price card ("Switch to SBI General by
  tapping Choose SBI General"), or it is a step of arithmetic ("Take HDFC ERGO's ₹15,508 and
  subtract SBI General's ₹14,948"). A comparison tied to one stated thing ("the better one on
  price", "the better one for cashless at your dealer's workshop") passes only when the tool
  results back it; tied to anything else, it is sent back. The wider list of banned wording is
  in ``app.ai.grounding``.

Shapes added after the re-check of 26 Nov 2026: the insurer's own figure after "you pay", "would
cost you", "comes in at", "charges" and "is priced at"; "A saves you ₹x compared with (over,
against) B" in both orders; "your renewal insured value"; and the bonus "at renewal" on a long
conversation, which must be the bonus the tools state for the renewal and not the nil bonus of a
third-party quote.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable

from app.ai import figures
from app.ai.figures import Figure, Ledger, Source
from app.quotes import catalog


@dataclass(frozen=True)
class Problem:
    """One statement that does not match the tool results: the words as written, and what is wrong."""

    text: str
    note: str


@dataclass
class Outcome:
    """What ``check`` found: ``problems``, and ``rescued`` sources for figures only this module can support."""

    problems: list[Problem] = field(default_factory=list)
    rescued: dict[int, dict[str, Any]] = field(default_factory=dict)  # position in the list of figures -> source


# --------------------------------------------------------------------------
# Sentences and insurer names
# --------------------------------------------------------------------------

_BREAK = re.compile(r"[.!?]+(?=\s|$)|\n+|;\s|\s[•·]\s")
_ABBREVIATION = re.compile(r"(?:\b(?:rs|no|approx|vs|e\.g|i\.e|a\.m|p\.m|mr|ms|dr|st)|\b[a-z])$", re.I)


def sentences(text: str) -> list[tuple[int, int]]:
    """The sentences of a reply as ``(start, end)``. A line, a bullet and a clause after ";" each count as one."""
    spans: list[tuple[int, int]] = []
    start = 0
    for m in _BREAK.finditer(text):
        if m.group().startswith(".") and _ABBREVIATION.search(text[start:m.start()]):
            continue
        if text[start:m.end()].strip():
            spans.append((start, m.end()))
        start = m.end()
    if text[start:].strip():
        spans.append((start, len(text)))
    return spans


_ALIASES: tuple[re.Pattern[str], list[str]] | None = None


def _alias_pattern() -> tuple[re.Pattern[str], list[str]]:
    """One pattern for every insurer name and alias (longest first), and the code each group stands for."""
    global _ALIASES
    if _ALIASES is None:
        parts = []
        for row in catalog.insurers():
            for alias in dict.fromkeys([row["name"].lower(), *row["aliases"]]):
                words = r"[\s\-]+".join(re.escape(word) for word in alias.split())
                parts.append((len(alias), row["code"], words))
        parts.sort(key=lambda item: -item[0])
        groups = "|".join(f"(?P<i{index}>{words})" for index, (_, _, words) in enumerate(parts))
        _ALIASES = (re.compile(rf"(?<![A-Za-z0-9])(?:{groups})(?![A-Za-z0-9])", re.I), [code for _, code, _ in parts])
    return _ALIASES


def mentions(text: str) -> list[tuple[str, int, int]]:
    """Every panel insurer named in the text as ``(code, start, end)``, longest name first on overlap."""
    pattern, codes = _alias_pattern()
    return [(codes[int(m.lastgroup[1:])], m.start(), m.end()) for m in pattern.finditer(text)]


def _code(label: str | None) -> str:
    """The panel code for an insurer as a tool wrote it (a name or a code); empty when it is neither."""
    if not label:
        return ""
    if catalog.insurer(label):
        return label
    return catalog.insurer_by_alias(label) or ""


def _names(codes: Iterable[str]) -> str:
    names = [catalog.insurer_name(code) for code in codes]
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


def _rupees(value: float) -> str:
    from app.ai.render import inr

    return inr(value)


# --------------------------------------------------------------------------
# The panel facts of a conversation, read from its tool results
# --------------------------------------------------------------------------


class Panel:
    """What the tool results say about each insurer: premiums by quote set, the dealer-workshop
    flag, the share of claims paid, the garage network, and which insurer is the current one."""

    def __init__(self, ledger: Ledger) -> None:
        self.premiums: dict[str, dict[str, int]] = {}  # quote set -> insurer code -> premium
        self.todays_cover: str = ""                    # the quote set for the same cover as today
        self.cashless: dict[str, bool] = {}
        self.claims_paid: dict[str, float] = {}
        self.garages: dict[str, float] = {}
        self.current: str = ""
        self.lowest: set[str] = set()
        self.highest_claims: set[str] = set()
        self.largest_network: set[str] = set()
        for position, (_, result) in enumerate(ledger.results, start=1):
            if isinstance(result, dict):
                self._read(result, position)
        for prices in self.price_sets():
            low = min(prices.values())
            self.lowest |= {code for code, premium in prices.items() if premium == low}
        if self.claims_paid:
            top = max(self.claims_paid.values())
            self.highest_claims |= {code for code, value in self.claims_paid.items() if value == top}
        if self.garages:
            top = max(self.garages.values())
            self.largest_network |= {code for code, value in self.garages.items() if value == top}

    def _read(self, result: dict[str, Any], position: int) -> None:
        current = result.get("current_insurer")
        if isinstance(current, dict):
            self.current = _code(current.get("code") or current.get("name")) or self.current
        if isinstance(result.get("current_insurer_code"), str):
            self.current = _code(result["current_insurer_code"]) or self.current
        key = f"result {position}"
        if "cover_type" in result and isinstance(result.get("addons"), list):
            key = f"{result['cover_type']}|{','.join(sorted(str(item) for item in result['addons']))}"
            if "end_date" in result or "same_cover" in result:  # get_renewal and compare_quotes speak of today's cover
                self.todays_cover = key
        rows = [row for name in ("quotes", "options") for row in result.get(name) or [] if isinstance(row, dict)]
        for row in rows:
            code = _code(row.get("insurer_code") or row.get("insurer_name"))
            if not code:
                continue
            if isinstance(row.get("premium"), (int, float)):
                self.premiums.setdefault(key, {})[code] = int(row["premium"])
            if isinstance(row.get("cashless_at_dealer_workshop"), bool):
                self.cashless[code] = row["cashless_at_dealer_workshop"]
            for name, table in (("claims_paid", self.claims_paid), ("garages", self.garages)):
                figure = row.get(name)
                if isinstance(figure, dict) and isinstance(figure.get("value"), (int, float)):
                    table[code] = float(figure["value"])
            if row.get("is_current_insurer") is True:
                self.current = code
        overall = result.get("cashless_at_dealer_workshop_overall")
        if isinstance(overall, list):
            listed = {_code(name) for name in overall} - {""}
            for code in catalog.insurer_codes():  # the list is the whole dealer record: the others have no tie-up
                self.cashless.setdefault(code, code in listed)
            for code in listed:
                self.cashless[code] = True
        for name, target in (("lowest_overall", self.lowest), ("highest_claims_paid_overall", self.highest_claims),
                             ("largest_network_overall", self.largest_network)):
            for row in result.get(name) or []:
                if isinstance(row, dict) and _code(row.get("insurer_name")):
                    target.add(_code(row.get("insurer_name")))

    def price_sets(self) -> list[dict[str, int]]:
        """The premiums a ranking is read from: the quote set for today's cover when the tools returned it,
        otherwise every quote set (third-party prices are the same with every insurer, so they rank nothing)."""
        main = self.premiums.get(self.todays_cover)
        return [main] if main else [prices for prices in self.premiums.values() if prices]

    @property
    def most_expensive(self) -> set[str]:
        found: set[str] = set()
        for prices in self.price_sets():
            top = max(prices.values())
            found |= {code for code, premium in prices.items() if premium == top}
        return found

    @property
    def lowest_cashless(self) -> set[str]:
        found: set[str] = set()
        for prices in self.price_sets():
            with_tie_up = {code: premium for code, premium in prices.items() if self.cashless.get(code)}
            if with_tie_up:
                low = min(with_tie_up.values())
                found |= {code for code, premium in with_tie_up.items() if premium == low}
        return found

    def gaps(self, first: str, second: str) -> set[int]:
        """The differences between two insurers' premiums, one per quote set that holds both."""
        return {
            abs(prices[first] - prices[second]) for prices in self.premiums.values() if first in prices and second in prices
        }


# --------------------------------------------------------------------------
# Words the rules look for
# --------------------------------------------------------------------------


def _rx(*patterns: str) -> re.Pattern[str]:
    return re.compile("|".join(f"(?:{p})" for p in patterns), re.I)


_MORE = r"more|higher|costlier|extra|dearer|up|above|zyada|jyada|mehenga|mehnga|mehengi|badh\w*"
_LESS = r"less|lower|cheaper|down|off|below|kam|sasta|sasti|ghat\w*"
_AFTER_UP = re.compile(rf"\s*(?:{_MORE})\b", re.I)
_AFTER_DOWN = re.compile(rf"\s*(?:{_LESS})\b", re.I)
_BEFORE_UP = re.compile(
    r"\b(?:up|increased|rose|risen|higher|more|gone up|went up|badha|badhi|zyada|jyada)\s+(?:by\s+)?(?:₹|rs\.?\s*)?$", re.I
)
_BEFORE_DOWN = re.compile(
    r"\b(?:down|decreased|fell|fallen|lower|less|dropped|reduced|cheaper|gone down|went down|ghata|ghati|kam)\s+(?:by\s+)?"
    r"(?:₹|rs\.?\s*)?$", re.I,
)
_AFTER_GAP = re.compile(rf"\s*(?:\([^)]*\)\s*)?(?:{_MORE}|{_LESS}|ka\s+(?:farak|fark|antar|difference)|ki\s+bachat)\b", re.I)
_BEFORE_GAP = re.compile(
    r"\b(?:gap|difference|farak|fark|antar)\s+(?:of|is|was|hai)?\s*(?:₹|rs\.?\s*)?$"
    r"|\b(?:saves?|saving|save|saved)\s+(?:you\s+|yourself\s+)?(?:about\s+)?(?:₹|rs\.?\s*)?$"
    r"|\bby\s+(?:₹|rs\.?\s*)?$"
    r"|\b(?:gap|difference)\s+between\b[^.;]*$", re.I,
)
# What may stand between an insurer's name and its own figure: "HDFC ERGO's premium is", "SBI General:", "ka premium".
_LINK = re.compile(
    r"(?:\s*(?:'s|’s|ka|ki|ke|renewal|premium|price|quote|total|line|own[\s-]damage|gst|net|third[\s-]party|add[\s-]?ons?|"
    r"is|was|are|at|costs?|comes|come|to|out|would|will|be|for|the|a|same|cover|today|now|this|year|it|your|current|"
    r"insurer|also|still|only|just|hai|hain|tha|thi|ab|abhi|wahi|"
    # "With HDFC ERGO you pay", "HDFC ERGO would cost you", "comes in at", "charges", "is priced at"
    r"you|pay|pays|paying|in|charges?|priced|quoted)\b|\s*[:,(\-–—=])*\s*", re.I,
)
# The same after the figure: "₹9,849 with SBI General", "₹14,948 (SBI General)", "₹14,948 from SBI General".
_LINK_AFTER = re.compile(r"\s*(?:with|from|for|at|by)\s+(?:the\s+)?", re.I)
_LINK_BRACKET = re.compile(r"\s*\(\s*")
_LINK_WEAK = re.compile(r"[\s,]*")
_PAIRED = re.compile(r"\s*(?:vs\.?|versus|against|ke\s+mukable|and|aur)\s+(?:₹|rs\.?\s*|inr\s*)?\d", re.I)
_THAN = re.compile(
    rf"\s*(?:\([^)]*\)\s*)?(?:{_MORE}|{_LESS})\s+(?:than|compared\s+(?:to|with)|vs\.?|versus|against)?\s*"
    r"(?:the\s+|your\s+)?(?:current\s+)?(?:insurer,?\s*)?", re.I,
)
# "A saves you ₹x compared with B", "Compared with B, A saves you ₹x".
_SAVES = re.compile(r"\s+(?:would\s+|will\s+|could\s+|can\s+)?sav(?:es?|ing)\s+(?:you\s+|yourself\s+)?(?:about\s+)?", re.I)
_COMPARED = re.compile(
    r"\s*,?\s*(?:compared\s+(?:with|to)|over|against|versus|vs\.?|than|relative\s+to)\s+(?:the\s+|your\s+)?(?:current\s+)?"
    r"(?:insurer,?\s*)?", re.I,
)
_COMPARED_FIRST = re.compile(
    r"\b(?:compared\s+(?:with|to)|against|versus|vs\.?|than|relative\s+to|over)\s+(?:the\s+|your\s+)?(?:current\s+)?"
    r"(?:insurer,?\s*)?$", re.I,
)
_YOUR = re.compile(r"\s*(?:aapk[aei]\s+)?(?:current\s+insurer\s+)?", re.I)
_SE = re.compile(r"\s+se\s+(?:sirf\s+|bas\s+)?", re.I)
_BETWEEN_AND = re.compile(r"\s+(?:and|aur)\s+", re.I)
_BETWEEN_TAIL = re.compile(
    r"\s+(?:is|was|comes\s+to|ke\s+beech(?:\s+(?:sirf|bas))?(?:\s+ka)?(?:\s+farak)?(?:\s+hai)?)?\s*(?:only\s+|just\s+)?", re.I
)
_LAST_YEAR = _rx(r"\blast\s+year", r"\bprevious\b", r"\bearlier\b", r"\bpichh?le\s+saal\b", r"\bpichh?li\s+baar\b",
                 r"\bis\s+baar\b", r"\bthis\s+year\b", r"\bis\s+saal\b", r"\bexpiring\b")
_LAST_YEAR_FIRST = _rx(r"\blast\s+year", r"\bprevious(?:ly)?\b", r"\bearlier\b", r"\bpichh?le\s+saal\b", r"\bpichh?li\s+baar\b")
_PRICE_PART = _rx(r"\bzero[\s-]*dep\w*", r"\broadside\b", r"\badd[\s-]?ons?\b", r"\bengine\s+protect\w*", r"\bconsumables?\b",
                  r"\bgst\b", r"\bown[\s-]damage\b", r"\bthird[\s-]party\b", r"\bbonus\b", r"\bncb\b", r"\bdiscount\b",
                  r"\bline\b", r"\bnet\b")
_BEFORE_GST = _rx(r"\bbefore\s+gst\b", r"\bgst\s+se\s+pehle\b", r"\bexcluding\s+gst\b", r"\bwithout\s+gst\b", r"\bplus\s+gst\b",
                  r"\+\s*gst\b", r"\bex[\s-]gst\b", r"\bgst\s+(?:extra|alag|is\s+added|added)\b", r"\bpre[\s-]gst\b")
_PREMIUM_WORD = _rx(r"\bpremium\b", r"\bprice\b", r"\bquote\b", r"\btotal\b")
_SAVING = re.compile(
    r"\b(?:saves?|saving|save|saved|bachat|bach\w+)\s+(?:you\s+|yourself\s+|aapko\s+|aapke\s+)?(?:about\s+)?(?:₹|rs\.?\s*)?$", re.I
)
_NCB = _rx(r"\bno[\s-]claims?[\s-]bonus\b", r"\bncb\b", r"\bbonus\b")
_CLAIMS_PAID = _rx(r"\bclaims?[\s-]paid\b", r"\bclaims?\s+settle\w*", r"\bsettlement\b", r"\bshare\s+of\s+claims\b",
                   r"\bclaims\s+(?:it\s+)?(?:paid|settled)\b", r"\bpaid\b[^.]{0,20}\bclaims\b")
_IDV = _rx(r"\binsured\s+(?:declared\s+)?value\b", r"\bidv\b", r"\bsum\s+insured\b")
_AT_RENEWAL = _rx(r"\b(?:at|on|upon|after)\s+(?:this\s+|the\s+|your\s+)?renewal\b", r"\brenewal\s+(?:par|pe|ke\s+baad|ke\s+time)\b",
                  r"\b(?:new|renewed)\s+policy\b", r"\bnayi\s+policy\b",
                  # "your renewal insured value", "the renewal bonus"
                  r"\brenewal\s+(?:insured\s+(?:declared\s+)?value|idv|sum\s+insured|no[\s-]claims?[\s-]bonus|ncb|bonus)\b")
_THIRD_PARTY = re.compile(r"\bthird[\s-]*party\b|\btp\b", re.I)
_RENEWAL_BONUS_FIELDS = ("ncb_percent_at_renewal", "new_ncb_percent")
_NOW = _rx(r"\bnow\b", r"\btoday\b", r"\bcurrently\b", r"\bat\s+present\b", r"\babhi\b", r"\bfilhaal\b", r"\baaj\b",
           r"\bon\s+(?:your\s+|the\s+)?(?:current|expiring|existing|present)\s+policy\b",
           r"\bcurrent\s+(?:no[\s-]claim[\s-]bonus|ncb|bonus|insured\s+value|idv)\b")
_MOVES = _rx(r"\bfrom\b", r"\bwas\b", r"\bwere\b", r"\bse\b", r"\btha\b", r"\bthi\b", r"\bearlier\b", r"\bbefore\b",
             r"\blast\s+year\b", r"\bpichh?le\b", r"\bup\b", r"\bdown\b", r"\brises?\b", r"\bdrops?\b", r"\bgoes\b", r"\bgo\b",
             r"\bbadh\w*", r"\bghat\w*", r"\bagainst\b", r"\bcompared\b", r"\binstead\b", r"\bjagah\b")
_ENDS = _rx(r"\bends?\b", r"\bending\b", r"\bended\b", r"\bexpir\w+", r"\bend\s+date\b", r"\bkhatam\b", r"\blapses?\b")
_STARTS = _rx(r"\bstarts?\b", r"\bstarting\b", r"\bstarted\b", r"\bbegins?\b", r"\bbeginning\b", r"\bfrom\b", r"\bshuru\b",
              r"\bse\b", r"\bstart\s+date\b")
_START_FIELDS = {"period_start", "start_date"}
_END_FIELDS = {"end_date", "policy_end_date", "period_end", "expiry_date"}
_TIME_UNIT = re.compile(
    r"\s*-?\s*(?:(?P<day>days?|din)|(?P<week>weeks?|haft[ae])|(?P<month>months?|mahin[ae])|(?P<year>years?|yrs?|saal)"
    r"|(?P<hour>hours?|hrs?|ghant[ae])|(?P<minute>minutes?|mins?))(?![A-Za-z])", re.I,
)

_RANKINGS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("lowest", _rx(r"\bcheapest\b", r"\blowest(?:[\s-]+(?:premium|price|priced|cost|quote|rate))?\b", r"\bleast\s+expensive\b",
                   r"\bmost\s+affordable\b", r"\bsabse\s+sast[ai]\b", r"\bsabse\s+kam(?:\s+(?:premium|price|daam|keemat))?\b")),
    ("most expensive", _rx(r"\bmost\s+expensive\b", r"\bcostliest\b", r"\bpriciest\b", r"\bdearest\b",
                           r"\bhighest\s+(?:premium|price|priced|cost|quote)\b", r"\bsabse\s+meh(?:e)?ng[ai]\b",
                           r"\bsabse\s+zyada\s+(?:premium|price)\b")),
    ("highest share of claims paid", _rx(r"\bhighest\s+(?:share\s+of\s+)?claims?[\s-]paid(?:\s+share)?\b", r"\bhighest\s+share\b",
                                         r"\bhighest\s+claims?[\s-]settlement\b", r"\bmost\s+claims\s+paid\b",
                                         r"\bsabse\s+zyada\s+(?:share|claims?)\b")),
    ("largest garage network", _rx(r"\b(?:largest|biggest|widest)\s+(?:garage\s+|cashless\s+|workshop\s+)?network\b",
                                   r"\bmost\s+garages\b", r"\bsabse\s+bad[ai]\s+(?:garage\s+)?network\b",
                                   r"\bsabse\s+zyada\s+garages?\b")),
)
_ORDINAL_RANK = _rx(
    r"\b(?:second|third|fourth|fifth|2nd|3rd|4th|5th|next|doosr[aie]|dusr[aie]|teesr[aie]|tisr[aie])[\s-]+"
    r"(?:lowest|cheapest|highest|largest|biggest|costliest|most\s+expensive|least\s+expensive|sabse)\b"
)
_PLURAL_AFTER = re.compile(r"s\b|\s+(?:premiums|prices|ones|quotes|options|three|two|four)\b", re.I)
# "HDFC ERGO is the", "SBI General has the", "ICICI Lombard" + "sabse sasta": the insurer is the one ranked.
_RANK_BEFORE = re.compile(
    r"(?:'s|’s)?(?:[\s,(]*(?:is|are|was|has|have|had|offers?|gives?|comes|with|at|also|still|again|the|a|an|your|current|"
    r"insurer|option|one|which|that|ka|ki|ke|mein|par|hai|hain|wala|wali|bhi|hi|premium|price|quote|renewal|today|here|now|"
    r"overall|clearly)\b)*[\s,(:]*", re.I,
)
# "The cheapest is", "Lowest premium:", "sabse kam premium" + the insurer.
_RANK_AFTER = re.compile(
    r"(?:\s+(?:premium|price|option|one|quote|insurer|is|was|comes|from|with|at|here|overall|today|hai|ka|wala|"
    r"of|claims|paid|share|garage|network|on|this|panel))*\s*[:,(\-–]?\s*", re.I,
)
_CASHLESS = re.compile(r"\bcashless\b(?!\s+(?:garages?|network|claims?|means)\b)(?!\s+(?:\w+\s+){0,2}network)", re.I)
_SUBJECT_GAP = re.compile(r"[^,;:()]{0,70}")
_JOINS = _rx(r"\band\b", r"\bbut\b", r"\byet\b", r"\bwhile\b", r"\bthough\b", r"\balthough\b", r"\bwhereas\b",
             r"\bthan\b", r"\baur\b", r"\blekin\b", r"\bmagar\b", r"\bjabki\b")
_CHAIN = re.compile(r"\s*(?:,|and|aur|&|,\s*and|,\s*aur)\s*", re.I)
_DENIES = _rx(r"\bnot\b", r"n't\b", r"\bno\b", r"\bnon\b", r"\bnahi\b", r"\bnahin\b", r"\bnhi\b", r"\bnever\b", r"\bwithout\b",
              r"\black(?:s|ing)?\b")
_DENIED_TAIL = re.compile(
    r"(?:\s+tie[\s-]up)?(?:\s+(?:at|with)\s+[^.,;:]{0,60})?\s*(?::\s*(?:no|nahi)\b|\s+(?:nahi|nahin|nhi)\b)", re.I
)
_LIST_AFTER = re.compile(r"[^.;:]{0,90}:\s*")
_NEGATIVE = _rx(r"\bnot\b", r"n't\b", r"\bno\b", r"\bnahi\b", r"\bnahin\b", r"\bnhi\b", r"\bneither\b", r"\bnone\b", r"\bnor\b",
                r"\bwithout\b", r"\bexcept\b", r"\bunlike\b", r"\bbut\b", r"\blekin\b", r"\bonly\b", r"\bsirf\b",
                r"\blos(?:e|es|ing|t)\b", r"\bgiv(?:e|es|ing)\s+up\b", r"\bforgo\w*", r"\bdrop(?:s|ped|ping)?\b", r"\bmiss\w*",
                r"\black\w*", r"\bno\s+longer\b", r"\binstead\b", r"\brather\b", r"\bhowever\b", r"\bthough\b",
                r"\balthough\b", r"\bwhile\b", r"\bwhereas\b", r"\bkho\w*", r"\bchhod\w*", r"\bbina\b")
"""Words that make a sentence about cashless say more than "A is cashless": such a sentence is not read."""
_CURRENT = re.compile(r"\b(?:current|existing|present|maujooda)\s+insurer\b", re.I)
_CURRENT_BEFORE = re.compile(r"(?:\s*,|\s*\(|\s+is|\s+hai|\s*[-–:])?\s*(?:your|the|aapk[aei])?\s*", re.I)
_CURRENT_AFTER = re.compile(r"(?:\s+is|\s+hai)?\s*[,:(\-–]?\s*(?:is\s+)?", re.I)
_INSURER_LIKE = re.compile(
    r"\b((?:[A-Z][A-Za-z&]+\s+){1,3})(General|Insurance|Assurance|Lombard|Allianz|Tokio|Sompo|Generali)\b"
    r"(?!\s+(?:Broking|Brokers?|Regulatory|Act\b|policy|policies|renewal|cover|company|companies))"
)
_NOT_A_NAME = {
    "motor", "car", "vehicle", "health", "life", "travel", "home", "your", "the", "this", "that", "comprehensive", "third",
    "party", "own", "damage", "renewal", "demo", "motors", "no", "zero", "any", "all", "each", "every", "which", "what", "is",
    "are", "for", "with", "in", "on", "of", "a", "an", "and", "or", "cashless", "general", "insurance", "my", "our", "their",
    "his", "her", "its", "new", "old", "other", "another", "same", "indian", "private", "public", "sample", "simulated", "real",
    "valid", "bike", "two", "wheeler", "four", "group", "term", "claim", "claims", "if", "when", "why", "how", "does", "do",
    "can", "will", "some", "most", "many", "one", "under", "about", "like", "than", "from", "to", "at", "by", "as", "but",
    "so", "not", "only", "also", "just", "yes", "ok", "sure", "sorry", "hello", "hi", "namaste", "aapka", "aapki", "aapke",
    "yeh", "woh", "ek", "koi", "kya", "mera", "meri",
}


_MASK = "§"  # stands in for a name the tools returned, so that a pattern cannot read across it
_NAME = r"[A-Z][A-Za-z&]*(?:\s+[A-Z][A-Za-z&]*){0,3}"
_PRICE_RANK = (
    r"(?:cheapest|cheaper|costliest|costlier|dearer|dearest|pricier|priciest|(?:least|less|more|most)\s+expensive|"
    r"most\s+affordable|lowest(?:[\s-]+(?:premium|price|priced|cost|quote))?|highest\s+(?:premium|price|share|claims?[\s-]paid)|"
    r"(?:largest|biggest|widest)\s+(?:garage\s+|cashless\s+|workshop\s+)?network)"
)
# "<Name> has the lowest premium", "<Name> is cheaper than ...", "<Name> is the cheapest"
_STRANGER_RANKED = re.compile(
    rf"(?<![A-Za-z{_MASK}])({_NAME})(?:'s|’s)?\s+(?:is|has|offers|gives|comes\s+(?:in|out)|would\s+be|will\s+be)\s+"
    rf"(?:also\s+|still\s+|again\s+|clearly\s+|now\s+)?(?:the\s+|a\s+)?(?:₹\s?[\d,]+\s+)?{_PRICE_RANK}\b"
)
# "... cheaper than <Name>"
_THAN_STRANGER = re.compile(rf"\b(?:cheaper|costlier|dearer|pricier|expensive)\s+than\s+({_NAME})(?![A-Za-z{_MASK}])")
_NOT_AN_INSURER = {
    "it", "he", "she", "they", "we", "i", "you", "there", "here", "neither", "either", "both", "none", "nobody", "nothing",
    "everything", "everyone", "premium", "premiums", "price", "prices", "cover", "option", "options", "quote", "quotes",
    "today", "tomorrow", "overall", "renewing", "switching", "staying", "gst", "idv", "ncb", "bonus", "total", "net",
    "roadside", "engine", "consumables", "dep", "depreciation", "yours", "mine", "last", "next", "year", "rs", "inr",
    "payment", "policy", "insurer", "insurers", "who", "whichever", "whoever", "three", "five", "everybody", "nothing",
    "january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november",
    "december", "that's", "it's", "ria", "choosing", "paying", "online", "petrol", "diesel", "something", "anything",
}
"""Words that open a sentence before "is cheaper" or "has the lowest premium" without being a name."""

# Advice in the shape of an instruction or a verdict (PRD 4.1 rule 3: information, not advice).
# "Choose" and "select" are left out: "Choose SBI General" is what the button on the price card says.
_PICK = r"(?:go\s+(?:with|for)|take|pick|opt\s+for|switch\s+to|move\s+to|stick\s+with|stay\s+with|buy|get|renew\s+with)"
_OPENS = r"^[\s\-•*\"“'(]*(?:(?:so|then|just|simply|please|definitely|honestly|ok|okay|yes|well)[\s,]+)*"
_IMPERATIVE = re.compile(rf"{_OPENS}{_PICK}\s+(?:the\s+)?$", re.I)
_CONDITION_AFTER = re.compile(
    r"\s*,?\s*(?:if|when|only\s+if|and\s+you|and\s+your|to\s+(?:keep|get|have|save)|or\b)", re.I
)
_VERDICT = r"(?:better|right|wiser|smarter|sensible|sound|obvious|safer|stronger)\s+(?:choice|option|pick|bet|buy|deal|one)"
_IS_THE_BETTER = re.compile(
    rf"(?:'s|’s)?\s+(?:is|would\s+be|will\s+be|looks\s+like|seems(?:\s+like)?|remains)\s+(?:clearly\s+|probably\s+|"
    rf"definitely\s+|certainly\s+|simply\s+|overall\s+|still\s+)*(?:the|a|your)\s+{_VERDICT}\b", re.I,
)
_ON = r"(?:on|for|in\s+terms\s+of|when\s+it\s+comes\s+to)"
_THE_BETTER_IS = re.compile(
    rf"\b(?:the|a|your)\s+{_VERDICT}\s+(?:here\s+|overall\s+|for\s+you\s+)?(?:is|would\s+be|will\s+be)?\s*:?\s*$"
    # "The better one on price is ...": the same, tied to one thing
    rf"|\b(?:the|a|your)\s+{_VERDICT}(?P<on>\s+{_ON}\s+[^,;:.]{{1,60}}?)\s+(?:is|would\s+be|will\s+be)\s*:?\s*$", re.I
)
# A comparison tied to one stated thing is information when the tool results back it: "the better one on price",
# "the better one for cashless at your dealer's workshop". Anything else it is tied to cannot be checked here.
_ON_PRICE = re.compile(rf"\s+{_ON}\s+(?:the\s+)?(?:price|premium|cost)\b(?!\s+(?:and|or|plus)\b)", re.I)
_ON_CASHLESS = re.compile(rf"\s+{_ON}\s+(?:a\s+)?cashless\b(?![^.;]*\b(?:and|or|plus)\b)", re.I)
_WHETHER = _rx(r"\bwhether\b", r"\bif\b")
# A sentence that says HOW to do something names a tap, a button or the price card ("Pick SBI General on the price
# card, then tap Confirm and pay", "Switch to SBI General by tapping Choose SBI General"): an instruction for the
# chat, not advice.
_HOW_TO = _rx(r"\btap(?:s|ping|ped)?\b", r"\bpress(?:es|ing|ed)?\b", r"\bbuttons?\b", r"\bprice\s+card\b",
              r"\bconfirm\s+(?:and|aur)\s+pay\b", r"\bdaba\w*")
# "Take HDFC ERGO's ₹15,508 and subtract SBI General's ₹14,948", "Take SBI General: ₹14,948 including GST": a step
# of arithmetic, or an example. The thing taken is the figure, not the insurer.
_TAKE = re.compile(rf"{_OPENS}take\s+(?:the\s+)?$", re.I)
_FIGURE_NEXT = re.compile(r"(?:'s|’s)?\s*:?\s*(?:₹|rs\.?\s*|inr\s*)\d", re.I)
_HI_TAKE = re.compile(
    r"\s+(?:hi\s+|ko\s+hi\s+|ko\s+)?(?:le\s+lijiye|lijiye|le\s+lo|lelo|le\s+lein|chun\s+lijiye|chuniye|chun\s+lo|chun\s+lein|"
    r"rakh\s+lijiye|rakhiye)\b", re.I,
)
_HI_CONDITION = _rx(r"\bagar\b", r"\bchah(?:ein|en|e|te|ti|iye)\b", r"\btoh\b", r"\bto\b")


# --------------------------------------------------------------------------
# One sentence
# --------------------------------------------------------------------------


@dataclass
class _Sentence:
    text: str
    start: int
    named: list[tuple[str, int, int]]                       # insurers named: (code, start, end) inside ``text``
    items: list[tuple[int, Figure, dict[str, Any] | None]]  # (position in the reply's figures, figure, its source)

    @property
    def insurers(self) -> list[str]:
        return [code for code, _, _ in self.named]

    @property
    def is_question(self) -> bool:
        return self.text.rstrip().endswith("?")

    def span(self, figure: Figure) -> tuple[int, int]:
        return figure.start - self.start, figure.end - self.start

    def before(self, figure: Figure, width: int = 40) -> str:
        offset = figure.start - self.start
        return self.text[max(0, offset - width):offset]

    def after(self, figure: Figure, width: int = 40) -> str:
        offset = figure.end - self.start
        return self.text[offset:offset + width]

    def last_before(self, position: int) -> tuple[str, int, int] | None:
        found = [item for item in self.named if item[2] <= position]
        return found[-1] if found else None

    def first_after(self, position: int) -> tuple[str, int, int] | None:
        found = [item for item in self.named if item[1] >= position]
        return found[0] if found else None


def _is_amount(figure: Figure, ledger: Ledger) -> bool:
    """A rupee amount, or a plain number that only money fields hold."""
    if figure.kind == "amount":
        return True
    if figure.kind != "number":
        return False
    sources = ledger.sources_for(figure.value)
    return bool(sources) and all(source.kind == "amount" for source in sources)


def _is_gap(sentence: _Sentence, figure: Figure) -> bool:
    """Is the figure written as a difference ("₹560 less", "a gap of ₹730", "saves you ₹560")?"""
    return bool(_AFTER_GAP.match(sentence.after(figure)) or _BEFORE_GAP.search(sentence.before(figure, 160)))


def _stated(sentence: _Sentence, value: float) -> bool:
    return any(f.kind in ("amount", "number") and round(float(f.value), 2) == round(value, 2) for _, f, _ in sentence.items)


def _beside(sentence: _Sentence, figure: Figure) -> tuple[str, str]:
    """The insurer a figure stands right beside ("₹9,849 with SBI General", "HDFC ERGO's premium is ₹15,508"),
    with the words that link the two; ``("", "")`` when the figure stands beside none."""
    text = sentence.text
    start, end = sentence.span(figure)
    before, after = sentence.last_before(start), sentence.first_after(end)
    lead = text[before[2]:start] if before is not None else None
    tail = text[end:after[1]] if after is not None else None
    if tail is not None and _LINK_AFTER.fullmatch(tail):
        return after[0], tail                            # "₹9,849 with SBI General"
    if lead is not None and "(" in lead and re.search(r"\d", text[end:].split(")")[0]):
        return "", ""                                    # "A is cheaper than B (₹14,948 vs ₹15,508)": two figures, in order
    if _PAIRED.match(text[end:]) and len([item for item in sentence.named if item[2] <= start]) >= 2:
        return "", ""                                    # "A costs less than B: ₹14,948 against ₹15,508": the same
    if lead is not None and _LINK.fullmatch(lead) and not _LINK_WEAK.fullmatch(lead):
        return before[0], lead                           # "HDFC ERGO's premium is ₹15,508", "SBI General: ₹14,948"
    if tail is not None and _LINK_BRACKET.fullmatch(tail):
        return after[0], tail                            # "₹14,948 (SBI General)"
    if lead is not None and _LINK_WEAK.fullmatch(lead):
        return before[0], lead                           # "SBI General, ₹14,948"
    return "", ""


def _whose(sentence: _Sentence, figure: Figure, ledger: Ledger) -> Problem | None:
    """An amount beside one insurer's name that the tools returned for other insurers only, and an amount
    called that insurer's premium that is not one of its premiums."""
    owner, link = _beside(sentence, figure)
    direct = ledger.sources_for(figure.value, "amount")
    if not owner or _is_gap(sentence, figure):
        return None
    last_year = bool(_LAST_YEAR.search(sentence.text))
    if _PREMIUM_WORD.search(link) and not _PRICE_PART.search(sentence.text) and not _IDV.search(sentence.text) and not last_year:
        # "SBI General's premium is ₹x": x must be a premium total the tools returned for SBI General.
        if not any(source.premium_set and _code(source.insurer) == owner for source in direct):
            return Problem(
                figure.text, f'"{figure.text}" is not a premium the tools returned for {catalog.insurer_name(owner)}.',
            )
        return None
    if not direct:
        return None
    owners: set[str] = set()
    for source in direct:
        code = _code(source.insurer)
        if source.from_text or not code or (last_year and source.tool == "explain_price_change"):
            if source.field != "lowest_premium":
                return None  # a figure that belongs to no insurer (the insured value, a note, last year's policy)
            continue
        owners.add(code)
    if not owners or owner in owners:
        return None
    return Problem(
        figure.text,
        f'"{figure.text}" is the figure the tools returned for {_names(sorted(owners))}, '
        f"not for {catalog.insurer_name(owner)}.",
    )


def _pair(sentence: _Sentence, figure: Figure) -> tuple[str, str] | None:
    """The two insurers a difference is said to lie between, or None when the sentence has another shape.

    "A is ₹x cheaper than B", "A aapke B se ₹x sasta hai", "the gap between A and B is ₹x",
    "A aur B ke beech ₹x ka farak hai".
    """
    text = sentence.text
    start, end = sentence.span(figure)
    before, after = sentence.last_before(start), sentence.first_after(end)
    if before is not None and after is not None:
        lead, rest = text[before[2]:start], text[end:after[1]]
        if _LINK.fullmatch(lead) and _THAN.fullmatch(rest):
            return before[0], after[0]
        if (_SAVES.fullmatch(lead) or _LINK.fullmatch(lead)) and _COMPARED.fullmatch(rest):
            return before[0], after[0]                   # "A saves you ₹x compared with B"
    if before is not None:
        earlier = sentence.last_before(before[1])
        if earlier is not None:
            between, tail = text[earlier[2]:before[1]], text[before[2]:start]
            if _COMPARED_FIRST.search(text[:earlier[1]]) and re.fullmatch(r"\s*,?\s*", between) and (
                    _SAVES.fullmatch(tail) or _LINK.fullmatch(tail)):
                return before[0], earlier[0]             # "Compared with B, A saves you ₹x"
            if _YOUR.fullmatch(between) and _SE.fullmatch(tail) and _AFTER_GAP.match(text[end:]):
                return earlier[0], before[0]
            if _BETWEEN_AND.fullmatch(between) and _BETWEEN_TAIL.fullmatch(tail):
                if re.search(r"\bbetween\s*$", text[:earlier[1]], re.I) or re.search(r"\bke\s+beech\b", tail, re.I):
                    return earlier[0], before[0]
    return None


def _between(sentence: _Sentence, figure: Figure, ledger: Ledger, panel: Panel) -> Problem | None:
    """A difference said to lie between two named insurers: it must be the gap between those two."""
    if not _is_gap(sentence, figure):
        return None
    pair = _pair(sentence, figure)
    if pair is None or pair[0] == pair[1]:
        return None
    value = round(float(figure.value), 2)
    real = panel.gaps(*pair)
    if value in real:
        return None
    if _PRICE_PART.search(sentence.text):
        for _, first, _, second in ledger.line_differences(value):
            if {_code(first.insurer), _code(second.insurer)} == set(pair):
                return None
        if any(source.topic == "addon_price" for source in ledger.sources_for(value, "amount")):
            return None  # the price of an add-on, stated beside the insurers
    real = {gap for gap in real if gap}
    hint = f" In the tool results it is {' or '.join(_rupees(gap) for gap in sorted(real))}." if real else ""
    return Problem(
        figure.text, f'"{figure.text}" is not the difference between the premiums of {_names(pair)}.{hint}',
    )


def _rescue(sentence: _Sentence, figure: Figure, ledger: Ledger) -> dict[str, Any] | None:
    """A source for a difference ``figures`` does not accept on the number alone: the same line of two
    breakdowns, or two garage networks, when the sentence names the insurers or states both numbers."""
    if figure.approximate or figure.kind not in ("amount", "number"):
        return None
    value = round(float(figure.value), 2)
    named = set(sentence.insurers)

    def shown(a: float, first: Source, b: float, second: Source) -> bool:
        codes = {_code(first.insurer), _code(second.insurer)} - {""}
        return (bool(codes) and codes <= named) or (_stated(sentence, a) and _stated(sentence, b))

    if figure.kind == "amount" or value >= figures.MONEY_CONTEXT_FROM:
        for a, first, b, second in ledger.line_differences(value):
            if shown(a, first, b, second):
                tools = first.tool if first.tool == second.tool else f"{first.tool}+{second.tool}"
                return {"figure": figure.text, "tool": tools, "field": f"{first.path} - {second.path}"}
    if figure.kind == "number" or figure.plain:
        for a, first, b, second in ledger.count_differences(value):
            if shown(a, first, b, second):
                return {"figure": figure.text, "tool": first.tool, "field": f"{first.path} - {second.path}"}
    return None


def _topic_and_time(sentence: _Sentence, ledger: Ledger) -> list[Problem]:
    """A No Claim Bonus that is really a share of claims paid, and "at renewal" said of today's figure."""
    problems: list[Problem] = []
    text = sentence.text
    for label, word, kind, topic in (("No Claim Bonus", _NCB, "percent", "ncb"), ("insured value", _IDV, "amount", "idv")):
        if not word.search(text):
            continue
        about: list[tuple[Figure, list[Source]]] = []
        for _, figure, source in sentence.items:
            if source is None or (figure.kind != kind and not (kind == "amount" and _is_amount(figure, ledger))):
                continue
            held = ledger.sources_for(figure.value, kind)
            if not held or any(item.from_text for item in held):
                continue
            on_topic = [item for item in held if item.topic == topic]
            if on_topic and (topic == "ncb" or len(on_topic) == len(held)):
                about.append((figure, on_topic))
            elif topic == "ncb" and all(item.topic == "claims_paid" for item in held) and not _CLAIMS_PAID.search(text):
                problems.append(Problem(
                    figure.text, f'"{figure.text}" is a share of claims paid in the tool results, not a No Claim Bonus.',
                ))
        if len(about) != 1 or _MOVES.search(text):
            continue
        if not _AT_RENEWAL.search(text) or _NOW.search(text):
            continue
        figure, held = about[0]
        if not any(item.when == "renewal" for item in held):
            problems.append(Problem(
                figure.text,
                f'"{figure.text}" is the {label} on the expiring policy in the tool results, not the one at renewal. '
                "State each with the time the tool gives it.",
            ))
        elif topic == "ncb" and not _THIRD_PARTY.search(text):
            # On a long conversation the ledger also holds the bonus of a third-party quote, which is nil.
            real = _renewal_bonus(ledger)
            if real and round(float(figure.value), 2) not in real:
                problems.append(Problem(
                    figure.text,
                    f'"{figure.text}" is not the No Claim Bonus at renewal in the tool results. '
                    f"That is {' or '.join(f'{value:g}%' for value in sorted(real))}.",
                ))
    return problems


def _renewal_bonus(ledger: Ledger) -> set[float]:
    """The No Claim Bonus at renewal as the tools state it for the record (``get_renewal``, ``explain_term``,
    ``explain_price_change``); when none of those was called, the bonus of the quotes that are not third-party only."""
    stated: set[float] = set()
    quoted: set[float] = set()

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if key in _RENEWAL_BONUS_FIELDS and isinstance(value, (int, float)) and not isinstance(value, bool):
                    stated.add(round(float(value), 2))
                else:
                    walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    for _, result in ledger.results:
        walk(result)
        if isinstance(result, dict) and result.get("cover_type") != "third_party":
            value = result.get("ncb_percent")
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                quoted.add(round(float(value), 2))
    return stated or quoted


def _addon_saving(sentence: _Sentence, figure: Figure, ledger: Ledger) -> Problem | None:
    """The price of an add-on before GST, stated as what the owner saves."""
    held = ledger.sources_for(figure.value, "amount")
    if not held or any(source.from_text or source.topic != "addon_price" for source in held):
        return None
    if _BEFORE_GST.search(sentence.text):
        return None
    if not (_SAVING.search(sentence.before(figure)) or _AFTER_DOWN.match(sentence.after(figure))):
        return None
    return Problem(
        figure.text,
        f'"{figure.text}" is the price of the add-on before GST, not what the premium falls by. Say it is the price '
        "before GST, or call get_quotes without the add-on and state the difference between the two premiums.",
    )


def _line_key(ledger: Ledger, source: Source) -> str:
    """The key of the price-change line a ``lines[n].change`` source belongs to (``own_damage``, ``ncb_discount``...)."""
    found = re.match(r"lines\[(\d+)\]\.", source.path)
    if not found or not 0 < source.result <= len(ledger.results):
        return ""
    result = ledger.results[source.result - 1][1]
    lines = result.get("lines") if isinstance(result, dict) else None
    index = int(found.group(1))
    if isinstance(lines, list) and index < len(lines) and isinstance(lines[index], dict):
        return str(lines[index].get("key") or "")
    return ""


def _direction(sentence: _Sentence, figure: Figure, ledger: Ledger) -> Problem | None:
    """A change against last year, stated the wrong way round ("up ₹3,221" when the premium is down)."""
    held = ledger.sources_for(figure.value, "amount")
    if not held or any(source.topic != "change" or source.sign == 0 for source in held):
        return None
    if any(_line_key(ledger, source) == "ncb_discount" for source in held):
        return None  # a bigger discount is a negative change: "more" and "less" both read naturally
    before, after = sentence.before(figure), sentence.after(figure)
    if _LAST_YEAR_FIRST.search(sentence.before(figure, 200)):
        return None  # "Last year you paid ₹3,221 more": the direction is last year's, and that is true
    up = bool(_AFTER_UP.match(after) or _BEFORE_UP.search(before))
    down = bool(_AFTER_DOWN.match(after) or _BEFORE_DOWN.search(before))
    if up == down:
        return None
    if all((source.sign > 0) != up for source in held):
        way = "went down" if up else "went up"
        return Problem(
            figure.text, f'The tool result shows that this {way} by "{figure.text}" against last year, not the other way.',
        )
    return None


def _start_or_end(sentence: _Sentence, ledger: Ledger) -> list[Problem]:
    """A date said to be when the policy ends that the tools returned only as a start date, or the reverse."""
    dates = [figure for _, figure, source in sentence.items if figure.kind == "date" and source is not None]
    ends, starts = bool(_ENDS.search(sentence.text)), bool(_STARTS.search(sentence.text))
    if len(dates) != 1 or ends == starts:
        return []
    figure = dates[0]
    value = str(figure.value)
    held = [
        path for iso, sources in ledger.dates.items() if iso == value or (value.startswith("--") and iso[4:] == value[1:])
        for _, path in sources
    ]
    names = {re.sub(r"\[\d+\]", "", path.split(".")[-1]) for path in held}
    if ends and names and names <= _START_FIELDS:
        return [Problem(figure.text, f'"{figure.text}" is the day the new policy starts in the tool results, not an end date.')]
    if starts and names and names <= _END_FIELDS:
        return [Problem(figure.text, f'"{figure.text}" is an end date in the tool results, not a start date.')]
    return []


def _length_of_time(sentence: _Sentence, figure: Figure, source: dict[str, Any] | None, ledger: Ledger) -> Problem | None:
    """"2 weeks", "10 days": the number must come from a field that holds that unit, or from a tool's own sentence."""
    if figure.kind != "number" or source is None or source.get("tool") == "allow-list":
        return None
    unit = _TIME_UNIT.match(sentence.after(figure, 16))
    if unit is None:
        return None
    stem = unit.lastgroup or ""
    held = ledger.sources_for(figure.value)
    if any(item.from_text or stem in item.field for item in held):
        return None
    words = (figure.text + sentence.after(figure, 16)[:unit.end()]).strip()
    return Problem(
        words, f'"{words}" is not a length of time any tool returned. State the days a tool gives, or leave it out.',
    )


def _rankings(sentence: _Sentence, panel: Panel) -> list[Problem]:
    """"A is the cheapest", "the highest share of claims paid: A": A must hold that place in the tool results."""
    text = sentence.text
    ordinal = _ORDINAL_RANK.search(text)
    if ordinal:
        return [Problem(
            ordinal.group(),
            f'"{ordinal.group()}" is a ranking no tool gives. State only the first places the tools return: lowest premium, '
            "highest share of claims paid, largest garage network.",
        )]
    if not sentence.named or sentence.is_question:
        return []
    problems: list[Problem] = []
    for label, pattern in _RANKINGS:
        for found in pattern.finditer(text):
            if _PLURAL_AFTER.match(text[found.end():]):
                continue  # "the three lowest premiums" ranks no single insurer
            before, after = sentence.last_before(found.start()), sentence.first_after(found.end())
            ranked = ""
            if before is not None and found.start() - before[2] <= 60 and _RANK_BEFORE.fullmatch(text[before[2]:found.start()]):
                ranked = before[0]
            elif after is not None and after[1] - found.end() <= 50 and _RANK_AFTER.fullmatch(text[found.end():after[1]]):
                ranked = after[0]
            if not ranked:
                continue
            holders = {
                "lowest": panel.lowest | (panel.lowest_cashless if re.search(r"\bcashless\b", text, re.I) else set()),
                "most expensive": panel.most_expensive,
                "highest share of claims paid": panel.highest_claims,
                "largest garage network": panel.largest_network,
            }[label]
            if ranked in holders or not holders:
                continue  # nothing to read the ranking from: not checked
            problems.append(Problem(
                found.group(),
                f'"{found.group()}" is not true of {catalog.insurer_name(ranked)} in the tool results. '
                f"In the tool results that is {_names(sorted(holders))}.",
            ))
            break
    return problems


def _cashless(sentence: _Sentence, panel: Panel) -> list[Problem]:
    """"A is cashless at your dealer's workshop", "A is not cashless", "Cashless at your dealer's workshop: A and B"."""
    text = sentence.text
    if not sentence.named or sentence.is_question:
        return []
    for found in _CASHLESS.finditer(text):
        subjects: list[str] = []
        denied = False
        before = sentence.last_before(found.start())
        gap = text[before[2]:found.start()] if before is not None else ""
        if before is not None and _SUBJECT_GAP.fullmatch(gap) and not _JOINS.search(gap):
            # "A [and B] is/are (not) cashless ..."
            denied = bool(_DENIES.search(gap) or _DENIED_TAIL.match(text[found.end():]))
            if not denied and _NEGATIVE.search(text):
                continue  # "with A you lose cashless", "neither A nor B is cashless": not a plain sentence
            subjects = [before[0]]
            item = before
            while True:
                earlier = sentence.last_before(item[1])
                if earlier is None or not _CHAIN.fullmatch(text[earlier[2]:item[1]]):
                    break
                subjects.append(earlier[0])
                item = earlier
        else:
            # "Cashless at your dealer's workshop: A, B and C."
            after = sentence.first_after(found.end())
            if after is None or not _LIST_AFTER.fullmatch(text[found.end():after[1]]) or _NEGATIVE.search(text):
                continue
            subjects = [code for code, start, _ in sentence.named if start >= after[1]]
        unknown = [code for code in subjects if code not in panel.cashless]
        if unknown:
            return [Problem(
                "cashless", f"No tool result says whether {_names(unknown)} is cashless at the dealer's workshop. "
                            "Call compare_quotes before you say so.",
            )]
        wrong = [code for code in subjects if panel.cashless[code] == denied]
        if wrong:
            fact = "is cashless" if denied else "is not cashless"
            return [Problem("cashless", f"The tool results say that {_names(wrong)} {fact} at the dealer's workshop.")]
    return []


def _current_insurer(sentence: _Sentence, panel: Panel) -> list[Problem]:
    """"Your current insurer is X", "X, your current insurer": X must be the insurer on the record."""
    if not panel.current or sentence.is_question:
        return []
    text = sentence.text
    for phrase in _CURRENT.finditer(text):
        beside = [
            item for item in sentence.named
            if (item[2] <= phrase.start() and _CURRENT_BEFORE.fullmatch(text[item[2]:phrase.start()]))
            or (item[1] >= phrase.end() and _CURRENT_AFTER.fullmatch(text[phrase.end():item[1]]))
        ]
        if beside and all(code != panel.current for code, _, _ in beside):
            code, start, end = beside[0]
            return [Problem(
                text[min(start, phrase.start()):max(end, phrase.end())],
                f"The current insurer on the record is {catalog.insurer_name(panel.current)}, "
                f"not {catalog.insurer_name(code)}.",
            )]
    return []


def _backed(code: str, others: list[str], on: str, panel: Panel) -> bool:
    """Do the tool results back "<insurer> is the better one <on ...>"? Only two things can be read: the
    price (the insurer's premium is below that of every other insurer the sentence names, or it is the
    lowest on the panel when none is named) and cashless at the dealer's workshop (the insurer has the
    tie-up and no other insurer the sentence names has it). Anything else is not backed."""
    if _ON_PRICE.match(on):
        sets = [prices for prices in panel.price_sets() if code in prices]
        if not sets:
            return False
        if not others:
            return code in panel.lowest
        return all(other in prices and prices[code] < prices[other] for prices in sets for other in others)
    if _ON_CASHLESS.match(on):
        return panel.cashless.get(code) is True and all(panel.cashless.get(other) is False for other in others)
    return False


def _advice(sentence: _Sentence, panel: Panel) -> list[Problem]:
    """Advice in three plain shapes: an instruction that opens the sentence ("Go with SBI General."), a
    verdict ("SBI General is the better choice.") and the Hinglish instruction ("SBI General hi lijiye.").

    A condition keeps the sentence information ("if you go with SBI General ...", "Go with SBI General if
    you want the lowest premium", "Agar ... toh SBI General lijiye"). So does a sentence that says HOW to
    do it: it names a tap, a button or the price card ("Switch to SBI General by tapping Choose SBI
    General"), or it is a step of arithmetic ("Take HDFC ERGO's ₹15,508 and subtract ..."). "Choose SBI
    General" is not read: it is what the button on the price card says. A comparison tied to one stated
    thing ("the better one on price", "... for cashless at your dealer's workshop") is information, and
    passes only when the tool results back it (``_backed``).
    """
    text = sentence.text
    if not sentence.named or sentence.is_question:
        return []
    note = "picks an insurer for the owner. Give information, not advice: state the facts and leave the choice to the owner."
    unbacked = ("is a comparison the tool results do not back, or cannot show. Say what the tools return (the premiums, which "
                "insurers are cashless at the dealer's workshop) and leave the choice to the owner.")
    for code, start, end in sentence.named:
        before, after = text[:start], text[end:]
        others = [other for other in sentence.insurers if other != code]
        if (_IMPERATIVE.fullmatch(before) and not _CONDITION_AFTER.match(after) and not _HOW_TO.search(after)
                and not (_TAKE.fullmatch(before) and _FIGURE_NEXT.match(after))):
            words = text[:end].strip()
            return [Problem(words, f'"{words}" {note}')]
        if not _DENIES.search(before) and not _WHETHER.search(before):
            verdict = _IS_THE_BETTER.match(after)
            if verdict:
                on = after[verdict.end():]
                if _ON_PRICE.match(on) or _ON_CASHLESS.match(on):
                    if _backed(code, others, on, panel):
                        continue
                    words = text[start:].strip().rstrip(".!")
                    return [Problem(words, f'"{words}" {unbacked}')]
                words = text[start:end + verdict.end()].strip()
                return [Problem(words, f'"{words}" {note}')]
            verdict = _THE_BETTER_IS.search(before)
            if verdict:
                words = text[verdict.start():end].strip()
                if verdict.group("on"):
                    if _backed(code, others, verdict.group("on"), panel):
                        continue
                    return [Problem(words, f'"{words}" {unbacked}')]
                return [Problem(words, f'"{words}" {note}')]
        taken = _HI_TAKE.match(after)
        if taken and not _HI_CONDITION.search(text) and not _HOW_TO.search(text):
            words = text[start:end + taken.end()].strip()
            return [Problem(words, f'"{words}" {note}')]
    return []


def _own_names(ledger: Ledger) -> list[str]:
    """Names the tool results hold that are not panel insurers: the dealer, the car, and an insurer the owner asked for."""
    names: list[str] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if key in ("dealer_name", "make", "model", "variant") and isinstance(value, str):
                    names.append(value)
                elif key in ("unknown_insurers", "not_answered") and isinstance(value, list):
                    names.extend(str(item) for item in value)  # a name the owner typed, given back by the tool
                else:
                    walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    for _, result in ledger.results:
        walk(result)
    return names


def _strangers(text: str, ledger: Ledger) -> list[Problem]:
    """A name that reads like an insurer and is not on the panel ("Reliance General")."""
    from app.config import get_settings

    masked = text
    for name in [get_settings().partner_name, *_own_names(ledger)]:
        if name:
            masked = re.sub(re.escape(name), lambda m: " " * len(m.group()), masked, flags=re.I)
    for _, start, end in mentions(masked):
        masked = masked[:start] + " " * (end - start) + masked[end:]
    problems: list[Problem] = []
    spans = sentences(text)
    # A name in the insurer's place of a comparison: "Northstar has the lowest premium", "Kite is cheaper than SBI General".
    known = text
    for name in [get_settings().partner_name, *_own_names(ledger)]:
        if name:
            known = re.sub(re.escape(name), lambda m: _MASK * len(m.group()), known, flags=re.I)
    for _, start, end in mentions(known):
        known = known[:start] + _MASK * (end - start) + known[end:]
    for pattern in (_STRANGER_RANKED, _THAN_STRANGER):
        for found in pattern.finditer(known):
            words = found.group(1).split()
            while words and words[0].lower() in _NOT_A_NAME | _NOT_AN_INSURER:
                words = words[1:]  # "Today Northstar has ...": the sentence's own first word is not part of the name
            name = " ".join(words)
            inside = next((text[start:end] for start, end in spans if start <= found.start(1) < end), "")
            if not words or any(word.lower() in _NOT_A_NAME | _NOT_AN_INSURER for word in words):
                continue
            if _NEGATIVE.search(inside) or inside.rstrip().endswith("?"):
                continue
            if all(problem.text != name for problem in problems):
                problems.append(Problem(
                    name, f'"{name}" is not an insurer in the tool results. Name only the insurers the tools return.',
                ))
    for found in _INSURER_LIKE.finditer(masked):
        words = [word for word in found.group(1).split() if word.lower() not in _NOT_A_NAME]
        if not words:
            continue
        inside = next((text[start:end] for start, end in spans if start <= found.start() < end), "")
        if _NEGATIVE.search(inside):
            continue  # "Reliance General is not on this panel" is a true answer to an owner who asked for it
        name = f"{' '.join(words)} {found.group(2)}"
        if all(problem.text != name and problem.text not in name for problem in problems):
            problems.append(Problem(
                name, f'"{name}" is not an insurer in the tool results. Name only the insurers the tools return.',
            ))
    return problems


# --------------------------------------------------------------------------
# The check
# --------------------------------------------------------------------------


_SERVICE_FIELD = re.compile(r"(?:^|\.)(claims_paid|garages)\.value$")


def _sourced_service_figures(value: Any, found: set[tuple[str, float]]) -> set[tuple[str, float]]:
    """Every (claims_paid or garages, value) in the tool results whose label names a source (RR-12)."""
    from app.engine import cards_tata

    if isinstance(value, dict):
        for key, item in value.items():
            if key in ("claims_paid", "garages") and isinstance(item, dict) and cards_tata.is_sourced(item):
                if isinstance(item.get("value"), (int, float)):
                    found.add((key, float(item["value"])))
            _sourced_service_figures(item, found)
    elif isinstance(value, list):
        for item in value:
            _sourced_service_figures(item, found)
    return found


def _unsourced(pairs: list[tuple[Figure, dict[str, Any] | None]], ledger: Ledger) -> list[Problem]:
    """RR-12: with RENEWALS_TATA_FIT on, a claims-paid share or a garage count is stated only when the tools gave
    that figure with a named source; a sample figure is not shown to the owner."""
    from app.engine import cards_tata

    if not cards_tata.enabled():
        return []
    sourced: set[tuple[str, float]] = set()
    for _, result in ledger.results:
        _sourced_service_figures(result, sourced)
    problems = []
    for figure, source in pairs:
        match = _SERVICE_FIELD.search(str((source or {}).get("field") or ""))
        if match and (match.group(1), float(figure.value)) not in sourced:
            what = "claims-paid share" if match.group(1) == "claims_paid" else "garage count"
            problems.append(Problem(figure.text, f'"{figure.text}" is a {what} with no named source (a sample figure): '
                                                 "leave it out, sample figures are not shown to the owner"))
    return problems


def check(text: str | None, ledger: Ledger, pairs: list[tuple[Figure, dict[str, Any] | None]] | None = None) -> Outcome:
    """Check what the figures and the claims of a draft are said to be. Never raises on odd text.

    ``pairs`` is ``figures.match_figures(text, ledger)`` when the caller has it already.
    ``Outcome.rescued`` gives a source for a figure ``figures`` left unsupported and this module
    can support (see ``_rescue``), by its position in ``pairs``.
    """
    text = text or ""
    outcome = Outcome()
    if not text.strip():
        return outcome
    if pairs is None:
        pairs = figures.match_figures(text, ledger)
    panel = Panel(ledger)
    named = mentions(text)
    seen: set[tuple[str, str]] = set()

    def report(problem: Problem | None) -> None:
        if problem is not None and (problem.text, problem.note) not in seen:
            seen.add((problem.text, problem.note))
            outcome.problems.append(problem)

    for start, end in sentences(text):
        sentence = _Sentence(
            text=text[start:end], start=start,
            named=[(code, a - start, b - start) for code, a, b in named if start <= a and b <= end],
            items=[(i, figure, source) for i, (figure, source) in enumerate(pairs) if start <= figure.start < end],
        )
        for position, figure, source in sentence.items:
            if source is None:
                rescued = _rescue(sentence, figure, ledger)
                if rescued is not None:
                    outcome.rescued[position] = rescued
                continue
            if source.get("tool") == "allow-list":
                continue
            if _is_amount(figure, ledger) or (figure.kind == "number" and figure.value >= figures.MONEY_CONTEXT_FROM):
                report(_between(sentence, figure, ledger, panel))
            if _is_amount(figure, ledger):
                report(_whose(sentence, figure, ledger))
                report(_addon_saving(sentence, figure, ledger))
                report(_direction(sentence, figure, ledger))
            report(_length_of_time(sentence, figure, source, ledger))
        for found in (_topic_and_time(sentence, ledger), _start_or_end(sentence, ledger), _rankings(sentence, panel),
                      _cashless(sentence, panel), _current_insurer(sentence, panel), _advice(sentence, panel)):
            for problem in found:
                report(problem)
    for problem in _strangers(text, ledger):
        report(problem)
    for problem in _unsourced(pairs, ledger):
        report(problem)
    return outcome
