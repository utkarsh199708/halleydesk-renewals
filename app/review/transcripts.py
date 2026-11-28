"""Transcript export, per renewal or per date range, as JSON or CSV (RR-78 part 1).

Read only. The review tools open the database with ``open_readonly()`` (SQLite ``mode=ro`` and
``query_only``), so nothing they do can add or change a row in the main tables.

What a transcript carries: the renewal's id, owner name, masked mobile, dealer and flags; and for each
message its time, direction, kind, who answered, the text and the option titles shown, and the figures
the assistant's tools returned. What it never carries: the stored record, the assistant's history
(``llm_history``, which holds prompt text), the tools' inputs, a key, or a signing token.
"""

from __future__ import annotations

import csv
import io
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Iterator

from app import clock, db
from app.config import get_settings
from app.review.masking import csv_cell, mask_phone, scrub, scrub_text

MAX_RANGE_DAYS = 92
"""The longest date range one export may cover."""

MAX_ROW_ID = 2**63 - 1
"""The largest id SQLite can store. A larger (or non-positive) renewal id names no renewal."""

OUT_OF_CALENDAR = "That date is outside the range this tool can read."

NOTE = (
    "Transcript export for review. Phone numbers are masked except their last two digits; signed links, "
    "keys and the assistant's internal prompt text are left out. Sample data only."
)

CSV_COLUMNS = (
    "renewal_id",
    "v2_renewal_id",
    "owner_name",
    "mobile",
    "message_id",
    "at",
    "direction",
    "kind",
    "answered_by",
    "template_name",
    "text",
    "options",
    "tool_figures",
)

# Parts of a tool-result key that mark it as internal: such a value is never shown.
_INTERNAL_KEY_PARTS = frozenset(
    {"prompt", "system", "secret", "token", "key", "apikey", "history", "instruction", "instructions", "signature", "sig", "password"}
)

_RENEWAL_COLUMNS = (
    "id, v2_renewal_id, owner_name, mobile, dealer_code, state, closed_reason, expiry_date, handled_by, "
    "handoff_reason, handoff_at, opted_out_at, is_sample_history"
)
_MESSAGE_COLUMNS = "id, renewal_id, direction, kind, body, answered_by, template_name, tool_calls, at"


class DatabaseMissing(RuntimeError):
    """There is no database file to read."""


@contextmanager
def open_readonly(path: str | Path | None = None) -> Iterator[sqlite3.Connection]:
    """A read-only connection to the database, closed when the block ends.

    Raises DatabaseMissing when the file does not exist (it is never created here).
    """
    if path is None and os.environ.get("RENEWALS_DATABASE_URL", "").strip():  # RR-21: the selected backend
        from app import storage

        try:
            backend = storage.get_backend()
            conn = None if backend.name == "sqlite" else backend.connect_readonly()
        except storage.StorageError as error:
            raise DatabaseMissing(str(error)) from None
        if conn is None:
            path = backend.path
        else:
            try:
                yield conn
            finally:
                conn.close()
            return
    target = Path(path) if path is not None else get_settings().db_path
    if not target.is_file():
        raise DatabaseMissing(f"There is no database at {target.name!r}. Start the app once, or set RENEWALS_DB_PATH.")
    conn = sqlite3.connect(f"{target.resolve().as_uri()}?mode=ro", uri=True, timeout=db.BUSY_TIMEOUT_MS / 1000,
                           check_same_thread=False)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only = ON")
        yield conn
    finally:
        conn.close()


# --------------------------------------------------------------------------
# Building blocks
# --------------------------------------------------------------------------


def _internal(key: str) -> bool:
    parts = {part for part in key.lower().replace("-", "_").split("_") if part}
    return bool(parts & _INTERNAL_KEY_PARTS)


