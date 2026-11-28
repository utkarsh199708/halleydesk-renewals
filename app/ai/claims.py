"""Figures stated by reference (PRD 11.6, FR-18, rule R-5).

A reply does not have to write a figure out. It can name the tool field that holds it, in double
braces, and code writes the value in:

    SBI General is {{get_quotes[SBI General].premium}}, which is
    {{compare_quotes[SBI General].difference_vs_current}} less than HDFC ERGO.

becomes "SBI General is ₹14,948, which is ₹560 less than HDFC ERGO." The owner never sees a brace,
a tool name or a field name: a reference that cannot be filled fails the whole draft.

What a reference looks like
---------------------------
``{{tool.path}}``, where ``tool`` is one of the six tools that read and ``path`` walks its result
the way the result is written: ``get_renewal.ncb_percent_at_renewal``,
``explain_price_change.difference``, ``get_status.chosen.premium``.

* A list of insurers is entered by name: ``get_quotes.quotes[SBI General].premium``. The short form
  ``get_quotes[SBI General].premium`` means the same (``compare_quotes[...]`` goes into ``options``).
  A line of the price change is entered by its key: ``explain_price_change.lines[own_damage].change``.
* A list entered without a name gives every row: ``compare_quotes.lowest_overall.insurer_name`` is
  the insurer (or insurers) with the lowest premium, and
  ``compare_quotes.options.cashless_at_dealer_workshop`` names the options for which that is true.
* When one tool was called more than once with different inputs and the calls disagree, the
  reference names the input: ``get_quotes(cover_type=third_party).quotes[SBI General].premium``,
  ``get_quotes(addons=roadside_assistance)...``. With no input named, the call with no input (the
  same cover as today) is the one meant.
* ``{{A - B}}`` and ``{{A + B}}`` are worked out by code from two fields, and only for two amounts
  that belong together (``app.ai.figures``): two premiums of one quote set, one insurer's premium
  for two covers, two lines of one breakdown, the same line of two breakdowns, two counts of a kind.
* ``{{path = ₹14,948}}`` states the value as well. Code checks it against the field; a value that
  does not match is a failed claim, and what is written is always the field's own value.

What code writes
----------------
An amount as ``₹14,948``, a percentage as ``35%``, a count as ``16,000``, a date as ``25 Dec 2026``,
a month as ``March 2026``, a name or a list of names as they are, and the one yes-or-no field a
reply states, ``cashless_at_dealer_workshop``, as "cashless at your dealer's workshop" or "not
cashless at your dealer's workshop".

What a reference settles
------------------------
``resolve`` returns the reply as the owner reads it and one ``Claim`` per reference, with the exact
field (``figures.Source``) each figure came from. ``app.ai.binding`` then reads the insurer, the
moment (today or at renewal) and the kind of figure from that field, not from the value and not
from the wording around it: a figure filled from SBI General's premium is SBI General's, whatever
the sentence says, and a sentence that gives it to another insurer is sent back.

The rule-based assistant writes its figures the same way: ``track`` wraps a tool result so that
the templates of ``app.ai.render`` put a reference where they would have put a number.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.ai import figures
from app.ai.binding import Problem, _code
from app.ai.figures import Ledger, Source

REFERENCE = re.compile(r"\{\{(.*?)\}\}", re.S)
READ_TOOLS = ("get_renewal", "get_quotes", "compare_quotes", "explain_price_change", "explain_term", "get_status")
"""The tools a reference can name: the six that read. The two that ask the engine for something return no facts."""
ROWS = {"get_quotes": "quotes", "compare_quotes": "options"}
"""Where ``tool[Insurer]`` goes: the list that holds one row per insurer."""
FLAG_WORDS = {
    "cashless_at_dealer_workshop": {
        "en": ("cashless at your dealer's workshop", "not cashless at your dealer's workshop"),
        "hinglish": ("aapke dealer ke workshop par cashless", "aapke dealer ke workshop par cashless nahi"),
    },
}
"""The yes-or-no fields a reference may state, as the words code writes for yes and for no."""
INTERNAL_FIELDS = frozenset({"code", "insurer_code", "current_insurer_code", "state", "selection", "handled_by", "closed_reason",
                             "status", "key", "term", "addon", "quote_id", "scenario"})
"""Text fields that hold a code or a state for the program. A reference to one is not filled."""
EXAMPLE = "{{get_quotes[SBI General].premium}}"
FORMAT_NOTE = (
    "A reference is written in double braces and names a tool and a field of its result, for example "
    f"{EXAMPLE}, {{{{compare_quotes[HDFC ERGO].difference_vs_lowest}}}} or {{{{get_renewal.ncb_percent_at_renewal}}}}. "
    "Use only tools you have called in this conversation and fields their results hold. Code writes the value in."
)

_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_ISO_STAMP = re.compile(r"(\d{4}-\d{2}-\d{2})T\d{2}:\d{2}")
_ISO_MONTH = re.compile(r"\d{4}-\d{2}")
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_RUPEE_SIGN = re.compile(r"(?:₹|\brs\.?|\binr)\s*$", re.I)
_OPERAND = re.compile(r"^(?:tool\s*:\s*)?(?P<tool>[A-Za-z_]+)\s*(?:\((?P<input>[^()]*)\))?\s*(?P<path>[.\[].*)$", re.S)
"""``tool(input).path``. The input may hold square brackets and quotes (``addons=[]``), never round ones."""


@dataclass(frozen=True)
class Claim:
    """One reference of a reply, filled in.

    ``text`` is what code wrote in its place, at ``start:end`` of the reply the owner reads.
    ``tool`` and ``field`` name the field as the console shows it (``quotes[1].premium``).
    ``kind`` is ``amount``, ``percent``, ``count``, ``date``, ``month``, ``names``, ``flag`` or
    ``text``. ``sources`` holds the ledger's own record of the field for a number (two for a
    figure worked out from two fields, with ``how`` "+" or "-"); ``insurer`` is the insurer whose
    row the field sits in, when it sits in one.
    """

    raw: str
    text: str
    start: int
    end: int
    tool: str
    field: str
    kind: str
    value: Any
    sources: tuple[Source, ...] = ()
    how: str = ""
    insurer: str = ""

    @property
    def source(self) -> dict[str, Any]:
        """The claim as the console's table of figures shows it."""
        return {"figure": self.text, "tool": self.tool, "field": self.field}


