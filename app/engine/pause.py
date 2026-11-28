"""The global send pause (RR-25; PRD 11, pilot stop conditions): on, with who, when and why; off only after a review.

A stop condition (``app.engine.stopguard``) or a reported data incident turns the pause on. While it
is on, the one send path (``app.engine.send``) refuses every message to every owner, with a
``send_refused`` row whose reason names the stop condition, and the scheduler sends nothing. Two
replies are exempt, because PRD 4.8 requires them and both answer a message the owner sent: the one
confirmation of an opt-out and the fixed "messages are stopped" line.

The pause is lifted only by ``resume``, which needs the reviewer's name and a note. Nothing else
lifts it: not a restart, not a later check that finds the tables clean, not time.

Storage is the ``settings`` table, so a restart keeps the pause:

* ``send_pause``: the pause that is on, as JSON. It holds every trigger since the pause began
  (``condition``, ``label``, ``reason``, ``evidence``, ``at``, ``by``). The key is absent when no
  pause is on.
* ``send_pause_reviewed``: what reviews have closed, as JSON: the evidence ids each review looked at
  (so the same rows do not pause sending again once they are reviewed) and one record per review
  (who, when, the note, which conditions, which evidence).

Every function takes ``conn`` and never commits. The audit rows written here are ``sends_paused``
(once for each new trigger) and ``sends_resumed`` (the review).
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from typing import Any, Iterable

from app import audit, clock, runtime

PAUSE_KEY = "send_pause"
REVIEWED_KEY = "send_pause_reviewed"

POLICY_WITHOUT_PAYMENT = "policy_without_payment"
FIGURE_MISMATCH = "figure_mismatch"
OPTED_OUT_MESSAGE = "opted_out_message"
DATA_INCIDENT = "data_incident"

CONDITIONS: dict[str, str] = {
    POLICY_WITHOUT_PAYMENT: "A policy was issued without a confirmed payment",
    FIGURE_MISMATCH: "The assistant stated a figure that differs from the system",
    OPTED_OUT_MESSAGE: "A message was sent to an owner who opted out",
    DATA_INCIDENT: "A data incident was reported",
}
"""The four stop conditions of PRD 11, by code, with the words the console shows."""

ACTION_PAUSED = "sends_paused"
ACTION_RESUMED = "sends_resumed"

MAX_NAME = 80
MAX_NOTE = 1000
MAX_EVIDENCE = 50
"""At most this many evidence ids are kept on one trigger; the count of the rest is kept too."""


class PauseError(ValueError):
    """A resume that cannot be done: no pause is on, or the reviewer or the note is missing."""


def _clean(text: Any, limit: int) -> str:
    return " ".join(str(text or "").split())[:limit]


def _load(conn: sqlite3.Connection, key: str) -> Any:
    raw = runtime.get(conn, key)
    if not raw:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        # A value that cannot be read must never read as "not paused".
        return {"unreadable": True} if key == PAUSE_KEY else None


def current(conn: sqlite3.Connection) -> dict[str, Any] | None:
    """The pause that is on, or None. Fails safe: a stored value that cannot be read is a pause."""
    value = _load(conn, PAUSE_KEY)
    if value is None:
        return None
    if not isinstance(value, dict) or value.get("unreadable") or not value.get("triggers"):
        return {
            "since": None,
            "triggers": [{
                "condition": DATA_INCIDENT, "label": CONDITIONS[DATA_INCIDENT],
                "reason": "The stored send pause could not be read, so sending stays paused until a review.",
                "evidence": [], "at": None, "by": "system",
            }],
        }
    return value


def is_paused(conn: sqlite3.Connection) -> bool:
    """Is sending paused?"""
    return current(conn) is not None


def conditions(pause: dict[str, Any] | None) -> list[str]:
    """The stop conditions of a pause, each once, in the order they came."""
    seen: list[str] = []
    for item in (pause or {}).get("triggers", []):
        if item.get("condition") not in seen:
            seen.append(item.get("condition"))
    return seen


def evidence(pause: dict[str, Any] | None) -> list[str]:
    """Every evidence id of a pause, each once."""
    seen: list[str] = []
    for item in (pause or {}).get("triggers", []):
        for ref in item.get("evidence", []):
            if ref not in seen:
                seen.append(ref)
    return seen


def refusal_reason(pause: dict[str, Any]) -> str:
    """The reason a refused message carries: it names the stop condition (or conditions) by code."""
    codes = conditions(pause)
    labels = "; ".join(f"{CONDITIONS.get(code, code)} (stop condition {code})" for code in codes)
    return f"Sending is paused: {labels}. Nothing is sent until a reviewer has resumed sending."


def reviewed(conn: sqlite3.Connection) -> set[str]:
    """The evidence ids that a review has already closed."""
    value = _load(conn, REVIEWED_KEY)
    if not isinstance(value, dict):
        return set()
    return {str(ref) for ref in value.get("evidence", [])}


def reviews(conn: sqlite3.Connection, limit: int = 5) -> list[dict[str, Any]]:
    """The latest reviews that resumed sending, newest first."""
    value = _load(conn, REVIEWED_KEY)
    if not isinstance(value, dict):
        return []
    return list(reversed(value.get("reviews", [])))[:limit]


def trigger(
    conn: sqlite3.Connection,
    condition: str,
    evidence_ids: Iterable[str],
    reason: str,
    *,
    by: str = "system",
    renewal_id: int | None = None,
    now: datetime | None = None,
) -> bool:
    """Turn the pause on for this stop condition, or add to the pause that is on. Never commits.

    Returns True when this was new (a ``sends_paused`` row was written); False when the pause
    already holds this condition with all of this evidence.
    """
    if condition not in CONDITIONS:
        raise ValueError(f"Unknown stop condition {condition!r}. Use one of: {', '.join(CONDITIONS)}.")
    refs = [str(ref) for ref in evidence_ids]
    pause = current(conn)
    if pause is not None:
        held = set(evidence(pause))
        same = [item for item in pause["triggers"] if item.get("condition") == condition]
        if same and (not refs or set(refs) <= held):
            return False
        refs = [ref for ref in refs if ref not in held]
    moment = clock.iso(now)
    kept = refs[:MAX_EVIDENCE]
    item = {
        "condition": condition, "label": CONDITIONS[condition], "reason": _clean(reason, MAX_NOTE),
        "evidence": kept, "more_evidence": len(refs) - len(kept), "at": moment, "by": by,
    }
    if renewal_id is not None:
        item["renewal_id"] = renewal_id
    fresh = pause is None
    pause = pause if pause is not None else {"since": moment, "triggers": []}
    pause["triggers"].append(item)
    runtime.set(conn, PAUSE_KEY, json.dumps(pause, ensure_ascii=False))
    audit.record(
        conn, renewal_id, by if by in audit.ACTORS else "system", ACTION_PAUSED,
        {"condition": condition, "reason": item["reason"], "evidence": kept, "more_evidence": item["more_evidence"],
         "new_pause": fresh},
    )
    return True


def resume(conn: sqlite3.Connection, reviewer: Any, note: Any, *, now: datetime | None = None) -> dict[str, Any]:
    """Lift the pause after a review. Needs the reviewer's name and a note. Never commits.

    The evidence of the pause is written down as reviewed, so the same rows do not pause sending
    again; anything found later pauses it again. Audited as ``sends_resumed``. Raises ``PauseError``
    when no pause is on or when the name or the note is missing.
    """
    name, words = _clean(reviewer, MAX_NAME), _clean(note, MAX_NOTE)
    if not name:
        raise PauseError("A resume needs the name of the person who reviewed the stop condition.")
    if not words:
        raise PauseError("A resume needs a note: what was found and what was fixed.")
    pause = current(conn)
    if pause is None:
        raise PauseError("Sending is not paused.")
    record = {
        "reviewer": name, "note": words, "at": clock.iso(now), "paused_since": pause.get("since"),
        "conditions": conditions(pause), "evidence": evidence(pause),
    }
    closed = _load(conn, REVIEWED_KEY)
    closed = closed if isinstance(closed, dict) else {}
    known = [str(ref) for ref in closed.get("evidence", [])]
    known.extend(ref for ref in record["evidence"] if ref not in known)
    history = list(closed.get("reviews", [])) + [record]
    runtime.set(conn, REVIEWED_KEY, json.dumps({"evidence": known, "reviews": history}, ensure_ascii=False))
    runtime.set(conn, PAUSE_KEY, None)
    audit.record(conn, None, "operator", ACTION_RESUMED, record)
    return record
