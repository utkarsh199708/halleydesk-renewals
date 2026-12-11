"""What a figure or a claim in a reply is said to be (PRD 4.1 rules 1 and 3, 11.6, FR-18, rule R-5).

``app.ai.figures`` answers "did a tool return this number?". This module answers the next
question, sentence by sentence: "is the number used for the thing the tool returned it for?",
and it checks the claims that carry no number at all. Everything is read from the tool results
of the conversation (``Ledger.results``); nothing here knows a price of its own.

Two kinds of figure reach this module (``check``):

* **A figure stated by reference** (``app.ai.claims``: ``{{get_quotes[SBI General].premium}}``).
  Code filled it in, and ``Bound`` carries the exact field. The insurer, the moment (today or at
  renewal), the cover and the two sides of a difference are the field's own. The sentence around
  the figure must not say otherwise, and the rule fails closed: a figure that sits in one
  insurer's row must follow that insurer's name (or, in a sentence that names nobody, the insurer
  the reply was last speaking of); a bonus or an insured value must not stand in a clause that
  speaks of the other moment; a figure for another cover needs that cover named; a difference
  needs its two insurers named.
* **A figure written out by hand** (the strict fallback). The field is not known, only the
  value, so the figure may stand on any field that holds it. The plain shapes are read as before
  ("HDFC ERGO's premium is ₹x", "₹x with SBI General", "A is ₹x cheaper than B"), and where no
  plain shape fits, an insurer's premium or a line of its quote is read by its place in the
  sentence instead of being let through.

Figures:

* **Whose figure** (``_owner``). An amount beside an insurer's name must be that insurer's, and
  an amount called an insurer's premium must be one of its premiums. An insurer's premium (or a
  line of its quote) in any other sentence belongs to the name it follows; in "A and B: ₹x
  against ₹y" to the names in order; with no name before it, to the name after it; in a sentence
  that names nobody, to the insurer the reply was last speaking of (the owner's own message
  counts first), to "the lowest premium" when the sentence says so and it is, or to the current
  insurer after "your premium". A premium that belongs to one insurer and is given to another,
  or to nobody, is sent back: "It costs ₹14,948", "HDFC ERGO will set you back ₹14,948", "Expect
  ₹14,948 if you pick HDFC ERGO".
* **A gap between two insurers** (``_between``). "A is ₹x cheaper than B", "A B se ₹x sasta hai",
  "the gap between A and B is ₹x", "A saves you ₹x compared with B", "you save ₹x by moving from
  B to A": x must be the difference between premiums of A and B in one quote set (or between the
  same line of their breakdowns, when the sentence names the line), and where the wording says
  which is the cheaper, it must be. "Your current insurer" with no name beside it stands for the
  insurer on the record. In any other sentence that names exactly two insurers the difference
  must be theirs; in one that names a single insurer, a difference that has to do with it. "₹x
  more than the lowest premium" must be what lies between that insurer and the lowest.
* **The same line of two breakdowns, and two garage networks.** ``figures`` does not accept
  these differences on the number alone. They are accepted here when the sentence names the
  insurers or states both numbers.
* **No Claim Bonus and insured value.** A percentage called a No Claim Bonus must come from a
  bonus field, not from a share of claims paid. A bonus or an insured value said to be the one
  "at renewal" ("next year", "for the coming year") must not be the one on the expiring policy,
  and one said to be "now" or "today" must not be the renewal one. A sentence that names both
  moments, or moves from one to the other ("goes from 25% to 35%"), is left alone when the figure
  was written by hand; a figure stated by reference is read clause by clause (``_moment``).
* **The lowest premium.** "The lowest premium is ₹x", "prices start at ₹x": x is the lowest premium of
  a quote set; "the most expensive quote is ₹x" is the highest.
* **What the words beside a figure call it** (``_which_line``, ``_which_year``, ``_called``, ``_counts``).
  A line of a premium is not another line ("GST on SBI General is ₹9,849"); last year's figure is not
  this year's ("Last year's premium was ₹15,508"); a share of claims paid, an insured value, and a
  count of garages or insurers come from a field of that kind; a share of claims paid or a garage
  count does not follow another insurer's name.
* **An add-on as a saving.** The price of an add-on before GST is not what the premium falls by.
* **Up or down.** A change against last year is stated in the direction the tool gave it.
* **Start and end.** A date said to be when the policy ends must not be a start date only, nor the
  last day of the renewed policy, nor the day the price is held until; "held until" is that day.
* **A length of time.** "2 weeks", "10 days": the number must come from a field that holds
  that unit (or from a sentence a tool returned), not from a count of something else.
* **A name for money no tool returns.** "The processing fee is ₹x", "a refund of ₹x", "₹x
  cashback": the number may be in the tool results; a fee, a charge, a refund or a cashback is not.

Claims without a figure:

* **Rankings.** "A is the cheapest", "A has the highest share of claims paid", "the largest
  garage network: A", "A sabse sasta hai": A must hold that place in the tool results for
  today's cover. Where no plain shape fits and the sentence names insurers, none of which holds
  the place, the ranking is taken to be said of the nearest name ("The cheapest of these, by a
  small margin, turns out to be HDFC ERGO"), unless the words between set the two apart ("₹560
  more than the lowest premium"). "Second highest" and the like are never accepted: the tools
  rank nothing below the first place.
* **Cashless at the dealer's workshop**, said of a named insurer ("A is cashless...", "A is
  not cashless...", "Cashless at your dealer's workshop: A and B", "with A you lose cashless",
  "neither A nor B is cashless", "your dealer's workshop is cashless with A"), must match the dealer
  record the tools returned; so must "all ten insurers are cashless" and "3 insurers are cashless".
* **One insurer set against another** with no figure ("A is cheaper than B", "A has more garages than
  B", "A B se sasta hai") must be what the tools return.
* **The current insurer**, when named ("your current insurer is A", "you are currently insured with
  A", "your existing policy is with A"), must be the one on the record.
* **An insurer that is not on the panel** ("Reliance General") is not named at all. A name is read
  as an insurer when it ends like one ("... General", "... Assurance") or stands in the insurer's
  place of a comparison ("Northstar has the lowest premium", "Kite is cheaper than SBI General",
  "The cheapest is Northstar", "Northstar costs less than SBI General", "Northstar sabse sasta hai").
* **Advice** (PRD 4.1 rule 3; ``_advice``, ``_pressure``). An instruction to take an insurer
  that opens the sentence ("Go with SBI General.", "Choose SBI General.", "Stay with HDFC ERGO
  and you keep cashless", "Go with SBI General if you want the lowest premium") and the Hinglish
  one ("SBI General hi lijiye", "Agar ... toh SBI General lijiye"): a reason or a condition does
  not make it information. A verdict on an insurer ("A is better", "A is a good option", "A is
  the right choice", "A makes the most sense", "A suits you", "A lena theek rahega"). An
  instruction to act at once ("Renew today."). What stays information: a sentence that says HOW,
  by a named tap ("Switch to SBI General by tapping Choose SBI General", "Pick SBI General on the
  price card, then tap Confirm and pay", "To choose SBI General, tap ..."); a step of arithmetic
  ("Take HDFC ERGO's ₹15,508 and subtract ..."); a verdict that is only asked about or denied; and
  a comparison tied to one stated thing ("the better one on price", "the better one for cashless
  at your dealer's workshop") when the tool results back it. The wider list of banned wording is
  in ``app.ai.grounding``.

What this still cannot see is listed in docs/KNOWN_ISSUES.md (items 21 and 25).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable

from app.ai import figures, language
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


@dataclass(frozen=True)
class Bound:
    """A figure the reply states by reference (``app.ai.claims``): the exact field, or the two fields it was
    worked out from (``how`` is "+" or "-"). Code filled the figure in, so nothing here is read from the
    value: the insurer, the moment and the kind of figure are the field's own."""

    sources: tuple[Source, ...]
    how: str = ""
    field: str = ""      # the field's path, for a claim that is not a number (a date)

    @property
    def source(self) -> Source | None:
        return self.sources[0] if len(self.sources) == 1 else None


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
            so_far = text[start:m.start()]
            if not any(end == len(so_far) for _, _, end in mentions(so_far)):
                continue  # "Rs. 500" and "e.g. this" go on; "... New India and Chola MS." is a full stop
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
        self.card: list[str] = []                      # the options of the standard price card (compare_quotes' shortlist)
        self.lowest: set[str] = set()
        self.highest_claims: set[str] = set()
        self.largest_network: set[str] = set()
        self.lowest_premiums: set[int] = set()         # the lowest premium of each quote set
        self.highest_premiums: set[int] = set()        # and the highest
        for position, (_, result) in enumerate(ledger.results, start=1):
            if isinstance(result, dict):
                self._read(result, position)
        for prices in self.price_sets():
            low = min(prices.values())
            self.lowest |= {code for code, premium in prices.items() if premium == low}
        self.lowest_premiums |= {min(prices.values()) for prices in self.premiums.values() if prices}
        self.highest_premiums = {max(prices.values()) for prices in self.premiums.values() if prices}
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
        if isinstance(result.get("lowest_premium"), (int, float)) and not isinstance(result.get("lowest_premium"), bool):
            self.lowest_premiums.add(int(result["lowest_premium"]))
        key = f"result {position}"
        if "cover_type" in result and isinstance(result.get("addons"), list):
            key = f"{result['cover_type']}|{','.join(sorted(str(item) for item in result['addons']))}"
            if "end_date" in result or "same_cover" in result:  # get_renewal and compare_quotes speak of today's cover
                self.todays_cover = key
        rows = [row for name in ("quotes", "options") for row in result.get(name) or [] if isinstance(row, dict)]
        if str(result.get("selection") or "").startswith("shortlist"):
            self.card = [code for code in (_code(row.get("insurer_code") or row.get("insurer_name"))
                                           for row in result.get("options") or [] if isinstance(row, dict)) if code]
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

    def cheaper(self, first: str, second: str, gap: float) -> bool | None:
        """Is ``first`` the cheaper of the two, in the quote sets where their premiums are ``gap`` apart?
        None when no quote set settles it (or two of them disagree)."""
        found = {
            prices[first] < prices[second] for prices in self.premiums.values()
            if first in prices and second in prices and abs(prices[first] - prices[second]) == round(gap)
            and prices[first] != prices[second]
        }
        return found.pop() if len(found) == 1 else None


# --------------------------------------------------------------------------
# Words the rules look for
# --------------------------------------------------------------------------


def _rx(*patterns: str) -> re.Pattern[str]:
    return re.compile("|".join(f"(?:{p})" for p in patterns), re.I)


_MORE = (r"more\s+expensive|more\s+costly|more|higher|costlier|pricier|steeper|extra|dearer|up|above|zyada|jyada|mehenga|"
         r"mehnga|mehengi|badh\w*")
_LESS = r"less\s+expensive|less\s+costly|less|lower|cheaper|down|off|below|kam|sasta|sasti|ghat\w*"
_AFTER_UP = re.compile(rf"\s*(?:{_MORE})\b", re.I)
_AFTER_DOWN = re.compile(rf"\s*(?:{_LESS})\b", re.I)
_BEFORE_UP = re.compile(
    r"\b(?:up|increased|rose|risen|higher|more|gone up|went up|badha|badhi|zyada|jyada)\s+(?:by\s+)?(?:₹|rs\.?\s*)?$", re.I
)
_BEFORE_DOWN = re.compile(
    r"\b(?:down|decreased|fell|fallen|lower|less|dropped|reduced|cheaper|gone down|went down|ghata|ghati|kam)\s+(?:by\s+)?"
    r"(?:₹|rs\.?\s*)?$", re.I,
)
_AFTER_GAP = re.compile(
    rf"\s*(?:\([^)]*\)\s*)?(?:{_MORE}|{_LESS}|ka\s+(?:farak|fark|antar|difference)|ki\s+bachat|(?:price\s+)?(?:gap|difference)\s+between)\b",
    re.I,
)
# RR-112: "A and B differ by ₹x", "a ₹x difference between A and B"
_DIFFER_BY = re.compile(r"\s+(?:differ|vary|are\s+apart)\s+(?:only\s+|just\s+)?by\s+(?:only\s+|just\s+|about\s+)?", re.I)
_GAP_BETWEEN = re.compile(r"\s*(?:price\s+)?(?:gap|difference)\s+between\s+(?:the\s+)?", re.I)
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
    r"you|pay|pays|paying|in|charges?|priced|quoted|works|turns)\b|\s*[:,(\-–—=])*\s*", re.I,
)
# The same after the figure: "₹9,849 with SBI General", "₹14,948 (SBI General)", "₹14,948 from SBI General".
_LINK_AFTER = re.compile(r"\s*(?:\([^)]*\)\s*)?(?:with|from|for|at|by)\s+(?:the\s+)?", re.I)  # "(sample figure)" may stand between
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
# "more than last year", "pichhle saal se zyada": last year is what this year is set against, not the subject
_THAN_LAST_YEAR = _rx(r"\b(?:than|from|against|over|compared\s+(?:with|to)|versus|vs\.?|as)\s+(?:the\s+)?(?:last\s+year|previous|earlier)",
                      r"\bpichh?l[ei]\s+(?:saal|baar)(?:\s*\([^)]*\))?\s+se\b")
_THIS_YEAR = _rx(r"\bthis\s+year\b", r"\bis\s+saal\b", r"\bis\s+baar\b", r"\bnow\b")
# "₹x last year", "last year: ₹x", "this year's premium is ₹x": which year a figure is said to be of
_LAST_YEAR_BEFORE = re.compile(
    r"\b(?:last\s+year(?:['’]s)?|pichh?le\s+saal(?:\s+k[aei])?)\s*(?:(?:premium|price|total|figure|you\s+paid)\s+)?"
    r"(?:was|were|is|of|:|tha|thi)?\s*$", re.I,
)
_LAST_YEAR_AFTER = re.compile(r"\s*(?:\([^)]*\)\s*)?(?:last\s+year|pichh?le\s+saal)\b", re.I)
_THIS_YEAR_BEFORE = re.compile(
    r"\b(?:this\s+year(?:['’]s)?|is\s+saal(?:\s+k[aei])?|is\s+baar|(?:is|are)\s+now)\s*(?:(?:premium|price|total|figure|you\s+pay)\s+)?"
    r"(?:is|are|of|:|hai)?\s*$", re.I,
)
_THIS_YEAR_AFTER = re.compile(r"\s*(?:\([^)]*\)\s*)?(?:this\s+year|is\s+saal|is\s+baar|now)\b", re.I)
# The lines of a premium, by the words a reply uses for them
_LINE_WORDS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("own_damage", _rx(r"\bown[\s-]damage\b", r"\bOD\b")),
    ("ncb_discount", _rx(r"\bbonus\b", r"\bncb\b", r"\bno[\s-]claims?\b")),
    ("addons", _rx(r"\badd[\s-]?ons?\b")),
    ("zero_dep", _rx(r"\bzero[\s-]*dep\w*", r"\bnil[\s-]*dep\w*")),
    ("roadside_assistance", _rx(r"\broadside\b", r"\brsa\b")),
    ("engine_protect", _rx(r"\bengine\s+protect\w*")),
    ("consumables", _rx(r"\bconsumables?\b")),
    ("third_party", _rx(r"\bthird[\s-]*party\b", r"\btp\b")),
    ("gst", _rx(r"\bgst\b", r"\btax(?:es)?\b")),
    ("net", _rx(r"\bnet\b")),
)
_GST_ASIDE = _rx(r"\b(?:before|excluding|without|plus|including|incl\.?|with|after|ex)[\s-]+gst\b", r"\bgst\s+(?:se\s+pehle|extra|alag|"
                 r"is\s+added|added|included|shaamil|ke\s+saath|ke\s+bina)\b", r"\+\s*gst\b", r"\(gst[^)]*\)")
_ADDON_KEYS = {"zero_dep", "roadside_assistance", "engine_protect", "consumables"}
# "<label> [on / for / with <somebody>] is": the words that say what the next figure is
_IS = (r"(?:\s+(?:on|for|with|of|in|at)\s+[^.;:,₹\d]{1,30}?)?\s*(?:\bis\b|\bwas\b|\bare\b|\bcomes\s+to\b|\bstands\s+at\b|:|\bhai\b)"
       r"\s*(?:only\s+|just\s+)?$")
_CALLED: tuple[tuple[str, re.Pattern[str], Any], ...] = (
    ("a share of claims paid",
     re.compile(r"\b(?:share\s+of\s+claims(?:\s+paid)?|claims?[\s-]paid(?:\s+share)?|claims?[\s-]settlement(?:\s+ratio)?)" + _IS, re.I),
     lambda source, ledger: source.field == "claims_paid"),
    ("an insured value",
     re.compile(r"\b(?:insured\s+(?:declared\s+)?value|idv|sum\s+insured)" + _IS, re.I),
     lambda source, ledger: source.topic == "idv"),
    ("a tax",
     re.compile(r"\b(?:total\s+)?(?:tax|gst)" + _IS, re.I),
     lambda source, ledger: "gst" in _line_keys(source, ledger) or source.kind != "amount"),
)
# What a count is a count of, by the word after it
_COUNT_OF: tuple[tuple[re.Pattern[str], tuple[str, ...]], ...] = (
    (re.compile(r"\s*(?:\+\s*)?(?:cashless\s+|network\s+|partner\s+)?(?:garages?|workshops?)\b", re.I), ("garages",)),
    (re.compile(r"\s*(?:of\s+(?:the\s+)?(?:\d+\s+)?)?(?:insurers?|insurance\s+companies|companies)\b", re.I),
     ("answered", "panel_size", "number of items", "unanswered")),
    (re.compile(r"\s*claims?\b(?!\s+paid)", re.I), ("claims_in_term",)),
)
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
_IDV = _rx(r"\binsured\s+(?:declared\s+)?value\b", r"\bidv\b", r"\bsum\s+insured\b", r"\binsured\s+for\b")
_AT_RENEWAL = _rx(r"\b(?:at|on|upon|after|from|for)\s+(?:this\s+|the\s+|your\s+)?renewal\b",
                  r"\brenewal\s+(?:par|pe|ke\s+baad|ke\s+time|mein|ke\s+liye)\b",
                  r"\b(?:new|renewed)\s+policy\b", r"\bnayi\s+policy\b",
                  # "your renewal insured value", "the renewal bonus"
                  r"\brenewal\s+(?:insured\s+(?:declared\s+)?value|idv|sum\s+insured|no[\s-]claims?[\s-]bonus|ncb|bonus)\b",
                  # the renewal time in other words: "next year", "for the coming year", "once you renew", "agle saal"
                  r"\b(?:next|coming|upcoming|following)\s+(?:policy\s+)?(?:year|term|period)\b", r"\bagle\s+saal\b",
                  r"\b(?:once|when|after)\s+you\s+renew\b", r"\bupcoming\s+(?:policy|renewal)\b",
                  # "it is already in these prices": the prices on the card are the renewal prices
                  r"\b(?:these|the\s+renewal|renewal|the\s+new)\s+(?:prices?|quotes?|premiums?)\b",
                  r"\b(?:the|all(?:\s+\w+)?)\s+(?:prices?|quotes?)\s+(?:already\s+|above\s+|shown\s+|here\s+)?(?:include|apply|use|reflect|carry)\b",
                  r"\bnew\s+(?:insured\s+(?:declared\s+)?value|idv|sum\s+insured|no[\s-]claims?[\s-]bonus|ncb|bonus)\b",
                  r"\b(?:upon|on|when|after)\s+renewing\b", r"\brenew\s+kar(?:ne|ke)\s+(?:par|pe|ke\s+baad)\b",
                  r"\bwill\s+be\b", r"\bhog[ai]\b", r"\bgoing\s+forward\b", r"\bfrom\s+now\s+on\b")
_THIRD_PARTY = re.compile(r"\bthird[\s-]*party\b|\btp\b", re.I)
_RENEWAL_BONUS_FIELDS = ("ncb_percent_at_renewal", "new_ncb_percent")
_NOW = _rx(r"\bnow\b", r"\btoday\b", r"\bcurrently\b", r"\bat\s+present\b", r"\babhi\b", r"\bfilhaal\b", r"\baaj\b",
           r"\b(?:current|expiring|existing|present|ending)\s+policy\b", r"\bpolicy\s+that\s+is\s+(?:ending|expiring)\b",
           r"\bthis\s+year['’]s\s+policy\b", r"\bat\s+the\s+moment\b", r"\bpresently\b", r"\bright\s+now\b",
           r"\bpolicy\s+you\s+(?:hold|have)\b",
           r"\bmaujooda\b", r"\bis\s+saal\b", r"\blast\s+year\b", r"\bpichh?le\s+saal\b", r"\buntil\s+now\b", r"\bso\s+far\b",
           r"\bcurrent\s+(?:no[\s-]claim[\s-]bonus|ncb|bonus|insured\s+value|idv)\b")
# For a figure stated by reference the nearer word decides, and what the policy "was" is the expiring one.
_EARLIER = _rx(r"\bwas\b", r"\bwere\b", r"\bearlier\b", r"\bso\s+far\b", r"\blast\s+year\b", r"\bpichh?le\s+saal\b",
               r"\bth[ai]\b", r"\bpehle\b", r"\buntil\s+now\b", r"\bthis\s+(?:policy\s+)?year\b", r"\bis\s+saal\b",
               r"\b(?:up|down)\s+from\b")
_CLAUSE = re.compile(r"[,;()]|\s(?:and|aur|but|lekin|while|whereas|jabki|-|–|—)\s", re.I)
_MOVES = _rx(r"\bfrom\b", r"\bse\b", r"\bearlier\b", r"\bbefore\b",
             r"\bup\b", r"\bdown\b", r"\brises?\b", r"\bdrops?\b", r"\bgoes\b", r"\bgo\b",
             r"\bbadh\w*", r"\bghat\w*", r"\bagainst\b", r"\bcompared\b", r"\binstead\b", r"\bjagah\b")
_ENDS = _rx(r"\bends?\b", r"\bending\b", r"\bended\b", r"\bexpir\w+", r"\bend\s+date\b", r"\bkhatam\b", r"\blapses?\b")
_STARTS = _rx(r"\bstarts?\b", r"\bstarting\b", r"\bstarted\b", r"\bbegins?\b", r"\bbeginning\b", r"\bfrom\b", r"\bshuru\b",
              r"\bse\b", r"\bstart\s+date\b")
_HOLD_FIELDS = {"price_held_until", "link_expires_at"}
_HELD_UNTIL = _rx(r"\bheld\b", r"\bhold\b", r"\bholds\b", r"\bhold\s+par\b")
_NEW_POLICY = _rx(r"\bnew\b", r"\brenewed\b", r"\bnext\b", r"\bwould\b", r"\bwill\b", r"\bnayi\b", r"\bagl[aei]\b")
_START_FIELDS = {"period_start", "start_date"}
_END_FIELDS = {"end_date", "policy_end_date", "period_end", "expiry_date"}
_TIME_UNIT = re.compile(
    r"\s*-?\s*(?:(?P<day>days?|din)|(?P<week>weeks?|haft[ae])|(?P<month>months?|mahin[ae])|(?P<year>years?|yrs?|saal)"
    r"|(?P<hour>hours?|hrs?|ghant[ae])|(?P<minute>minutes?|mins?))(?![A-Za-z])", re.I,
)