@dataclass
class Resolved:
    """A reply with its references filled in: the text the owner reads, the claims, and what could not be filled."""

    text: str
    claims: list[Claim] = field(default_factory=list)
    problems: list[Problem] = field(default_factory=list)


class _Unfilled(Exception):
    """A reference that cannot be filled; the message says why, in words for the model."""


def has_references(text: str | None) -> bool:
    return bool(text) and "{{" in text


# --------------------------------------------------------------------------
# Reading a reference
# --------------------------------------------------------------------------


def _split(body: str, marks: tuple[str, ...]) -> tuple[str, str, str] | None:
    """Split at the first of ``marks`` that stands outside brackets: (left, mark, right)."""
    depth = 0
    for at, char in enumerate(body):
        if char in "([":
            depth += 1
        elif char in ")]":
            depth = max(0, depth - 1)
        elif depth == 0:
            for mark in marks:
                if body.startswith(mark, at):
                    return body[:at], mark, body[at + len(mark):]
    return None


def _segments(path: str) -> list[tuple[str, str]]:
    """``.quotes[SBI General].premium`` as [("key", "quotes"), ("pick", "SBI General"), ("key", "premium")]."""
    found: list[tuple[str, str]] = []
    at = 0
    while at < len(path):
        if path[at] == ".":
            name = _NAME.match(path, at + 1)
            if name is None:
                raise _Unfilled("it is not written as tool.field")
            found.append(("key", name.group()))
            at = name.end()
        elif path[at] == "[":
            close = path.find("]", at)
            if close < 0:
                raise _Unfilled("a square bracket is not closed")
            found.append(("pick", path[at + 1:close].strip().strip("\"'")))
            at = close + 1
        elif path[at].isspace():
            at += 1
        else:
            raise _Unfilled("it is not written as tool.field")
    if not found:
        raise _Unfilled("it names no field")
    return found


def _same(first: Any, second: Any) -> bool:
    """Do two names mean the same thing (an insurer by any of its names, or the same word)?"""
    a, b = " ".join(str(first).replace("_", " ").split()).lower(), " ".join(str(second).replace("_", " ").split()).lower()
    if a == b:
        return True
    return bool(_code(str(first).strip())) and _code(str(first).strip()) == _code(str(second).strip())


