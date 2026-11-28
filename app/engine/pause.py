"""The global pause on messages to owners (RR-25; PRD 11, the pilot's stop conditions).

A stop condition pauses every message to every owner until a person has fixed the cause and
resumed sending with a review. This module holds that pause; ``app.engine.stopguard`` finds the
conditions, ``app.engine.send`` refuses while a pause holds, and the scheduler sends nothing.

The four stop conditions (``CONDITIONS``):

* ``policy_without_payment``: a policy was issued without a confirmed payment;
* ``figure_mismatch``: the assistant stated a figure that differs from the system;
* ``opted_out_message``: a message was sent to an owner who opted out;
* ``data_incident``: a person reported a data incident on the console.

The pause is kept in the ``settings`` table, so it survives a restart:

* ``send_pause``: the pause that holds now, as JSON: when it began and who or what began it, and
  every condition found while it held, each with its plain-words detail, its evidence (the
  table and id of each row that shows it) and when it was found. No row means no pause.
* ``send_pause_history``: every pause that was lifted, with the reviewer, their note and when.
* ``send_pause_reviewed``: the evidence a reviewer has seen (``table:id``), so the same rows do
  not pause sending again once the reviewer resumed. New rows still do.

Only ``resume`` lifts a pause, and only with a reviewer's name and a note that a person can read
(format and invisible characters, Unicode category Cf, do not count). A ``send_pause`` row that
cannot be read is a pause too, never an open gate: a reviewer resumes it like any other. Every step is also
written to the audit trail (``stop_condition_found``, ``sends_paused``, ``sends_resumed``). A
pause stops messages only: it changes no payment, no policy and no message already stored.
"""

from __future__ import annotations

import json
import sqlite3
import unicodedata
from datetime import datetime
from typing import Any, Iterable

from app import audit, clock, runtime
from app.db import transaction

PAUSE_KEY = "send_pause"
HISTORY_KEY = "send_pause_history"
REVIEWED_KEY = "send_pause_reviewed"

CONDITIONS = {
    "policy_without_payment": "a policy was issued without a confirmed payment",
    "figure_mismatch": "the assistant stated a figure that differs from the system",
    "opted_out_message": "a message was sent to an owner who opted out",
    "data_incident": "a data incident was reported",
}
"""The stop conditions of PRD section 11, with the words the refusals and the banner use."""

GUARD = "stop guard"
"""Who began a pause the checks found (``paused_by``); a data incident names the person."""

NAME_MAX = 80
NOTE_MAX = 500
DETAIL_MAX = 500
EVIDENCE_MAX = 50  # rows kept as evidence for one condition; the count says if there were more


class PauseError(ValueError):
    """A pause or a resume that is not allowed, in plain words."""


def _read(conn: sqlite3.Connection, key: str, default: Any) -> Any:
    raw = runtime.get(conn, key)
    if raw is None:
        return default
    try:
        return json.loads(raw)
    except ValueError:
        return default


def _write(conn: sqlite3.Connection, key: str, value: Any) -> None:
    runtime.set(conn, key, None if value is None else json.dumps(value, ensure_ascii=False, separators=(",", ":")))


_HANGUL_FILLERS = frozenset("\u115f\u1160\u3164\uffa0")
_INVISIBLE_MARKS = frozenset("\u034f\u2800") | frozenset(chr(code) for code in range(0xFE00, 0xFE10)) \
    | frozenset(chr(code) for code in range(0xE0100, 0xE01F0))
"""Marks that show nothing: the combining grapheme joiner, the blank Braille pattern, the variation selectors."""
_DROPPED_CATEGORIES = ("Cf", "Cc", "Co", "Cs", "Cn")
"""Format, control, private-use, surrogate and unassigned characters: never part of a name a person can read."""


def _clean(text: Any, limit: int) -> str:
    """Plain text as a person reads it, or "" when nothing readable is left.

    Format, control, private-use and unassigned characters, the Hangul fillers and the marks that show
    nothing (U+034F, the variation selectors, the blank Braille pattern) are removed; spaces are folded;
    the text is cut to ``limit``. What is left must hold at least one letter or digit (a character of
    Unicode category L or N), else it counts as not filled in. Ordinary combining marks stay, so a name in
    Devanagari or with accents is kept as written.
    """
    visible = "".join(
        char for char in str(text or "")
        if unicodedata.category(char) not in _DROPPED_CATEGORIES
        and char not in _HANGUL_FILLERS and char not in _INVISIBLE_MARKS
    )
    folded = " ".join(visible.split())[:limit]
    if not any(unicodedata.category(char)[0] in "LN" for char in folded):
        return ""
    return folded


clean_text = _clean
"""The same cleaning for the API's required fields, so both refuse the same blanks."""

UNREADABLE = "The stored pause state could not be read, so sending stays paused until a reviewer resumes it."


def _unreadable() -> dict[str, Any]:
    """The pause that holds when the stored one cannot be read: closed, never open (gate finding 5)."""
    return {
        "paused_at": None, "paused_by": GUARD, "condition": "data_incident", "unreadable": True,
        "conditions": [{
            "condition": "data_incident", "label": "the pause state could not be read", "detail": UNREADABLE,
            "evidence": [], "evidence_count": 0, "at": None, "by": GUARD,
        }],
    }


def current(conn: sqlite3.Connection) -> dict[str, Any] | None:
    """The pause that holds now, or None when messages may go out."""
    raw = runtime.get(conn, PAUSE_KEY)
    if raw is None:
        return None
    try:
        state = json.loads(raw)
    except ValueError:
        return _unreadable()
    if isinstance(state, dict) and isinstance(state.get("conditions"), list) and state["conditions"] \
            and all(isinstance(item, dict) for item in state["conditions"]):
        return state
    return _unreadable()  # a row is there but holds no pause anyone can read: it stays paused


