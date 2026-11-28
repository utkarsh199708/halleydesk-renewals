"""Values typed in while the demo runs, kept in the ``settings`` table.

Two keys are in use: ``baseline_tat``, the text of the "Your process today" tile on
the console, and ``scheduler_last_tick``, written by the background scheduler on every
tick (when it ran and how many reminders it sent, queued and dropped, as JSON).
"""

from __future__ import annotations

import sqlite3

from app import clock


def get(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    """The stored value for ``key``, or ``default`` when there is none."""
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    if row is None or row["value"] is None:
        return default
    return row["value"]


def set(conn: sqlite3.Connection, key: str, value: str | None) -> None:  # noqa: A001 - the PRD names this function
    """Store ``value`` under ``key``; None removes the key. Takes ``conn`` and never commits."""
    if value is None:
        conn.execute("DELETE FROM settings WHERE key = ?", (key,))
        return
    conn.execute(
        "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT (key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
        (key, str(value), clock.iso()),
    )
