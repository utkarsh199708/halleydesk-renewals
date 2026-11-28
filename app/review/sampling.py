"""The weekly random verification sample and its review worksheet (RR-78 part 1).

Each week staff check a random sample of the assistant's conversations, the way a distance-marketing
compliance team checks recorded sales calls.

* The pool: every renewal with at least one message in the ISO week (Monday 00:00 to Monday 00:00,
  India time). The default week is the last complete one before the clock's now (``now`` can be passed in).
* Classes: each conversation gets flags and one class, the first flag in ``CLASSES`` order:

  - ``opt_out``: an ``opted_out`` or ``opt_out_confirm_offered`` audit row in the week, or the renewal's
    ``opted_out_at`` falls in the week;
  - ``handoff``: a ``handoff_raised`` or ``operator_takeover`` audit row in the week, ``handoff_at`` in the
    week, or a message in the week answered by a person;
  - ``expiry_hold``: the lapsed reminder (``renewal_lapsed``) was sent in the week, a payment link that
    was never paid ran out in the week, a price hold ended in the week while the renewal was still
    unpaid, or the policy end date falls in the week while the renewal is not paid, issued or closed;
  - ``standard``: none of these.

* Stratified: one conversation is drawn from every class that has any, then the rest of the sample is
  drawn from what is left. A size too small to cover every class is raised to the number of classes.
* Deterministic: the draw uses ``random.Random`` seeded with SHA-256 of ``seed|week``, over pools sorted
  by renewal id, so the same seed, week and data always give the same sample and the same worksheet
  (byte for byte: the files carry no time of drawing; the reviewer writes the date on the sheet).

Nothing here writes to the database. ``write_worksheet`` writes two files (Markdown with checkboxes for
staff, and the same sample as JSON) under ``review_dir()``, which is outside the repository.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import re
import sqlite3
import unicodedata
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from app import clock
from app.config import ROOT
from app.review.transcripts import conversations_between, day_bounds

CLASSES = ("opt_out", "handoff", "expiry_hold", "standard")
"""The conversation classes, in priority order: a conversation's class is its first flag in this order."""

DEFAULT_SAMPLE_SIZE = 10
MAX_SAMPLE_SIZE = 200
MAX_SEED_LENGTH = 64
REVIEW_DIR_ENV = "RENEWALS_REVIEW_DIR"

CHECKBOXES = ("correct", "wrong", "needs compliance")

_WEEK = re.compile(r"^(\d{4})-W(\d{2})$")
_SAFE_NAME = re.compile(r"[^A-Za-z0-9_-]+")
_UNPAID_STATES = ("due", "reminded", "engaged", "quotes_shown", "insurer_chosen", "payment_pending")


# --------------------------------------------------------------------------
# Weeks
# --------------------------------------------------------------------------


def parse_week(text: str) -> tuple[str, date]:
    """``2026-W47`` as (label, Monday of that ISO week). Raises ValueError for anything else."""
    match = _WEEK.match((text or "").strip())
    if not match:
        raise ValueError("A week is written like 2026-W47 (ISO year, W, week number).")
    year, week = int(match.group(1)), int(match.group(2))
    try:
        monday = date.fromisocalendar(year, week, 1)
    except ValueError:
        raise ValueError(f"{year} has no ISO week {week}.") from None
    return f"{year:04d}-W{week:02d}", monday


def last_complete_week(now: datetime | None = None) -> str:
    """The ISO week before the one ``now`` (default: the clock's now) falls in."""
    try:
        today = clock.to_ist(now).date() if now is not None else clock.today()
        year, week, _ = (today - timedelta(days=7)).isocalendar()
    except (OverflowError, ValueError):
        raise ValueError("That day is outside the range this tool can read.") from None
    return f"{year:04d}-W{week:02d}"


def _window(week: str | None, now: datetime | None) -> tuple[str, date, date, str, str]:
    label, monday = parse_week(week if week is not None else last_complete_week(now))
    try:
        sunday = monday + timedelta(days=6)
    except OverflowError:
        raise ValueError(f"The week {label} is outside the range this tool can read.") from None
    start_iso, end_iso = day_bounds(monday, sunday)
    return label, monday, sunday, start_iso, end_iso


# --------------------------------------------------------------------------
# Classes
# --------------------------------------------------------------------------


def _ids_with(conn: sqlite3.Connection, sql: str, params: tuple[Any, ...]) -> set[int]:
    return {int(row[0]) for row in conn.execute(sql, params) if row[0] is not None}