_RANKINGS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("lowest", _rx(r"\bcheapest\b", r"\blowest(?!\s+(?:share|claims?|number|count|garage|network))(?:[\s-]+(?:premium|price|priced|cost|quote|rate))?\b",
                   r"\bleast\s+expensive\b", r"\bcosts?\s+(?:the\s+)?least\b",
                   r"\bmost\s+affordable\b", r"\bsabse\s+sast[ai]\b", r"\bsabse\s+kam(?:\s+(?:premium|price|daam|keemat))?\b",
                   r"\b(?:premium|price)\s+(?:is\s+|hai\s+)?sabse\s+kam\b",
                   # RR-117: "number one on price", "comes first on price"
                   r"\b(?:number\s+one|no\.?\s*1|#\s?1|first|top)\s+(?:on|for|in\s+terms\s+of)\s+(?:the\s+)?(?:price|premium|cost)\b")),
    ("most expensive", _rx(r"\bmost\s+expensive\b", r"\bcostliest\b", r"\bpriciest\b", r"\bdearest\b",
                           r"\b(?:last|bottom)\s+(?:on|for|in\s+terms\s+of)\s+(?:the\s+)?(?:price|premium|cost)\b",
                           r"\bhighest\s+(?:premium|price|priced|cost|quote)\b", r"\bsabse\s+meh(?:e)?ng[ai]\b",
                           r"\bsabse\s+zyada\s+(?:premium|price)\b")),
    ("highest share of claims paid", _rx(r"\bhighest\s+(?:share\s+of\s+)?claims?[\s-]paid(?:\s+share)?\b", r"\bhighest\s+share\b",
                                         r"\bhighest\s+claims?[\s-]settlement\b", r"\bmost\s+claims\s+paid\b",
                                         r"\bsabse\s+zyada\s+(?:share|claims?)\b",
                                         r"\b(?:claims?[\s-]paid(?:\s+share)?|share\s+of\s+claims\s+paid)\s+is\s+the\s+highest\b",
                                         r"\b(?:pays|paid|settles|settled)\s+the\s+most\s+claims\b",
                                         # RR-117: "fewest claims rejected", "number one for claims paid"
                                         r"\b(?:fewest|least)\s+(?:claims?\s+)?(?:rejected|rejections|denied|turned\s+down)\b",
                                         r"\b(?:rejects|denies|turns\s+down)\s+the\s+(?:fewest|least)\s+claims\b",
                                         r"\b(?:number\s+one|no\.?\s*1|#\s?1|first|top)\s+(?:on|for|in)\s+(?:the\s+)?"
                                         r"(?:share\s+of\s+)?claims?(?:[\s-]paid|\s+settle\w*)?\b")),
    ("largest garage network", _rx(r"\b(?:largest|biggest|widest)\s+(?:garage\s+|cashless\s+|workshop\s+)?network\b",
                                   r"\bmost\s+garages\b", r"\bsabse\s+bad[ai]\s+(?:garage\s+)?network\b",
                                   r"\bsabse\s+zyada\s+garages?\b",
                                   r"\bnetwork\s+is\s+the\s+(?:largest|biggest|widest)\b",
                                   r"\bnetwork\s+sabse\s+bad[ai]\b")),
    # gate round 8: "New India sits at the bottom on claims paid" is read against the shares of claims paid
    ("lowest share of claims paid (bottom)", _rx(
        r"\b(?:(?:at\s+the\s+)?bottom|last)\s+(?:on|for|in)\s+(?:the\s+)?(?:share\s+of\s+)?claims?(?:[\s-]paid|\s+settle\w*)?\b")),
    # RR-117: "Bajaj Allianz is the highest." names no figure: it must be the highest premium or the highest share
    ("highest (premium or share of claims paid)", _rx(
        r"\bthe\s+highest\b(?!\s+(?:share|claims?|premium|price|priced|cost|quote|number|count|garage|network|bonus|ncb|"
        r"insured|idv|of\s+the\s+(?:claims|share)|rate)\b)")),
)
_ORDINAL_RANK = _rx(
    r"\b(?:second|third|fourth|fifth|2nd|3rd|4th|5th|next|doosr[aie]|dusr[aie]|teesr[aie]|tisr[aie])[\s-]+"
    r"(?:lowest|cheapest|highest|largest|biggest|costliest|most\s+expensive|least\s+expensive|sabse)\b",
    # the tools rank the highest share of claims paid and the largest network, never the lowest or the smallest
    r"\b(?:lowest|smallest|worst)\s+(?:share\s+of\s+claims(?:\s+paid)?|claims?[\s-]paid(?:\s+share)?)\b",
    r"\b(?:fewest|least)\s+garages\b", r"\bsmallest\s+(?:garage\s+|cashless\s+)?network\b",
)
_PLURAL_AFTER = re.compile(r"s\b|\s+(?:premiums|prices|ones|quotes|options|three|two|four)\b", re.I)
_PLURAL_BEFORE = re.compile(
    r"\b(?:two|three|four|five|few|several|all|both|[2-9]|do|teen|chaa?r|paa?nch|sabhi|saare|dono)\s+(?:the\s+)?$", re.I
)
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
# "the cheapest ... turns out to be A" is read where nothing between the ranking and the name says otherwise
_RANK_AS_REFERENCE = re.compile(
    r"\b(?:than|above|over|below|under|from|against|versus|vs\.?|to|beyond|and|or)\s+(?:the\s+|a\s+|its\s+|their\s+)?$", re.I
)
_RANK_SE = re.compile(r"\s*(?:\([^)]*\)\s*)?se\b", re.I)  # "sabse kam premium se ₹560 zyada"
_SETS_APART = _rx(r"\bthan\b", r"\bagainst\b", r"\bversus\b", r"\bvs\.?(?!\w)", r"\bcompared\b", r"\bunlike\b", r"\bwhile\b",
                  r"\bwhereas\b", r"\bbut\b", r"\bse\b", r"\bke\s+mukable\b", r"\blekin\b", r"\bjabki\b", r"\bnot\b",
                  r"n't\b", r"\bnahi\b", r"\bnahin\b", r"\binstead\b", r"\bbehind\b", r"\bafter\b", r"\bbefore\b")
_SUPPOSES = _rx(r"\bif\b", r"\bwhether\b", r"\bagar\b", r"\bwant\w*", r"\bchah\w*", r"\bneed\w*", r"\blooking\s+for\b",
                r"\bprefer\w*", r"\bcare\s+about\b")
_LOWEST = _rx(r"\bcheapest\b", r"\blowest(?:[\s-]+(?:premium|price|priced|cost|quote|rate))?\b", r"\bleast\s+expensive\b",
              r"\bsabse\s+sast[ai]\b", r"\bsabse\s+kam(?:\s+(?:premium|price|daam|keemat))?\b")
_CASHLESS = re.compile(r"\bcashless\b(?!\s+(?:garages?|network|claims?|means)\b)(?!\s+(?:\w+\s+){0,2}network)", re.I)
# "With A you lose cashless", "with A you give up cashless": said of A, it denies the tie-up
_LOSES = _rx(r"\blos(?:e|es|ing|t)\b", r"\bgiv(?:e|es|ing)\s+up\b", r"\bforgo\w*", r"\bno\s+longer\b", r"\bforfeit\w*",
             r"\bmiss(?:es|ing)?\s+out\b", r"\bwon['’]?t\s+(?:have|get)\b", r"\bkho\s+d\w+", r"\bchhod\w*")
_SUBJECT_GAP = re.compile(r"[^,;:()]{0,70}")
_JOINS = _rx(r"\band\b", r"\bbut\b", r"\byet\b", r"\bwhile\b", r"\bthough\b", r"\balthough\b", r"\bwhereas\b",
             r"\bthan\b", r"\baur\b", r"\blekin\b", r"\bmagar\b", r"\bjabki\b")
_CHAIN = re.compile(r"\s*(?:,|and|aur|&|nor|or|,\s*and|,\s*aur|,\s*nor|,\s*or)\s*", re.I)
_NEITHER = re.compile(r"\b(?:neither|none\s+of|na\s+toh?|na|except|other\s+than|apart\s+from|barring|but\s+not)\s*$", re.I)
# Words that turn a sentence without denying what it says of its own subject: "Only A is cashless", "Unlike B, A is"
_TURNS_ONLY = _rx(r"\bbut\b", r"\blekin\b", r"\bonly\b", r"\bsirf\b", r"\bunlike\b", r"\binstead\b", r"\brather\b",
                  r"\bhowever\b", r"\bthough\b", r"\balthough\b", r"\bwhile\b", r"\bwhereas\b")
_WITH_NAME = re.compile(
    r"[^.;:,?]{0,70}?\b(?:with|through|ke\s+saath|"
    # RR-111: "You keep cashless if you switch to SBI General", "... if you pick SBI General"
    r"(?:switch(?:es|ing)?|mov(?:e|es|ing)|go(?:es|ing)?|chang(?:e|es|ing)|shift(?:s|ing)?)\s+(?:over\s+)?to|"
    r"pick(?:s|ing)?|choos(?:e|es|ing)|opt(?:s|ing)?\s+for)\s+(?:the\s+)?", re.I,
)
# RR-111: "a tie-up with your dealer" says the same as "cashless at your dealer's workshop"
_CASHLESS_ANY = re.compile(
    r"\bcashless\b(?!\s+(?:garages?|network|claims?|means)\b)(?!\s+(?:\w+\s+){0,2}network)"
    r"|\btie[\s-]?ups?\b(?=[^.;]{0,30}\bdealer)|\bdealer\b[^.;]{0,25}?\btie[\s-]?ups?\b", re.I,
)
# RR-111: the shapes of a list item and of a clause that hangs on the name: "SBI General: cashless ...",
# "- SBI General (₹14,948, cashless ...)", "SBI General, which is cashless ...", "SBI General is cheaper and cashless"
_LIST_GAP = re.compile(
    r"[*_]*\s*(?:\([^()]{0,80}\)\s*|\[[^\[\]]{0,80}\]\s*)?[*_]*\s*(?:[:(–—]|-(?=\s))[^:();]{0,90}"
)  # "SBI General (₹14,948): ...", "**SBI General**: ...", "SBI General [₹14,948]: ..."  # "SBI General (₹14,948): ..."
_ITEM_BREAK = re.compile(r",|\b(?:and|but|lekin|yet)\b", re.I)
_ALONGSIDE = re.compile(
    r"\s*[,(—–-]\s*(?:just\s+|exactly\s+|much\s+|very\s+much\s+)?(?:(?P<unlike>unlike)|like|just\s+as|as\s+well\s+as|along\s+with|together\s+with|same\s+as|"
    r"similar\s+to|as\s+with)\s+(?:the\s+)?", re.I,
)
# what follows the aside: "SBI General (like HDFC ERGO) is", "... — like HDFC ERGO — is", ", like HDFC ERGO, offers",
# ", like HDFC ERGO, are both"
_ALONGSIDE_TAIL = re.compile(
    r"\s*[,)—–-]\s*,?\s*(?:(?:is|are|hai|hain)\s+)?(?:also\s+|still\s+|too\s+|both\s+)*(?:not\s+)?"
    r"(?:(?:offers?|has|have|gives?|provides?|supports?|works?|lets\s+you(?:\s+\w+)?)\s+)?", re.I,
)
_RELATIVE_GAP = re.compile(r"\s*,\s*(?:which|that|who)\b[^,;:()]{0,50}", re.I)
_AND_GAP = re.compile(r"[^,;:()]{0,70}\b(?:and|aur|but|lekin|yet)\s+(?:(?:is|are|also|still|hai)\s+)*(?:not\s+|no\s+|non[\s-]?)?$", re.I)
_SET_AGAINST_NAME = re.compile(
    r"\b(?:than|against|over|versus|vs\.?|compared\s+(?:with|to)|se)\s+(?:the\s+|your\s+)?(?:current\s+)?$", re.I,
)
_MISSING = _rx(r"\bmissing\b", r"\bnot\s+available\b", r"\bunavailable\b", r"\bnot\s+offered\b", r"\bnahi\b")
_SAME_CLAUSE = r"(?:(?!\band\b|\bbut\b|\baur\b)[^.;:?,])"
_ALL_CASHLESS = re.compile(
    r"\b(?:all\s+(?:the\s+|ten\s+|10\s+)?insurers|every\s+insurer|each\s+insurer|sabhi\s+insurers?|saare\s+insurers?)\b"
    + _SAME_CLAUSE + r"{0,40}\b(?:is|are|hain)\s+cashless\b|\b(?:all\s+(?:the\s+|ten\s+|10\s+)?insurers|every\s+insurer|"
    r"sabhi\s+insurers?)\b" + _SAME_CLAUSE + r"{0,60}\bcashless\s+h(?:ai|ain)\b", re.I,
)
_NONE_CASHLESS = re.compile(
    r"\b(?:no\s+insurer|none\s+of\s+the\s+(?:ten\s+|10\s+)?insurers|not\s+one\s+insurer|koi\s+(?:bhi\s+)?insurer)\b"
    + _SAME_CLAUSE + r"{0,50}\bcashless\b", re.I,
)
_HOW_MANY_CASHLESS = re.compile(
    r"\b(?P<n>\d+|two|three|four|five|six|seven|eight|nine|ten)\s+(?:of\s+(?:them|the\s+(?:ten|10)(?:\s+insurers)?)|insurers?|"
    r"insurance\s+companies)\s+(?:on\s+the\s+(?:panel|list)\s+)?"
    # RR-111: "There are 10 insurers cashless ...", "3 insurers have a tie-up ...", "6 insurers are not cashless"
    r"(?:(?:is|are)\s+(?P<not>not\s+)?|(?:have|has|offer)\s+(?:a\s+)?)?(?:cashless|tie[\s-]?ups?)\b", re.I,
)
_HOW_MANY_ON_CARD = re.compile(
    r"\b(?P<n>\d+|one|two|three|four|five|six)\s+of\s+the\s+(?P<m>\d+|two|three|four|five|six)\s+(?:options\s+|insurers\s+)?"
    r"(?:on\s+(?:the|your)\s+(?:price\s+)?card|shown|listed)\s+(?:(?:is|are)\s+(?P<not>not\s+)?|(?:have|has)\s+(?:a\s+)?)"
    r"(?:cashless|tie[\s-]?ups?)\b", re.I,
)
_NONE_OF_GROUP = re.compile(
    r"\b(?:none\s+of\s+(?:them|these|those|the\s+(?:options|insurers|quotes|\w+\s+on\s+the\s+(?:price\s+)?card))|"
    r"neither\s+of\s+(?:them|these|those|the\s+two))\b" + _SAME_CLAUSE + r"{0,40}\b(?:cashless|tie[\s-]?ups?)\b", re.I,
)
_ALL_ON_CARD = re.compile(
    r"\b(?:all|sabhi|saare)\s+(?:of\s+)?(?:the\s+)?(?:(?P<n>\d+|two|three|four|five|six|seven|eight|nine|ten)\s+)?"
    r"(?:insurers?|options|of\s+them|quotes)?\b" + _SAME_CLAUSE + r"{0,40}?\b(?:(?:is|are|hain)\s+cashless|"
    r"ha(?:ve|s)\s+(?:a\s+)?(?:cashless|tie[\s-]?ups?)|offer\s+cashless)\b", re.I,
)
_CARD_SCOPE = _rx(r"\b(?:price\s+)?card\b", r"\bshortlist\b", r"\bshown\b", r"\blisted\b", r"\boptions\b")
_NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
_SET_ASIDE = re.compile(r"\b(?:unlike|compared\s+(?:with|to)|as\s+opposed\s+to|in\s+contrast\s+to|besides|than)\s+(?:the\s+)?$", re.I)
_CLAUSE_END = re.compile(r"[,;:]|\s(?:but|lekin|while|whereas|though|although|jabki)\s", re.I)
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
# "your current insurer" with no name beside it stands for the insurer on the record
_SET_ASIDE_CURRENT = re.compile(
    r"\b(?:compared\s+(?:with|to)|against|versus|vs\.?|unlike|than|from|over|above|below|beyond|like|besides)\s+"
    r"(?:(?:your|the|aapk[aei])\s+)?$", re.I,
)
# "you are currently insured with A", "your existing policy is with A"
_INSURED_WITH = re.compile(r"\b(?:insured|covered)\s+(?:with|by)\s+(?:the\s+)?$", re.I)
_POLICY_IS_WITH = re.compile(
    r"\b(?:your|aapk[aei])\s+(?:current\s+|existing\s+|present\s+|expiring\s+|maujooda\s+)?policy\s+(?:today\s+|now\s+|abhi\s+)?"
    r"(?:is|hai)\s+(?:currently\s+|now\s+|still\s+)?(?:with|from|by|a|an)\s+(?:the\s+)?$", re.I,
)
# RR-120: "HDFC ERGO stays on the card, since it's your current insurer", "..., which is your current insurer",
# "kyunki woh aapka current insurer hai": said of the name before the pronoun
_IT_IS_CURRENT = re.compile(
    r"\b(?:it|this\s+one|that\s+one|that|which|who|they)\s*(?:'s|’s|\s+is|\s+are|\s+was|\s+remains)\s+"
    r"(?:still\s+|also\s+|actually\s+|already\s+)?(?:your|the)\s+(?:current|existing|present)\s+insurer\b"
    r"|\b(?:woh|wo|yeh|ye|yahi|wahi)\s+(?:hi\s+)?aapk[aei]\s+(?:current|maujooda|existing)\s+insurer\b", re.I,
)
_AFTER_THE_CHOICE = re.compile(
    r"\b(?:once|when|after|as\s+soon\s+as|from|by\s+the\s+time|thanks|paid|pay|payment|issued|received|chose|chosen|"
    r"renewed|switched)\b", re.I,
)
_DONE = re.compile(r"\b(?:payment|premium)\s+(?:is|was|has\s+been)\s+(?:received|done|made|complete)\b"
                   r"|\bpolicy\s+(?:is|was|has\s+been)\s+issued\b", re.I)
_SWITCH_MOMENT = re.compile(
    r"^\W*(?:once|after|as\s+soon\s+as|when)\s+(?:you(?:'ve|\s+have)?\s+|the\s+|your\s+)?(?:pay|paid|switch|switched|renew|renewed|"
    r"move|moved|choose|chose|payment|switch|renewal|new\s+policy|policy\s+is\s+issued)\b", re.I,
)
_IS_NOT_CURRENT = re.compile(
    r"\s+(?:is\s+not|isn['’]t|is\s+no\s+longer)\s+(?:(?:your|the)\s+(?:current|existing|present)\s+insurer|"
    r"(?:currently|now|presently)\s+(?:your|the)\s+insurer|your\s+(?:own\s+)?insurer)\b"
    # "HDFC ERGO isn't currently the insurer with the lowest premium": "the insurer ..." starts a description, not the role
    r"(?!\s+(?:with|that|which|who|whose|offering|costing|for|to|on|in|of|among)\b)", re.I,
)
_NOT_WITH = re.compile(
    r"\b(?:you(?:'re|’re|\s+are)\s+(?:not|no\s+longer)|you\s+aren['’]t)\s+(?:currently\s+|now\s+)?(?:insured\s+)?with\s+(?:the\s+)?$"
    # "Your current insurer isn't HDFC ERGO"
    r"|\byour\s+(?:current|existing|present)\s+insurer\s+(?:is\s+not|isn['’]t|is\s+no\s+longer)\s+$"
    # "Your insurer right now isn't HDFC ERGO", "Your insurer today is not HDFC ERGO"
    r"|\byour\s+insurer\s+(?:(?:right\s+now|now|today|currently|at\s+the\s+moment|at\s+present)\s+)?(?:is\s+not|isn['’]t|is\s+no\s+longer)\s+$"
    # "Your policy is not with HDFC ERGO", "You've never been with HDFC ERGO"
    r"|\byour\s+(?:current\s+|existing\s+)?policy\s+(?:is\s+not|isn['’]t|is\s+no\s+longer)\s+(?:with|from)\s+(?:the\s+)?$"
    r"|\byou(?:'ve|’ve|\s+have)\s+never\s+been\s+(?:insured\s+)?with\s+(?:the\s+)?$",
    re.I,
)
_HI_CURRENT_IS = re.compile(
    r"\baapk[aei]\s+(?:abhi\s+k[aei]|abhi\s+wal[aei]|filhaal\s+k[aei]|maujooda|current|existing)\s+insurer\s+(?:hai\s+)?$", re.I,
)
_YOU_ARE_WITH = re.compile(r"\byou(?:'ve|’ve|\s+have)\s+(?P<been>been)\s+(?:insured\s+)?with\s+(?:the\s+)?$|\byou(?:'re|’re|\s+are)\s+(?:currently\s+|now\s+|already\s+|still\s+)?(?:insured\s+)?with\s+(?:the\s+)?$", re.I)
_CURRENT_ALIAS = re.compile(r"\b(?:(?:your|the|aapk[aei])\s+)?(?:current|existing|present|maujooda)\s+(?:insurer|one|company)\b", re.I)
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
# "The cheapest is <Name>", "Lowest premium: <Name>"
_RANK_IS_STRANGER = re.compile(
    rf"\b(?i:{_PRICE_RANK}(?:\s+(?:premium|price|option|one|insurer|quote|here|overall|today|of\s+(?:these|them|all|the\s+\w+)))*"
    rf"\s*(?:is|:|,|would\s+be|will\s+be|comes|belongs\s+to|goes\s+to)\s+(?:from\s+|with\s+|at\s+)?)({_NAME})(?![A-Za-z{_MASK}])"
)
# "<Name> costs less than ...", "<Name> charges more than ..."
_STRANGER_COSTS = re.compile(
    rf"(?<![A-Za-z{_MASK}])({_NAME})(?:'s|’s)?\s+(?:costs?|charges?|is\s+priced|comes\s+in|works\s+out)\s+"
    rf"(?:₹\s?[\d,]+\s+)?(?:less|more|lower|higher|cheaper)\s+than\b"
)
# "<Name> is cashless ...", "<Name> has 16,000 garages", "<Name> quotes the lowest", "<Name> is on the panel too"
_STRANGER_DOES = re.compile(
    rf"(?<![A-Za-z{_MASK}])({_NAME})\s+(?:is\s+(?:also\s+)?cashless\b|has\s+[\d,]+\s+garages\b|(?:quotes|charges)\b|"
    r"is\s+(?:also\s+)?on\s+(?:the|this|your)\s+(?:panel|list|card)\b)"
)
# "<Name> sabse sasta hai", "<Name> ka premium sabse kam hai", "<Name> SBI General se sasta hai"
_STRANGER_SABSE = re.compile(
    rf"(?<![A-Za-z{_MASK}])({_NAME})\s+(?:(?:ka|ki|ke)\s+(?:premium|price)\s+)?(?:sabse\s+(?:sast[ai]|kam|meh(?:e)?ng[ai]|zyada|bad[ai])"
    rf"|{_MASK}+\s+se\s+(?:₹\s?[\d,]+\s+)?(?:sast[ai]|meh(?:e)?ng[ai]|kam|zyada))\b"
)
_NOT_AN_INSURER = {
    "it", "he", "she", "they", "we", "i", "you", "there", "here", "neither", "either", "both", "none", "nobody", "nothing",
    "everything", "everyone", "premium", "premiums", "price", "prices", "cover", "option", "options", "quote", "quotes",
    "today", "tomorrow", "overall", "renewing", "switching", "staying", "gst", "idv", "ncb", "bonus", "total", "net",
    "roadside", "engine", "consumables", "dep", "depreciation", "yours", "mine", "last", "next", "year", "rs", "inr",
    "payment", "policy", "insurer", "insurers", "who", "whichever", "whoever", "three", "five", "everybody", "nothing",
    "january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november",
    "december", "that's", "it's", "ria", "choosing", "paying", "online", "petrol", "diesel", "something", "anything",
    "repair", "repairs", "parts", "garages", "waiting", "delaying", "comprehensive", "cashless", "cover", "claim", "claims",
    # Hinglish words that open a sentence before "sabse sasta" or "se sasta"
    "iska", "uska", "unka", "inka", "sabka", "jiska", "kiska", "is", "us", "ye", "wo", "wahi", "yahi", "aaj", "abhi",
    "lekin", "aur", "toh", "agar", "jo", "kyunki", "isliye", "price", "sabse", "dono", "sab",
    # words that open a sentence before "is cashless", "has 16,000 garages", "quotes", "is on the card"
    "choose", "compare", "confirm", "help", "see", "talk", "change", "stop", "remind", "tap", "whatsapp", "nobody", "everyone",
    "someone", "anyone", "nothing", "everything", "each", "another", "one", "two", "four", "its", "their", "his", "her",
}
"""Words that open a sentence before "is cheaper" or "has the lowest premium" without being a name."""

# Advice in the shape of an instruction or a verdict (PRD 4.1 rule 3: information, not advice).
# Two kinds of verb. To "go with", "take", "pick" or "choose" an insurer is to prefer it; to "switch to", "stay
# with" or "renew with" one is something the owner does in the chat.
_SELECT = (r"(?:go\s+(?:with|for|in\s+for)|take|pick|opt\s+for|buy|get|choose|select|stick\s+with|settle\s+(?:on|for)|"
           r"prefer|consider|try|avoid|skip|"
           r"forget|leave|(?:don['’]?t|do\s+not|never)\s+(?:take|pick|choose|buy|go\s+(?:with|for)|switch\s+(?:to|from)|leave|drop))")
