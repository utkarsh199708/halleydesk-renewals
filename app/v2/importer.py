"""Load the renewals due into the ``renewals`` table (PRD 7, 11.4).

Reads every page of the adapter's feed. Items already present (same platform
reference) are skipped, so a second call changes nothing.
"""

from __future__ import annotations

import sqlite3
from datetime import timedelta

from app import audit, clock, db
from app.v2 import get_adapter

WINDOW_DAYS = 3650  # wide enough to take everything the feed holds


def import_due(conn: sqlite3.Connection) -> int:
    """Add each feed item not yet in the book, in state ``due``. Returns how many were added.

    Never commits: the caller owns the transaction.
    """
    adapter = get_adapter()
    today = clock.today()
    cursor = None
    added = 0
    while True:
        page = adapter.fetch_renewals_due(
            today - timedelta(days=WINDOW_DAYS), today + timedelta(days=WINDOW_DAYS), cursor=cursor
        )
        for item in page["items"]:
            if conn.execute("SELECT 1 FROM renewals WHERE v2_renewal_id = ?", (item.renewal_id,)).fetchone():
                continue
            customer = item.customer
            opted_in = bool(customer.whatsapp_opt_in)
            new_id = conn.execute(
                "INSERT INTO renewals (v2_renewal_id, record, state, expiry_date, owner_name, owner_first_name,"
                " mobile, dealer_code, language, consent_opted_in, consent_at, consent_source, scenario)"
                " VALUES (?, ?, 'due', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    item.renewal_id,
                    db.to_json(item.to_record()),
                    item.policy.expiry_date.isoformat(),
                    customer.full_name,
                    customer.first_name,
                    customer.mobile_e164,
                    item.dealer.dealer_code,
                    "hinglish" if customer.preferred_language == "hi" else "en",
                    int(opted_in),
                    clock.iso(customer.opt_in_at) if opted_in and customer.opt_in_at else None,
                    customer.opt_in_source if opted_in else None,
                    item.demo.scenario if item.demo else None,
                ),
            ).lastrowid
            audit.record(conn, new_id, "v2_adapter", "record_imported", {"v2_renewal_id": item.renewal_id})
            from app.engine import rm_route  # RR-80: a premium owner's manager is notified first

            rm_route.notify_first(conn, new_id)
            added += 1
        cursor = page["next_cursor"]
        if cursor is None:
            return added