def _row_names(row: Any) -> list[str]:
    """What a row of a list can be entered by: the insurer, the line's key, the add-on, the term."""
    if not isinstance(row, dict):
        return []
    return [str(row[key]) for key in ("insurer_code", "insurer_name", "key", "addon", "term", "name", "code") if row.get(key)]


def _walk(node: Any, segments: list[tuple[str, str]], path: str) -> list[tuple[Any, str]]:
    """Every (value, path) the segments lead to. More than one when a list is passed through without a name."""
    if not segments:
        if isinstance(node, dict) and "value" in node and not isinstance(node["value"], (dict, list)):
            return [(node["value"], f"{path}.value")]       # {"value": 99.5, "label": "sample figure"}
        if isinstance(node, dict) and set(node) == {"code", "name"}:
            return [(node["name"], f"{path}.name")]         # the current insurer
        return [(node, path)]
    (kind, name), rest = segments[0], segments[1:]
    if isinstance(node, list) and kind == "key":
        found: list[tuple[Any, str]] = []
        for index, item in enumerate(node):
            if isinstance(item, dict) and name in item:
                found.extend(_walk(item[name], rest, f"{path}[{index}].{name}"))
        if not found:
            raise _Unfilled(f'no row of that list has a field "{name}"')
        return found
    if kind == "key":
        if not isinstance(node, dict) or name not in node:
            raise _Unfilled(f'the result has no field "{name}" there')
        return _walk(node[name], rest, f"{path}.{name}" if path else name)
    if isinstance(node, list):
        if name.isdigit() and int(name) < len(node):
            return _walk(node[int(name)], rest, f"{path}[{int(name)}]")
        for index, item in enumerate(node):
            if any(_same(name, known) for known in _row_names(item)) or (isinstance(item, str) and _same(name, item)):
                return _walk(item, rest, f"{path}[{index}]")
        raise _Unfilled(f'the list has no row for "{name}"')
    if isinstance(node, dict):
        for key in node:
            if _same(name, key):
                return _walk(node[key], rest, f"{path}.{key}" if path else str(key))
    raise _Unfilled(f'nothing there is called "{name}"')


def _stated_input(wanted: str) -> list[tuple[str, list[str] | None]]:
    """What a reference says of a call's input, as (key, values): ``cover_type=third_party, addons=[]``,
    ``addons=roadside_assistance``, ``insurers=[SBI General, HDFC ERGO]``, ``insurers=SBI General+HDFC ERGO``.
    A word with no key comes back as ``("", [word])``. Brackets and quotes are dropped."""
    parts: list[str] = []
    depth, start = 0, 0
    for at, char in enumerate(wanted):
        if char in "[{(":
            depth += 1
        elif char in "]})":
            depth = max(0, depth - 1)
        elif char == "," and depth == 0:
            parts.append(wanted[start:at])
            start = at + 1
    parts.append(wanted[start:])
    found: list[tuple[str, list[str] | None]] = []
    for part in (item.strip() for item in parts):
        if not part:
            continue
        key, mark, value = part.partition("=")
        if not mark or not _NAME.fullmatch(key.strip()):
            word = part.strip("\"' ")
            if found and found[-1][0] and found[-1][1] is not None and word.lower() not in ("default", "today"):
                found[-1][1].append(word)        # "insurers=SBI General, HDFC ERGO": the list goes on
            else:
                found.append(("", [word]))
            continue
        value = value.strip().strip("[]{}()").strip()
        items = [item.strip().strip("\"'") for item in re.split(r"\s*(?:,|\+|\||&|;)\s*", value)] if value else []
        found.append((key.strip(), [item for item in items if item]))
    return found


def _input_matches(wanted: str, given: Any) -> bool:
    """Does a call's input fit what the reference says of it (``cover_type=third_party, addons=roadside_assistance``)?"""
    given = given if isinstance(given, dict) else {}
    for key, values in _stated_input(wanted):
        values = values or []
        if not key:
            word = values[0] if values else ""
            if word.lower() in ("default", "today", "same cover", "no input"):
                if given:
                    return False
                continue
            held = [item for stated in given.values() for item in (stated if isinstance(stated, list) else [stated])]
            if not any(_same(word, item) for item in held):
                return False
            continue
        if key not in given:
            return False
        stated = given[key]
        if isinstance(stated, list):
            if len(values) != len(stated) or not all(any(_same(item, other) for other in stated) for item in values):
                return False
        elif len(values) != 1 or not _same(values[0], stated):
            return False
    return True