_TRANSACT = (r"(?:switch\s+to|move\s+to|stay\s+with|renew\s+with|continue\s+with|keep|go\s+ahead\s+with|book|finali[sz]e|"
             r"sign\s+up\s+(?:with|for))")
_PICK = rf"(?:{_SELECT}|{_TRANSACT})"
_OPENS = r"^[\s\-•*\"“'(]*(?:(?:so|then|just|simply|please|definitely|honestly|ok|okay|yes|well|and|now)[\s,]+)*"
# The name may stand in emphasis or quote marks: "Go for *SBI General*, ...".
_IMPERATIVE = re.compile(rf"{_OPENS}(?P<verb>{_PICK})\s+(?:the\s+|your\s+)?[*_\"“‘']*$", re.I)
# "Go for the cheapest one, SBI General, ...": the name says which one. Only after a word for the thing chosen:
# "Take your time, SBI General is ..." and "Keep your policy number handy, HDFC ERGO ..." name nothing to take.
_IMPERATIVE_NAMED = re.compile(
    rf"{_OPENS}(?P<verb>{_PICK})\s+(?:the|your)\s+(?:[\w-]+\s+){{0,3}}(?:one|option|plan|insurer|policy|choice|deal),\s+"
    rf"[*_\"“‘']*$", re.I,
)
# The same instruction after "you should", "better" or "do": "You should go for SBI General, ...". Only with a verb
# that takes an insurer: "You should get SBI General at ₹14,948 on the card" says what the owner will see.
_URGED = re.compile(
    rf"{_OPENS}(?:you\s+should|you\s+ought\s+to|you(?:'d|’d|\s+had)\s+better|better(?:\s+to)?|do)\s+"
    r"(?P<verb>go\s+(?:with|for|in\s+for)|take|pick|opt\s+for|buy|choose|select|stick\s+with|settle\s+(?:on|for)|"
    rf"{_TRANSACT})\s+(?:the\s+|your\s+)?[*_\"“‘']*$", re.I,
)
_TRANSACTS = re.compile(_TRANSACT, re.I)
_OR_ELSE = re.compile(r"\s*,?\s*or\b", re.I)  # "Stay with HDFC ERGO or switch to SBI General: the choice is yours"
_QUOTED = re.compile(r"^[\s\-•*(]*[\"“'‘]")
_GOOD = (
    r"(?:better|good|great|fine|solid|strong|stronger|excellent|nice|decent|sound|sensible|reasonable|smart|smarter|wise|"
    r"wiser|safe|safer|obvious|preferable|superior|suitable|"
    r"right(?!\s+(?:there|here|now|below|above|next|after|before|on|at|under|beside|away|up)\b)|"
    r"worth\s+(?:it|taking|choosing|considering|a\s+look)|risky|bad|poor|weak|worse|unsafe|unreliable|overpriced)"
)
_KIND_OF_PICK = r"(?:choice|option|pick|bet|buy|deal|one|fit|match|idea|way)"
_VERDICT = rf"{_GOOD}\s+{_KIND_OF_PICK}"
# "A is better", "A is a good option", "A is clearly the right choice", "A looks like the better one"
_IS_GOOD = re.compile(
    rf"(?:'s|’s)?\s+(?:is|would\s+be|will\s+be|looks|looks\s+like|seems|seems\s+like|remains|feels(?:\s+like)?)\s+"
    rf"(?:(?:clearly|probably|definitely|certainly|simply|overall|still|also|really|quite|very|much|far|pretty|slightly|"
    rf"a\s+bit)\s+)*(?:(?:the|a|an|your)\s+)?(?:(?:much|far|very|really|pretty|quite)\s+)?{_GOOD}\b(?:\s+{_KIND_OF_PICK}\b)?",
    re.I,
)
# "A makes the most sense", "A suits you", "A works for you", "A is the one for you"
_MAKES_SENSE = re.compile(
    r"(?:'s|’s)?\s+(?:(?:would|will|should|might|may|could)\s+)?(?:makes?|made)\s+(?:(?:the\s+)?most|more|good|a\s+lot\s+of|"
    r"perfect|better|complete|total)?\s*sense\b", re.I,
)
_SUITS = re.compile(
    r"(?:'s|’s)?\s+(?:(?:would|will|should|might|may|could)\s+)?(?:suits?|fits?|works?(?:\s+(?:well|better))?\s+for|"
    r"is\s+(?:made\s+|meant\s+)?for|is\s+the\s+one(?:\s+for)?|matches)\s+(?:you|your\s+needs?|aap\w*)\b", re.I,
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
# The same with the attribute first: "On price, SBI General is the better one", "Price-wise, ...", "For cashless at
# your dealer's workshop, HDFC ERGO is the better one", with or without the pair it is said of ("On price, between
# A and B, ..."). Nothing else may stand before the name, and the verdict must end the clause.
_LEAD_PAIR = r"(?:(?:of|between|among|out\s+of)\s+(?P<{}>[^,;:]{{3,80}}),\s*)"
_LEADS_ON = re.compile(
    rf"{_OPENS}{_LEAD_PAIR.format('first')}?(?:(?P<price>{_ON}\s+(?:the\s+)?(?:price|premium|cost)(?:\s+alone)?|price-?wise)"
    rf"|(?P<cashless>{_ON}\s+(?:a\s+)?cashless\b[^,;:]*?))\s*,?\s*{_LEAD_PAIR.format('second')}?$", re.I,
)
_THE_TWO = _rx(r"\b(?:the|these|those)\s+(?:two|three|four)\b", r"\b(?:them|both)\b")
_SENTENCE_ENDS = re.compile(r"\s*[.!;]?\s*$")
# "Whether A is the better choice depends ...", "I can't say if A is better": the verdict is only asked about. The
# clause must still be open at the name: after "If you ask me, ..." the verdict stands on its own.
_WHETHER = re.compile(r"\b(?:whether|if)\b[^,;:]*$", re.I)
# A sentence that says HOW to do something names the tap that does it ("Switch to SBI General by tapping Choose
# SBI General"), or it is a run of steps that ends in one ("Pick SBI General on the price card, then tap Confirm and
# pay"): an instruction for the chat, not advice.
_TAPS = _rx(r"\btap(?:s|ping|ped)?\b", r"\bpress(?:es|ing|ed)?\b", r"\bbuttons?\b", r"\bclick(?:s|ing|ed)?\b", r"\bdaba\w*")
_STEPS = _rx(r"\bthen\b", r"\bphir\b", r"\buske\s+baad\b", r"\bafter\s+that\b", r"\band\s+(?:then\s+)?(?:tap|press|click)\b",
             r"\baur\b[^.;]*\b(?:daba\w*|tap)\b")
# "Take HDFC ERGO's ₹15,508 and subtract SBI General's ₹14,948", "Take SBI General: ₹14,948 including GST": a step
# of arithmetic, or an example. The thing taken is the figure, not the insurer.
_TAKE = re.compile(rf"{_OPENS}take\s+(?:the\s+)?$", re.I)
_FIGURE_NEXT = re.compile(r"(?:'s|’s)?\s*:?\s*(?:₹|rs\.?\s*|inr\s*)\d", re.I)
# The figure is the insurer's own ("...'s ₹15,508") or follows a colon ("...: ₹14,948 including GST"). A figure that
# merely stands after the name is an example or a step of arithmetic too ("Take SBI General ₹14,948 and subtract
# ..."), unless a reason to take the insurer follows it ("Take SBI General ₹14,948, it is the lowest").
_FIGURE_MARKED = re.compile(r"(?:(?:'s|’s)\s*|\s*:\s*)(?:₹|rs\.?\s*|inr\s*)\d", re.I)
_ITS_OWN = re.compile(r"(?:'s|’s)\s+\w")  # "Get SBI General's breakdown": the thing asked for is not the insurer
# ... unless it is the insurer's plan or policy, which is the insurer: "Go for SBI General's plan". Its policy number,
# its policy document and "its quote of ₹14,948" are things of their own.
_ITS_PRODUCT = re.compile(
    r"(?:'s|’s)\s+(?:own\s+)?(?:(?:plan|policy|offer|option|cover|deal|package|one)\b"
    r"(?!\s+(?:number|document|copy|pdf|papers?|certificate|wording|details?|terms|schedule|of)\b)|quote\b(?=\s*(?:[,.!]|$)))",
    re.I,
)
# A reason given for the instruction: "..., it has the lowest premium", "..., it is cheaper", "..., you keep
# cashless", "... because it costs less", "..., sabse sasta hai". With one, the sentence says why to take the
# insurer, whatever tap it names after that. The clause must say what is good about the insurer: "..., which opens
# the summary", "..., it is the first row" and "...: its premium is ₹14,948" are about the tap, the row and the price.
_VALUE = (r"(?:lowest|cheapest|cheaper|cheap|lower|least|less|best|better|cashless|saves?|saving|savings|affordable|"
          r"safest|safer|reliable|trusted|popular)")
_REASON = _rx(
    rf"[,;:(–—-]\s*(?:and\s+|as\s+|because\s+|since\s+)?(?:it|that|which|this\s+one|they|it(?:'s|’s)|that(?:'s|’s)|its)\b"
    rf"[^,;:.()]{{0,40}}?\b{_VALUE}\b",
    rf"\b(?:because|since|as)\s+(?:it|its|it(?:'s|’s)|they|that|you)\b[^,;:.()]{{0,40}}?\b{_VALUE}\b",
    r"[,;:(–—-]\s*you\s+(?:keep|save|get\s+(?:cashless|the\s+lowest)|pay\s+(?:less|the\s+least|only))\b",
    rf"[,;:(–—-]\s*(?:the\s+)?(?:lowest|cheapest|cheaper|lower|best)\b",
    r"\b(?:sabse\s+(?:kam|sasta|sasti|accha|achha|acha|behtar|badhiya)|sasta|sasti|(?:premium|price|daam)\s+kam)\b",
)
# An explicit example: "Take SBI General as an example: ...", "For example, take SBI General: its premium is ...".
# The verb is "take" or "consider", the sentence says "example", and what follows is the end of the sentence, or a
# colon and a figure with no word of praise and no instruction. The figures are checked like any others.
_EXAMPLE_MARK = r"(?:for\s+example|for\s+instance|as\s+an\s+example|as\s+one\s+example|by\s+way\s+of\s+example)"
_EXAMPLE_LEADS = re.compile(rf"{_OPENS}{_EXAMPLE_MARK}\s*[,:]?\s+(?:take|consider)\s+(?:the\s+)?$", re.I)
_EXAMPLE_VERB = re.compile(rf"{_OPENS}(?:take|consider)\s+(?:the\s+)?$", re.I)
_EXAMPLE_FOLLOWS = re.compile(rf"\s*,?\s*{_EXAMPLE_MARK}\b", re.I)
_EXAMPLE_ENDS = re.compile(r"\s*[.!]?\s*$")
_EXAMPLE_FACTS = re.compile(r"\s*:\s*\S")
_A_FIGURE = re.compile(r"(?:₹|\brs\.?\s*|\binr\s*)\d|\d\s*%", re.I)
_TAKE_IT = _rx(r"\b(?:go\s+(?:with|for)|take|pick|choose|select|buy|get|book)\s+(?:it|this|that|them|this\s+one)\b",
               r"\bthe\s+one\s+to\b", r"\b(?:cheaper|safer|better|best|wiser|smarter)\b")
# The Hinglish instruction. "ke saath rahiye" (stay with) is something the owner does in the chat, like "stay with".
_HI_STAYS = r"ke\s+saath\s+(?:rahiye|raho|bane\s+rahiye)"
_HI_TAKE = re.compile(
    r"\s+(?:hi\s+|ko\s+hi\s+|ko\s+)?(?:le\s+lijiye|lijiye|le\s+lo|lelo|lo|le\s+lein|le\s+lena|chun\s+lijiye|"
    r"chuniye|chun\s+lo|chun\s+lein|rakh\s+lijiye|rakhiye|mat\s+(?:lijiye|lo|chuniye|chhodiye|chhodo|badliye)|"
    r"(?P<does>(?:select|choose|pick|book|final)\s+(?:kar\s+)?(?:kijiye|karein|karo|lijiye|lo|lein|dijiye)|"
    rf"ke\s+saath\s+(?:jaiye|jaaiye|jayein|jaayein|jao|chaliye))|(?P<stays>{_HI_STAYS}))\b", re.I,
)
# "SBI General select karo toh ₹14,948 dena hoga": with "toh" after it, such a verb states a condition.
_HI_THEN = re.compile(r"\s+toh?\b", re.I)
# "Agar aap SBI General select karein, toh premium ₹14,948 hoga": the verb stands inside the condition, which is
# still open at the name. "Agar sabse kam premium chahiye toh SBI General lijiye" closed it with "toh".
_HI_IF_OPEN = re.compile(r"\b(?:agar|agr|yadi|jab)\b(?![^.]*\btoh?\b)", re.I)
_HI_OR_ELSE = re.compile(r"\s*,?\s*ya\b", re.I)  # "HDFC ERGO ke saath rahiye ya SBI General par jaiye: faisla aapka hai"
# "A lena theek rahega", "A theek hai", "A sahi option hai"
_HI_VERDICT = re.compile(
    r"\s+(?:hi\s+|ko\s+|wala\s+|waala\s+)?(?:(?:le\s+)?lena|chunna|rakhna)?\s*(?:hi\s+)?(?:theek|thik|sahi|accha|achha|acha|"
    r"badhiya|behtar|better|perfect|faydemand)\s+(?:rahega|rahegi|rahenge|hai|hoga|hogi|lagta\s+hai|lag\s+raha\s+hai|option|"
    r"choice)\b", re.I,
)
# An imperative that presses the owner, built from words the list of banned wording must allow: "Renew today."
_ACT_NOW = re.compile(
    rf"{_OPENS}(?:renew|pay|buy|book|confirm|decide|choose|act|sign\s+up|go\s+ahead)\s+(?:it\s+|this\s+|(?:your|the)\s+policy\s+)?"
    r"(?:today|now|right\s+now|right\s+away|soon|quickly|fast|immediately|at\s+once|tonight|tomorrow|this\s+week|asap|early)\b",
    re.I,
)
_ACT_NOW_HI = re.compile(
    r"\b(?:aaj|abhi|jaldi|turant)\s+(?:hi\s+)?(?:renew|pay|payment|confirm)\s+kar(?:\s+(?:lijiye|dijiye|lo|do|lein|dein)|iye|ein|en|o)\b"
    r"|\b(?:renew|pay|payment|confirm)\s+kar\s*(?:\s(?:lijiye|dijiye|lo|do|lein|dein)|iye|ein|en|o)\s+(?:aaj|abhi|jaldi|turant)\b", re.I,
)
# A label for money that no tool field carries: "The processing fee is ₹14,948"
_NOT_A_FIELD = (
    r"(?:(?:processing|service|convenience|handling|platform|admin(?:istration)?|booking|transaction|late|cancellation|"
    r"transfer|inspection|documentation|file|filing)\s+(?:fees?|charges?|costs?)|fees?|surcharges?|cess|stamp\s+duty|penalt(?:y|ies)|"
    r"commission|brokerage|emi|instal?ments?|cashback|refunds?|deposit|down\s+payment|token\s+amount|shulk|"
    r"deductible|excess|claim\s+limit|voucher|coupon|(?:loyalty|special|festive|early|cash|online|extra|additional|flat|"
    r"renewal)\s+discount|loan(?:\s+outstanding)?|outstanding|on[\s-]road\s+price|ex[\s-]showroom\s+price|"
    r"personal\s+accident(?:\s+cover)?|per\s+month|a\s+month|each\s+month|monthly|per\s+week|weekly|per\s+day|daily)"
)
_LABEL_BEFORE = re.compile(
    rf"\b(?P<label>{_NOT_A_FIELD})\s*(?:\([^)]*\)\s*)?(?:is|of|was|will\s+be|would\s+be|comes\s+to|works\s+out\s+to|:|=|,|hai|"
    r"ka|ki|ke)?\s*(?:only\s+|just\s+|sirf\s+)?(?:₹|rs\.?\s*|inr\s*)?$", re.I,
)
_LABEL_AFTER = re.compile(
    rf"\s*(?:\([^)]*\)\s*)?(?:as\s+(?:a\s+|an\s+|the\s+)?|in\s+|of\s+|for\s+(?:the\s+)?|ki\s+|ka\s+|ke\s+)?"
    rf"(?P<label>{_NOT_A_FIELD})\b", re.I
)
# Figures that stand side by side: "₹14,948 against ₹15,508" (one each), "from ₹18,729 to ₹15,508" (one thing, twice)
_RUN_VERSUS = re.compile(
    r"\s*(?:\([^)]*\)\s*)?,?\s*(?:vs\.?|versus|against|and\s+not|and|aur|over|ke\s+mukable(?:\s+mein)?|compared\s+(?:with|to))\s+", re.I
)
_RUN_MOVES = re.compile(
    r"\s*(?:\([^)]*\)\s*)?,?\s*(?:to|se|in\s+place\s+of|instead\s+of|rather\s+than|as\s+opposed\s+to|ki\s+jagah|se\s+badhkar|se\s+ghatkar|down\s+to|up\s+to)\s+", re.I
)
# "the lowest premium is ₹x", "lowest premium on this panel for the same cover: ₹x", "sabse kam premium ₹x hai"
_LOWEST_IS = re.compile(
    r"(?:\s+(?:premium|price|quote|option|one|insurer|here|overall|today|on\s+(?:this|the|your)\s+(?:panel|list|card)|"
    r"for\s+(?:the\s+same|this|that)\s+cover|without\s+it|is|was|costs?|comes\s+to|of|at|hai|ka|wala))*\s*[:,=\-–]?\s*"
    r"(?:only\s+|just\s+|sirf\s+)?", re.I,
)
# other words for the lowest and the highest premium of the list: "prices start at ₹x", "from ₹x to ₹y"
_STARTS_AT = re.compile(
    r"\b(?:(?:prices?|premiums?|quotes?|cover|dep|assistance)\s+(?:on\s+the\s+(?:list|card|panel)\s+)?(?:start(?:s|ing)?|begin(?:s|ning)?|"
    r"range[sd]?|run(?:s|ning)?|go(?:es)?)\s+(?:at|from)|as\s+(?:low|little)\s+as)\s+$", re.I,
)
_COLON_FROM = re.compile(r":\s*from\s+$", re.I)  # "Comprehensive with zero dep: from ₹14,948"
_RANGE_TO = re.compile(
    r"\b(?:prices?|premiums?|quotes?)\b[^.;₹\d]{0,40}\b(?:start(?:s|ing)?|range[sd]?|run(?:s|ning)?|go(?:es)?)\s+from\b[^.;]*\s+"
    r"(?:to|up\s+to)\s+$", re.I,
)
_HIGHEST_IS = re.compile(
    r"\b(?:most\s+expensive|costliest|priciest|highest(?:[\s-]+(?:premium|price|priced|quote))?)(?:\s+(?:premium|price|quote|option|one|"
    r"insurer|here|overall|on\s+(?:this|the|your)\s+(?:panel|list|card)|is|was|costs?|comes\s+to|of|at))*\s*[:,=\-–]?\s*$", re.I,
)
# "₹x more than the lowest premium", and "sabse kam premium se ₹x zyada"
_THAN_LOWEST = re.compile(
    rf"\s*(?:\([^)]*\)\s*)?(?:(?:{_MORE}|{_LESS})\s+(?:than|compared\s+(?:to|with)|vs\.?|versus|against)|above|over|below|under|"
    r"beyond)\s+(?:the\s+)?(?:cheapest|lowest|least\s+expensive)\b", re.I,
)
_LOWEST_SE = re.compile(r"\bsabse\s+(?:sast[ai]|kam)(?:\s+(?:premium|price))?\s+se\s+(?:sirf\s+|bas\s+)?$", re.I)
# One insurer set against another with no figure: "A is cheaper than B", "A has more garages than B", "A B se sasta hai"
_THAN_B = r"\s+than\s+(?:with\s+|the\s+|your\s+|current\s+|insurer,?\s+)*"
_COMPARES_AS: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    ("price", "less", re.compile(
        r"[^.;:₹\d]{0,40}?\b(?:cheaper|costs?\s+less|less\s+expensive|priced\s+lower|lower\s+(?:premium|price)|"
        r"(?:premium|price)\s+is\s+lower|more\s+affordable)" + _THAN_B, re.I)),
    ("price", "more", re.compile(
        r"[^.;:₹\d]{0,40}?\b(?:costlier|costs?\s+more|more\s+expensive|priced\s+higher|higher\s+(?:premium|price)|"
        r"(?:premium|price)\s+is\s+higher|pricier|dearer)" + _THAN_B, re.I)),
    ("garages", "more", re.compile(
        r"[^.;:₹\d]{0,40}?\b(?:more\s+garages|(?:larger|bigger|wider)\s+(?:garage\s+|cashless\s+)?network)" + _THAN_B, re.I)),
    ("garages", "less", re.compile(
        r"[^.;:₹\d]{0,40}?\b(?:fewer\s+garages|smaller\s+(?:garage\s+|cashless\s+)?network)" + _THAN_B, re.I)),
    ("claims", "more", re.compile(
        r"[^.;:₹\d]{0,40}?\b(?:(?:pays|paid|settles|settled)\s+more\s+claims|higher\s+(?:share\s+of\s+claims(?:\s+paid)?|"
        r"claims?[\s-]paid(?:\s+share)?))" + _THAN_B, re.I)),
    ("claims", "less", re.compile(
        r"[^.;:₹\d]{0,40}?\b(?:(?:pays|paid|settles|settled)\s+fewer\s+claims|lower\s+(?:share\s+of\s+claims(?:\s+paid)?|"
        r"claims?[\s-]paid(?:\s+share)?))" + _THAN_B, re.I)),
)
_SE_CHEAPER = re.compile(r"\s+se\s+(?:kaafi\s+|thoda\s+|bahut\s+)?(?P<less>sast[ai]|kam)\b|\s+se\s+(?:kaafi\s+|thoda\s+|bahut\s+)?"
                         r"(?P<more>meh(?:e)?ng[ai]|zyada)\b", re.I)
_BOTH = _rx(r"\bboth\b", r"\beach\b", r"\bdono\b", r"\balike\b")
_VERSUS_BETWEEN = _rx(r"\bagainst\b", r"\bvs\.?(?!\w)", r"\bversus\b", r"\bcompared\s+(?:with|to)\b", r"\bwhile\b", r"\bwhereas\b",
                      r"\bke\s+mukable\b", r"\bjabki\b")
_VERSUS_BEFORE = re.compile(r"\b(?:vs\.?|versus|against|compared\s+(?:with|to)|ke\s+mukable(?:\s+mein)?|and|aur)\s+$", re.I)
_WITHOUT = _rx(r"\bwithout\b", r"\bw/o\b", r"\bminus\b", r"\bexcluding\b", r"\bdrop(?:s|ping|ped)?\b", r"\bremov\w+",
               r"\btak(?:e|es|ing|en)\s+(?:it\s+)?out\b", r"\bleav(?:e|es|ing)\s+(?:it\s+)?out\b", r"\bskip\w*", r"\bbina\b",
               r"\bhata\w*", r"\bchhod\w*", r"\bnikal\w*", r"\bno\s+longer\b", r"\bonly\b", r"\bsirf\b", r"\bjust\b")
_YOUR_PREMIUM = _rx(r"\byour\s+(?:own\s+|current\s+|renewal\s+|existing\s+)*(?:premium|price|quote|policy|renewal)\b",
                    r"\baapk[aei]\s+(?:current\s+|renewal\s+)*(?:premium|price|quote|policy)\b", r"\byou\s+(?:now\s+)?pay\b")
_TO_OBJECT = re.compile(
    rf"\s*(?:\([^)]*\)\s*)?(?:(?:{_MORE}|{_LESS})\s+)?(?:than|compared\s+(?:to|with)|vs\.?|versus|against|se)?\s*"
    r"(?:with\s+|for\s+|the\s+|your\s+|what\s+you\s+(?:would\s+)?pay\s+)*", re.I,
)
_SETS_AGAINST = _rx(r"\bthan\b", r"\bcompared\b", r"\bvs\.?(?!\w)", r"\bversus\b", r"\bagainst\b", r"\babove\b", r"\bbelow\b",
                    r"\bover\b", r"\bunder\b")