def _flatten(value: Any, prefix: str = "") -> dict[str, Any]:
    """Scalar leaves of a tool result as ``{"dotted.key": value}``. Internal keys are dropped."""
    out: dict[str, Any] = {}
    if isinstance(value, dict):
        for key, item in value.items():
            if _internal(str(key)):
                continue
            out.update(_flatten(item, f"{prefix}.{key}" if prefix else str(key)))
    elif isinstance(value, list):
        if all(not isinstance(item, (dict, list)) for item in value):
            if prefix:
                out[prefix] = [scrub(item) for item in value]
        else:
            for index, item in enumerate(value):
                out.update(_flatten(item, f"{prefix}.{index}" if prefix else str(index)))
    elif prefix:
        out[prefix] = scrub(value)
    return out


def tool_figures(tool_calls_json: str | None) -> list[dict[str, Any]]:
    """The figures each tool returned, by tool name. The tools' inputs are never included."""
    try:
        calls = db.from_json(tool_calls_json, []) or []
    except ValueError:
        return []
    figures = []
    for call in calls if isinstance(calls, list) else []:
        if not isinstance(call, dict):
            continue
        figures.append({"tool": str(call.get("name", "")), "figures": _flatten(call.get("result"))})
    return figures


def _options(body: dict[str, Any]) -> list[str]:
    """The titles of the buttons, list rows or link shown with a message."""
    titles = [str(item.get("title", "")) for item in body.get("buttons") or [] if isinstance(item, dict)]
    for item in body.get("rows") or []:
        if isinstance(item, dict):
            titles.append(str(item.get("title", "")))
    if body.get("link_title"):
        titles.append(str(body["link_title"]))
    if body.get("document_title") or body.get("filename"):
        titles.append(str(body.get("document_title") or body.get("filename")))
    return [scrub_text(title) for title in titles if title]


def message_view(row: sqlite3.Row) -> dict[str, Any]:
    """One message as a reviewer sees it."""
    try:
        body = db.from_json(row["body"], {}) or {}
    except ValueError:
        body = {"text": str(row["body"])}
    if not isinstance(body, dict):
        body = {"text": str(body)}
    return {
        "message_id": row["id"],
        "at": row["at"],
        "direction": row["direction"],
        "kind": row["kind"],
        "answered_by": row["answered_by"],
        "template_name": row["template_name"],
        "text": scrub_text(str(body.get("text", ""))),
        "options": _options(body),
        "tool_figures": tool_figures(row["tool_calls"]),
    }


def renewal_view(row: sqlite3.Row) -> dict[str, Any]:
    """The renewal a conversation belongs to: ids, owner, masked mobile and flags. No record, no history."""
    return {
        "renewal_id": row["id"],
        "v2_renewal_id": row["v2_renewal_id"],
        "owner_name": row["owner_name"],
        "mobile": mask_phone(row["mobile"]),
        "dealer_code": row["dealer_code"],
        "state": row["state"],
        "closed_reason": row["closed_reason"],
        "expiry_date": row["expiry_date"],
        "handled_by": row["handled_by"],
        "handoff_reason": scrub_text(row["handoff_reason"]) if row["handoff_reason"] else None,
        "opted_out": row["opted_out_at"] is not None,
        "is_sample_history": bool(row["is_sample_history"]),
    }


def day_bounds(start: date, end: date) -> tuple[str, str]:
    """Stored-time text for 00:00 India time on ``start`` and on the day after ``end``.

    Raises ValueError for a day at the very edge of the calendar (year 1 or 9999), where the next day
    or the conversion to stored time does not exist.
    """
    try:
        first = clock.to_ist(f"{start.isoformat()}T00:00:00")
        after = clock.to_ist(f"{(end + timedelta(days=1)).isoformat()}T00:00:00")
        return clock.iso(first), clock.iso(after)
    except (OverflowError, ValueError):
        raise ValueError(OUT_OF_CALENDAR) from None


def parse_range(start: str | date, end: str | date) -> tuple[date, date]:
    """Two dates (YYYY-MM-DD), the first not after the second, at most MAX_RANGE_DAYS apart."""
    try:
        first = start if isinstance(start, date) else date.fromisoformat(str(start))
        last = end if isinstance(end, date) else date.fromisoformat(str(end))
    except ValueError:
        raise ValueError("Dates must be written YYYY-MM-DD.") from None
    if last < first:
        raise ValueError("The end date is before the start date.")
    if (last - first).days + 1 > MAX_RANGE_DAYS:
        raise ValueError(f"A range can cover at most {MAX_RANGE_DAYS} days.")
    return first, last