@dataclass(frozen=True)
class _Found:
    """What one operand of a reference names: the value, and where it sits."""

    value: Any
    tool: str
    path: str
    result: int                  # position of the tool result in the ledger, counted from 1
    insurer: str = ""            # the insurer whose row the field sits in
    rows: tuple[Any, ...] = ()   # every value, when a list was passed through without a name


def _insurer_of(result: Any, path: str) -> str:
    """The insurer of the innermost row a path goes through (``quotes[1].breakdown.gst`` -> that quote's insurer)."""
    node, found = result, ""
    for part in re.findall(r"[^.\[\]]+|\[\d+\]", path):
        if isinstance(node, dict):
            found = str(node.get("insurer_name") or node.get("insurer_code") or found)
        try:
            node = node[int(part[1:-1])] if part.startswith("[") else node[part]
        except (KeyError, IndexError, TypeError, ValueError):
            break
    return _code(found)


def _called_instead(tool: str, segments: list[tuple[str, str]], ledger: Ledger) -> str:
    """RR-109: for a reference to a tool not called, the field of a called tool that holds the same figure, if any
    ("or use {{explain_price_change.previous_ncb_percent}}, which holds the No Claim Bonus on the expiring policy")."""
    from app.ai.binding import MOMENT_FIELDS, MOMENT_WORDS, moment_fields

    if not segments or segments[0][0] != "key":
        return ""
    wanted = f"{tool}.{segments[0][1]}"
    for (topic, when), refs in MOMENT_FIELDS.items():
        if wanted in refs:
            held = [ref for ref in moment_fields(ledger, topic, when) if ref != wanted]
            if held:
                return f", or use {{{{{held[0]}}}}}, a field of a tool already called that holds {MOMENT_WORDS[(topic, when)]}"
    return ""


def _operand(text: str, ledger: Ledger) -> _Found:
    """Find the field one operand names, among the tool results of this conversation."""
    match = _OPERAND.match(text.strip())
    if match is None:
        raise _Unfilled("it is not written as tool.field")
    tool, wanted = match.group("tool"), match.group("input")
    if tool not in READ_TOOLS:
        raise _Unfilled(f'"{tool}" is not a tool whose result holds facts (use {", ".join(READ_TOOLS)})')
    segments = _segments(match.group("path"))
    if segments[0][0] == "pick":
        if tool not in ROWS:
            raise _Unfilled(f"{tool} has no list of insurers to enter by name")
        segments.insert(0, ("key", ROWS[tool]))
    calls = [(position, result, ledger.inputs[position - 1] if position <= len(ledger.inputs) else None)
             for position, (name, result) in enumerate(ledger.results, start=1) if name == tool]
    if not calls:
        raise _Unfilled(f"{tool} has not been called in this conversation: call it before you refer to its result"
                        + _called_instead(tool, segments, ledger))
    if wanted is not None:
        calls = [call for call in calls if _input_matches(wanted, call[2])]
        if not calls:
            raise _Unfilled(f"no call of {tool} in this conversation had the input ({wanted})")
    held: list[tuple[int, list[tuple[Any, str]], Any, Any]] = []
    reason = ""
    for position, result, given in calls:
        if isinstance(result, dict) and "error" in result:
            continue
        try:
            held.append((position, _walk(result, segments, ""), given, result))
        except _Unfilled as error:
            reason = str(error)
    if not held:
        raise _Unfilled(reason or f"{tool} returned an error")

    def stands(item: tuple[int, list[tuple[Any, str]], Any, Any]) -> list[Any]:
        return [value for value, _ in item[1]]

    plain = [item for item in held if not item[2]]  # the call with no input: the same cover as today
    if all(stands(item) == stands(held[0]) for item in held):
        held = plain or held  # the same value everywhere: it is the plain call's field that the reference names
    else:
        if wanted is None and plain and all(stands(item) == stands(plain[0]) for item in plain):
            held = plain
        else:
            raise _Unfilled(
                f"{tool} was called more than once and the calls hold different values there: name the input of the "
                f"call you mean, for example {{{{{tool}(cover_type=third_party)...}}}} or {{{{{tool}(addons=roadside_assistance)...}}}}"
            )
    position, leaves, _, result = held[-1]
    if len(leaves) == 1:
        value, path = leaves[0]
        return _Found(value, tool, path, position, _insurer_of(result, path))
    rows = []
    for value, path in leaves:
        owner = _insurer_of(result, path)
        rows.append((value, path, owner))
    return _Found(None, tool, re.sub(r"\[\d+\]", "", leaves[0][1]), position, rows=tuple(rows))