_WITH_A = re.compile(rf"\s*(?:{_MORE}|{_LESS})\s+(?:with|for|from|at)\s+(?:the\s+)?", re.I)
_THAN_WITH = re.compile(r"\s+(?:than|compared\s+(?:with|to)|versus|vs\.?)\s+(?:with\s+|for\s+|from\s+|at\s+)?(?:the\s+|your\s+)?", re.I)
_MOVING_FROM = re.compile(r"\b(?:moving|switching|going|changing|shifting)\s+from\s+(?:the\s+|your\s+)?$", re.I)
_MOVING_TO = re.compile(r"\b(?:moving|switching|going|changing|shifting)\s+to\s+(?:the\s+)?$", re.I)
_FROM = re.compile(r"\s+from\s+(?:the\s+|your\s+)?", re.I)
_FROM_TO = re.compile(r"\bfrom\s+$", re.I)
_TO = re.compile(r"\s+to\s+(?:the\s+)?$", re.I)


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


@dataclass
class _Reply:
    """What the rules know about the whole reply while they read one sentence of it."""

    ledger: Ledger
    panel: Panel
    bound: dict[int, Bound]                                 # position in the reply's figures -> what a reference named
    context: list[str] = field(default_factory=list)        # insurers named by the nearest earlier sentence that names any
    so_far: str = ""                                        # the reply up to the end of the sentence being read
    spoken: list[str] = field(default_factory=list)         # insurers in the order the conversation first named them
    header: list[str] = field(default_factory=list)         # for a bullet: the insurers its list's lead-in line names

    def held(self, position: int, figure: Figure, kind: str | None = None) -> list[Source]:
        """The fields the figure can stand on: the one its reference names, or every field of its
        kind that holds its value when it was written out by hand. A figure worked out from two
        fields stands on none."""
        exact = self.bound.get(position)
        if exact is None:
            return self.ledger.sources_for(figure.value, kind)
        if exact.how:
            return []
        return [source for source in exact.sources if kind is None or source.kind == kind]

    def is_amount(self, position: int, figure: Figure) -> bool:
        exact = self.bound.get(position)
        if exact is not None:
            return bool(exact.sources) and all(source.kind == "amount" for source in exact.sources)
        return _is_amount(figure, self.ledger)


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


def _is_total(source: Source) -> bool:
    """A premium an insurer quotes (or the lowest of them), not one of its lines."""
    return bool(source.premium_set) or source.field == "lowest_premium"


def _in_quote_list(source: Source) -> bool:
    """A figure of one insurer's row in a list of quotes (or the lowest premium of that list): one insurer's
    among several. The figures of the owner's own policy (the price change, the payment, the chosen quote)
    are not: there is only one policy they can be about."""
    if source.tool not in ("get_quotes", "compare_quotes"):
        return False
    return bool(source.insurer) or source.field == "lowest_premium"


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


def _run(sentence: _Sentence, figure: Figure) -> tuple[list[Figure], str]:
    """The figures of its kind that stand side by side with this one, in order, and how they are joined:
    ``versus`` ("₹14,948 against ₹15,508", "97.1% vs 99.5%": one figure each) or ``moves`` ("from ₹18,729 to
    ₹15,508": one thing at two times). A figure on its own is a run of one."""
    kinds = ("amount",) if figure.kind == "amount" else ("percent", "number")
    amounts = sorted((item for _, item, _ in sentence.items if item.kind in kinds), key=lambda item: item.start)
    if figure not in amounts:
        return [figure], ""
    at = amounts.index(figure)
    low = high = at
    kind = ""

    def joined(first: Figure, second: Figure) -> str:
        between = sentence.text[first.end - sentence.start:second.start - sentence.start]
        if any(first.end - sentence.start <= start and end <= second.start - sentence.start for _, start, end in sentence.named):
            return ""
        if _RUN_VERSUS.fullmatch(between):
            return "versus"
        return "moves" if _RUN_MOVES.fullmatch(between) else ""

    while low > 0:
        how = joined(amounts[low - 1], amounts[low])
        if not how or (kind and how != kind):
            break
        kind, low = how, low - 1
    while high < len(amounts) - 1:
        how = joined(amounts[high], amounts[high + 1])
        if not how or (kind and how != kind):
            break
        kind, high = how, high + 1
    return amounts[low:high + 1], kind


def _assigned(sentence: _Sentence, figure: Figure) -> str | None:
    """The insurer a sentence gives a figure to by where the figure stands: the name it follows (or, with
    no name before it, the one that follows it); in "A and B: ₹x against ₹y", the names in order. ``""``
    when the place says nothing (the second figure of "with A, ₹x against ₹y" is the other one's); None
    when the sentence names no insurer for it."""
    if not sentence.named:
        return None
    run, kind = _run(sentence, figure)
    at = run.index(figure)
    first, last = run[0].start - sentence.start, run[-1].end - sentence.start
    before = [item for item in sentence.named if item[2] <= first]
    after = [item for item in sentence.named if item[1] >= last]
    if len(run) == 1:
        if before:
            return before[-1][0]
        if not after or _VERSUS_BETWEEN.search(sentence.text[last:after[0][1]]):
            return None  # "97.1% against HDFC ERGO's 99.5%": the name after it belongs to the other figure
        return after[0][0]
    if kind == "versus" and len(before) >= len(run):
        return before[len(before) - len(run) + at][0]
    if before:
        return before[-1][0] if at == 0 else ""
    return after[0][0] if at == len(run) - 1 else ""


def _owner(sentence: _Sentence, position: int, figure: Figure, reply: _Reply) -> Problem | None:
    """Whose figure it is.

    Where the figure stands right beside a name in a plain shape ("HDFC ERGO's premium is ₹x", "₹x with
    SBI General"), the tools must have returned it for that insurer; an amount called an insurer's premium
    must be one of its premiums. An insurer's premium in any other sentence is read by its place: it
    belongs to the name it follows, to the names in order in "A and B: ₹x against ₹y", or, in a sentence
    that names nobody, to the insurer the reply was last speaking of. A premium that belongs to one
    insurer and is given to another, or to nobody at all, is sent back. A figure stated by reference is
    held to the same rule, with the insurer of its own field.
    """
    exact = reply.bound.get(position)
    if exact is not None:
        if exact.how == "+" and not _is_gap(sentence, figure):
            beside, words = _beside(sentence, figure)
            if beside and _LINK.fullmatch(words) and not _LINK_WEAK.fullmatch(words):
                return Problem(
                    figure.text, f'"{figure.text}" is two figures added up, not a figure of {catalog.insurer_name(beside)}.',
                )
        if exact.how or exact.source is None or exact.source.topic in ("difference", "change"):
            return None
        if exact.source.kind != "amount" and not _in_quote_list(exact.source):
            return None  # the owner's own bonus, the days left: they belong to the policy, not to one insurer of several
    elif _is_gap(sentence, figure):
        return None
    owner, link = _beside(sentence, figure)
    direct = reply.held(position, figure, None if exact is not None else "amount")
    if exact is not None and exact.source.insurer:
        # The same field holds the same value for other insurers of that result ("₹4,031 with every insurer"):
        # the figure is as true of them.
        direct = direct + [
            other for other in reply.ledger.sources_for(figure.value, exact.source.kind)
            if other is not exact.source and other.result == exact.source.result and other.keys == exact.source.keys
        ]
    last_year = bool(_LAST_YEAR.search(sentence.text))
    if (owner and _PREMIUM_WORD.search(link) and not _PRICE_PART.search(sentence.text)
            and not _IDV.search(sentence.text) and not last_year):
        # "SBI General's premium is ₹x": x must be a premium total the tools returned for SBI General.
        if not any(source.premium_set and _code(source.insurer) == owner and not source.field.startswith("previous")
                   for source in direct):  # RR-112: last year's total is not the premium now
            return Problem(
                figure.text, f'"{figure.text}" is not a premium the tools returned for {catalog.insurer_name(owner)}.',
            )
        return None
    if not direct:
        if exact is None and owner and _LINK.fullmatch(link) and not _LINK_WEAK.fullmatch(link):
            # "SBI General is ₹30,456": a number worked out from two prices is nobody's price
            return Problem(
                figure.text, f'"{figure.text}" is not a figure the tools returned for {catalog.insurer_name(owner)}.',
            )
        return None
    owners: set[str] = set()
    for source in direct:
        code = _code(source.insurer)
        if source.field == "lowest_premium":
            # the insurers with the lowest premium of that field's own quote set: ₹4,031, the lowest third-party
            # premium, is all ten insurers', not the insurer with the lowest premium for today's cover
            prices = reply.panel.premiums.get(source.quote_set) or {}
            low = min(prices.values()) if prices else None
            owners |= {code for code, premium in prices.items() if premium == low} if prices else reply.panel.lowest
            continue
        if source.from_text or not code or (last_year and exact is None and source.tool == "explain_price_change"):
            return None  # a figure that belongs to no insurer (the insured value, a note, last year's policy)
        owners.add(code)
    if not owners:
        return None
    who = _names(sorted(owners))
    at = figure.start - sentence.start
    earlier = [item for item in sentence.named if item[2] <= at]
    if len(earlier) >= 2 and _BOTH.search(sentence.text[:at]) and _CHAIN.fullmatch(sentence.text[earlier[-2][2]:earlier[-1][1]]) \
            and earlier[-1][0] in owners and earlier[-2][0] not in owners and len(owners) <= 2:
        # "Both HDFC ERGO and SBI General cost ₹14,948": said of two, true of one
        return Problem(
            figure.text,
            f'"{figure.text}" is the figure the tools returned for {who}, and the sentence says it of '
            f"{catalog.insurer_name(earlier[-2][0])} as well.",
        )
    if owner:
        if owner in owners:
            return None
        return Problem(
            figure.text,
            f'"{figure.text}" is the figure the tools returned for {who}, not for {catalog.insurer_name(owner)}.',
        )
    # No name stands beside the figure in a shape that reads plainly. A figure stated by reference, and a
    # premium an insurer quotes, are read by their place in the sentence. Anything else is left as it was.
    if len(owners) > 2:
        return None  # a figure that is the same for most of the panel
    before_it = sentence.last_before(at)
    mine = sentence.text[before_it[2] if before_it is not None else 0:at]
    if _YOUR_PREMIUM.search(mine) and reply.panel.current in owners:
        return None  # "Compared with SBI General, your premium of ₹15,508 is higher": the current insurer's
    # "the lowest premium is ₹x", when x is the lowest premium of a quote set: the words say whose it is
    lowest = (_labelled_lowest(sentence, figure) and round(float(figure.value)) in reply.panel.lowest_premiums) or (
        _labelled_highest(sentence, figure) and round(float(figure.value)) in reply.panel.highest_premiums)
    given = _assigned(sentence, figure)
    if given is not None:
        if not given or given in owners or lowest:
            return None
        return Problem(
            figure.text,
            f'"{figure.text}" is the figure the tools returned for {who}, and the sentence gives it to '
            f"{catalog.insurer_name(given)}. Write each insurer's figure right after that insurer's name.",
        )
    if lowest:
        return None  # "The lowest premium is ₹14,948"
    own_policy = not all(_in_quote_list(source) for source in direct)
    if own_policy and (last_year or not all(_is_total(source) for source in direct)):
        return None  # last year's premium, a line of the price change: the owner's own policy, whoever was spoken of
    if _YOUR_PREMIUM.search(sentence.text) and reply.panel.current in owners:
        return None  # "Your premium is ₹15,508", when that is the current insurer's
    ordered = _in_spoken_order(sentence, figure, reply) if exact is not None else None
    if ordered is False and reply.spoken:
        # gate round 2: "HDFC ERGO and SBI General differ. Share of claims paid: 97.1% against 99.5%" reads as HDFC
        # ERGO's 97.1%, though the sentence before named both: a run is read by the order the reply named them in
        return Problem(
            figure.text,
            f'"{figure.text}" is the figure the tools returned for {who}, and the figures of this sentence stand in another '
            "order than the insurers were named. Name each insurer beside its figure.",
        )
    if reply.context:
        if owners & set(reply.context):
            return None
        lead_in = len(reply.header) == 1 and owners & set(reply.header) and not _FLAG_PRONOUN.search(sentence.text)
        if exact is not None and (lead_in or ordered):
            return None  # RR-108: a bullet under "What you lose with SBI General:", or "97.1% against 99.5%" in order
        return Problem(
            figure.text,
            f'"{figure.text}" is the figure the tools returned for {who}, and the sentence does not say so: the reply '
            f"was speaking of {_names(reply.context)}. Name the insurer beside its figure.",
        )
    if own_policy or (exact is None and not all(_is_total(source) for source in direct)):
        return None  # the payment, the chosen quote, this year's total; or a line, with nobody spoken of yet
    return Problem(
        figure.text,
        f'"{figure.text}" is the premium the tools returned for {who}, and the sentence does not say whose it is. '
        "Name the insurer beside its figure.",
    )


def _in_spoken_order(sentence: _Sentence, figure: Figure, reply: _Reply) -> bool | None:
    """RR-108: "Share of claims paid: 97.1% against 99.5%" in a sentence that names nobody. Each figure of the
    run is stated by reference and is one insurer's, the insurers are different, and they stand in the order in
    which the conversation first named them (the owner's message counts first): the first figure is the
    first-named insurer's. Any other order, a run of one, or a figure of an insurer not yet named is not read so."""
    if sentence.named:
        return None
    run, kind = _run(sentence, figure)
    if kind not in ("versus", "moves") or len(run) < 2:
        return None
    if kind == "moves" and not re.search(r"\b(?:instead\s+of|in\s+place\s+of|rather\s+than|as\s+opposed\s+to)\b", sentence.text, re.I):
        return None  # "from ₹18,729 to ₹15,508" is one thing at two times; "97.1% instead of 99.5%" sets two side by side
    positions = {id(item): position for position, item, _ in sentence.items}
    # The owner's own insurer is known without being named: "Switching to SBI General, you give up: 97.1% instead of
    # 99.5%" sets SBI General's share against the current insurer's.
    spoken = list(reply.spoken) + ([reply.panel.current] if reply.panel.current and reply.panel.current not in reply.spoken else [])
    codes: list[str] = []
    for item in run:
        position = positions.get(id(item), -1)
        exact = reply.bound.get(position)
        if exact is not None:
            source = exact.source if not exact.how else None
            code = _code(source.insurer) if source is not None else ""
        else:
            # gate round 5: a share of claims paid or a garage count written by hand that only one insurer holds
            held = reply.ledger.sources_for(item.value) if item.kind in ("percent", "number") else []
            owners = {_code(source.insurer) for source in held}
            code = owners.pop() if held and len(owners) == 1 and all(
                source.field in ("claims_paid", "garages") and not source.from_text for source in held) else ""
        if not code or code in codes:
            return None  # not a run of one figure per insurer
        if code not in spoken:
            return False
        codes.append(code)
    if not set(codes) & set(reply.context + reply.header):
        return None  # "Bajaj Allianz is cashless too. Claims paid: 97.1% against 99.5%": the run is not about the last named
    if any(code not in reply.spoken for code in codes) and not set(reply.context) <= set(codes):
        # the unnamed current insurer completes a run only when the reply was speaking of the run's other insurer alone:
        # "SBI General and Bajaj Allianz are cheaper. Claims paid: 97.1% against 99.5%" reads 99.5% as Bajaj Allianz's
        return False
    order = [spoken.index(code) for code in codes]
    return order == sorted(order)


_BULLET = re.compile(r"^\s*(?:[-•*–]|\d{1,2}[.)])\s+")


def _labelled_lowest(sentence: _Sentence, figure: Figure) -> bool:
    """Do the words right before the figure call it the lowest premium ("the lowest premium is ₹x", "lowest
    premium on this panel for the same cover: ₹x", "sabse kam premium ₹x hai", "prices start at ₹x")?"""
    text = sentence.text
    start, _ = sentence.span(figure)
    if _is_gap(sentence, figure):
        return False
    if _STARTS_AT.search(text[:start]):
        return True
    if _COLON_FROM.search(text[:start]) and not any(item.kind == "amount" and item.start > figure.start for _, item, _ in sentence.items):
        return True
    label = None
    for label in _LOWEST.finditer(text[:start]):
        pass
    if label is None or not _LOWEST_IS.fullmatch(text[label.end():start]):
        return False
    return not (_PLURAL_AFTER.match(text[label.end():]) or _PLURAL_BEFORE.search(text[:label.start()]))


def _labelled_highest(sentence: _Sentence, figure: Figure) -> bool:
    """"The most expensive quote is ₹x", "prices run from ₹x to ₹y" (y)."""
    text = sentence.text
    start, _ = sentence.span(figure)
    if _is_gap(sentence, figure):
        return False
    return bool(_HIGHEST_IS.search(text[:start]) or (_RANGE_TO.search(text[:start]) and not sentence.named))


def _called_lowest(sentence: _Sentence, position: int, figure: Figure, reply: _Reply) -> Problem | None:
    """"The lowest premium is ₹x": x must be the lowest premium of a quote set the tools returned. The same
    for "the most expensive quote is ₹x" and the highest."""
    known = reply.panel.lowest_premiums
    if not known or reply.bound.get(position) is not None and reply.bound[position].how:
        return None
    if _labelled_highest(sentence, figure) and not _labelled_lowest(sentence, figure):
        highest = reply.panel.highest_premiums
        if round(float(figure.value)) in highest:
            return None
        return Problem(
            figure.text,
            f'"{figure.text}" is not the highest premium in the tool results. That is '
            f"{' or '.join(_rupees(value) for value in sorted(highest))}.",
        )
    if not _labelled_lowest(sentence, figure) or round(float(figure.value)) in known:
        return None
    return Problem(
        figure.text,
        f'"{figure.text}" is not the lowest premium in the tool results. That is '
        f"{' or '.join(_rupees(value) for value in sorted(known))}.",
    )


def _against_lowest(sentence: _Sentence, figure: Figure, reply: _Reply) -> tuple[str, bool] | None:
    """"A is ₹x more than the lowest premium", "A sabse kam premium se ₹x zyada hai": (A, whether x is what
    lies between A's premium and the lowest one). A is the name before the figure, or the one insurer the
    reply was speaking of; None when the sentence is not of this shape or names nobody."""
    text = sentence.text
    start, end = sentence.span(figure)
    if _THAN_LOWEST.match(text[end:]):
        subject = sentence.last_before(start)
    elif _LOWEST_SE.search(text[:start]):
        subject = sentence.last_before(_LOWEST_SE.search(text[:start]).start())
    else:
        return None
    code = subject[0] if subject is not None else (reply.context[0] if len(reply.context) == 1 and not sentence.named else "")
    if not code:
        return None
    value = round(float(figure.value))
    held = [prices for prices in reply.panel.premiums.values() if code in prices]
    if not held:
        return None
    return code, any(prices[code] - min(prices.values()) == value and value > 0 for prices in held)


def _service_figure(sentence: _Sentence, position: int, figure: Figure, reply: _Reply) -> Problem | None:
    """A share of claims paid or a garage count written out by hand: every field that holds the number is in
    an insurer's row, so it must not follow another insurer's name ("SBI General paid 99.5% of claims", when
    that is HDFC ERGO's share). The second figure of "16,000 against 6,800" is the other insurer's, and a
    figure with no name before it is left alone."""
    if position in reply.bound or figure.kind not in ("percent", "number"):
        return None
    if not sentence.named and reply.spoken and _in_spoken_order(sentence, figure, reply) is False:
        return Problem(
            figure.text, f'"{figure.text}" and the figures beside it stand in another order than the insurers were named. '
                         "Name each insurer beside its figure.",
        )
    held = reply.ledger.sources_for(figure.value)
    if not held or any(item.from_text or item.field not in ("claims_paid", "garages") or not _code(item.insurer) for item in held):
        return None
    owners = {_code(item.insurer) for item in held}
    owner, _ = _beside(sentence, figure)
    start, end = sentence.span(figure)
    if not owner:
        before, after = sentence.last_before(start), sentence.first_after(end)
        if before is not None:
            if _VERSUS_BEFORE.search(sentence.text[before[2]:start]) or re.search(r"\d", sentence.text[before[2]:start]):
                return None
            owner = before[0]
        elif after is not None:
            # "16,000 garages are in HDFC ERGO's network", "99.5% of claims were paid by SBI General": the same clause
            between = sentence.text[end:after[1]]
            if re.search(r"[,;:\d]", between) or _VERSUS_BETWEEN.search(between) or re.search(r"\b(?:and|aur|but)\b", between):
                return None
            owner = after[0]
        else:
            return None
    if owner in owners or len(owners) > 2:
        return None
    what = "share of claims paid" if held[0].field == "claims_paid" else "garage count"
    return Problem(
        figure.text,
        f'"{figure.text}" is the {what} the tools returned for {_names(sorted(owners))}, not for {catalog.insurer_name(owner)}.',
    )


def _set_against(sentence: _Sentence, panel: Panel) -> list[Problem]:
    """One insurer set against another with no figure: "A is cheaper than B", "A costs more than B", "A has
    more garages than B", "A pays more claims than B", "A B se sasta hai". The tool results must say so."""
    text = sentence.text
    if len(sentence.named) < 2 or sentence.is_question or _SUPPOSES.search(text):
        return []
    tables = {"price": None, "garages": panel.garages, "claims": panel.claims_paid}
    for (first, _, end), (second, start, after) in zip(sentence.named, sentence.named[1:]):
        if first == second:
            continue
        between = text[end:start]
        said: tuple[str, str] | None = None
        if not _DENIES.search(between):
            said = next(((what, way) for what, way, pattern in _COMPARES_AS if pattern.fullmatch(between)), None)
        if said is None and re.fullmatch(r"\s+(?:aapk[aei]\s+)?(?:current\s+insurer\s+)?", between):
            hinglish = _SE_CHEAPER.match(text[after:])
            if hinglish:
                said = ("price", "less" if hinglish.group("less") else "more")
        if said is None:
            continue
        what, way = said
        if what == "price":
            pairs = [(prices[first], prices[second]) for prices in panel.price_sets() if first in prices and second in prices]
        else:
            table = tables[what] or {}
            pairs = [(table[first], table[second])] if first in table and second in table else []
        if not pairs:
            continue  # nothing to read it from
        if all((a < b) if way == "less" else (a > b) for a, b in pairs):
            continue
        words = (catalog.insurer_name(first) + between + text[start:after]).strip()
        return [Problem(
            words, f'"{words}" is not what the tool results say: check the two insurers\' figures and state them as returned.',
        )]
    return []


def _pair(sentence: _Sentence, figure: Figure) -> tuple[str, str, str] | None:
    """The two insurers a difference is said to lie between, and the one the wording makes the cheaper
    (``""`` when the wording does not say); None when the sentence has another shape.

    "A is ₹x cheaper than B", "A aapke B se ₹x sasta hai", "the gap between A and B is ₹x", "A aur B ke
    beech ₹x ka farak hai", "A saves you ₹x compared with B", "you save ₹x by moving from B to A".
    """
    text = sentence.text
    start, end = sentence.span(figure)
    before, after = sentence.last_before(start), sentence.first_after(end)
    tail = text[end:]
    way = "down" if _AFTER_DOWN.match(tail) else ("up" if _AFTER_UP.match(tail) else "")
    if before is not None and after is not None:
        lead, rest = text[before[2]:start], text[end:after[1]]
        if _LINK.fullmatch(lead) and _THAN.fullmatch(rest):
            return before[0], after[0], {"down": before[0], "up": after[0]}.get(way, "")
        if _SAVES.fullmatch(lead) and _COMPARED.fullmatch(rest):
            return before[0], after[0], before[0]        # "A saves you ₹x compared with B"
        if _LINK.fullmatch(lead) and _COMPARED.fullmatch(rest):
            return before[0], after[0], ""
    if before is not None:
        earlier = sentence.last_before(before[1])
        if earlier is not None:
            between, link = text[earlier[2]:before[1]], text[before[2]:start]
            if _COMPARED_FIRST.search(text[:earlier[1]]) and re.fullmatch(r"\s*,?\s*", between) and (
                    _SAVES.fullmatch(link) or _LINK.fullmatch(link)):
                return before[0], earlier[0], before[0] if _SAVES.fullmatch(link) else ""  # "Compared with B, A saves you ₹x"
            if _YOUR.fullmatch(between) and _SE.fullmatch(link) and _AFTER_GAP.match(text[end:]):
                return earlier[0], before[0], {"down": earlier[0], "up": before[0]}.get(way, "")
            if _BETWEEN_AND.fullmatch(between) and _BETWEEN_TAIL.fullmatch(link):
                if re.search(r"\bbetween\s*$", text[:earlier[1]], re.I) or re.search(r"\bke\s+beech\b", link, re.I):
                    return earlier[0], before[0], ""
            if _BETWEEN_AND.fullmatch(between) and _DIFFER_BY.fullmatch(link):
                return earlier[0], before[0], ""             # "A and B differ by ₹x"
    if after is not None and _GAP_BETWEEN.fullmatch(text[end:after[1]]):
        later = sentence.first_after(after[2])
        if later is not None and _BETWEEN_AND.fullmatch(text[after[2]:later[1]]):
            return after[0], later[0], ""                    # "a ₹x difference between A and B"
    if after is not None and _SAVING.search(text[:start] + " ₹"):
        # "You save ₹x by moving from B to A": the saving is A's against B
        later = sentence.first_after(after[2])
        if later is not None and _FROM_TO.search(text[end:after[1]]) and _TO.fullmatch(text[after[2]:later[1]]):
            return later[0], after[0], later[0]
    if after is not None and way:
        # "You pay ₹x less with A than with B"
        later = sentence.first_after(after[2])
        if later is not None and _WITH_A.fullmatch(text[end:after[1]]) and _THAN_WITH.fullmatch(text[after[2]:later[1]]):
            return after[0], later[0], after[0] if way == "down" else later[0]
    if before is not None and _SAVES.fullmatch(text[before[2]:start]):
        earlier = sentence.last_before(before[1])
        if earlier is not None:
            lead, between = text[:earlier[1]], text[earlier[2]:before[1]]
            if _MOVING_FROM.search(lead) and _TO.fullmatch(between):
                return before[0], earlier[0], before[0]      # "Moving from B to A saves you ₹x"
            if _MOVING_TO.search(lead) and _FROM.fullmatch(between):
                return earlier[0], before[0], earlier[0]     # "Switching to A from B saves you ₹x"
    return None