def conversations_between(conn: sqlite3.Connection, start_iso: str, end_iso: str) -> list[dict[str, Any]]:
    """Every renewal with a message at or after ``start_iso`` and before ``end_iso``, oldest renewal first.

    Each item is ``{"renewal": ..., "messages": [...]}`` with only the messages inside the window.
    """
    rows = conn.execute(
        f"SELECT {_MESSAGE_COLUMNS} FROM messages WHERE at >= ? AND at < ? ORDER BY renewal_id, at, id",
        (start_iso, end_iso),
    ).fetchall()
    by_renewal: dict[int, list[dict[str, Any]]] = {}
    for row in rows:
        by_renewal.setdefault(int(row["renewal_id"]), []).append(message_view(row))
    if not by_renewal:
        return []
    marks = ", ".join("?" for _ in by_renewal)
    renewals = {
        int(row["id"]): renewal_view(row)
        for row in conn.execute(f"SELECT {_RENEWAL_COLUMNS} FROM renewals WHERE id IN ({marks})", list(by_renewal))
    }
    return [{"renewal": renewals[rid], "messages": messages} for rid, messages in by_renewal.items() if rid in renewals]


# --------------------------------------------------------------------------
# The two exports
# --------------------------------------------------------------------------


def export_renewal(conn: sqlite3.Connection, renewal_id: int) -> dict[str, Any] | None:
    """The whole conversation of one renewal, or None when there is no such renewal."""
    if isinstance(renewal_id, bool) or not isinstance(renewal_id, int) or not 1 <= renewal_id <= MAX_ROW_ID:
        return None
    row = conn.execute(f"SELECT {_RENEWAL_COLUMNS} FROM renewals WHERE id = ?", (int(renewal_id),)).fetchone()
    if row is None:
        return None
    messages = conn.execute(
        f"SELECT {_MESSAGE_COLUMNS} FROM messages WHERE renewal_id = ? ORDER BY at, id", (int(renewal_id),)
    ).fetchall()
    return {"renewal": renewal_view(row), "messages": [message_view(message) for message in messages]}


def export_range(conn: sqlite3.Connection, start: str | date, end: str | date) -> list[dict[str, Any]]:
    """Every conversation with a message between ``start`` and ``end`` (whole days, India time, inclusive)."""
    first, last = parse_range(start, end)
    bounds = day_bounds(first, last)
    return conversations_between(conn, *bounds)


def counts(conversations: list[dict[str, Any]]) -> dict[str, int]:
    return {"conversations": len(conversations), "messages": sum(len(item["messages"]) for item in conversations)}


def to_json(conversations: list[dict[str, Any]], *, scope: dict[str, Any] | None = None) -> str:
    """The JSON export: the scope asked for, the counts, a note and the conversations."""
    payload = {
        "generated_at": clock.iso(),
        "scope": scope or {},
        "counts": counts(conversations),
        "note": NOTE,
        "conversations": conversations,
    }
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def _figures_text(figures: list[dict[str, Any]]) -> str:
    parts = []
    for call in figures:
        pairs = "; ".join(f"{key}={json.dumps(value, ensure_ascii=False) if isinstance(value, list) else value}"
                          for key, value in call["figures"].items())
        parts.append(f"{call['tool']}: {pairs}" if pairs else call["tool"])
    return " | ".join(parts)


def to_csv(conversations: list[dict[str, Any]]) -> str:
    """The CSV export: one row per message. Every cell is formula-safe."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(CSV_COLUMNS)
    for item in conversations:
        renewal = item["renewal"]
        for message in item["messages"]:
            values = (
                renewal["renewal_id"],
                renewal["v2_renewal_id"],
                renewal["owner_name"],
                renewal["mobile"],
                message["message_id"],
                message["at"],
                message["direction"],
                message["kind"],
                message["answered_by"],
                message["template_name"],
                message["text"],
                " / ".join(message["options"]),
                _figures_text(message["tool_figures"]),
            )
            writer.writerow([csv_cell(value) for value in values])
    return out.getvalue()