def _flags(conn: sqlite3.Connection, start_iso: str, end_iso: str, sunday: date) -> dict[str, set[int]]:
    """Renewal ids that carry each flag in the week (read only, plain SELECTs)."""
    window = (start_iso, end_iso)
    unpaid = ", ".join(f"'{state}'" for state in _UNPAID_STATES)
    opt_out = _ids_with(conn, "SELECT renewal_id FROM audit_log WHERE action IN ('opted_out', 'opt_out_confirm_offered')"
                              " AND at >= ? AND at < ?", window)
    opt_out |= _ids_with(conn, "SELECT id FROM renewals WHERE opted_out_at >= ? AND opted_out_at < ?", window)
    handoff = _ids_with(conn, "SELECT renewal_id FROM audit_log WHERE action IN ('handoff_raised', 'operator_takeover')"
                              " AND at >= ? AND at < ?", window)
    handoff |= _ids_with(conn, "SELECT id FROM renewals WHERE handoff_at >= ? AND handoff_at < ?", window)
    handoff |= _ids_with(conn, "SELECT renewal_id FROM messages WHERE answered_by = 'operator' AND at >= ? AND at < ?", window)
    expiry = _ids_with(conn, "SELECT renewal_id FROM messages WHERE template_name = 'renewal_lapsed' AND at >= ? AND at < ?",
                       window)
    expiry |= _ids_with(conn, "SELECT renewal_id FROM payments WHERE status != 'paid' AND link_expires_at >= ?"
                              " AND link_expires_at < ?", window)
    expiry |= _ids_with(conn, "SELECT q.renewal_id FROM quote_sets q JOIN renewals r ON r.id = q.renewal_id"
                              f" WHERE q.valid_until >= ? AND q.valid_until < ? AND r.state IN ({unpaid})", window)
    expiry |= _ids_with(conn, f"SELECT id FROM renewals WHERE expiry_date >= ? AND expiry_date <= ? AND state IN ({unpaid})",
                        (start_iso[:10], sunday.isoformat()))
    return {"opt_out": opt_out, "handoff": handoff, "expiry_hold": expiry}


def _pool(conn: sqlite3.Connection, week: str | None, now: datetime | None) -> dict[str, Any]:
    label, monday, sunday, start_iso, end_iso = _window(week, now)
    conversations = conversations_between(conn, start_iso, end_iso)
    flags = _flags(conn, start_iso, end_iso, sunday)
    for item in conversations:
        rid = item["renewal"]["renewal_id"]
        item["flags"] = [name for name in CLASSES[:-1] if rid in flags[name]]
        item["class"] = item["flags"][0] if item["flags"] else "standard"
    return {"week": label, "from": monday.isoformat(), "to": sunday.isoformat(), "conversations": conversations}


def _class_counts(conversations: list[dict[str, Any]]) -> dict[str, int]:
    found = {name: 0 for name in CLASSES}
    for item in conversations:
        found[item["class"]] += 1
    return found


def week_counts(conn: sqlite3.Connection, week: str | None = None, *, now: datetime | None = None) -> dict[str, Any]:
    """How many conversations the week holds, by class. No transcripts."""
    pool = _pool(conn, week, now)
    return {
        "week": pool["week"],
        "from": pool["from"],
        "to": pool["to"],
        "counts": _class_counts(pool["conversations"]),
        "total": len(pool["conversations"]),
    }


# --------------------------------------------------------------------------
# The draw
# --------------------------------------------------------------------------


