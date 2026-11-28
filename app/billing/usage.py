"""Read-only usage counts for one tenant and one month.

A renewed case is a renewal in state ``issued`` whose policy was issued in the month. Closures
without a renewal (not my car, sold, ...) are counted but not billed. Messages are counted
the way the console cost panel (app/metrics.py, RR-100) prices them: every outbound message that did
not fail and was sent in the month, templates by category (utility or marketing) and every other
outbound message as a service message. The free allowance applies to service messages (see invoice.py).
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
    "SELECT category, template_name, COUNT(*) FROM messages WHERE direction = 'out'"
    " AND status != 'failed' AND substr(at, 1, 7) = ? GROUP BY category, template_name"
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


def template_category(name: str | None) -> str:
    """The category of a template, from app.channel.templates (an unknown name is priced as utility, as the console does)."""
    from app.channel import templates

    try:
        return templates.category_for(str(name))
    except KeyError:
        return "utility"


def collect_usage(conn: sqlite3.Connection, tenant: str, month: str, rates: dict[str, Any] | None = None) -> dict[str, Any]:
    """Counts for ``tenant`` in ``month`` ('YYYY-MM'). Read-only."""
    check_month(month)
    check_tenant(tenant)
    rates = rates or load_rates()
    counts = {category: 0 for category in rates["rates_inr"]}
    closed = not_renewed = senders = 0
    if tenant in KNOWN_TENANTS:
        closed = conn.execute(SQL_RENEWED, (month,)).fetchone()[0]
        not_renewed = conn.execute(SQL_NOT_RENEWED, (month,)).fetchone()[0]
        for kind, name, count in conn.execute(SQL_MESSAGES, (month,)).fetchall():
            counts[template_category(name) if kind == "template" else "service"] += count
        senders = 1  # one sender number for the demo tenant
    return {
        "tenant": tenant,
        "month": month,
        "closed_cases": closed,
        "not_renewed_closures": not_renewed,
        "billable_messages": counts,
        "sender_numbers": senders,
    }