def history(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Every pause that was lifted, oldest first, each with its reviewer, note and time."""
    items = _read(conn, HISTORY_KEY, [])
    return items if isinstance(items, list) else []


def reviewed(conn: sqlite3.Connection) -> set[str]:
    """The evidence (``table:id``) a reviewer has seen and resumed after."""
    items = _read(conn, REVIEWED_KEY, [])
    return {str(item) for item in items} if isinstance(items, list) else set()


def evidence_key(item: dict[str, Any]) -> str:
    return f"{item.get('table')}:{item.get('id')}"


def evidence_keys(state: dict[str, Any] | None) -> list[str]:
    """Every piece of evidence of a pause, as ``table:id``, in the order found."""
    keys: list[str] = []
    for condition in (state or {}).get("conditions", []):
        for item in condition.get("evidence", []):
            key = evidence_key(item)
            if key not in keys:
                keys.append(key)
    return keys


def conditions_of(state: dict[str, Any] | None) -> list[str]:
    """The names of the conditions of a pause, each once, in the order found."""
    names: list[str] = []
    for condition in (state or {}).get("conditions", []):
        if condition.get("condition") not in names:
            names.append(condition.get("condition"))
    return names


def labels_of(state: dict[str, Any] | None) -> str:
    """The plain words of every condition of a pause, each once, joined with "; "."""
    words: list[str] = []
    for condition in (state or {}).get("conditions", []):
        name = condition.get("condition")
        text = CONDITIONS.get(name, str(name)) if not (state or {}).get("unreadable") else condition.get("label")
        if text not in words:
            words.append(text)
    return "; ".join(words)


def refusal_reason(state: dict[str, Any]) -> str:
    """The reason a message is refused while ``state`` holds. It names the stop conditions."""
    labels = labels_of(state)
    return f"Sending is paused by a stop condition: {labels}. Nothing goes out until a reviewer resumes sending."


def trigger(
    conn: sqlite3.Connection,
    condition: str,
    *,
    detail: str,
    evidence: Iterable[dict[str, Any]] = (),
    by: str = GUARD,
    actor: str = "system",
    now: datetime | None = None,
) -> dict[str, Any]:
    """Pause sending for ``condition``, or add it to the pause that holds. Returns the pause. Never commits.

    ``evidence`` lists ``{table, id, renewal_id}`` for each row that shows the condition. Audited
    as ``stop_condition_found``, and as ``sends_paused`` when this begins the pause.
    """
    if condition not in CONDITIONS:
        raise PauseError(f"There is no stop condition {condition!r}.")
    who = _clean(by, NAME_MAX)
    if not who:
        raise PauseError("Say who reports the stop condition.")
    text = _clean(detail, DETAIL_MAX) or CONDITIONS[condition]
    rows = [
        {"table": str(item.get("table")), "id": item.get("id"), "renewal_id": item.get("renewal_id")}
        for item in evidence
    ]
    at = clock.iso(clock.to_ist(now) if now is not None else None)
    entry = {
        "condition": condition, "label": CONDITIONS[condition], "detail": text,
        "evidence": rows[:EVIDENCE_MAX], "evidence_count": len(rows), "at": at, "by": who,
    }
    renewals = {item["renewal_id"] for item in rows if item.get("renewal_id") is not None}
    renewal_id = next(iter(renewals)) if len(renewals) == 1 else None
    with transaction(conn):
        state = current(conn)
        starts = state is None
        if starts:
            state = {"paused_at": at, "paused_by": who, "condition": condition, "conditions": []}
        state["conditions"].append(entry)
        _write(conn, PAUSE_KEY, state)
        audit.record(conn, renewal_id, actor, "stop_condition_found", {
            "condition": condition, "detail": text, "evidence": [evidence_key(item) for item in rows[:EVIDENCE_MAX]],
            "by": who,
        })
        if starts:
            audit.record(conn, None, actor, "sends_paused", {"condition": condition, "by": who, "paused_at": at})
    return state


def resume(
    conn: sqlite3.Connection, *, reviewer: str, note: str, now: datetime | None = None
) -> dict[str, Any]:
    """Lift the pause after a review. ``reviewer`` and ``note`` are required. Returns the closed record.

    Raises ``PauseError`` when nothing is paused or a field is empty. Never commits. The record goes
    to ``send_pause_history``, its evidence to ``send_pause_reviewed``, and ``sends_resumed`` is audited.
    """
    who, why = _clean(reviewer, NAME_MAX), _clean(note, NOTE_MAX)
    if not who:
        raise PauseError("A resume needs the name of the person who reviewed the stop condition.")
    if not why:
        raise PauseError("A resume needs a note: what was found and what was fixed.")
    at = clock.iso(clock.to_ist(now) if now is not None else None)
    with transaction(conn):
        state = current(conn)
        if state is None:
            raise PauseError("Sending is not paused, so there is nothing to resume.")
        record = {**state, "resumed_at": at, "reviewer": who, "note": why}
        _write(conn, HISTORY_KEY, [*history(conn), record])
        seen = reviewed(conn) | set(evidence_keys(state))
        _write(conn, REVIEWED_KEY, sorted(seen))
        _write(conn, PAUSE_KEY, None)
        audit.record(conn, None, "operator", "sends_resumed", {
            "reviewer": who, "note": why, "paused_at": state.get("paused_at"), "paused_by": state.get("paused_by"),
            "conditions": conditions_of(state), "evidence": evidence_keys(state),
        })
    return record