def _turns(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The conversation as turns: what the owner sent, then everything sent back until the owner's next message."""
    turns: list[dict[str, Any]] = []
    for message in messages:
        if message["direction"] == "in":
            typed = message["kind"] == "text"
            turns.append({"at": message["at"], "asked": message["text"], "asked_how": "typed" if typed else "tapped",
                          "answers": []})
            continue
        if not turns:
            turns.append({"at": message["at"], "asked": None, "asked_how": None, "answers": []})
        turns[-1]["answers"].append({key: message[key] for key in
                                     ("message_id", "at", "kind", "answered_by", "template_name", "text", "options",
                                      "tool_figures")})
    return turns


def _rng(seed: str, week: str) -> random.Random:
    digest = hashlib.sha256(f"{seed}|{week}".encode("utf-8")).digest()
    return random.Random(int.from_bytes(digest, "big"))


def _check_seed(seed: str) -> str:
    cleaned = (seed or "").strip() if isinstance(seed, str) else ""
    if not cleaned:
        raise ValueError("A seed is needed, so the sample can be drawn again the same way.")
    if len(cleaned) > MAX_SEED_LENGTH:
        raise ValueError(f"A seed is at most {MAX_SEED_LENGTH} characters.")
    if any(_is_control(ch) for ch in cleaned):
        raise ValueError("A seed may not hold line breaks, tabs or other control characters.")
    return cleaned


def _is_control(ch: str) -> bool:
    """Control, format and line or paragraph separator characters: anything that can break a line."""
    return unicodedata.category(ch)[0] == "C" or unicodedata.category(ch) in ("Zl", "Zp")


def draw_sample(
    conn: sqlite3.Connection,
    *,
    seed: str,
    week: str | None = None,
    size: int = DEFAULT_SAMPLE_SIZE,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Draw the week's verification sample. Same seed, week and data: same sample."""
    seed = _check_seed(seed)
    if isinstance(size, bool) or not isinstance(size, int) or not 1 <= size <= MAX_SAMPLE_SIZE:
        raise ValueError(f"The sample size must be a whole number from 1 to {MAX_SAMPLE_SIZE}.")
    pool = _pool(conn, week, now)
    conversations = sorted(pool["conversations"], key=lambda item: item["renewal"]["renewal_id"])
    by_class = {name: [item for item in conversations if item["class"] == name] for name in CLASSES}
    present = [name for name in CLASSES if by_class[name]]
    notes: list[str] = []

    target = size
    if size < len(present):
        target = len(present)
        notes.append(f"The sample size was raised from {size} to {target} so every class in the week is represented.")
    target = min(target, len(conversations))

    rng = _rng(seed, pool["week"])
    chosen: list[dict[str, Any]] = [rng.choice(by_class[name]) for name in present]
    picked = {item["renewal"]["renewal_id"] for item in chosen}
    rest = [item for item in conversations if item["renewal"]["renewal_id"] not in picked]
    chosen += rng.sample(rest, max(0, target - len(chosen)))
    chosen.sort(key=lambda item: (CLASSES.index(item["class"]), item["renewal"]["renewal_id"]))
    if not conversations:
        notes.append("No conversations in this week.")

    items = [
        {"renewal": item["renewal"], "class": item["class"], "flags": item["flags"], "turns": _turns(item["messages"])}
        for item in chosen
    ]
    return {
        "week": pool["week"],
        "from": pool["from"],
        "to": pool["to"],
        "seed": seed,
        "size_requested": size,
        "size": len(items),
        "counts": _class_counts(conversations),
        "sampled": _class_counts(chosen),
        "total": len(conversations),
        "notes": notes,
        "items": items,
    }


# --------------------------------------------------------------------------
# The worksheet
# --------------------------------------------------------------------------


def review_dir() -> Path:
    """Where worksheets are written: RENEWALS_REVIEW_DIR, or a folder in the user's data directory.

    Refuses (ValueError) a folder inside the repository, so transcripts never end up in git.
    """
    configured = os.environ.get(REVIEW_DIR_ENV, "").strip()
    if configured:
        target = Path(configured).expanduser()
    else:
        base = os.environ.get("XDG_DATA_HOME", "").strip()
        target = (Path(base) if base else Path.home() / ".local" / "share") / "ria-renewals" / "review-worksheets"
    if not target.is_absolute():
        raise ValueError(f"{REVIEW_DIR_ENV} must be an absolute path.")
    return _outside_repo(target)


def _outside_repo(target: Path) -> Path:
    """``target``, or ValueError when it is inside the repository (transcripts must never be committed)."""
    if target.resolve().is_relative_to(ROOT.resolve()):
        raise ValueError("The worksheet folder must be outside the repository, so transcripts are never committed.")
    return target


_MD_ESCAPES = str.maketrans({
    "\\": "\\\\", "`": "\\`", "*": "\\*", "[": "\\[", "]": "\\]", "(": "\\(", ")": "\\)",
    "#": "\\#", "|": "\\|", "~": "\\~", "<": "&lt;", ">": "&gt;",
})


def _md_inline(value: Any) -> str:
    """A stored value on one Markdown line: control characters and line breaks become spaces, markup is escaped.

    Every value the worksheet did not write itself (the seed, names, ids, states, tool names and keys,
    message text) goes through here, so none of them can start a line, tick a box or add a heading.
    """
    text = "" if value is None else str(value)
    flat = "".join(" " if _is_control(ch) else ch for ch in text)
    return flat.translate(_MD_ESCAPES)


def _md_text(text: str | None) -> list[str]:
    """Message text as quoted Markdown lines (one per line of the message), each escaped by ``_md_inline``."""
    if text is None or text == "":
        return ["> (no text)"]
    return [f"> {_md_inline(line)}".rstrip() for line in str(text).splitlines() or [""]]


def _figure_lines(figures: list[dict[str, Any]]) -> list[str]:
    lines = []
    for call in figures:
        lines.append(f"  - Tool {_md_inline(call['tool'])}" + ("" if call["figures"] else ": no figures"))
        for key, value in call["figures"].items():
            shown = json.dumps(value, ensure_ascii=False) if isinstance(value, (list, dict)) else value
            lines.append(f"    - {_md_inline(key)} = {_md_inline(shown)}")
    return lines


def render_worksheet(sample: dict[str, Any]) -> str:
    """The worksheet as Markdown: one section per sampled conversation, one set of checkboxes per turn.

    Only the worksheet's own words start a line; every stored value is escaped onto its line.
    """
    e = _md_inline
    out = [
        f"# Weekly verification sample {e(sample['week'])}",
        "",
        "Demo. Sample data. Phone numbers are masked except their last two digits.",
        "",
        f"- Week: {e(sample['week'])} ({e(sample['from'])} to {e(sample['to'])}, India time)",
        f"- Seed: {e(sample['seed'])}",
        f"- Sample size: {int(sample['size'])} (asked for {int(sample['size_requested'])})",
        "- Conversations in the week by class: "
        + ", ".join(f"{name} {int(sample['counts'][name])}" for name in CLASSES),
        "- Sampled by class: " + ", ".join(f"{name} {int(sample['sampled'][name])}" for name in CLASSES),
        "",
    ]
    for note in sample["notes"]:
        out += [f"Note: {e(note)}", ""]
    if not sample["items"]:
        out += ["No conversations in this week, so there is nothing to review.", ""]
    for number, item in enumerate(sample["items"], start=1):
        renewal = item["renewal"]
        out += [
            f"## {number}. Renewal {int(renewal['renewal_id'])}: {e(item['class'])}",
            "",
            f"- Renewal: {e(renewal['v2_renewal_id'])}",
            f"- Owner: {e(renewal['owner_name'])}, mobile {e(renewal['mobile'])}",
            f"- Flags: {e(', '.join(item['flags']) or 'none')}; handled by {e(renewal['handled_by'])}; "
            f"state {e(renewal['state'])}",
            "",
        ]
        for turn_number, turn in enumerate(item["turns"], start=1):
            asked = "The owner did not write first (a reminder or a system message)." if turn["asked"] is None else (
                f"The owner {e(turn['asked_how'])} at {e(turn['at'])}:")
            out += [f"### Turn {turn_number}", "", asked]
            if turn["asked"] is not None:
                out += _md_text(turn["asked"])
            out.append("")
            if not turn["answers"]:
                out += ["No answer was sent in this week.", ""]
            for answer in turn["answers"]:
                template = f", template {e(answer['template_name'])}" if answer["template_name"] else ""
                out += [f"Answer at {e(answer['at'])}. Answered by: {e(answer['answered_by'])}{template}", ""]
                out += _md_text(answer["text"])
                if answer["options"]:
                    out += ["", "Options shown: " + " / ".join(e(option) for option in answer["options"])]
                if answer["tool_figures"]:
                    out += ["", "Tool figures shown:"] + _figure_lines(answer["tool_figures"])
                out.append("")
            out += [f"- [ ] {box}" for box in CHECKBOXES] + ["", "Reviewer notes:", "", ""]
    out += ["Reviewed by: ____________________    Date: ____________", ""]
    return "\n".join(out)


def worksheet_name(sample: dict[str, Any]) -> str:
    """``review-2026-W47-<seed>-<size>``: no folder, no extension."""
    seed = _SAFE_NAME.sub("_", sample["seed"])[:32] or "seed"
    fingerprint = hashlib.sha256(sample["seed"].encode("utf-8")).hexdigest()[:8]
    return f"review-{sample['week']}-{seed}-{fingerprint}-n{sample['size']}"


def write_worksheet(sample: dict[str, Any], directory: Path | None = None) -> Path:
    """Write the worksheet (``.md``) and the sample (``.json``); returns the Markdown file's path."""
    target = _outside_repo(Path(directory).expanduser()) if directory is not None else review_dir()
    target.mkdir(parents=True, exist_ok=True)
    stem = worksheet_name(sample)
    markdown = target / f"{stem}.md"
    markdown.write_text(render_worksheet(sample), encoding="utf-8")
    (target / f"{stem}.json").write_text(json.dumps(sample, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return markdown
