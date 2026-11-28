"""Stored quote sets and the price hold (PRD 4.4, 12; FR-27).

A quote set is priced once and kept for RENEWALS_QUOTE_VALID_HOURS (168 by default). ``hold_ended``
is the one rule for when a hold is over; ``fresh_quote_set`` prices again into a new set once it is
(FR-14). Functions here take ``conn`` and never commit: the caller owns the transaction.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from app import clock, db
from app.config import get_settings
from app.models import Quote, QuoteSet, make_quote_id, parse_quote_id
from app.quotes import pricing
from app.quotes.rules import as_record


def hold_ended(valid_until: datetime | str | None, now: datetime | None = None) -> bool:
    """Has a price hold ended? It ends at ``valid_until`` exactly: from that second the price is no longer held.

    The one rule for every expiry check (the cards, the taps, the payment link and the pay page), so they
    can never disagree about the last second. A missing time is not an ended hold.
    """
    moment = clock.parse(valid_until) if isinstance(valid_until, str) else valid_until
    if moment is None:
        return False
    return clock.to_ist(moment) <= (now if now is not None else clock.now())


def _renewal_record(conn: Any, renewal_id: int) -> Any:
    row = conn.execute("SELECT record FROM renewals WHERE id = ?", (renewal_id,)).fetchone()
    if row is None:
        raise LookupError(f"No renewal with id {renewal_id}")
    return as_record(db.from_json(row["record"]))


def _from_row(row: Any) -> QuoteSet:
    """Rebuild a QuoteSet from a ``quote_sets`` row."""
    inputs = db.from_json(row["inputs"], {})
    return QuoteSet(
        id=row["id"], renewal_id=row["renewal_id"], cover_type=inputs["cover_type"], addons=inputs["addons"],
        idv=inputs["idv"], ncb_percent=inputs["ncb_percent"],
        period_start=date.fromisoformat(inputs["period_start"]), period_end=date.fromisoformat(inputs["period_end"]),
        quotes=[Quote.model_validate(item) for item in db.from_json(row["quotes"], [])],
        unanswered=inputs.get("unanswered", []), valid_until=clock.parse(row["valid_until"]),
        created_at=clock.parse(row["created_at"]),
    )


def get_quote_set(conn: Any, quote_set_id: int) -> QuoteSet | None:
    """A stored quote set by id, or None."""
    row = conn.execute("SELECT * FROM quote_sets WHERE id = ?", (quote_set_id,)).fetchone()
    return _from_row(row) if row else None


def get_quote(conn: Any, quote_id: str) -> Quote | None:
    """One stored quote by its id ``q-<quote_set_id>-<INSURER_CODE>``, or None."""
    parsed = parse_quote_id(quote_id)
    if parsed is None:
        return None
    stored = get_quote_set(conn, parsed[0])
    if stored is None:
        return None
    return next((q for q in stored.quotes if q.quote_id == quote_id), None)


def current_quote_set(
    conn: Any, renewal_id: int, cover_type: str | None = None, addons: list[str] | None = None
) -> QuoteSet:
    """The stored, unexpired quote set for these inputs, or a freshly priced and stored one.

    ``renewal_id`` is the ``renewals.id``. ``cover_type`` and ``addons`` default to the expiring
    policy's. A stored set is reused until its ``valid_until``; after that a new row is written, and
    it records in ``repriced_from`` the latest set of the same inputs whose hold has ended (FR-14), so
    every path that prices again (the assistant's tools, the cards) lands on one linked set.
    Does not commit.
    """
    record = _renewal_record(conn, renewal_id)
    cover = cover_type or record.policy.cover_type
    wanted = pricing.resolve_addons(record, cover, addons)
    now = clock.now()

    held = _held_with_inputs(conn, renewal_id, cover, wanted, now)
    if held is not None:
        return held
    earlier = conn.execute(
        "SELECT id, inputs FROM quote_sets WHERE renewal_id = ? ORDER BY id DESC", (renewal_id,)
    ).fetchall()
    replaced = next((item["id"] for item in earlier if _same_inputs(item, cover, wanted)), None)  # all are expired here
    return _price_and_store(conn, renewal_id, record, cover, wanted, now, replaces=replaced)


def _same_inputs(row: Any, cover: str, wanted: list[str]) -> bool:
    inputs = db.from_json(row["inputs"], {})
    return inputs.get("cover_type") == cover and inputs.get("addons") == wanted


def _held_with_inputs(
    conn: Any, renewal_id: int, cover: str, wanted: list[str], now: datetime, *, after: int = 0
) -> QuoteSet | None:
    """The newest stored set of this renewal with these inputs that is still held (and newer than ``after``)."""
    rows = conn.execute(
        "SELECT * FROM quote_sets WHERE renewal_id = ? AND id > ? ORDER BY id DESC", (renewal_id, after)
    ).fetchall()
    for row in rows:
        if _same_inputs(row, cover, wanted) and not hold_ended(row["valid_until"], now):
            return _from_row(row)
    return None


def fresh_quote_set(conn: Any, renewal_id: int, expired: QuoteSet) -> QuoteSet:
    """Today's prices for the inputs of ``expired``, whose hold has ended: a set other than ``expired``.

    The re-pricing of FR-14, with one rule for every path: when a set with the same inputs was stored
    after ``expired`` and is still held (the assistant's tools may have priced it through
    ``current_quote_set``), that set is used, so the owner's figures and the card's rows come from one
    set. Otherwise the renewal is priced again through the same path, with today's date and a new hold,
    into a new row that records ``repriced_from``. The expired set is never reused and never changed.
    Raises ValueError when ``expired`` is not a stored set of this renewal or its hold has not ended.
    Does not commit.
    """
    if expired.id is None or expired.renewal_id != renewal_id:
        raise ValueError("Only a stored quote set of this renewal can be priced again.")
    if not hold_ended(expired.valid_until):
        raise ValueError("This quote set is still held; it is not priced again.")
    now = clock.now()
    successor = _held_with_inputs(conn, renewal_id, expired.cover_type, list(expired.addons), now, after=expired.id)
    if successor is not None:
        return successor
    record = _renewal_record(conn, renewal_id)
    return _price_and_store(conn, renewal_id, record, expired.cover_type, list(expired.addons), now, replaces=expired.id)


def _price_and_store(
    conn: Any, renewal_id: int, record: Any, cover: str, wanted: list[str], now: datetime, *, replaces: int | None = None
) -> QuoteSet:
    """Price one quote set with the sample rate card and store it with a hold that starts now."""
    priced = pricing.price_renewal(record, cover_type=cover, addons=wanted, today=clock.today())
    valid_until = now + timedelta(hours=get_settings().quote_valid_hours)
    inputs = {
        "cover_type": priced.cover_type, "addons": priced.addons, "idv": priced.idv, "ncb_percent": priced.ncb_percent,
        "period_start": priced.period_start.isoformat(), "period_end": priced.period_end.isoformat(),
        "unanswered": priced.unanswered,
    }
    if replaces is not None:
        inputs["repriced_from"] = replaces
    cursor = conn.execute(
        "INSERT INTO quote_sets (renewal_id, inputs, quotes, valid_until, created_at) VALUES (?, ?, ?, ?, ?)",
        (renewal_id, db.to_json(inputs), "[]", clock.iso(valid_until), clock.iso(now)),
    )
    set_id = cursor.lastrowid
    for quote in priced.quotes:
        quote.quote_id = make_quote_id(set_id, quote.insurer_code)
    conn.execute(
        "UPDATE quote_sets SET quotes = ? WHERE id = ?",
        (db.to_json([q.model_dump(mode="json") for q in priced.quotes]), set_id),
    )
    priced.id, priced.renewal_id = set_id, renewal_id
    priced.valid_until, priced.created_at = valid_until, now
    return priced
