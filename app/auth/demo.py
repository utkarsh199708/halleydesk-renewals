"""Demo users for a walk-through of the roles. Fake by design.

They exist only once ``RENEWALS_AUTH_DEMO_USERS`` is on (they are added at the first sign-in after
that), and they sign in and keep a session only while it stays on. Their passwords are written here
in clear text on purpose: they are not secrets, and they open nothing unless the demo flag is set.
Never switch the demo flag on for a real deployment.
"""

from __future__ import annotations

import sqlite3

DEMO_USERS: tuple[tuple[str, str, str], ...] = (
    ("demo-viewer", "viewer", "demo-fake-password-viewer"),
    ("demo-operator", "operator", "demo-fake-password-operator"),
    ("demo-reviewer", "reviewer", "demo-fake-password-reviewer"),
    ("demo-admin", "admin", "demo-fake-password-admin"),
)
"""(username, role, password) of each demo user."""


def ensure_demo_users(conn: sqlite3.Connection) -> None:
    """Add any demo user that is missing. Leaves an existing user of the same name as it is."""
    from app.auth import service

    for username, role, password in DEMO_USERS:
        if conn.execute("SELECT 1 FROM auth_users WHERE username = ?", (username,)).fetchone() is None:
            try:
                service.create_user(conn, username, password, role, is_demo=True)
            except service.UserError:
                pass  # another request added it first
