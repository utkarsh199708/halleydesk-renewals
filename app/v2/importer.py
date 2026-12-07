"""Load the renewals due into the ``renewals`` table (PRD 7, 11.4).

Reads every page of the adapter's feed. Items already present (same platform
reference) are skipped, so a second call changes nothing.
"""

from __future__ import annotations

import logging
import sqlite3
from datetime import timedelta
from typing import Any

from app import audit, clock, db
from app.interfaces import PlatformAdapter
from app.v2 import get_adapter

WINDOW_DAYS = 3650  # wide enough to take everything the feed holds
MAX_PAGES = 10_000  # a feed longer than this is taken to be broken, not read for ever
log = logging.getLogger(__name__)


class CursorLoopError(RuntimeError):
    """The feed gave back a cursor it had already given, or never ended. Nothing more is read."""


def import_due(conn: sqlite3.Connection, adapter: PlatformAdapter | None = None) -> int:
    """Add each feed item not yet in the book, in state ``due``. Returns how many were added.

    ``adapter`` defaults to ``get_adapter()`` (the demo's mock). Never commits: the caller owns the transaction.
    """
    return import_due_report(conn, adapter=adapter)["added"]


def import_due_report(conn: sqlite3.Connection, adapter: PlatformAdapter | None = None) -> dict[str, Any]:
    """``import_due`` with what the strict check found (RR-19): ``{added, rejected, extra_fields}``.

    ``rejected`` lists the records the adapter set aside (renewal id, field paths and problem codes, never
    values); they are not imported. ``extra_fields`` lists fields the contract does not name; they are kept
    in the stored record and named in the item's ``record_imported`` audit row. The mock reports neither.
    """
    adapter = adapter or get_adapter()
    today = clock.today()
    cursor = None
    added = 0
    rejected: list[dict[str, Any]] = []
    extra_fields: set[str] = set()
    seen_cursors: set[str] = set()
    pages = 0
    while True:
        page = adapter.fetch_renewals_due(
            today - timedelta(days=WINDOW_DAYS), today + timedelta(days=WINDOW_DAYS), cursor=cursor
        )
        pages += 1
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
            detail: dict[str, Any] = {"v2_renewal_id": item.renewal_id}
            extras = (page.get("extra_fields_by_renewal") or {}).get(item.renewal_id)
            if extras:
                detail["extra_fields"] = list(extras)
            audit.record(conn, new_id, "v2_adapter", "record_imported", detail)
            from app.engine import rm_route  # RR-80: a premium owner's manager is notified first

            rm_route.notify_first(conn, new_id)
            from app import hd_events  # X-10: placed in a group and reported; does nothing while HD_EVENTS is off

            hd_events.on_renewal_imported(conn, new_id)
            added += 1
        rejected += page.get("rejected") or []
        extra_fields.update(page.get("extra_fields") or [])
        cursor = page["next_cursor"]
        if cursor is not None:
            # A platform that repeats a cursor, or never ends, would keep this loop (and its transaction) going.
            if cursor in seen_cursors:
                raise CursorLoopError(
                    f"The feed sent back a cursor it had already given (page {pages}). The import stopped; "
                    "nothing from it is kept unless the caller commits.")
            if pages >= MAX_PAGES:
                raise CursorLoopError(f"The feed did not end after {pages} pages. The import stopped.")
            seen_cursors.add(cursor)
        if cursor is None:
            if rejected:
                log.warning("%s record(s) from v2.0 were not imported because they break the contract: %s",
                            len(rejected), [entry.get("renewal_id") for entry in rejected])
            return {"added": added, "rejected": rejected, "extra_fields": sorted(extra_fields)}