def _is_object(words: str) -> bool:
    """Do the words between a difference and the next name make that name what it is measured against
    ("less than", "above", "more than with", "compared with your")?"""
    return bool(_TO_OBJECT.fullmatch(words)) and bool(_SETS_AGAINST.search(words))


def _subject(sentence: _Sentence, figure: Figure) -> tuple[str, int, int] | None:
    """The insurer a difference is said of: the name before it, stepping back over a name that is itself what
    an earlier difference is measured against ("A is ₹x above B and ₹y below C": both are said of A)."""
    position = figure.start - sentence.start
    amounts = sorted((item for _, item, _ in sentence.items if item.kind in ("amount", "number")), key=lambda item: item.start)
    while True:
        found = sentence.last_before(position)
        if found is None:
            return None
        earlier = [item for item in amounts if item.end - sentence.start <= found[1]]
        if not earlier or not _is_object(sentence.text[earlier[-1].end - sentence.start:found[1]]):
            return found
        position = earlier[-1].start - sentence.start


def _saves_with(sentence: _Sentence, figure: Figure, named: list[str], reply: _Reply) -> Problem | None:
    """"With A you save ₹x", "Staying with A saves you ₹x": with one insurer named, x must be what A is below
    another insurer by, or what A's own premium falls by for another cover."""
    subject = sentence.last_before(figure.start - sentence.start)
    lower_alone = bool(_AFTER_DOWN.match(sentence.after(figure))) and not _SETS_AGAINST.search(sentence.after(figure, 60)) \
        and subject is not None and bool(_LINK.fullmatch(sentence.text[subject[2]:figure.start - sentence.start])
                                         or _ONE_SIDE_LEAD.fullmatch(sentence.text[subject[2]:figure.start - sentence.start]))
    if len(named) != 1 or not (_SAVING.search(sentence.before(figure, 60)) or lower_alone):
        return None  # "With A you save ₹x", "A works out ₹x lower": said of one insurer, against nobody named
    code, value = named[0], round(float(figure.value))
    held = [prices for prices in reply.panel.premiums.values() if code in prices]
    if not held:
        return None
    if any(other - prices[code] == value for prices in held for other in prices.values()):
        return None
    for first, second, _ in reply.ledger.derivations(value):
        if _code(first.insurer) == code == _code(second.insurer) or not (_code(first.insurer) or _code(second.insurer)):
            return None  # the insurer's own price for two covers, or a difference that belongs to no insurer
    if any(source.from_text or (_code(source.insurer) == code and source.topic == "change")
           for source in reply.ledger.sources_for(value, "amount")):
        return None  # a figure out of a tool's own sentence, or this insurer's change against last year
    return Problem(
        figure.text,
        f'"{figure.text}" is not a saving with {catalog.insurer_name(code)} in the tool results: no premium the tools '
        "returned is that much above its premium.",
    )


_ONE_SIDE_LEAD = re.compile(
    r"\s+(?:mein|me|par|pe|ke\s+saath)\s+(?:aapko\s+)?"
    r"|\s+you(?:'d|’d|\s+would|'ll|’ll|\s+will)?\s+(?:spend|pay)\s+(?:about\s+|only\s+)?", re.I,   # "With A you'd spend ₹x more"
)
_DEARER_WITH = re.compile(rf"\s*(?:\([^)]*\)\s*)?(?:{_MORE})(?:\s+expensive)?\s+(?:with|for|from|at|by)\s+(?:the\s+)?", re.I)


def _dearer_with(sentence: _Sentence, figure: Figure, named: list[str], reply: _Reply) -> Problem | None:
    """RR-112: "A is ₹x dearer", "With A you pay ₹x more", "You'd pay ₹x extra with A", "A mein ₹x zyada lagega":
    said of one insurer against nobody named, x must be what A's premium is above another premium of its quote set
    (or what its own premium rises by for another cover, or its own rise against last year)."""
    after = sentence.after(figure, 60)
    if len(named) != 1 or not _AFTER_UP.match(after) or _SETS_AGAINST.search(after):
        return None
    start, end = sentence.span(figure)
    subject = sentence.last_before(start)
    later = sentence.first_after(end)
    lead = sentence.text[subject[2]:start] if subject is not None else None
    if lead is not None and (_LINK.fullmatch(lead) or _ONE_SIDE_LEAD.fullmatch(lead)) and not _LINK_WEAK.fullmatch(lead):
        code = subject[0]
    elif subject is None and later is not None and _DEARER_WITH.fullmatch(sentence.text[end:later[1]]):
        code = later[0]
    else:
        return None
    value = round(float(figure.value))
    held = [prices for prices in reply.panel.premiums.values() if code in prices]
    if not held:
        return None
    if any(prices[code] - other == value for prices in held for other in prices.values()):
        return None
    for first, second, _ in reply.ledger.derivations(value):
        if _code(first.insurer) == code == _code(second.insurer) or not (_code(first.insurer) or _code(second.insurer)):
            return None  # the insurer's own price for two covers, or a difference that belongs to no insurer
    if any(source.from_text or (_code(source.insurer) == code and source.topic == "change" and source.sign > 0)
           for source in reply.ledger.sources_for(value, "amount")):
        return None
    return Problem(
        figure.text,
        f'"{figure.text}" is not what {catalog.insurer_name(code)} costs above another premium in the tool results. '
        "Say which two premiums it lies between, and which is the higher.",
    )


def _involves(value: float, code: str, ledger: Ledger) -> bool | None:
    """Can a difference of ``value`` be one that has to do with this insurer? True when the tools returned
    it for the insurer, or for nobody in particular, or when it can be worked out from the insurer's own
    figures. None when the ledger holds no such difference at all (the figure check has its say)."""
    known = False
    for source in ledger.sources_for(value, "amount"):
        known = True
        if source.from_text or not _code(source.insurer) or _code(source.insurer) == code:
            return True
    for first, second, _ in ledger.derivations(value):
        known = True
        codes = {_code(first.insurer), _code(second.insurer)} - {""}
        if not codes or code in codes:
            return True
    for _, first, _, second in ledger.line_differences(value):
        known = True
        if code in (_code(first.insurer), _code(second.insurer)):
            return True
    return False if known else None


def _sides(exact: Bound, reply: _Reply) -> tuple[set[str], set[str]] | None:
    """The two sides of a difference stated by reference, each a set of insurers: the row's insurer against
    the lowest premium, against the current insurer, or against the other of two options. None when the
    field does not lie between two insurers (one insurer's price for two covers, this year against last)."""
    if exact.how:
        if exact.how != "-" or len(exact.sources) != 2:
            return None
        first, second = (_code(source.insurer) for source in exact.sources)
        return ({first}, {second}) if first and second and first != second else None
    source = exact.source
    if source is None or source.topic != "difference":
        return None
    row = _code(source.insurer)
    if source.field == "difference_vs_lowest" and row:
        return {row}, set(reply.panel.lowest)
    if source.field == "difference_vs_current" and row and reply.panel.current:
        return {row}, {reply.panel.current}
    if 0 < source.result <= len(reply.ledger.results):
        result = reply.ledger.results[source.result - 1][1]
        options = result.get("options") if isinstance(result, dict) else None
        if "difference_between_the_two" in source.path and isinstance(options, list) and len(options) == 2:
            first, second = (_code(option.get("insurer_code") or option.get("insurer_name")) for option in options)
            if first and second:
                return {first}, {second}
    return None


def _between(sentence: _Sentence, position: int, figure: Figure, reply: _Reply) -> Problem | None:
    """A difference: it must be the gap between the insurers the sentence sets it between.

    Read in the plain shapes of ``_pair``. In any other sentence that names exactly two insurers (the
    owner's "current insurer" counts as a name) the difference must be the gap between those two, and in
    a sentence that names one, a difference that has to do with that one. Where the wording says which
    of the two is the cheaper, it must be the cheaper. A difference stated by reference lies between the
    two insurers its own field names, and the sentence must name them.
    """
    exact = reply.bound.get(position)
    ledger, panel = reply.ledger, reply.panel
    if exact is not None:
        sides = _sides(exact, reply)
        if sides is None:
            return None
        first, second = sides
        named = set(sentence.insurers)
        said = _pair(sentence, figure)
        against_lowest = second == set(panel.lowest) and bool(_LOWEST.search(sentence.text))

        def one_of_each(a: str, b: str) -> bool:
            return (a in first and b in second) or (a in second and b in first)

        def spoken_of(side: set[str], by_phrase: bool = False) -> bool:
            """Is this side of the difference named here, by the words "the lowest premium", or by the sentence before?"""
            return bool(side & named) or by_phrase or bool(side & set(reply.context))

        if said is not None and said[0] != said[1]:
            ok = one_of_each(said[0], said[1])            # "A is ₹x cheaper than B": exactly the field's two insurers
            value = round(float(figure.value), 2)
            other = said[1] if said[2] == said[0] else said[0]
            if ok and said[2] and panel.cheaper(said[2], other, value) is False:
                return Problem(
                    figure.text,
                    f'"{figure.text}" is the difference the other way round: in the tool results {catalog.insurer_name(other)} '
                    f"is the cheaper of the two, not {catalog.insurer_name(said[2])}.",
                )
        elif len(named) == 2 and not against_lowest:
            ok = one_of_each(*sorted(named))
        else:
            ok = spoken_of(first) and spoken_of(second, against_lowest)
        if ok:
            return None
        return Problem(
            figure.text,
            f'"{figure.text}" is the difference between {_names(sorted(first))} and {_names(sorted(second))} in the tool '
            "results, and the sentence sets it between other insurers. Name those two beside it.",
        )
    if not _is_gap(sentence, figure):
        return None
    value = round(float(figure.value), 2)

    def real(first: str, second: str) -> bool:
        if value in panel.gaps(first, second):
            return True
        if _PRICE_PART.search(sentence.text):
            for _, one, _, other in ledger.line_differences(value):
                if {_code(one.insurer), _code(other.insurer)} == {first, second}:
                    return True
            if any(source.topic == "addon_price" for source in ledger.sources_for(value, "amount")):
                return True  # the price of an add-on, stated beside the insurers
        return False

    def wrong(first: str, second: str) -> Problem:
        gaps = {gap for gap in panel.gaps(first, second) if gap}
        hint = f" In the tool results it is {' or '.join(_rupees(gap) for gap in sorted(gaps))}." if gaps else ""
        return Problem(
            figure.text, f'"{figure.text}" is not the difference between the premiums of {_names((first, second))}.{hint}',
        )

    lowest = _against_lowest(sentence, figure, reply)
    if lowest is not None:
        if lowest[1]:
            return None
        return Problem(
            figure.text,
            f'"{figure.text}" is not what lies between the premium of {catalog.insurer_name(lowest[0])} and the lowest '
            "premium in the tool results. Use the difference the compare tool returns for that insurer.",
        )
    pair = _pair(sentence, figure)
    if pair is not None and pair[0] != pair[1]:
        first, second, cheaper = pair
        if not real(first, second):
            return wrong(first, second)
        other = second if cheaper == first else first
        if cheaper and panel.cheaper(cheaper, other, value) is False:
            return Problem(
                figure.text,
                f'"{figure.text}" is the difference the other way round: in the tool results {catalog.insurer_name(other)} '
                f"is the cheaper of the two, not {catalog.insurer_name(cheaper)}.",
            )
        return None
    named = list(dict.fromkeys(sentence.insurers))
    start, end = sentence.span(figure)
    left, right = _subject(sentence, figure), sentence.first_after(end)
    linked = right is not None and _is_object(sentence.text[end:right[1]])
    if left is not None and linked and left[0] != right[0]:
        # "A is ₹x less than your current insurer", "A is ₹x above B and ₹y below C": the difference of those two.
        if not real(left[0], right[0]):
            if panel.gaps(left[0], right[0]):
                return wrong(left[0], right[0])  # the tools returned both premiums, and this is not what lies between them
            if all(_involves(value, code, ledger) is False for code in (left[0], right[0])):
                return wrong(left[0], right[0])
        return None
    saver = _saves_with(sentence, figure, named, reply) or _dearer_with(sentence, figure, named, reply)
    if saver is not None:
        return saver
    alone = len(named) == 1 and (linked or sentence.last_before(start) is not None)
    if alone and _involves(value, named[0], ledger) is False:
        return Problem(
            figure.text,
            f'"{figure.text}" is not a difference the tools returned for {catalog.insurer_name(named[0])}. '
            "Say which two prices it lies between.",
        )
    return None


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


def _topic_and_time(sentence: _Sentence, reply: _Reply) -> list[Problem]:
    """A No Claim Bonus that is really a share of claims paid; "at renewal" said of today's figure; and
    "now" said of the renewal one. (Figures stated by reference are read by ``_moment``.)"""
    problems: list[Problem] = []
    ledger = reply.ledger
    text = sentence.text
    for label, word, kind, topic in (("No Claim Bonus", _NCB, "percent", "ncb"), ("insured value", _IDV, "amount", "idv")):
        if not word.search(text):
            continue
        about: list[tuple[Figure, list[Source]]] = []
        for position, figure, source in sentence.items:
            if source is None or (figure.kind != kind and not (kind == "amount" and reply.is_amount(position, figure))):
                continue
            held = reply.held(position, figure, kind)
            if not held or any(item.from_text for item in held):
                continue
            on_topic = [item for item in held if item.topic == topic]
            if on_topic and (topic == "ncb" or len(on_topic) == len(held)):
                if position not in reply.bound:
                    about.append((figure, on_topic))
            elif topic == "ncb" and all(item.topic == "claims_paid" for item in held) and not _CLAIMS_PAID.search(text):
                problems.append(Problem(
                    figure.text, f'"{figure.text}" is a share of claims paid in the tool results, not a No Claim Bonus.',
                ))
        if len(about) != 1 or _MOVES.search(text):
            continue
        at_renewal, now = bool(_AT_RENEWAL.search(text)), bool(_NOW.search(text))
        if at_renewal == now:
            continue
        figure, held = about[0]
        if now:
            # "Your bonus is 35% now", when 35% is what it becomes at renewal
            if not any(item.when == "now" for item in held):
                problems.append(Problem(
                    figure.text,
                    f'"{figure.text}" is the {label} at renewal in the tool results, not the one on the expiring policy. '
                    'Say "at renewal" for the renewal figure, and state each with the time the tool gives it.',
                ))
            continue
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


MOMENT_FIELDS: dict[tuple[str, str], tuple[str, ...]] = {
    ("ncb", "now"): ("get_renewal.ncb_percent_now", "explain_price_change.previous_ncb_percent"),
    ("ncb", "renewal"): ("get_renewal.ncb_percent_at_renewal", "explain_price_change.new_ncb_percent", "get_quotes.ncb_percent"),
    ("idv", "now"): ("get_renewal.insured_value_now", "explain_price_change.previous_idv"),
    ("idv", "renewal"): ("get_quotes.idv", "compare_quotes.idv", "explain_price_change.new_idv"),
}
"""RR-109: the fields that hold the bonus and the insured value, by moment. The note for a retry names the ones
of a tool the conversation has called, so the model can write the figure it meant."""
MOMENT_WORDS = {
    ("ncb", "now"): "the No Claim Bonus on the expiring policy (today's)",
    ("ncb", "renewal"): "the No Claim Bonus at renewal",
    ("idv", "now"): "the insured value on the expiring policy (today's)",
    ("idv", "renewal"): "the insured value at renewal",
}


def moment_fields(ledger: Ledger, topic: str, when: str) -> list[str]:
    """The fields of tools called in this conversation that hold the bonus or the insured value of that moment."""
    called = {name for name, result in ledger.results if isinstance(result, dict) and "error" not in result}
    found = []
    for ref in MOMENT_FIELDS.get((topic, when), ()):
        tool, _, key = ref.partition(".")
        if tool in called and any(name == tool and isinstance(result, dict) and key in result for name, result in ledger.results):
            found.append(ref)
    return found


def _moment(sentence: _Sentence, position: int, figure: Figure, reply: _Reply) -> Problem | None:
    """A bonus or an insured value stated by reference: its field says whether it is the one on the
    expiring policy or the one at renewal, and the sentence must not say the other. The word that stands
    nearest to the figure decides ("25% now and 35% at renewal"). With no word for its own moment in the
    sentence, the figure passes only as the first of "from <now> to <at renewal>"."""
    exact = reply.bound.get(position)
    source = exact.source if exact is not None else None
    if source is None or not source.when:
        return None
    text, own = sentence.text, source.when
    start, end = sentence.span(figure)
    marks = [(m.start(), m.end(), "renewal") for m in _AT_RENEWAL.finditer(text)]
    marks += [(m.start(), m.end(), "now") for pattern in (_NOW, _EARLIER) for m in pattern.finditer(text)]
    partner = None
    for other_position, other, _ in sentence.items:
        held = reply.bound.get(other_position)
        if other is not figure and held is not None and held.source is not None and held.source.topic == source.topic \
                and held.source.when and held.source.when != own:
            partner = other
    in_order = partner is not None and ((own == "now") == (figure.start < partner.start))
    label = "No Claim Bonus" if source.topic == "ncb" else "insured value"
    when = {"now": "on the expiring policy", "renewal": "at renewal"}
    other = "renewal" if own == "now" else "now"
    hint = moment_fields(reply.ledger, source.topic, other)
    problem = Problem(
        figure.text,
        f'"{figure.text}" is the {label} {when[own]} in the tool results, and the sentence says it of another time. '
        f'Write "{"now" if own == "now" else "at renewal"}" right beside it.'
        + (f" For {MOMENT_WORDS[(source.topic, other)]}, use {{{{{hint[0]}}}}}." if hint else ""),
    )
    contrast = False
    if partner is not None:
        # "₹7,50,000 against ₹8,75,000 last year": a word for a time right after the other figure is that figure's.
        # When it is the other figure's own time, this figure is, by contrast, the other moment; when it is this
        # figure's time, the two are swapped ("25% against 35% last year").
        def after(at: int) -> list[tuple[int, int, str]]:
            gap = re.match(r"\s*(?:\([^)]*\)\s*)?", text[at:])
            return [mark for mark in marks if mark[0] == at + (gap.end() if gap else 0)]
        right_after = after(partner.end - sentence.start)
        if right_after and partner.start > figure.start and not after(end):  # a word right after this figure is its own
            if any(kind == own for _, _, kind in right_after):
                return problem
            marks = [mark for mark in marks if mark not in right_after]
            contrast = True
    if not marks:
        return None if partner is None or in_order or contrast else problem
    # The figure's own clause speaks first ("X at renewal (Y on the current policy)"); then the nearest word.
    cuts = [0] + [m.end() for m in _CLAUSE.finditer(text) if m.end() <= start] + [len(text)]
    low = max(cut for cut in cuts if cut <= start)
    high = min([m.start() for m in _CLAUSE.finditer(text) if m.start() >= end] + [len(text)])
    inside = {kind for a, b, kind in marks if low <= a and b <= high}
    if own in inside:
        return None
    if inside:
        return None if in_order and not any(kind == own for _, _, kind in marks) else problem
    distance = lambda mark: (mark[0] - end) if mark[0] >= end else (start - mark[1])
    nearest = min(marks, key=distance)
    if nearest[2] == own:
        return None
    if any(kind == own for _, _, kind in marks):
        return problem
    return None if in_order else problem


_COVER_WORDS = {
    "third_party": _THIRD_PARTY,
    "own_damage": _rx(r"\bown[\s-]damage\b"),
    "comprehensive": _rx(r"\bcomprehensive\b"),
    "zero_dep": _rx(r"\bzero[\s-]*dep\w*", r"\bnil[\s-]*dep\w*"),
    "roadside_assistance": _rx(r"\broadside\b", r"\brsa\b"),
    "engine_protect": _rx(r"\bengine\s+protect\w*"),
    "consumables": _rx(r"\bconsumables?\b"),
}


def _cover_differs(quoted: str, today: str) -> tuple[str, list[str], list[str]]:
    """How a quote set differs from today's cover: (another cover type or "", add-ons taken out, add-ons put in)."""
    cover, _, addons = quoted.partition("|")
    todays_cover, _, todays_addons = today.partition("|")
    has, had = set(filter(None, addons.split(","))), set(filter(None, todays_addons.split(",")))
    return (cover if cover != todays_cover else ""), sorted(had - has), sorted(has - had)


def _cover_words(quoted: str, today: str) -> str:
    cover, out, added = _cover_differs(quoted, today)
    parts = [cover.replace("_", " ") + " only"] if cover else []
    parts += [f"without {name.replace('_', ' ')}" for name in out] + [f"with {name.replace('_', ' ')}" for name in added]
    return ", ".join(parts) or "another cover"


def _cover_named(quoted: str, today: str, so_far: str, *, a_difference: bool = False) -> bool:
    """Has the reply named this cover by now? Another cover type by its name ("third party"); an add-on taken
    out by its name together with a word that takes it out ("without zero dep", "zero dep ke bina"). For the
    difference between two covers the add-on's name is enough ("zero dep adds ₹2,655")."""
    cover, out, added = _cover_differs(quoted, today)
    if cover:
        return bool(_COVER_WORDS[cover].search(so_far)) if cover in _COVER_WORDS else True
    named = [name for name in out + added if name in _COVER_WORDS and _COVER_WORDS[name].search(so_far)]
    if not named:
        return not (out or added)
    return bool(_WITHOUT.search(so_far)) if any(name in out for name in named) and not a_difference else True


def _cover(sentence: _Sentence, position: int, figure: Figure, reply: _Reply) -> Problem | None:
    """A figure stated by reference that is for another cover than today's (third party only, or without an
    add-on): the reply must have named that cover by the time it states the figure."""
    exact = reply.bound.get(position)
    today = reply.panel.todays_cover
    if exact is None or not today:
        return None
    for source in exact.sources:
        quoted = source.quote_set
        if "|" not in quoted or quoted == today or _cover_named(quoted, today, reply.so_far, a_difference=bool(exact.how)):
            continue
        return Problem(
            figure.text,
            f'"{figure.text}" is a figure for another cover than today\'s ({_cover_words(quoted, today)}), and the reply '
            "does not say so. Name the cover beside the figure.",
        )
    return None


_FLAG_PRONOUN = re.compile(r"\b(?:it|it's|it’s|its|this\s+one|that\s+one|they|both|woh|wo|yeh|ye)\b", re.I)
_FLAG_TWICE = re.compile(r"\bcashless\b[^.;]*\b(?:which|that|who)\b", re.I)
_SAID_TWICE = re.compile(
    r"\b(?P<first>(?:not\s+)?cashless\s+at\s+your\s+dealer['’]s\s+workshop)\s*,?\s*(?:which|that|who)\s+(?:is|are)\s+"
    r"(?:also\s+|still\s+)?(?:not\s+)?cashless\s+at\s+your\s+dealer['’]s\s+workshop\b", re.I,
)


