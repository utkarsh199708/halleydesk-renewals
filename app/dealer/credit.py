"""Dealer credit and the weekly dealer summary. Read-only: every query here is a SELECT.

Credit goes to the SELLING dealer: the ``dealer_code`` stored on the renewal when it was imported.
Nothing here moves a case to another dealer, whoever handled it.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from app import clock
from app.config import ROOT
from app.dealer.rules import norm_code

DEALERS_PATH: Path = ROOT / "app" / "data" / "dealers.json"
WEEK_COLUMNS = ("due", "reminded", "engaged", "renewed", "lapsed", "renewed_elsewhere")


def known_dealers() -> dict[str, dict[str, Any]]:
    """The synthetic dealers of app/data/dealers.json, by code."""
    data = json.loads(DEALERS_PATH.read_text(encoding="utf-8"))
    return {norm_code(d["dealer_code"]): d for d in data["dealers"]}


def _names(codes: set[str]) -> list[tuple[str, str | None]]:
    known = known_dealers()
    ordered = sorted(set(known) | codes)
    return [(code, known[code]["dealer_name"] if code in known else None) for code in ordered]


class WeekOutOfRange(ValueError):
    """The requested week is outside the dates the dealer view can report."""


def credit_per_dealer(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Per dealer: renewals it sold, renewed (policy issued) and closed. Counts only."""
    counts: dict[str, dict[str, int]] = {}
    for row in conn.execute("SELECT dealer_code, state, COUNT(*) AS n FROM renewals GROUP BY dealer_code, state"):
        bucket = counts.setdefault(norm_code(row["dealer_code"]), {"renewals": 0, "renewed": 0, "closed": 0})
        bucket["renewals"] += row["n"]
        if row["state"] == "issued":
            bucket["renewed"] += row["n"]
        elif row["state"] == "closed":
            bucket["closed"] += row["n"]
    empty = {"renewals": 0, "renewed": 0, "closed": 0}
    return [
        {"dealer_code": code, "dealer_name": name, **counts.get(code, empty)}
        for code, name in _names(set(counts))
    ]


def week_start_of(day: date | datetime | str | None = None) -> date:
    """The Monday of the week that holds ``day`` (the clock's today when None)."""
    if day is None:
        day = clock.today()
    elif isinstance(day, str):
        day = date.fromisoformat(day)
    elif isinstance(day, datetime):
        day = clock.to_ist(day).date()
    try:
        return day - timedelta(days=day.weekday())
    except OverflowError:
        raise WeekOutOfRange("That week is outside the dates the dealer view can report") from None


def _audited(conn: sqlite3.Connection, action: str, start: datetime, end: datetime) -> dict[int, bool]:
    seen: dict[int, bool] = {}
    for row in conn.execute("SELECT renewal_id, at FROM audit_log WHERE action = ? AND renewal_id IS NOT NULL", (action,)):
        moment = clock.parse(row["at"])
        if moment is not None and start <= moment < end:
            seen[row["renewal_id"]] = True
    return seen


def weekly_summary(conn: sqlite3.Connection, week: date | datetime | str | None = None) -> dict[str, Any]:
    """Per dealer, for the Monday-to-Sunday week holding ``week`` (the clock's week when None).

    * due: policies whose expiry date falls in the week.
    * reminded / engaged / renewed: renewals with a ``reminder_sent`` / ``owner_replied`` /
      ``policy_issued`` audit row in the week (each renewal counted once).
    * lapsed: due in the week, expiry already passed by the clock's today, no policy issued, and
      not closed as renewed elsewhere (true lapses only).
    * renewed_elsewhere: due in the week and closed by the owner as ``renewed_elsewhere``.
    """
    try:
        first = week_start_of(week)
        last = first + timedelta(days=6)
        start = datetime.combine(first, datetime.min.time(), tzinfo=clock.IST)
        end = start + timedelta(days=7)
    except OverflowError:
        raise WeekOutOfRange("That week is outside the dates the dealer view can report") from None
    today = clock.today()

    dealer_of = {r["id"]: norm_code(r["dealer_code"]) for r in conn.execute("SELECT id, dealer_code FROM renewals")}
    rows: dict[str, dict[str, int]] = {}

    def bucket(code: str) -> dict[str, int]:
        return rows.setdefault(code, {name: 0 for name in WEEK_COLUMNS})

    for r in conn.execute(
        "SELECT dealer_code, state, closed_reason, expiry_date FROM renewals WHERE expiry_date >= ? AND expiry_date <= ?",
        (first.isoformat(), last.isoformat()),
    ):
        b = bucket(norm_code(r["dealer_code"]))
        b["due"] += 1
        if r["state"] == "closed" and r["closed_reason"] == "renewed_elsewhere":
            b["renewed_elsewhere"] += 1
        elif date.fromisoformat(r["expiry_date"][:10]) < today and r["state"] not in ("paid", "issued"):
            b["lapsed"] += 1
    for action, column in (("reminder_sent", "reminded"), ("owner_replied", "engaged"), ("policy_issued", "renewed")):
        for rid in _audited(conn, action, start, end):
            if rid in dealer_of:
                bucket(dealer_of[rid])[column] += 1

    zero = {name: 0 for name in WEEK_COLUMNS}
    return {
        "week_start": first.isoformat(),
        "week_end": last.isoformat(),
        "dealers": [{"dealer_code": c, "dealer_name": n, **rows.get(c, zero)} for c, n in _names(set(rows))],
    }
