"""The simulated channel: stores each message in the ``messages`` table and shows it on the phone page.

Nothing leaves the machine. It keeps the rules the real channel will have:
the size limits, and the 24-hour window for ``session`` messages (FR-36, FR-37).
"""

from __future__ import annotations

import sqlite3

from app import clock
from app.channel.limits import validate
from app.db import to_json
from app.interfaces import ChannelRefused
from app.models import OutboundMessage

WINDOW_CLOSED_REASON = "The 24-hour window is closed, so only an approved template can be sent."


class SimulatorChannel:
    """A ``Channel`` that writes to the database and nowhere else."""

    def send(self, conn: sqlite3.Connection, renewal_id: int, message: OutboundMessage) -> int:
        """Check the limits and the window, store the message and return its id. Never commits."""
        validate(message)
        row = conn.execute("SELECT window_expires_at FROM renewals WHERE id = ?", (renewal_id,)).fetchone()
        if row is None:
            raise LookupError(f"There is no renewal {renewal_id}.")
        if message.category == "session" and not _window_open(row["window_expires_at"]):
            raise ChannelRefused(WINDOW_CLOSED_REASON)

        meta = message.meta
        cursor = conn.execute(
            "INSERT INTO messages (renewal_id, direction, kind, category, body, answered_by, template_name,"
            " tool_calls, sources, status, at) VALUES (?, 'out', ?, ?, ?, ?, ?, ?, ?, 'sent', ?)",
            (
                renewal_id,
                message.kind,
                message.category,
                to_json(message.body()),
                meta.answered_by,
                meta.template_name,
                to_json(meta.tool_calls),
                to_json(meta.sources),
                clock.iso(),
            ),
        )
        return int(cursor.lastrowid)


def _window_open(expires_at: str | None) -> bool:
    """True when the 24-hour window is set and has not run out yet."""
    moment = clock.parse(expires_at)
    return moment is not None and moment > clock.now()