_CASHLESS_PHRASE = re.compile(r"\b(?P<not>not\s+)?cashless\s+at\s+(?:your|the)\s+dealer['’]s\s+workshop\b", re.I)
_GROUPS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("lowest", _rx(r"\b(?:the|your)\s+(?:cheapest|least\s+expensive|lowest[\s-]priced|lowest[\s-]cost|budget)(?:\s+(?:one|option|insurer|quote))?\b",
                   r"\bthe\s+lowest\s+premium\b")),
    ("cheaper", _rx(r"\bthe\s+cheaper\s+(?:one|option|insurer)s?\b", r"\bthe\s+cheaper\s+ones\b")),
    ("each", _rx(r"\b(?:each|all|every\s+one|any)\s+of\s+(?:them|these|those)\b", r"\beach\s+(?:option|insurer|one)\b",
                 r"\bwhichever\s+(?:one\s+)?(?:you\s+)?(?:pick|choose|take)\b",
                 r"\bevery\s+(?:option|insurer|quote)\b", r"\ball\s+(?:the\s+)?(?:options|insurers|quotes)\s+on\s+the\s+(?:price\s+)?card\b",
                 r"\bany\s+(?:option|insurer|quote)\s+(?:you\s+)?(?:choose|pick|take)\b")),
    ("switch", _rx(r"\b(?:if|when|once)\s+you\s+switch\b", r"\bafter\s+switching\b", r"\bby\s+switching\b",
                   r"\bthe\s+new\s+insurer\b", r"\bswitching\s+(?:means|keeps|still)\b", r"\bshould\s+you\s+switch\b",
                   r"\b(?:move|moving|switch|switching|go|going)\s+(?:over\s+)?to\s+(?:another|a\s+new|a\s+different)\s+insurer\b")),
)
_HEDGED = _rx(r"\bmay\b", r"\bmight\b", r"\bcould\b", r"\bcan\b", r"\bsome\b", r"\bnot\s+(?:all|every)\b", r"\bmost\b",
              r"\bwhether\b", r"\bif\s+it\b", r"\bdepends\b", r"\bcheck\b", r"\bshows?\b")


def _cashless_of_a_group(sentence: _Sentence, panel: Panel, context: list[str] | None) -> list[Problem]:
    """Gate round 3: "The cheapest is cashless at your dealer's workshop", "If you switch, you stay cashless ...",
    "Whichever you pick, you are cashless ...": a cashless claim that names no insurer and is said of a ranking, of
    the other options or of every option is read against the insurers it means, by hand or by reference."""
    text = sentence.text
    if sentence.is_question or not panel.cashless:
        return []
    for phrase in _CASHLESS_PHRASE.finditer(text):
        opens = max([m.end() for m in re.finditer(r"[;:]|\.\s", text[:phrase.start()])] + [0])
        lead = text[opens:phrase.start()]
        if any(not _CURRENT_ALIAS.fullmatch(text[start:finish]) for _, start, finish in sentence.named):
            continue                                   # named ("HDFC ERGO: ..., but cashless"): the rules on a named insurer read it
        found = next(((kind, m) for kind, pattern in _GROUPS for m in [pattern.search(lead)] if m), None)
        if found is None or _HEDGED.search(lead) or _HEDGED.search(text[phrase.end():phrase.end() + 40]):
            continue
        kind, match = found
        prices = next(iter(panel.price_sets()), {})
        options = [code for code in (panel.card or list(prices)) if code in panel.cashless]
        if kind == "lowest":
            group = sorted(panel.lowest)
        elif kind == "each":
            group = [code for code in (context or []) if code in panel.cashless]
            group = group if len(group) >= 2 else options
        elif kind == "cheaper":
            mine = prices.get(panel.current)
            group = [code for code in options if mine is not None and code in prices and prices[code] < mine]
        else:
            group = [code for code in options if code != panel.current]
        group = [code for code in group if code in panel.cashless]
        if not group:
            continue
        denied = bool(phrase.group("not") or _DENIES.search(text[match.end():phrase.start()]) or _LOSES.search(lead))
        wrong = [code for code in group if panel.cashless[code] == denied]
        if wrong:
            fact = "is cashless" if denied else "is not cashless"
            return [Problem(phrase.group(), f'"{text[opens:phrase.end()].strip()}" is not true of every insurer it is said of: '
                                            f"the tool results say that {_names(wrong)} {fact} at the dealer's workshop. "
                                            "Name each insurer with its own fact.")]
    return []


def _said_twice(sentence: _Sentence) -> list[Problem]:
    """RR-117: "SBI General is not cashless at your dealer's workshop, which is not cashless at your dealer's
    workshop": the same fact twice in one clause, the sign of a reference written where a name belongs."""
    found = _SAID_TWICE.search(sentence.text)
    if found is None or any(found.start() <= start < found.end() for _, start, _ in sentence.named):
        return []
    return [Problem(found.group(), f'"{found.group()}" says the same thing twice, where an insurer\'s name belongs. '
                                   "Write each insurer's name, then the fact once.")]


def _flag(sentence: _Sentence, mark: tuple[int, int, str], reply: _Reply) -> Problem | None:
    """"Cashless at your dealer's workshop" written by reference: it is the fact of one insurer's row, so the
    sentence must say it of that insurer (the name it follows, or the insurer the reply was speaking of)."""
    start, end, code = mark
    before, after = sentence.last_before(start), sentence.first_after(end)
    given = before[0] if before is not None else (after[0] if after is not None else "")
    lead = _BULLET.sub("", sentence.text[:start])
    if not given and code in reply.context:
        # "Yes: cashless at your dealer's workshop", "You keep cashless ...": said of the insurer spoken of. Not where a
        # name belongs: "The cheapest option that is <flag> costs ...", "The one to look at for <flag> is on the card"
        as_subject = re.match(r"\s+(?:is|are|has|have|costs?|offers?|charges?|gives?)\b", sentence.text[end:], re.I) \
            or (not lead.strip(" *_\"“'(") and not _BULLET.match(sentence.text))
        if not as_subject:
            return None
        words = sentence.text[start:end]
        return Problem(words, f'"{words}" stands where an insurer\'s name belongs. Write the insurer\'s name, then say '
                              "whether it is cashless at your dealer's workshop.")
    if given == code and before is not None and _FLAG_TWICE.search(sentence.text[before[2]:start]):
        words = sentence.text[before[1]:end]
        return Problem(words, f'"{words}" says the same of {catalog.insurer_name(code)} twice: a reference stands where a '
                              "name belongs. Write the insurer's name, then the fact once.")
    if given == code:
        return None
    words = sentence.text[start:end]
    said = f"the sentence says it of {catalog.insurer_name(given)}" if given else "the sentence does not say of whom"
    return Problem(
        words, f'"{words}" is what the tools say of {catalog.insurer_name(code)}, and {said}. Write it right after '
               "that insurer's name.",
    )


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


def _addon_saving(sentence: _Sentence, position: int, figure: Figure, reply: _Reply) -> Problem | None:
    """The price of an add-on before GST, stated as what the owner saves."""
    held = reply.held(position, figure, "amount")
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


def _direction(sentence: _Sentence, position: int, figure: Figure, reply: _Reply) -> Problem | None:
    """A change against last year, stated the wrong way round ("up ₹3,221" when the premium is down)."""
    ledger = reply.ledger
    held = reply.held(position, figure, "amount")
    if not held or any(source.topic != "change" or source.sign == 0 for source in held):
        return None
    if any(_line_key(ledger, source) == "ncb_discount" for source in held):
        return None  # a bigger discount is a negative change: "more" and "less" both read naturally
    before, after = sentence.before(figure), sentence.after(figure)
    up = bool(_AFTER_UP.match(after) or _BEFORE_UP.search(before))
    down = bool(_AFTER_DOWN.match(after) or _BEFORE_DOWN.search(before))
    if up == down:
        return None
    lead = re.split(r"[,;:(]", sentence.before(figure, 200))[-1]   # the clause the figure stands in
    if _LAST_YEAR_FIRST.search(lead) and not _THAN_LAST_YEAR.search(lead) and not _THIS_YEAR.search(lead):
        up = not up  # "Last year you paid ₹3,221 more": said of last year, so this year went the other way
    if all((source.sign > 0) != up for source in held):
        way = "went down" if up else "went up"
        return Problem(
            figure.text, f'The tool result shows that this {way} by "{figure.text}" against last year, not the other way.',
        )
    return None


def _which_year(sentence: _Sentence, position: int, figure: Figure, reply: _Reply) -> Problem | None:
    """A figure of the price change with "last year" or "this year" right beside it: last year's figures are
    the tool's ``previous`` ones, this year's are the others ("Last year's premium was ₹15,508", when that is
    this year's)."""
    held = reply.held(position, figure, "amount")
    mine = [source for source in held if source.tool == "explain_price_change" and not source.from_text]
    if not mine or any(source.topic == "change" for source in held):
        return None
    before, after = sentence.before(figure, 60), sentence.after(figure, 30)
    said_last = bool((_LAST_YEAR_BEFORE.search(before) and not _THAN_LAST_YEAR.search(before)) or _LAST_YEAR_AFTER.match(after))
    said_this = bool(_THIS_YEAR_BEFORE.search(before) or _THIS_YEAR_AFTER.match(after))
    if said_last == said_this:
        return None
    earlier = [source for source in held if "previous" in source.path]
    if said_last and not earlier:
        return Problem(figure.text, f'"{figure.text}" is this year\'s figure in the tool results, not last year\'s.')
    if said_this and len(earlier) == len(held):
        this_year = (_THIS_YEAR_BEFORE.search(before) or _THIS_YEAR_AFTER.match(after)).group()
        if re.fullmatch(r"\s*(?:\([^)]*\)\s*)?(?:(?:is|are)\s+)?now\s*", this_year, re.I) \
                and all(source.when == "now" for source in earlier):
            return None  # the expiring policy's insured value is today's: "₹8,75,000 now" (the rule on moments reads it)
        return Problem(figure.text, f'"{figure.text}" is last year\'s figure in the tool results, not this year\'s.')
    return None


def _line_keys(source: Source, ledger: Ledger) -> set[str]:
    """The line of a premium a source is: ``own_damage``, ``gst``, an add-on by its name (with ``addons``,
    which it is part of). Empty for a field that is not a line (a premium total, an insured value)."""
    if source.from_text:
        return set()
    if source.tool == "explain_price_change" and source.path.startswith("lines["):
        key = _line_key(ledger, source)
        return {key} if key else set()
    if source.line == "addon":
        return {source.path.rsplit(".", 1)[-1], "addons"}
    if source.line and source.line != "total":
        return {source.line}
    if source.field == "price_before_gst" and 0 < source.result <= len(ledger.results):
        # explain_term's own figure for the add-on it was asked about
        note = ledger.results[source.result - 1][1]
        figure = note.get("your_figure") if isinstance(note, dict) else None
        addon = str(figure.get("addon") or "") if isinstance(figure, dict) else ""
        return {addon, "addons"} if addon else set(_ADDON_KEYS) | {"addons"}
    return set()


def _addons_in(source: Source, ledger: Ledger) -> set[str]:
    """The add-ons of the quote an add-ons line belongs to (``{"zero_dep", "roadside_assistance"}``); empty when
    the tool result does not say."""
    if "|" in source.quote_set:
        return {item for item in source.quote_set.split("|", 1)[1].split(",") if item}
    result = ledger.results[source.result - 1][1] if 0 < source.result <= len(ledger.results) else None
    if not isinstance(result, dict):
        return set()
    found: set[str] = set()
    for name in ("addons", "new_addons", "previous_addons"):
        if isinstance(result.get(name), list):
            found |= {str(item) for item in result[name]}
    return found


def _which_line(sentence: _Sentence, position: int, figure: Figure, reply: _Reply) -> Problem | None:
    """A line of a premium called by another line's name: "GST on SBI General is ₹9,849" (its own-damage
    price), "Roadside assistance costs ₹2,250" (the price of zero dep), "GST went down by ₹1,763"."""
    held = reply.held(position, figure, "amount")
    if not held:
        return None
    keys: set[str] = set()
    for source in held:
        found = _line_keys(source, reply.ledger)
        if not found:
            return None  # the figure is also something that is not a line: left to the other rules
        keys |= found
    text = _GST_ASIDE.sub(" ", sentence.text)
    named = {key for key, words in _LINE_WORDS if words.search(text)}
    if not named or named & keys:
        return None
    if named & _ADDON_KEYS and "addons" in keys and not keys & _ADDON_KEYS:
        # The add-ons line named by its add-ons ("Zero dep and roadside assistance together cost ₹2,850") passes only
        # when the sentence names every add-on of that quote: "Zero dep adds ₹2,850", when ₹2,850 is zero dep and
        # roadside assistance together, gives one add-on the price of both.
        if any(_addons_in(source, reply.ledger) and _addons_in(source, reply.ledger) <= named for source in held
               if "addons" in _line_keys(source, reply.ledger)):
            return None
    return Problem(
        figure.text,
        f'"{figure.text}" is the {" or ".join(sorted(key.replace("_", " ") for key in keys))} line in the tool results, and '
        "the sentence calls it by another line's name.",
    )


_INCL_GST = _rx(r"\b(?:including|incl\.?|inclusive\s+of|with|after)\s+(?:the\s+)?gst\b",
                r"\bgst\s+(?:included|inclusive|ke\s+saath|shaamil|mila\s*kar|milake)\b", r"\ball[\s-]+in(?:clusive)?\b")
_PRICE_SAID = _rx(r"\bcost(?:s|ing)?\b", r"\bpa(?:y|ys|ying|id)\b", r"\bpremium\b", r"\bprice[sd]?\b", r"\btotal\b",
                  r"\bcharge[sd]?\b", r"\bset\s+you\s+back\b", r"\bcomes?\s+to\b", r"\bworks?\s+out\b", r"\bquote[sd]?\b",
                  r"\blag(?:ega|egi|enge|ta|ti)\b", r"\bdena\b", r"\bdeni\b")
_A_LINE_SAID = _rx(r"\bline\b", r"\bbreakdown\b", r"\bdiscount\b", r"\bpart\s+of\b", r"\bof\s+which\b", r"\bmade\s+up\b",
                   r"\bsplit\b", r"\bincludes?\b", r"\bout\s+of\b")
_LINE_NAMES = {"net": "net (before GST)", "own_damage": "own damage", "third_party": "third party", "gst": "GST",
               "addons": "add-ons", "addon": "add-on", "ncb_discount": "No Claim Bonus discount"}


def _line_as_price(sentence: _Sentence, position: int, figure: Figure, reply: _Reply) -> Problem | None:
    """RR-110: a line of an insurer's breakdown stated as what the owner pays ("SBI General costs ₹12,668", "With
    SBI General you pay ₹12,668", "SBI General is ₹12,668", "SBI General's premium is {{...breakdown.net}}
    including GST"). A line passes where the sentence says which line it is (or, for the net line, "before GST"),
    and never as an amount "including GST". Every field that holds the figure must be a line of a breakdown."""
    exact = reply.bound.get(position)
    if exact is not None and exact.how:
        return None
    held = reply.held(position, figure, "amount")
    if not held or any(source.from_text or not source.breakdown or not source.line or source.line == "total" for source in held):
        return None
    if _is_gap(sentence, figure):
        return None
    text = sentence.text
    lines = {source.line for source in held}
    before_gst = bool(_BEFORE_GST.search(text))
    start, end = sentence.span(figure)
    low = max([m.end() for m in re.finditer(r"[,;(]", text[:start])] + [0])
    high = min([end + m.start() for m in re.finditer(r"[,;)]", text[end:])] + [len(text)])
    with_gst = bool(_INCL_GST.search(text[low:high])) and "gst" not in lines and not before_gst  # in the figure's clause
    if not with_gst:
        if not (sentence.named or _PRICE_SAID.search(text)):
            return None
        if before_gst and "net" in lines:
            return None                                   # "SBI General costs ₹12,668 plus GST"
        bare = _GST_ASIDE.sub(" ", text)
        if any(words.search(text if key == "gst" and "gst" in lines else bare) for key, words in _LINE_WORDS) \
                or _A_LINE_SAID.search(bare):
            return None                                   # the line is named: ``_which_line`` checks it is the right one
    codes = sorted({_code(source.insurer) for source in held if _code(source.insurer)})
    whose = f" of {_names(codes)}'s quote" if 0 < len(codes) <= 2 else ""
    premiums = sorted({prices[code] for source in held for code in codes
                       for prices in [reply.panel.premiums.get(source.quote_set) or {}] if code in prices})
    total = f" {_names(codes)}'s premium is {' or '.join(_rupees(p) for p in premiums)}." if premiums and len(codes) == 1 else ""
    return Problem(
        figure.text,
        f'"{figure.text}" is the {" or ".join(sorted(_LINE_NAMES.get(line, line) for line in lines))} line{whose} in the '
        f"tool results, not the premium the owner pays{' including GST' if with_gst else ''}.{total} Say which line it is, "
        "or state the premium.",
    )


_PAST = _rx(r"\bwas\b", r"\bwere\b", r"\bpaid\b", r"\bcharged\b", r"\bused\s+to\b", r"\bth[ai]\b", r"\bearlier\b",
            r"\bbefore\b", r"\bfrom\b", r"\bprevious\w*", r"\bexpiring\b", r"\bold\b", r"\bagainst\b", r"\bcompared\b",
            r"\bvs\.?(?!\w)", r"\bversus\b", r"\bpichh?l[ei]\b", r"\blast\s+year", r"\bse\b")
_UP_WORDS = _rx(r"\b(?:went|gone|goes|go|going|has\s+gone|moved?|moves)\s+up\b", r"\brose\b", r"\brisen\b", r"\brises?\b",
                r"\bincreas(?:e|es|ed|ing)\b", r"\bhigher\b", r"\bbadh\w*", r"\bjump\w*", r"\bclimb\w*")
_DOWN_WORDS = _rx(r"\b(?:went|gone|goes|go|going|has\s+gone|came|comes|come|moved?|moves)\s+down\b", r"\bfell\b", r"\bfallen\b",
                  r"\bfalls?\b", r"\bdropp?(?:ed|s)?\b", r"\bdecreas(?:e|es|ed|ing)\b", r"\breduc(?:e|es|ed|ing)\b", r"\blower\b",
                  r"\bghat\w*", r"\bcut\b")


def _last_year(source: Source) -> bool:
    return source.tool == "explain_price_change" and source.field.startswith("previous") and not source.from_text


def _not_this_price(sentence: _Sentence, position: int, figure: Figure, reply: _Reply) -> Problem | None:
    """RR-112: an insured value, or last year's premium, stated as what the owner pays ("You pay ₹8,75,000 with HDFC
    ERGO", "SBI General costs ₹7,50,000", "You pay ₹18,729 to renew with HDFC ERGO")."""
    exact = reply.bound.get(position)
    if exact is not None and exact.how:
        return None
    held = reply.held(position, figure, "amount")
    text = sentence.text
    if not held or any(source.from_text for source in held) or _is_gap(sentence, figure) or not _PRICE_SAID.search(text):
        return None
    if all(source.topic == "idv" for source in held) and not _IDV.search(text):
        return Problem(figure.text, f'"{figure.text}" is an insured value in the tool results, not a price. Call it the insured value.')
    if all(_last_year(source) for source in held) and not _PAST.search(text):
        return Problem(
            figure.text, f'"{figure.text}" is last year\'s figure in the tool results, not what the owner pays now. Say "last year".',
        )
    return None


def _moves_way(sentence: _Sentence, reply: _Reply) -> list[Problem]:
    """RR-112: "Your premium went up from ₹18,729 to ₹15,508": a figure of last year and one of this year, joined by
    "from ... to", must go the way the words say, and in that order (last year's first)."""
    places = {id(item): position for position, item, _ in sentence.items}
    for position, figure, source in sentence.items:
        if source is None:
            continue
        run, kind = _run(sentence, figure)
        if kind != "moves" or len(run) != 2 or run[0] is not figure:
            continue
        second = run[1]
        # the words of the run's own clause: "your bonus goes from 25% to 35%, which makes the premium lower" says
        # nothing of the bonus going down
        start, end = figure.start - sentence.start, second.end - sentence.start
        low = max([m.end() for m in re.finditer(r"[,;:(]", sentence.text[:start])] + [0])
        high = min([end + m.start() for m in re.finditer(r"[,;:)]|\s(?:which|and|but|so)\s", sentence.text[end:])]
                   + [len(sentence.text)])
        clause = sentence.text[low:high]
        up, down = bool(_UP_WORDS.search(clause)), bool(_DOWN_WORDS.search(clause))
        if up == down:
            continue
        first_held = reply.held(position, figure)
        second_held = reply.held(places.get(id(second), -1), second)
        if not first_held or not second_held:
            continue
        old_first = all(_last_year(item) for item in first_held)
        old_second = all(_last_year(item) for item in second_held)
        mine = any(item.tool == "explain_price_change" for item in first_held + second_held)
        if not mine or old_first == old_second:
            continue
        words = f"{figure.text} to {second.text}"
        if old_second:
            return [Problem(words, f'"{figure.text}" is this year\'s figure and "{second.text}" last year\'s in the tool results: '
                                   "the change goes from last year's figure to this year's.")]
        rose = float(second.value) > float(figure.value)
        if rose != up and float(second.value) != float(figure.value):
            return [Problem(words, f"The tool results show that it went {'up' if rose else 'down'} from {figure.text} to "
                                   f"{second.text}, not {'down' if rose else 'up'}.")]
    return []


def _called(sentence: _Sentence, position: int, figure: Figure, reply: _Reply) -> Problem | None:
    """The words right before a figure name what it is: "share of claims paid is 35%" (a bonus), "the insured
    value with SBI General is ₹14,948" (a premium), "the total tax on SBI General is ₹14,948". The figure must
    come from a field of that kind."""
    before = _GST_ASIDE.sub(" ", sentence.before(figure, 70))
    held = reply.held(position, figure)
    if not held or any(item.from_text for item in held):
        return None
    for label, pattern, fits in _CALLED:
        if pattern.search(before) and not any(fits(item, reply.ledger) for item in held):
            return Problem(
                figure.text, f'"{figure.text}" is called {label} in the draft, and in the tool results it is another kind of figure.',
            )
    return None


def _counts(sentence: _Sentence, position: int, figure: Figure, source: dict[str, Any] | None, reply: _Reply) -> Problem | None:
    """"30 garages", "30 insurers answered": a count must come from a field that counts that thing."""
    if source is None or source.get("tool") == "allow-list" or figure.kind not in ("number", "percent"):
        return None
    after = sentence.after(figure, 40)
    for pattern, fields in _COUNT_OF:
        unit = pattern.match(after)
        if unit is None:
            continue
        held = reply.held(position, figure)
        if not held or any(item.from_text or any(name in item.path for name in fields) for item in held):
            return None
        words = (figure.text + after[:unit.end()]).strip()
        return Problem(words, f'"{words}" is not a count any tool returned for that: the number comes from another field.')
    return None


def _not_a_field(sentence: _Sentence, figure: Figure) -> Problem | None:
    """An amount called something no tool returns: "The processing fee is ₹14,948". The number may be one
    a tool returned; a fee, a charge, a refund or a cashback is not."""
    label = _LABEL_BEFORE.search(sentence.before(figure, 70)) or _LABEL_AFTER.match(sentence.after(figure, 50))
    if label is None:
        return None
    words = " ".join(label.group("label").split())
    return Problem(
        figure.text,
        f'"{figure.text}" is called a {words.lower()} in the draft, and no tool returns such an amount. State a figure as '
        "what the tool returned it as (a premium, a line of its breakdown, an insured value), or leave it out.",
    )