# --------------------------------------------------------------------------
# Writing the value
# --------------------------------------------------------------------------


def _join(items: list[str], language: str) -> str:
    from app.ai.render import names

    return names(items, language)


def _number_text(value: float, kind: str, path: str) -> str:
    from app.ai import render

    if kind == "amount":
        return render.inr(value)
    if kind == "percent":
        return render.pct(abs(value))
    whole = abs(value)
    if whole != int(whole):
        return f"{whole:g}"
    if "year" in path.rsplit(".", 1)[-1]:
        return str(int(whole))
    return render.count(whole)


def _write(found: _Found, ledger: Ledger, language: str) -> tuple[str, str, Any, tuple[Source, ...]]:
    """(text, kind, value, sources) for what one operand names."""
    from app.ai import render
    from app.quotes import catalog

    leaf = found.path.rsplit(".", 1)[-1]
    if found.rows:
        values = [value for value, _, _ in found.rows]
        if all(isinstance(value, bool) for value in values) and leaf in FLAG_WORDS:
            listed = [catalog.insurer_name(owner) for value, _, owner in found.rows if value and owner]
            if not listed:
                raise _Unfilled("that is true of none of them: say so in words")
            return _join(listed, language), "names", listed, ()
        if all(isinstance(value, str) for value in values):
            listed = list(dict.fromkeys(values))
            return _join(listed, language), "names", listed, ()
        raise _Unfilled("it names a whole list: enter the list by an insurer's name, as in [SBI General]")
    value = found.value
    if isinstance(value, bool):
        if leaf not in FLAG_WORDS:
            raise _Unfilled(f'"{leaf}" is a yes-or-no field: say it in words')
        yes, no = FLAG_WORDS[leaf]["hinglish" if language == "hinglish" else "en"]
        return (yes if value else no), "flag", value, ()
    if isinstance(value, (int, float)):
        source = ledger.source_at(found.result, found.path)
        kind = source.kind if source is not None else "count"
        return _number_text(float(value), kind, found.path), kind, float(value), ((source,) if source is not None else ())
    if isinstance(value, list):
        if value and all(isinstance(item, str) for item in value):
            return _join([str(item) for item in value], language), "names", list(value), ()
        raise _Unfilled("that list is empty: say so in words" if not value else "it names a whole list, not one field")
    if isinstance(value, str) and value.strip():
        text = value.strip()
        stamp = _ISO_STAMP.match(text)
        if _ISO_DATE.fullmatch(text) or stamp:
            return render.day(text[:10]), "date", text[:10], ()
        if _ISO_MONTH.fullmatch(text):
            return render.month(text), "month", text, ()
        if "{" in text or "}" in text:
            raise _Unfilled("that field cannot be shown")
        if leaf in INTERNAL_FIELDS or "_" in text:
            raise _Unfilled("that field is a code for the program, not something to show the owner: use the name instead")
        return text, "text", text, ()
    if value is None or value == "":
        raise _Unfilled("the tool returned no value there")
    raise _Unfilled("it names a group of fields, not one: add the field you mean")


def _together(first: Source, second: Source, how: str) -> bool:
    """May code work out ``first + second`` or ``first - second``? Only for figures that belong together."""
    if first.kind == "amount" and second.kind == "amount":
        return figures._belong_together(first, second, how) or (how == "-" and figures._same_line_elsewhere(first, second))
    if first.kind == second.kind == "count" and how == "-":
        return first.result == second.result and first.keys == second.keys and first.path != second.path
    return False


