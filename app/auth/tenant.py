"""Per-tenant settings: display name, default assistant mode and quiet hours (RR-22).

A minimal record that an admin edits on the sign-in page. Until the tenant id of RR-82 lands there
is one tenant, ``default``. A tenant with no saved row reads its values from the running settings
(``RENEWALS_PARTNER_NAME``, ``RENEWALS_LLM``, ``RENEWALS_QUIET_HOURS``).

The record is stored and served here only. The scheduler and the assistant still read their own
settings; making them read this record is a follow-up for the branches that own them.
"""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime
from typing import Any

from app import audit, clock, db
from app.auth import store
from app.config import LLM_CHOICES, get_settings

FIELDS = ("display_name", "assistant_mode_default", "quiet_hours")
DISPLAY_NAME_MAX = 80
_QUIET_HOURS = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)-([01]\d|2[0-3]):([0-5]\d)$")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


class TenantSettingsError(ValueError):
    """A change to the tenant settings is not valid. The message says which field and why."""


def _defaults() -> dict[str, Any]:
    settings = get_settings()
    return {
        "display_name": settings.partner_name[:DISPLAY_NAME_MAX],
        "assistant_mode_default": settings.llm,
        "quiet_hours": settings.quiet_hours,
    }


def read(conn: sqlite3.Connection, tenant_id: str) -> dict[str, Any]:
    """The settings of a tenant, with when and by whom they were last saved (None when never)."""
    store.ensure_schema(conn)
    row = conn.execute("SELECT * FROM tenant_settings WHERE tenant_id = ?", (tenant_id,)).fetchone()
    if row is None:
        return {"tenant_id": tenant_id, **_defaults(), "updated_at": None, "updated_by": None}
    return dict(row)


def choices() -> dict[str, list[str]]:
    """The allowed values of the fields that have a fixed list."""
    return {"assistant_mode_default": list(LLM_CHOICES)}


def _clean(field: str, value: Any) -> str:
    if field == "display_name":
        if not isinstance(value, str) or not value.strip():
            raise TenantSettingsError("The display name cannot be empty.")
        text = value.strip()
        if len(text) > DISPLAY_NAME_MAX or _CONTROL.search(text):
            raise TenantSettingsError(f"The display name is one line of at most {DISPLAY_NAME_MAX} characters.")
        return text
    if field == "assistant_mode_default":
        if value not in LLM_CHOICES:
            raise TenantSettingsError(f"The assistant mode must be one of: {', '.join(LLM_CHOICES)}.")
        return value
    if not isinstance(value, str) or not (value.strip().lower() == "off" or _QUIET_HOURS.match(value.strip())):
        raise TenantSettingsError("Quiet hours must be off or a range such as 21:00-09:00.")
    return value.strip().lower()


def update(
    conn: sqlite3.Connection, tenant_id: str, changes: Any, *, by: str, now: datetime | None = None
) -> dict[str, Any]:
    """Save a change to some of the fields and audit what changed. Raises TenantSettingsError."""
    if not isinstance(changes, dict) or not changes:
        raise TenantSettingsError(f"Send at least one of: {', '.join(FIELDS)}.")
    unknown = sorted(set(changes) - set(FIELDS))
    if unknown:
        raise TenantSettingsError(f"These are not tenant settings: {', '.join(unknown)}.")
    cleaned = {field: _clean(field, value) for field, value in changes.items()}
    with db.transaction(conn):
        current = read(conn, tenant_id)
        diff = {f: {"from": current[f], "to": v} for f, v in cleaned.items() if current[f] != v}
        if diff:
            saved = {f: cleaned.get(f, current[f]) for f in FIELDS}
            stamp = clock.iso(clock.to_ist(now) if now is not None else None)
            conn.execute(
                "INSERT INTO tenant_settings (tenant_id, display_name, assistant_mode_default, quiet_hours,"
                " updated_at, updated_by) VALUES (?, ?, ?, ?, ?, ?)"
                " ON CONFLICT (tenant_id) DO UPDATE SET display_name = excluded.display_name,"
                " assistant_mode_default = excluded.assistant_mode_default, quiet_hours = excluded.quiet_hours,"
                " updated_at = excluded.updated_at, updated_by = excluded.updated_by",
                (tenant_id, saved["display_name"], saved["assistant_mode_default"], saved["quiet_hours"], stamp, by),
            )
            audit.record(
                conn, None, "operator", "tenant_settings_changed",
                {"tenant_id": tenant_id, "by": by, "changes": {f: diff[f] for f in FIELDS if f in diff}},
            )
        return read(conn, tenant_id)