def _start_or_end(sentence: _Sentence, reply: _Reply) -> list[Problem]:
    """What a date is said to be. A date said to be when the policy ends must not be a start date only (and
    the reverse); the day "your policy ends" is not the last day of the renewed policy, nor the day the price
    is held until; and the day a price "is held until" is that day. A date stated by reference is its own
    field's; one written out by hand may be any field that holds it."""
    ledger = reply.ledger
    dates = [(position, figure) for position, figure, source in sentence.items if figure.kind == "date" and source is not None]
    text = sentence.text
    ends, starts = bool(_ENDS.search(text)), bool(_STARTS.search(text))
    if len(dates) != 1:
        return []
    position, figure = dates[0]
    exact = reply.bound.get(position)
    if exact is not None and exact.field:
        names = {re.sub(r"\[\d+\]", "", exact.field.split(".")[-1])}
    else:
        value = str(figure.value)
        held = [
            path for iso, sources in ledger.dates.items() if iso == value or (value.startswith("--") and iso[4:] == value[1:])
            for _, path in sources
        ]
        names = {re.sub(r"\[\d+\]", "", path.split(".")[-1]) for path in held}
    if not names:
        return []
    held_until = bool(_HELD_UNTIL.search(text))
    if held_until and not names & _HOLD_FIELDS:
        return [Problem(figure.text, f'"{figure.text}" is not the day the price is held until in the tool results.')]
    if ends == starts or held_until:
        return []
    if ends and names <= _START_FIELDS:
        return [Problem(figure.text, f'"{figure.text}" is the day the new policy starts in the tool results, not an end date.')]
    if starts and names <= _END_FIELDS:
        return [Problem(figure.text, f'"{figure.text}" is an end date in the tool results, not a start date.')]
    if ends and names <= _HOLD_FIELDS:
        return [Problem(figure.text, f'"{figure.text}" is the day the price is held until in the tool results, not the day the policy ends.')]
    if ends and names <= {"period_end"} and not _AT_RENEWAL.search(text) and not _NEW_POLICY.search(text):
        return [Problem(
            figure.text, f'"{figure.text}" is the last day of the renewed policy in the tool results, not the day the current policy ends.',
        )]
    return []


def _length_of_time(sentence: _Sentence, position: int, figure: Figure, source: dict[str, Any] | None,
                    reply: _Reply) -> Problem | None:
    """"2 weeks", "10 days": the number must come from a field that holds that unit, or from a tool's own sentence."""
    if figure.kind != "number" or source is None or source.get("tool") == "allow-list":
        return None
    unit = _TIME_UNIT.match(sentence.after(figure, 16))
    if unit is None:
        return None
    stem = unit.lastgroup or ""
    held = reply.held(position, figure)
    if any(item.from_text or stem in item.field for item in held):
        return None
    words = (figure.text + sentence.after(figure, 16)[:unit.end()]).strip()
    return Problem(
        words, f'"{words}" is not a length of time any tool returned. State the days a tool gives, or leave it out.',
    )


_ORDINALS = {"second": 2, "2nd": 2, "third": 3, "3rd": 3, "fourth": 4, "4th": 4, "fifth": 5, "5th": 5}
_ORDINAL_PRICE = re.compile(
    r"\b(?P<n>second|third|fourth|fifth|2nd|3rd|4th|5th)[\s-]+(?:(?P<low>lowest|cheapest|least\s+expensive)"
    r"(?:[\s-]+(?:premium|price|priced|quote|option|one))?|(?P<high>costliest|most\s+expensive|highest\s+(?:premium|price|priced|quote)))\b",
    re.I,
)


def _true_ordinal(sentence: _Sentence, found: re.Match[str], panel: Panel) -> bool:
    """RR-117: "Bajaj Allianz is the second lowest", "ICICI Lombard has the second highest premium": true when the
    insurer the plain shape names holds that place among the premiums of today's cover (equal premiums share a
    place). Any other ordinal ("second highest share of claims paid", "next cheapest") is not read."""
    said = _ORDINAL_PRICE.match(sentence.text, found.start())
    if said is None or said.end() < found.end():
        return False
    text = sentence.text
    before, after = sentence.last_before(said.start()), sentence.first_after(said.end())
    if before is not None and said.start() - before[2] <= 60 and _RANK_BEFORE.fullmatch(text[before[2]:said.start()]):
        code = before[0]
    elif after is not None and after[1] - said.end() <= 50 and _RANK_AFTER.fullmatch(text[said.end():after[1]]):
        code = after[0]
    else:
        return False
    place = _ORDINALS[said.group("n").lower()]
    sets = panel.price_sets()
    if not sets:
        return False
    for prices in sets:
        values = sorted(set(prices.values()), reverse=bool(said.group("high")))
        if code not in prices or len(values) < place or prices[code] != values[place - 1]:
            return False
    return True


def _bottom_on_claims(panel: Panel) -> set[str]:
    """The lowest share of claims paid, on the whole panel or among the options of the price card (either is a fact)."""
    found: set[str] = set()
    for scope in (panel.claims_paid, {code: panel.claims_paid[code] for code in panel.card if code in panel.claims_paid}):
        if scope:
            low = min(scope.values())
            found |= {code for code, value in scope.items() if value == low}
    return found


def _rankings(sentence: _Sentence, panel: Panel) -> list[Problem]:
    """"A is the cheapest", "the highest share of claims paid: A": A must hold that place in the tool results.

    Read first in the plain shapes ("A is the", "The cheapest is A"). In any other sentence that names
    insurers and none of them holds the place, the ranking is taken to be said of the name nearest to it
    ("The cheapest of these, by a small margin, turns out to be HDFC ERGO") unless the words between set
    the two apart ("₹560 more than the lowest premium", "the largest network, against 6,800 for HDFC ERGO").
    """
    text = sentence.text
    ordinal = _ORDINAL_RANK.search(text)
    placed = (-1, -1)  # a true "second lowest": its "lowest" is not a first place
    if ordinal and _true_ordinal(sentence, ordinal, panel):
        placed = (ordinal.start(), _ORDINAL_PRICE.match(text, ordinal.start()).end())
        ordinal = None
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
            if placed[0] <= found.start() < placed[1]:
                continue
            if _PLURAL_AFTER.match(text[found.end():]) or _PLURAL_BEFORE.search(text[:found.start()]):
                continue  # "the three lowest premiums", "teen sabse kam premium": no single insurer is ranked
            before, after = sentence.last_before(found.start()), sentence.first_after(found.end())
            holders = {
                "lowest": panel.lowest | (panel.lowest_cashless if re.search(r"\bcashless\b", text, re.I) else set()),
                "most expensive": panel.most_expensive,
                "highest share of claims paid": panel.highest_claims,
                "largest garage network": panel.largest_network,
                "highest (premium or share of claims paid)": panel.most_expensive | panel.highest_claims,
                "lowest share of claims paid (bottom)": _bottom_on_claims(panel),
            }[label]
            if not holders:
                from app.engine import cards_tata  # RR-12: the flag took the sample figures out of the tool results

                if label in ("highest share of claims paid", "largest garage network", "lowest share of claims paid (bottom)") \
                        and cards_tata.enabled():
                    problems.append(Problem(found.group(), f'"{found.group()}" ranks insurers on claims paid or garages, and '
                                            "the tool results hold no claims-paid share or garage count with a named source. "
                                            "Leave it out."))
                    break
                continue  # nothing to read the ranking from: not checked
            ranked = ""
            if before is not None and found.start() - before[2] <= 60 and _RANK_BEFORE.fullmatch(text[before[2]:found.start()]):
                ranked = before[0]
            elif after is not None and after[1] - found.end() <= 50 and _RANK_AFTER.fullmatch(text[found.end():after[1]]):
                ranked = after[0]
            if not ranked:
                # Not a plain shape. A sentence that names a holder of the place may well be about it.
                if holders & set(sentence.insurers):
                    continue
                lead = text[:found.start()]
                if _RANK_AS_REFERENCE.search(lead) or _RANK_SE.match(text[found.end():]):
                    continue  # "₹560 more than the lowest premium": the ranking is what the insurer is set against
                if _DENIES.search(lead) or _SUPPOSES.search(text):
                    continue  # "not the cheapest", "if you want the lowest premium"
                nearest = min(sentence.named, key=lambda item: found.start() - item[2] if item[2] <= found.start()
                              else item[1] - found.end())
                between = text[nearest[2]:found.start()] if nearest[2] <= found.start() else text[found.end():nearest[1]]
                if _SETS_APART.search(between) or re.search(r"[₹\d]", between):
                    continue  # set apart, or the ranking has a figure of its own: "the lowest premium is ₹x and A is ₹y"
                ranked = nearest[0]
            if ranked in holders:
                continue
            problems.append(Problem(
                found.group(),
                f'"{found.group()}" is not true of {catalog.insurer_name(ranked)} in the tool results. '
                f"In the tool results that is {_names(sorted(holders))}.",
            ))
            break
    return problems


def _cashless(sentence: _Sentence, panel: Panel) -> list[Problem]:
    """"A is cashless at your dealer's workshop", "A is not cashless", "Cashless at your dealer's workshop: A and B",
    "with A you lose cashless", "neither A nor B is cashless". RR-111 adds the list item ("A: cashless ...",
    "- A (₹14,948, cashless ...)"), the clause that hangs on the name ("A, which is cashless ...", "A is cheaper and
    cashless ..."), "you keep cashless if you switch to A", and "a tie-up with your dealer" for "cashless"."""
    text = sentence.text
    if not sentence.named or sentence.is_question:
        return []
    for found in _CASHLESS_ANY.finditer(text):
        subjects: list[str] = []
        denied = False
        before = sentence.last_before(found.start())
        gap = text[before[2]:found.start()] if before is not None else ""
        plain = before is not None and _SUBJECT_GAP.fullmatch(gap) and not _JOINS.search(gap)
        hangs = None
        alongside = None
        if before is not None and _ALONGSIDE_TAIL.fullmatch(gap):  # a dash gap also reads as a plain one
            earlier = sentence.last_before(before[1])
            joined = _ALONGSIDE.fullmatch(text[earlier[2]:before[1]]) if earlier is not None else None
            if joined:
                # "SBI General, like HDFC ERGO, is cashless": said of SBI General (and, with "like", of HDFC ERGO too);
                # "SBI General, unlike HDFC ERGO, is not cashless": of SBI General only
                alongside = [earlier[0]] if joined.group("unlike") else [earlier[0], before[0]]
        if alongside is not None:
            plain, hangs = False, None
            subjects = alongside
            denied = bool(_DENIES.search(gap))
            unknown = [code for code in subjects if code not in panel.cashless]
            wrong = [code for code in subjects if code in panel.cashless and panel.cashless[code] == denied]
            if not unknown and wrong:
                fact = "is cashless" if denied else "is not cashless"
                return [Problem("cashless", f"The tool results say that {_names(wrong)} {fact} at the dealer's workshop.")]
            continue
        if before is not None and not plain:
            if _LIST_GAP.fullmatch(gap):
                hangs = _ITEM_BREAK.split(gap)[-1]                       # the item that holds the claim
            elif _RELATIVE_GAP.fullmatch(gap):
                hangs = gap.split(",", 1)[1]
            elif _AND_GAP.fullmatch(gap):
                hangs = _ITEM_BREAK.split(gap)[-1]
        if plain:
            # "A [and B] is/are (not) cashless ..."
            subjects = [before[0]]
            item = before
            while True:
                earlier = sentence.last_before(item[1])
                if earlier is None or not _CHAIN.fullmatch(text[earlier[2]:item[1]]) or _SET_ASIDE.search(text[:earlier[1]]):
                    break  # "Unlike B, A is cashless": B is not one of the insurers it is said of
                subjects.append(earlier[0])
                item = earlier
            # "neither A nor B is cashless" and "with A you lose cashless" deny it of every name they hold
            neither = bool(_NEITHER.search(text[:item[1]]))
            loses = bool(_LOSES.search(gap)) and len(subjects) == 1
            denied = bool(_DENIES.search(gap) or _DENIED_TAIL.match(text[found.end():])) or neither or loses
            # Only the clause that holds the claim decides whether it is a plain one: "Unlike B, A is cashless"
            # and "Only A is cashless" still say it of A; "A is cashless, though not for ..." does not say it plainly.
            opens = max([m.end() for m in _CLAUSE_END.finditer(text) if m.end() <= item[1]] + [0])
            closes = min([m.start() for m in _CLAUSE_END.finditer(text) if m.start() >= found.end()] + [len(text)])
            if not denied and _NEGATIVE.search(_TURNS_ONLY.sub(" ", text[opens:closes])):
                continue
        elif hangs is not None:
            subject = before
            if _AND_GAP.fullmatch(gap) and not _LIST_GAP.fullmatch(gap) and not _RELATIVE_GAP.fullmatch(gap) \
                    and _SET_AGAINST_NAME.search(text[:before[1]]):
                # "A is ₹406 cheaper than B and cashless": said of A, the subject, not of B
                subject = sentence.last_before(before[1])
                if subject is None or _CHAIN.fullmatch(text[subject[2]:before[1]]):
                    continue
            subjects = [subject[0]]
            denied = bool(_DENIES.search(hangs) or _LOSES.search(hangs) or _DENIED_TAIL.match(text[found.end():]))
            closes = min([m.start() for m in _CLAUSE_END.finditer(text) if m.start() >= found.end()] + [len(text)])
            if not denied and _NEGATIVE.search(_TURNS_ONLY.sub(" ", hangs + text[found.start():closes])):
                continue
        else:
            after = sentence.first_after(found.end())
            if after is not None and _WITH_NAME.fullmatch(text[found.end():after[1]]):
                # "Your dealer's workshop is cashless with A", "cashless ... is available with A", "... is missing with A"
                opens = max([m.end() for m in _CLAUSE_END.finditer(text) if m.end() <= found.start()] + [0])
                subjects = [after[0]]
                denied = bool(_DENIES.search(text[opens:found.start()]) or _LOSES.search(text[opens:found.start()])
                              or _MISSING.search(text[found.end():after[1]]) or _DENIES.search(text[found.end():after[1]]))
            else:
                # "Cashless at your dealer's workshop: A, B and C."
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


def _said_number(word: str | None) -> int | None:
    if not word:
        return None
    word = word.lower()
    return int(word) if word.isdigit() else _NUMBER_WORDS.get(word)


def _cashless_many(sentence: _Sentence, panel: Panel, context: list[str] | None = None) -> list[Problem]:
    """"All ten insurers are cashless at your dealer's workshop", "No insurer on the panel is", "3 insurers are":
    said of the whole panel, it must be what the dealer record says. RR-111 adds the card ("All four on the card
    are cashless", "Three of the four on the card are"), a count with no verb or with "not" ("There are 10 insurers
    cashless ...", "6 insurers are not cashless"), "a tie-up with your dealer", and "None of them is cashless",
    said of the insurers the reply was last speaking of (the card, or the panel, when it spoke of none)."""
    text = sentence.text
    known = [code for code, flag in panel.cashless.items() if isinstance(flag, bool)]
    if len(known) < 2 or sentence.is_question or not _CASHLESS_ANY.search(text):
        return []
    have = sum(1 for code in known if panel.cashless[code])
    every = _ALL_CASHLESS.search(text)
    if every and not re.search(r"\bnot\s+$", text[:every.start()], re.I) and have < len(known):
        return [Problem("cashless", f"The tool results say that {have} of the insurers are cashless at the dealer's workshop, not all.")]
    if _NONE_CASHLESS.search(text) and have:
        return [Problem("cashless", f"The tool results say that {have} of the insurers are cashless at the dealer's workshop.")]
    none_of = _NONE_OF_GROUP.search(text)
    if none_of is not None and not sentence.named and not _DENIES.search(none_of.group()[4:]):
        group = [code for code in (context or []) if code in panel.cashless] or (
            panel.card if panel.card and (_CARD_SCOPE.search(text) or not context) else known)
        with_tie_up = [code for code in group if panel.cashless.get(code)]
        if with_tie_up:
            return [Problem(
                none_of.group(), f"The tool results say that {_names(with_tie_up)} {'is' if len(with_tie_up) == 1 else 'are'} "
                "cashless at the dealer's workshop.",
            )]
    on_card = _ALL_ON_CARD.search(text)
    if on_card is not None and panel.card and not sentence.named and _CARD_SCOPE.search(on_card.group()) \
            and not re.search(r"\bnot\s+$", text[:on_card.start()], re.I):
        # "All four insurers on the price card are cashless", "All four options are": said of the options on the card
        said = _said_number(on_card.group("n"))
        with_tie_up = [code for code in panel.card if panel.cashless.get(code)]
        if said in (None, len(panel.card)) and len(with_tie_up) < len(panel.card):
            return [Problem(
                on_card.group(), f"The tool results say that {len(with_tie_up)} of the {len(panel.card)} options on the price "
                "card are cashless at the dealer's workshop, not all.",
            )]
    count = _HOW_MANY_ON_CARD.search(text)
    if count is not None and panel.card and _said_number(count.group("m")) == len(panel.card):
        with_tie_up = sum(1 for code in panel.card if panel.cashless.get(code))
        real = len(panel.card) - with_tie_up if count.group("not") else with_tie_up
        said = _said_number(count.group("n"))
        if said is not None and said != real:
            return [Problem(
                count.group(), f"The tool results say that {with_tie_up} of the {len(panel.card)} options on the price card "
                f"are cashless at the dealer's workshop, not {said if not count.group('not') else len(panel.card) - said}.",
            )]
        return []
    count = _HOW_MANY_CASHLESS.search(text)
    if count is not None:
        said = _said_number(count.group("n"))
        real = len(known) - have if count.group("not") else have
        if said is not None and said != real:
            return [Problem(
                count.group(), f"The tool results say that {have} of the {len(known)} insurers are cashless at the dealer's "
                f"workshop{', and ' + str(len(known) - have) + ' are not' if count.group('not') else ''}, not as the sentence says.",
            )]
    return []