def _agrees(stated: str, text: str, kind: str, value: Any) -> bool:
    """Does the value the draft states beside a reference equal the field's own value?"""
    if kind in ("amount", "percent", "count", "date", "month"):
        found = figures.extract_figures(stated)
        if len(found) != 1 or found[0].approximate:
            return False
        if kind in ("date", "month"):
            return found[0].kind == kind and str(found[0].value) == str(value)
        wanted = {"amount": ("amount", "number"), "percent": ("percent",), "count": ("number",)}[kind]
        return found[0].kind in wanted and round(float(found[0].value), 2) == round(abs(float(value)), 2)
    return " ".join(stated.split()).lower() == " ".join(text.split()).lower()


def _fill(body: str, ledger: Ledger, language: str) -> dict[str, Any]:
    """Fill one reference (the text between the braces). Raises ``_Unfilled`` with the reason."""
    stated = None
    parts = _split(body, ("=",))
    if parts is not None:
        body, _, stated = parts
    parts = _split(body, (" - ", " + ", " − "))
    if parts is None:
        found = _operand(body, ledger)
        text, kind, value, sources = _write(found, ledger, language)
        filled = {"text": text, "kind": kind, "value": value, "sources": sources, "how": "", "tool": found.tool,
                  "field": found.path, "insurer": found.insurer}
    else:
        how = "+" if parts[1].strip() == "+" else "-"
        first, second = _operand(parts[0], ledger), _operand(parts[2], ledger)
        one, other = ledger.source_at(first.result, first.path), ledger.source_at(second.result, second.path)
        if one is None or other is None:
            raise _Unfilled("only two numbers the tools returned can be added or taken from each other")
        if not _together(one, other, how):
            raise _Unfilled(
                "these two fields do not belong together: code works out only the gap between two premiums of one quote "
                "set, one insurer's premium for two covers, two lines of one breakdown, or the same line of two breakdowns"
            )
        a, b = abs(float(first.value)), abs(float(second.value))
        value = a + b if how == "+" else abs(a - b)
        filled = {"text": _number_text(value, one.kind, first.path), "kind": one.kind, "value": value, "sources": (one, other),
                  "how": how, "tool": first.tool if first.tool == second.tool else f"{first.tool}+{second.tool}",
                  "field": f"{first.path} {how} {second.path}", "insurer": ""}
    if stated is not None and stated.strip() and not _agrees(stated, filled["text"], filled["kind"], filled["value"]):
        raise _Unfilled(f'the draft states "{stated.strip()}" for it, and the field holds {filled["text"]}')
    return filled


def resolve(text: str | None, ledger: Ledger, language: str | None = "en") -> Resolved:
    """Fill every reference of a reply from the tool results of this conversation.

    Returns the reply as the owner reads it, one ``Claim`` per reference that was filled, and one
    problem per reference that could not be (nothing is written in its place). Text with no
    reference comes back as it is. Never raises on odd text.
    """
    text = text or ""
    language = "hinglish" if language == "hinglish" else "en"
    if "{{" not in text and "}}" not in text:
        return Resolved(text)
    out: list[str] = []
    claims: list[Claim] = []
    problems: list[Problem] = []
    at = length = 0
    for match in REFERENCE.finditer(text):
        before = text[at:match.start()]
        at = match.end()
        raw = match.group()
        try:
            filled = _fill(match.group(1).strip(), ledger, language)
        except _Unfilled as error:
            filled = None
            problems.append(Problem(raw, f"The reference {raw} could not be filled: {error}."))
        except Exception:  # an odd reference must never end a turn: it is a failed claim like any other
            filled = None
            problems.append(Problem(raw, f"The reference {raw} could not be filled: it is not written as tool.field."))
        if filled is not None and filled["kind"] == "amount":
            before = _RUPEE_SIGN.sub("", before)  # "₹{{...}}": code writes the sign itself, once
        if filled is not None and filled["kind"] == "percent" and text.startswith("%", at):
            at += 1                               # "{{...}}%": the same for the percent sign
        out.append(before)
        length += len(before)
        if filled is None:
            continue
        written = filled["text"]
        claims.append(Claim(
            raw=raw, text=written, start=length, end=length + len(written), tool=filled["tool"], field=filled["field"],
            kind=filled["kind"], value=filled["value"], sources=tuple(filled["sources"]), how=filled["how"],
            insurer=filled["insurer"],
        ))
        out.append(written)
        length += len(written)
    out.append(text[at:])
    public = "".join(out)
    if "{{" in public or "}}" in public:
        problems.append(Problem("{{", "A reference is not closed: write it as {{tool.field}}, with two braces on each side."))
    return Resolved(public, claims, problems)


