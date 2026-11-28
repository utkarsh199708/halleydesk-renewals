"""Read-only usage counts for one tenant and one month.

A renewed case is a renewal in state ``issued`` whose policy was issued in the month. Closures
without a renewal (not my car, sold, ...) are counted but not billed. A billable message is an
outbound template message that was not marked failed, sent in the month; session replies are free.
Only counts are read: no amount, premium or brokerage column is ever selected.

The tables have no tenant column yet (single tenant 'demo'). ``tenant`` is a real parameter so the
interface will not change: an unknown tenant has no rows and so an empty report.

KNOWN LIMIT: the message category (utility or marketing) is not stored per message, so it is decided
when the report runs, from the template name and RENEWALS_REMINDER_STYLE. Run a month's report with
the same style the month was sent under, or the pass-through is priced wrongly. Follow-up for the
message table's owner: record the Meta category on each outbound template message.
"""
from __future__ import annotations

import re
import sqlite3
from typing import Any

from app.billing.config import load_rates, reminder_style

KNOWN_TENANTS = ("demo",)
_MONTH = re.compile(r"([0-9]{4})-(0[1-9]|1[0-2])")
_TENANT = re.compile(r"[a-z0-9_]+")

SQL_RENEWED = (
    "SELECT COUNT(*) FROM renewals r JOIN policies p ON p.renewal_id = r.id"
    " WHERE r.state = 'issued' AND substr(p.issued_at, 1, 7) = ?"
)
SQL_NOT_RENEWED = (
    "SELECT COUNT(*) FROM audit_log WHERE action = 'closed' AND substr(at, 1, 7) = ?"
)
SQL_MESSAGES = (
    "SELECT template_name FROM messages WHERE direction = 'out' AND category = 'template'"
    " AND status != 'failed' AND substr(at, 1, 7) = ? ORDER BY at, id"
)
SQL_STATEMENTS = (SQL_RENEWED, SQL_NOT_RENEWED, SQL_MESSAGES)


def check_month(month: str) -> str:
    if not isinstance(month, str) or not _MONTH.fullmatch(month):
        raise ValueError(f"month must look like 2026-11, got {month!r}")
    return month


def check_tenant(tenant: str) -> str:
    """Tenant ids are lower-case letters, digits and underscores, so an id maps to one invoice number and one file name."""
    if not isinstance(tenant, str) or not _TENANT.fullmatch(tenant):
        raise ValueError(f"tenant id must be lower-case letters, digits and underscores, got {tenant!r}")
    return tenant


def template_category(name: str | None, rates: dict[str, Any]) -> str:
    if name in rates["marketing_style_templates"] and reminder_style() == "marketing":
        return "marketing"
    return rates["template_categories"].get(name or "", rates["default_template_category"])


def allocate_free(categories_in_order: list[str], allowance: int, rates: dict[str, Any]) -> dict[str, int]:
    """Chronological free tier: the earliest ``allowance`` messages of the month are free."""
    free = {category: 0 for category in rates["rates_inr"]}
    for category in categories_in_order[: max(allowance, 0)]:
        free[category] += 1
    return free


def collect_usage(conn: sqlite3.Connection, tenant: str, month: str, rates: dict[str, Any] | None = None) -> dict[str, Any]:
    """Counts for ``tenant`` in ``month`` ('YYYY-MM'). Read-only."""
    check_month(month)
    check_tenant(tenant)
    rates = rates or load_rates()
    counts = {category: 0 for category in rates["rates_inr"]}
    closed = not_renewed = senders = 0
    sequence: list[str] = []
    if tenant in KNOWN_TENANTS:
        closed = conn.execute(SQL_RENEWED, (month,)).fetchone()[0]
        not_renewed = conn.execute(SQL_NOT_RENEWED, (month,)).fetchone()[0]
        for (name,) in conn.execute(SQL_MESSAGES, (month,)).fetchall():
            category = template_category(name, rates)
            counts[category] += 1
            sequence.append(category)
        senders = 1  # one sender number for the demo tenant
    return {
        "tenant": tenant,
        "month": month,
        "closed_cases": closed,
        "not_renewed_closures": not_renewed,
        "billable_messages": counts,
        "free_messages": allocate_free(sequence, int(rates["free_messages_per_number_per_month"]) * senders, rates),
        "sender_numbers": senders,
    }