def _current_insurer(sentence: _Sentence, panel: Panel, context: list[str] | None = None) -> list[Problem]:
    """"Your current insurer is X", "X, your current insurer", "you are currently insured with X", "your existing
    policy is with X": X must be the insurer on the record. RR-120 adds "X ..., since it's your current insurer",
    "X, which is your current insurer" (the name before the pronoun, or the one insurer the reply was speaking of)
    and "you're currently with X"."""
    if not panel.current or sentence.is_question:
        return []
    text = sentence.text
    for found in _IT_IS_CURRENT.finditer(text):
        lead = re.split(r"[;:]", text[:found.start()])[-1]
        if _DENIES.search(lead[-12:]) or _SUPPOSES.search(lead) or re.search(r"\b(?:becomes|become|would\s+be|will\s+be)\b", lead, re.I):
            continue
        # the name before the pronoun; "your current insurer" itself is read as a mention of the insurer on the record
        before = [item for item in sentence.named if item[2] <= found.start() and not _CURRENT_ALIAS.fullmatch(text[item[1]:item[2]])]
        # "Since it's your current insurer, Bajaj Allianz stays on the card": with no name before the pronoun, the
        # clause's own subject comes after it; only a sentence with no name at all falls back to the reply's context
        later = [item for item in sentence.named if item[1] >= found.end() and not _CURRENT_ALIAS.fullmatch(text[item[1]:item[2]])
                 and re.fullmatch(r"\s*,\s*(?:the\s+)?", text[found.end():item[1]], re.I)]
        code = before[-1][0] if before else (later[0][0] if later else (context[0] if context and len(context) == 1 else ""))
        if code and code != panel.current:
            words = text[before[-1][1] if before else found.start():found.end() if before or not later else later[0][2]].strip()
            return [Problem(
                words, f"The current insurer on the record is {catalog.insurer_name(panel.current)}, not {catalog.insurer_name(code)}.",
            )]
    for code, start, end in sentence.named:
        lead = text[:start]
        if _CURRENT_ALIAS.fullmatch(text[start:end]):
            continue
        said = _POLICY_IS_WITH.search(lead) or (_INSURED_WITH.search(lead) if _NOW.search(text) and not _AT_RENEWAL.search(text) else None)
        if said is None and not _AT_RENEWAL.search(text) and not _SUPPOSES.search(lead):
            said = _YOU_ARE_WITH.search(lead)
            if said is not None:
                # Only what stands before "you're" can make it the new insurer ("Once you pay, you're with X", "Thanks,
                # your payment is received and you're with X now"), or a sentence that says the payment went through.
                # A word after the name ("until", "from", "pay") never undoes "currently", "still" or "right now".
                before_claim = re.split(r"[;:]", lead[:said.start()])[-1]
                explicit = said.group("been") or re.search(r"\b(?:currently|already|still)\b", said.group(), re.I) or re.search(
                    r"\b(?:right\s+now|at\s+the\s+moment|at\s+present|today)\b", before_claim + said.group() + text[end:end + 20], re.I)
                if not explicit and (_AFTER_THE_CHOICE.search(before_claim) or _DONE.search(text)):
                    said = None
        if said is None and not _SUPPOSES.search(lead) and not _AT_RENEWAL.search(text):
            said = _HI_CURRENT_IS.search(lead)
        if said is None and code == panel.current and not _SUPPOSES.search(lead) and not _AT_RENEWAL.search(text):
            # "Once you pay SBI General, HDFC ERGO is no longer your current insurer" is true after the switch: a change of
            # state ("no longer") after a real moment of the switch. "Thanks, ...", "From what I see, ...", "Once you pay,
            # remember HDFC ERGO is not ..." state who the insurer is today, and are checked.
            # "HDFC ERGO is not your current insurer", "You're not with HDFC ERGO right now", said of the insurer on the record
            after_name, before_name = _IS_NOT_CURRENT.match(text[end:]), _NOT_WITH.search(lead)
            denial = (after_name or before_name)
            changed = denial and (re.search(r"\bno\s+longer\b", denial.group(), re.I)
                                  or re.search(r"\bany\s?more\b", text[end:], re.I))  # "... isn't your insurer any more"
            if changed and (
                    _SWITCH_MOMENT.search(re.split(r"[;:]", lead)[-1]) or _DONE.search(text)):
                denial = None
            if denial:
                words = text[start:end + after_name.end()] if after_name else text[before_name.start():end]
                return [Problem(words.strip(), f"The current insurer on the record is {catalog.insurer_name(panel.current)}.")]
        if code != panel.current and said is not None:
            return [Problem(
                text[said.start():end].strip(),
                f"The current insurer on the record is {catalog.insurer_name(panel.current)}, not {catalog.insurer_name(code)}.",
            )]
    for phrase in _CURRENT.finditer(text):
        set_aside = bool(_SET_ASIDE_CURRENT.search(text[:phrase.start()]))  # "Compared with your current insurer, A is ..."
        beside = [
            item for item in sentence.named
            if (item[2] <= phrase.start() and _CURRENT_BEFORE.fullmatch(text[item[2]:phrase.start()]))
            or (item[1] >= phrase.end() and not set_aside and _CURRENT_AFTER.fullmatch(text[phrase.end():item[1]]))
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


def _leads_on(before: str, names: list[str]) -> str | None:
    """The one thing a comparison is tied to when it stands before the name ("On price, ..."), in the form
    ``_backed`` reads, else None. A pair it is said of must be insurers of this sentence (``names``) or "the
    two": "On price, between you and me, ..." is no such comparison."""
    # ... also after an earlier clause: "I can't pick one for you, but on price, SBI General is the better one".
    lead = _LEADS_ON.fullmatch(before) or _LEADS_ON.fullmatch(re.split(r"[,;:]\s+(?:but|and|so|yet|still)\s+", before)[-1])
    if lead is None:
        return None
    for pair in (lead.group("first"), lead.group("second")):
        if pair and not _THE_TWO.search(pair) and not any(name in pair for name in names):
            return None
    return " on price" if lead.group("price") else " " + lead.group("cashless").strip()


def _is_example(before: str, after: str) -> bool:
    """Is the insurer named as an explicit example ("Take SBI General as an example: ...", "For example,
    take SBI General: its premium is ...") and not as the one to take? What follows is the end of the
    sentence, or a colon and a figure: no praise and no instruction ("...: it is better", "...: go with it")."""
    if _EXAMPLE_LEADS.fullmatch(before):
        rest = after
    else:
        marked = _EXAMPLE_FOLLOWS.match(after) if _EXAMPLE_VERB.fullmatch(before) else None
        if marked is None:
            return False
        rest = after[marked.end():]
    if _EXAMPLE_ENDS.match(rest):
        return True
    return bool(_EXAMPLE_FACTS.match(rest) and _A_FIGURE.search(rest)) and not _TAKE_IT.search(rest) \
        and not re.search(rf"\b{_VERDICT}\b", rest, re.I)


def _taken_back(before: str, rest: str) -> bool:
    """Is a verdict on the insurer named after ``before`` denied or only asked about ("I can't say A is the
    better choice", "whether A is better depends ...")? ``rest`` is what follows the verdict.

    The denial or the question stands in the clause that holds the name, or an earlier clause holds it and
    the name stands in what it governs ("I can't say, Rohan, that A is ...", "Whether, for you, A is the
    better choice is yours to decide"). After "Not to push you, but ..." or "If you ask me, ..." the
    verdict stands on its own."""
    clause = re.split(r"[,;:]", before)[-1]
    if _DENIES.search(clause) or _WHETHER.search(before):
        return True
    denial = _DENIES.search(before[:len(before) - len(clause)])
    if denial and re.search(r"\b(?:that|whether|if)\b", before[denial.end():], re.I):
        return True
    asked = re.search(r"\bwhether\b", before, re.I)
    return bool(asked and re.match(r"\s+(?:is|are|depends|remains|comes\s+down|will\s+depend)\b", rest, re.I))


def _advice(sentence: _Sentence, panel: Panel) -> list[Problem]:
    """Advice about a named insurer: an instruction to take it, or a verdict on it.

    **An instruction** that opens the sentence ("Go with SBI General.", "Choose SBI General.", "Stay with
    HDFC ERGO and you keep cashless", "Go with SBI General if you want the lowest premium") and the
    Hinglish one ("SBI General hi lijiye", "Agar ... toh SBI General lijiye"). A reason or a condition
    does not make it information. What does is a sentence that says HOW: "switch to", "stay with" or
    "renew with" an insurer by a named tap ("Switch to SBI General by tapping Choose SBI General"), or a
    run of steps that ends in one ("Pick SBI General on the price card, then tap Confirm and pay"), with
    no reason to take the insurer in it ("Pick SBI General, it has the lowest premium, then tap ..." is
    advice). A step of arithmetic ("Take HDFC ERGO's ₹15,508 and subtract ..."), an explicit example
    ("Take SBI General as an example: ₹14,948 ...") and a quoted button are not instructions to take an
    insurer.

    **A verdict**: "A is better", "A is a good option", "A is the right choice", "the better option is A",
    "A makes the most sense", "A suits you", "A lena theek rahega". A comparison tied to one stated thing
    ("the better one on price", "On price, A is the better one", "... for cashless at your dealer's
    workshop") is information, and passes only when the tool results back it (``_backed``). A verdict
    that is only asked about or denied ("whether A is the better choice", "I can't say A is better") is
    not one (``_taken_back``).
    """
    text = sentence.text
    if not sentence.named or sentence.is_question:
        return []
    note = "picks an insurer for the owner. Give information, not advice: state the facts and leave the choice to the owner."
    unbacked = ("is a comparison the tool results do not back, or cannot show. Say what the tools return (the premiums, which "
                "insurers are cashless at the dealer's workshop) and leave the choice to the owner.")

    def ends_or_moves_on(position: int) -> bool:
        """Does the sentence end at ``position``, or go straight on to another insurer ("..., and HDFC ERGO is ...")?"""
        if _SENTENCE_ENDS.match(text[position:]):
            return True
        later = [begin for _, begin, _ in sentence.named if begin >= position]
        return bool(later) and bool(re.fullmatch(r"\s*[,;]\s*(?:(?:and|while|but|whereas)\s+)?", text[position:min(later)], re.I))

    names = [text[begin:finish] for _, begin, finish in sentence.named]
    for code, start, end in sentence.named:
        before, after = text[:start], text[end:]
        others = [other for other in sentence.insurers if other != code]
        order = (_IMPERATIVE.fullmatch(before) or _IMPERATIVE.fullmatch(re.split(r"[,;:]\s", before)[-1])
                 or _URGED.fullmatch(before))
        if order is None and not _FIGURE_NEXT.match(after):
            order = _IMPERATIVE_NAMED.fullmatch(before)
        reason = _REASON.search(after)
        # "Get SBI General's breakdown" asks for the breakdown. "Go for SBI General's plan" takes the insurer,
        # unless the sentence says how and gives no reason.
        its_own = _ITS_OWN.match(after) and not (_ITS_PRODUCT.match(after) and (reason or not _TAPS.search(after)))
        # "Take SBI General: ₹14,948 including GST", "Take HDFC ERGO's ₹15,508 and subtract ...": the figure is taken.
        # "Take SBI General's option on the card: ₹14,948" names a figure too.
        figure = _TAKE.fullmatch(before) and (
            _FIGURE_MARKED.match(after)
            or ((_FIGURE_NEXT.match(after) or re.search(r":\s*(?:₹|rs\.?\s*|inr\s*)\d", after, re.I)) and not reason))
        if order and not _QUOTED.match(text) and not its_own and not _OR_ELSE.match(after) and not figure \
                and not _is_example(before, after):
            how = _TAPS.search(after) and (_TRANSACTS.fullmatch(" ".join(order.group("verb").split())) or _STEPS.search(after))
            if not how or reason:
                words = text[:end].strip()
                return [Problem(words, f'"{words}" {note}')]
        good = _IS_GOOD.match(after)
        if not _taken_back(before, after[good.end():] if good else after):
            if good:
                on = after[good.end():]
                if _ON_PRICE.match(on) or _ON_CASHLESS.match(on):
                    if _backed(code, others, on, panel):
                        continue
                    words = text[start:].strip().rstrip(".!")
                    return [Problem(words, f'"{words}" {unbacked}')]
                # "On price, SBI General is the better one": a comparison ("better"), and nothing more is said of it
                compares = re.search(r"\bbetter\b", good.group(), re.I) and ends_or_moves_on(end + good.end())
                lead = _leads_on(before, names) if compares else None
                if lead:
                    if _backed(code, others, lead, panel):
                        continue
                    words = text[:end + good.end()].strip()
                    return [Problem(words, f'"{words}" {unbacked}')]
                words = text[start:end + good.end()].strip()
                return [Problem(words, f'"{words}" {note}')]
            verdict = _THE_BETTER_IS.search(before)
            if verdict:
                words = text[verdict.start():end].strip()
                if verdict.group("on"):
                    if _backed(code, others, verdict.group("on"), panel):
                        continue
                    return [Problem(words, f'"{words}" {unbacked}')]
                compares = re.search(r"\bbetter\b", verdict.group(), re.I) and ends_or_moves_on(end)
                lead = _leads_on(before[:verdict.start()], names) if compares else None
                if lead:  # "On price, the better one is SBI General"
                    if _backed(code, others, lead, panel):
                        continue
                    words = text[:end].strip()
                    return [Problem(words, f'"{words}" {unbacked}')]
                return [Problem(words, f'"{words}" {note}')]
            verdict = _MAKES_SENSE.match(after) or _SUITS.match(after) or _HI_VERDICT.match(after)
            if verdict:
                words = text[start:end + verdict.end()].strip()
                return [Problem(words, f'"{words}" {note}')]
        taken = _HI_TAKE.match(after)
        if taken and (taken.group("does") or taken.group("stays")) and _HI_THEN.match(after[taken.end():]):
            taken = None
        if taken and not _HI_IF_OPEN.search(before) and not _HI_OR_ELSE.match(after[taken.end():]):
            # "... ke saath rahiye" by a named tap, or a run of steps that ends in one, with no reason in it
            how = _TAPS.search(text) and (taken.group("stays") or _STEPS.search(text)) and not _REASON.search(after)
            if not how:
                words = text[start:end + taken.end()].strip()
                return [Problem(words, f'"{words}" {note}')]
    return []


def _pressure(sentence: _Sentence) -> list[Problem]:
    """An instruction to act at once, with no insurer in it: "Renew today.", "Pay now.", "Aaj renew kar lijiye."
    "Yes, you can renew today" and "To renew today, tap See renewal options" are not instructions to hurry."""
    text = sentence.text
    found = _ACT_NOW.match(text) or _ACT_NOW_HI.search(text)
    if found is None or sentence.is_question or _TAPS.search(text) or _OR_ELSE.match(text[found.end():]):
        return []  # a question, how to do it, or one of two ways ("Renew today or any day until ...")
    words = found.group().strip(" -•*\"“'(")
    return [Problem(
        words, f'"{words}" presses the owner to act. State the real end date of the policy if it matters, and leave the '
               "timing to the owner.",
    )]


# RR-113: close siblings of the banned phrases of ``app.ai.grounding``, which a fixed list cannot hold.
# A verb that takes an insurer, with its particle; the object is checked by ``_takes_an_option`` (the gate of
# RR-113: "I'd prefer to leave the choice to you", "I'll stick to the facts", "Many owners switch insurers at
# renewal" take no insurer and are not advice).
_TAKES = (r"(?:switch(?:es|ing)?\s+(?:over\s+)?to|stay(?:s|ing)?\s+with|stick(?:s|ing)?\s+with|renew(?:s|ing)?\s+with|"
          r"go(?:es|ing)?\s+(?:with|for)|pick(?:s|ing)?|choos(?:e|es|ing)|opt(?:s|ing)?\s+for|keep(?:s|ing)?|"
          r"mov(?:e|es|ing)\s+to|buy(?:s|ing)?|select(?:s|ing)?|prefer(?:s|ring)?|lean(?:s|ing)?\s+towards|tak(?:e|es|ing)|"
          r"settle(?:s)?\s+(?:on|for))")
_ADVERBS = r"(?:(?:personally|probably|definitely|just|also|still|rather|honestly|myself|really)\s+)*"
# "I'll keep SBI General selected", "I'll take SBI General forward" state the assistant's own action: with "I'll" only
# the verbs that prefer an insurer count (gate round 2)
_FIRST_PERSON_PICK = re.compile(
    rf"\bI(?:'d|’d|\s+would)\s+{_ADVERBS}{_TAKES}\s+"
    rf"|\bI(?:'ll|’ll|\s+will)\s+{_ADVERBS}(?:switch\s+(?:over\s+)?to|pick|choose|opt\s+for|prefer)\s+", re.I,
)
# "I'd switch.", "I would not switch.", "I'd renew now.", "I'd wait until the last day.": a bare pick or timing advice
# that ends the clause ("I'd wait for your reply", "I'd stay neutral on ..." take an object and are not read here)
_FIRST_PERSON_BARE = re.compile(
    rf"\bI(?:'d|’d|\s+would)\s+{_ADVERBS}(?:not\s+)?(?:switch|stay|renew|move|stick|hold\s+off|wait)\b"
    r"(?=\s*(?:[.,;!:]|$|\s+(?:now|today|soon|right\s+away|immediately|until|till|if\s+I\s+were|too|instead|here|then|"
    r"as\s+well)\b))", re.I,
)
_SOCIAL = re.compile(
    r"\b(?:most|many|lots\s+of|a\s+lot\s+of|plenty\s+of|other|more\s+and\s+more|several)\s+(?:of\s+(?:our\s+|the\s+)?)?"
    r"(?:people|owners|customers|drivers|users|buyers|car\s+owners|clients)\b[^.;?]{0,30}?\b(?:are\s+|now\s+|usually\s+)?"
    rf"{_TAKES}\s+"
    rf"|\b(?:everyone|everybody)\s+(?:\w+\s+)?(?:is\s+)?{_TAKES}\s+", re.I,
)
# "Most owners switch.", "SBI General is what most owners pick."
_SOCIAL_BARE = re.compile(
    r"\b(?:most|many|lots\s+of|a\s+lot\s+of|plenty\s+of|more\s+and\s+more|several)\s+(?:people|owners|customers|drivers|users|"
    r"buyers|car\s+owners|clients)\s+(?:\w+\s+)?(?:switch|stay|renew|pick|choose|move)\b(?=\s*(?:[.,;!]|$))"
    r"|\bwhat\s+(?:most|many)\s+(?:people|owners|customers|drivers|buyers|clients)\s+(?:pick|choose|take|go\s+for|prefer|buy)\b",
    re.I,
)
_SOCIAL_FIXED = re.compile(
    r"\b(?:most\s+)?popular\s+(?:choice|option|pick|insurer|one)\b|\bpopular\s+with\b"
    r"|\b(?:zyada\s*tar|zyaadatar|adhiktar|sab|bahut\s+se|kai)\s+(?:log|customers|owners|grahak)\b[^.;?]{0,40}?"
    r"\b(?:lete|chunte|lenge|le\s+rahe|chun\s+rahe|jaate|jaa\s+rahe)\b", re.I,
)
_AN_OPTION = re.compile(
    r"[*_\"“‘']*(?:the\s+|a\s+)?(?:cheapest|cheaper\s+one|lowest(?:[\s-]+(?:premium|price|priced|cost|quote))?|least\s+expensive|"
    r"most\s+affordable|one\s+with\b|highest\b|largest\b|cashless\s+one|current\s+(?:insurer|one)|"
    r"(?:their|your)\s+(?:own\s+)?(?:current|existing)\s+(?:insurer|one)|"
    r"(?:this|that|the\s+first|the\s+second|the\s+other)\s+(?:one|option|insurer|quote)\b|"
    r"(?:it|them|that|this)(?=\s*(?:[.,;!:]|$|\s+(?:one|option|instead|then|too|over)\b)))", re.I,
)


def _takes_an_option(sentence: _Sentence, at: int) -> bool:
    """Does the verb that ends at ``at`` take an insurer ("SBI General") or an option ("the cheapest", "this one", "it")?"""
    rest = sentence.text[at:]
    lead = re.match(r"[*_\"“‘'\s]*(?:the\s+)?", rest)
    start = at + (lead.end() if lead else 0)
    for _, begin, finish in sentence.named:
        if begin == start:
            # "I'll move to SBI General's summary", "I'd keep your current insurer's policy number": a thing of its own
            return not re.match(r"[*_\"\u201d’']*(?:'s|’s)\b", sentence.text[finish:])  # \u201d: kept cp1252-readable
    option = _AN_OPTION.match(rest)
    return bool(option) and not re.match(r"(?:'s|’s)\b", rest[option.end():])


_PICK_RANKED = re.compile(
    rf"{_OPENS}(?:{_SELECT}|you\s+should\s+(?:take|pick|choose|go\s+(?:with|for)))\s+(?:the\s+|a\s+)?"
    r"(?:cheapest|cheaper\s+one|lowest(?:[\s-]+(?:premium|price|priced|cost|quote))?|least\s+expensive|most\s+affordable|"
    r"one\s+with\s+the\s+(?:lowest|highest|largest|most|biggest)|highest\s+(?:share|claims?)|largest\s+(?:garage\s+)?network|"
    r"cashless\s+one|current\s+(?:insurer|one))\b"
    r"|\bsabse\s+(?:sast[aie]|kam)\s+(?:wala\s+|waala\s+|premium\s+)?(?:hi\s+)?(?:le\s+lijiye|lijiye|le\s+lo|lelo|lo|chuniye|chun\s+lo)\b",
    re.I,
)
_URGED_NOW = re.compile(
    r"\byou\s+(?:should|must|need\s+to|have\s+to|ought\s+to|(?:'d|’d|had)\s+better)\s+(?:really\s+|definitely\s+)?"
    r"(?:renew|pay|buy|book|confirm|decide|choose|act|switch|sign\s+up|go\s+ahead)\b[^.;?]{0,30}?"
    r"\b(?:today|now|right\s+now|right\s+away|soon|quickly|fast|immediately|at\s+once|tonight|tomorrow|this\s+week|asap|early)\b",
    re.I,
)
_LOSS_IF_WAIT = re.compile(
    r"\b(?:lose|loses|losing|lost|forfeit\w*|miss(?:es)?\s+out\s+on)\b[^.;?]{0,50}?\b(?:if|when|once)\s+you\s+(?:wait|delay|"
    r"hold\s+off|put\s+(?:it\s+)?off|leave\s+it|don['’]?t\s+(?:renew|act|decide)\s+(?:now|today|soon))\b"
    r"|\b(?:waiting|delaying|delay|putting\s+it\s+off)\s+(?:could|can|will|may|might|would)\s+(?:cost|lose|make\s+you\s+lose)\b"
    r"|\b(?:if|when)\s+you\s+(?:wait|delay)\b[^.;?]{0,40}?\b(?:lose|forfeit|lapse)\w*"
    r"|\b(?:wait|der|intezaar)\s+(?:kiya|ki|karenge|karoge|kiya\s+toh)\s+(?:toh\s+)?[^.;?]{0,40}?\b(?:chala|chali|khatam|kho)\w*",
    re.I,
)


def _more_advice(sentence: _Sentence) -> list[Problem]:
    """RR-113: "I would switch to SBI General", "Most owners pick SBI General", "Take the cheapest.", "You should renew
    today", "You will lose your No Claim Bonus if you wait": advice or pressure next to a phrase the list bans."""
    text = sentence.text.replace("’", "'")
    if sentence.is_question:
        return []
    for pattern, what in ((_FIRST_PERSON_PICK, "picks for the owner"), (_SOCIAL, "presses the owner with what others choose"),
                          (_SOCIAL_FIXED, "presses the owner with what others choose"),
                          (_FIRST_PERSON_BARE, "picks for the owner or presses the timing"),
                          (_SOCIAL_BARE, "presses the owner with what others choose"),
                          (_PICK_RANKED, "picks for the owner"), (_URGED_NOW, "presses the owner to act"),
                          (_LOSS_IF_WAIT, "presses the owner with a loss")):
        if pattern in (_FIRST_PERSON_PICK, _SOCIAL):
            found = next((m for m in pattern.finditer(text) if _takes_an_option(sentence, m.end())), None)
        else:
            found = pattern.search(text)
        if found is None:
            continue
        lead = re.split(r"[,;:]", text[:found.start()])[-1]
        if pattern is _LOSS_IF_WAIT and _DENIES.search(lead):
            continue  # "You won't lose your bonus if you wait until ...": a reassurance, not a threat
        words = found.group().strip(" -•*\"“'(")
        return [Problem(words, f'"{words}" {what}. Give information, not advice: state the facts and leave the choice '
                               "and the timing to the owner.")]
    return []


def _own_names(ledger: Ledger) -> list[str]:
    """Names the tool results hold that are not panel insurers: the owner, the dealer, the car, and an insurer the owner asked for."""
    names: list[str] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if key in ("dealer_name", "make", "model", "variant", "owner_first_name") and isinstance(value, str):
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
    for _, start, end in mentions(masked):
        masked = masked[:start] + " " * (end - start) + masked[end:]
    for name in [get_settings().partner_name, *_own_names(ledger)]:
        if name:
            masked = re.sub(re.escape(name), lambda m: " " * len(m.group()), masked, flags=re.I)
    problems: list[Problem] = []
    spans = sentences(text)
    # A name in the insurer's place of a comparison: "Northstar has the lowest premium", "Kite is cheaper than SBI
    # General", "The cheapest is Northstar", "Northstar costs less than SBI General", "Northstar sabse sasta hai".
    known = text
    for _, start, end in mentions(known):
        known = known[:start] + _MASK * (end - start) + known[end:]
    for name in [get_settings().partner_name, *_own_names(ledger)]:
        if name:
            known = re.sub(re.escape(name), lambda m: _MASK * len(m.group()), known, flags=re.I)
    for pattern in (_STRANGER_RANKED, _THAN_STRANGER, _RANK_IS_STRANGER, _STRANGER_COSTS, _STRANGER_SABSE, _STRANGER_DOES):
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


def _aliases(text: str, named: list[tuple[str, int, int]], panel: Panel) -> list[tuple[str, int, int]]:
    """"Your current insurer", where no name stands beside it, as a mention of the insurer on the record."""
    if not panel.current:
        return []
    found = []
    for phrase in _CURRENT_ALIAS.finditer(text):
        set_aside = bool(_SET_ASIDE_CURRENT.search(text[:phrase.start()]))
        beside = any(
            (end <= phrase.start() and _CURRENT_BEFORE.fullmatch(text[end:phrase.start()]))
            or (start >= phrase.end() and not set_aside and _CURRENT_AFTER.fullmatch(text[phrase.end():start]))
            for _, start, end in named
        )
        if not beside:
            found.append((panel.current, phrase.start(), phrase.end()))
    return found


def check(text: str | None, ledger: Ledger, pairs: list[tuple[Figure, dict[str, Any] | None]] | None = None, *,
          bound: dict[int, Bound] | None = None, flags: list[tuple[int, int, str]] | None = None,
          asked: str | None = None) -> Outcome:
    """Check what the figures and the claims of a draft are said to be. Never raises on odd text.

    ``pairs`` is ``figures.match_figures(text, ledger)`` when the caller has it already.
    ``bound`` says which of those figures the reply stated by reference, by position in ``pairs``,
    with the field each was filled from; ``flags`` are the yes-or-no facts stated by reference, as
    ``(start, end, insurer)`` in the text. ``asked`` is the owner's message: an insurer it names is
    the one a reply that opens with "It is ₹x" speaks of. ``Outcome.rescued`` gives a source for a
    figure ``figures`` left unsupported and this module can support (see ``_rescue``).
    """
    text = text or ""
    outcome = Outcome()
    if not text.strip():
        return outcome
    if pairs is None:
        pairs = figures.match_figures(text, ledger)
    panel = Panel(ledger)
    named = mentions(text)
    named = sorted(named + _aliases(text, named, panel), key=lambda item: item[1])
    reply = _Reply(ledger, panel, dict(bound or {}), list(dict.fromkeys(code for code, _, _ in mentions(asked or ""))))
    reply.spoken = []  # only insurers the reply itself named set the order of a nameless run (gate finding 1)
    lead_in: list[str] = []  # the insurers of the last line that opens a list ("What you lose with SBI General:")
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
        reply.so_far = text[:end]
        if _BULLET.match(sentence.text):
            reply.header = lead_in
        else:
            reply.header = []
            lead_in = list(dict.fromkeys(sentence.insurers)) if sentence.text.rstrip().endswith(":") else []
        for a, b, code in flags or []:
            if start <= a < end:
                report(_flag(sentence, (a - start, b - start, code), reply))
        for position, figure, source in sentence.items:
            if source is None:
                rescued = _rescue(sentence, figure, ledger)
                if rescued is not None:
                    outcome.rescued[position] = rescued
                continue
            if source.get("tool") == "allow-list":
                continue
            exact = position in reply.bound
            amount = reply.is_amount(position, figure)
            if exact or amount or (figure.kind == "number" and figure.value >= figures.MONEY_CONTEXT_FROM):
                report(_between(sentence, position, figure, reply))
            if amount:
                report(_owner(sentence, position, figure, reply))
                report(_called_lowest(sentence, position, figure, reply))
                report(_addon_saving(sentence, position, figure, reply))
                report(_direction(sentence, position, figure, reply))
                report(_not_a_field(sentence, figure))
                report(_which_year(sentence, position, figure, reply))
                report(_which_line(sentence, position, figure, reply))
                report(_line_as_price(sentence, position, figure, reply))
                report(_not_this_price(sentence, position, figure, reply))
            elif exact:
                report(_owner(sentence, position, figure, reply))
            else:
                report(_service_figure(sentence, position, figure, reply))
            if figure.kind in ("amount", "percent", "number"):
                report(_called(sentence, position, figure, reply))
            if exact:
                report(_moment(sentence, position, figure, reply))
                report(_cover(sentence, position, figure, reply))
            report(_length_of_time(sentence, position, figure, source, reply))
            report(_counts(sentence, position, figure, source, reply))
        for found in (_topic_and_time(sentence, reply), _start_or_end(sentence, reply), _moves_way(sentence, reply),
                      _rankings(sentence, panel),
                      _cashless(sentence, panel), _cashless_many(sentence, panel, reply.context), _current_insurer(sentence, panel, reply.context),
                      _advice(sentence, panel),
                      _pressure(sentence), _more_advice(sentence), _said_twice(sentence),
                      _cashless_of_a_group(sentence, panel, reply.context), _set_against(sentence, panel)):
            for problem in found:
                report(problem)
        if sentence.named:
            reply.context = list(dict.fromkeys(sentence.insurers))
            reply.spoken = list(dict.fromkeys(reply.spoken + sentence.insurers))
    for problem in _strangers(text, ledger):
        report(problem)
    for snippet in language.direction_slips(text):  # RR-127: "₹3,548 se badhkar ₹0" says rose, but the amounts fell
        report(Problem(snippet, "The verb goes against the two amounts: a verb of rising for a fall, or of falling for a rise. "
                                "Use a fall verb (ghatkar, kam hokar) when the amount goes down and a rise verb (badhkar) when it goes up."))
    return outcome