# --------------------------------------------------------------------------
# References written by code: the rule-based assistant
# --------------------------------------------------------------------------


def _reference(ref: str) -> str:
    return "{{" + ref + "}}"


class StatedInt(int):
    """A whole number of a tool result that knows which field it is (``ref``).

    It behaves as the number everywhere (comparisons, sorting, arithmetic). Written into a reply
    with no format of its own, or through ``render.inr``, ``render.pct`` or ``render.count``, it
    writes the reference to its field, and code fills the value in like any other reference. The
    difference or the sum of two such numbers is a reference to both fields.
    """

    ref: str
    worked_out: bool

    def __new__(cls, value: int, ref: str, worked_out: bool = False) -> "StatedInt":
        made = int.__new__(cls, value)
        made.ref = ref
        made.worked_out = worked_out
        return made

    def __format__(self, spec: str) -> str:
        return _reference(self.ref) if not spec else int.__format__(int(self), spec)

    def _with(self, other: Any, how: str) -> Any:
        value = int(self) - int(other) if how == "-" else int(self) + int(other)
        if isinstance(other, StatedInt) and not self.worked_out and not other.worked_out:
            return StatedInt(value, f"{self.ref} {how} {other.ref}", True)
        return value

    def __sub__(self, other: Any) -> Any:
        return self._with(other, "-") if isinstance(other, int) else NotImplemented

    def __add__(self, other: Any) -> Any:
        return self._with(other, "+") if isinstance(other, int) else NotImplemented


class StatedFloat(float):
    """A number with a fraction (a share of claims paid) that knows which field it is."""

    ref: str

    def __new__(cls, value: float, ref: str) -> "StatedFloat":
        made = float.__new__(cls, value)
        made.ref = ref
        return made

    def __format__(self, spec: str) -> str:
        return _reference(self.ref) if not spec else float.__format__(float(self), spec)


class StatedText(str):
    """A text of a tool result that knows which field it is. It is written as the text it is (a name stays a
    name); ``render.day`` and ``render.month`` write the reference for a date."""

    ref: str

    def __new__(cls, value: str, ref: str) -> "StatedText":
        made = str.__new__(cls, value)
        made.ref = ref
        return made


def _input_words(given: Any) -> str:
    """The input of a call as a reference writes it: ``cover_type=third_party, addons=roadside_assistance``."""
    if not isinstance(given, dict) or not given:
        return ""
    parts = []
    for key, value in given.items():
        if isinstance(value, (list, tuple)):
            parts.append(f"{key}={'+'.join(str(item) for item in value)}")
        else:
            parts.append(f"{key}={value}")
    return ", ".join(parts)


def track(result: Any, tool: str, given: Any = None) -> Any:
    """A copy of a tool result in which every number and every text knows the reference to its own field.

    ``tool`` and ``given`` are the name and the input of the call. A row of a list is entered by
    the insurer's name (or the line's key) where it has one, so the reference reads as a person
    would write it: ``compare_quotes.options[SBI General].premium``.
    """
    words = _input_words(given)
    if any(mark in words for mark in "(){}[]"):
        words = ""  # an input that cannot be written inside a reference: the plain reference is used
    head = f"{tool}({words})" if words else tool

    def wrap(node: Any, path: str) -> Any:
        if isinstance(node, dict):
            return {key: wrap(value, f"{path}.{key}") for key, value in node.items()}
        if isinstance(node, (list, tuple)):
            out = []
            for index, item in enumerate(node):
                name = next((str(item[key]) for key in ("insurer_name", "key") if isinstance(item, dict) and item.get(key)), "")
                clean = bool(name) and not any(mark in name for mark in "(){}[]=")
                out.append(wrap(item, f"{path}[{name if clean else index}]"))
            return out
        if isinstance(node, bool) or node is None:
            return node
        if isinstance(node, int):
            return StatedInt(node, path)
        if isinstance(node, float):
            return StatedFloat(node, path)
        if isinstance(node, str):
            return StatedText(node, path)
        return node

    return wrap(result, head)
