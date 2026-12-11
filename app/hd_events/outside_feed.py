"""Renewals made outside Ria: the customer's outcome feed (RR-155, X-10).

The comparison with the hold-out group needs the outcome of every due policy, also those renewed by
the customer's own process (every renewal of the hold-out group, and some of the Ria group). This
product cannot see those renewals; the customer's system can. This module reads a CSV file from that
system and relays each renewal it lists through ``hd_events.record_outside_renewal`` with ``closed_by``
``customer_process``, so the collector receives one ``renewal.completed`` per renewal.

**The columns are provisional.** No customer feed has been seen yet. The names below were chosen here
and are documented in ``docs/outcome-events.md``; when a real feed arrives, ``COLUMN_ALIASES`` is the
one place to map its names.

==========================  ========  =================================================================
column                      needed    meaning
==========================  ========  =================================================================
``policy_number``           one of    The policy number of the policy that was up for renewal (the
``renewal_ref``             the two   platform renewal reference, for example ``V2-RNW-000001``).
``renewed_on``              yes       When the renewal was made: a date (``2026-12-03``, taken as the
                                      end of that day in India time, or now when it is today) or a date
                                      and time (no offset: India time).
``basis``                   no        ``issued`` (the default) or ``paid``.
``payment_confirmed_by``    no        ``gateway``, ``insurer`` or ``staff``.
``person_involved``         no        ``yes`` or ``no`` (also true/false, 1/0). Not given: ``yes``, the
                                      strict reading (a renewal by the customer's process is staff work).
==========================  ========  =================================================================

Rules it keeps:

* **Idempotent.** A renewal already known to be completed (issued or paid here, or relayed by an
  earlier feed) is reported as ``already_completed`` and nothing is stored again. Importing the same
  file twice counts nothing twice. (A Voice close is caught only once something records it here with
  ``record_outside_renewal(closed_by="voice")``; nothing does yet.)
* **A date alone is the end of that day.** The collector credits a policy to its earliest
  ``renewal.completed``. A feed row with only a date must not beat a WhatsApp or Voice close made later
  that same day, so it is taken as 23:59:59 India time (now, when the date is today).
* **A bad row is reported and skipped**; the other rows go on. The report names the line, the column
  and the problem, never the value.
* **Nothing waits for the collector.** A row only writes the outbox, in its own transaction; the
  background sender (``app.hd_events.sender``) sends later. A row that cannot be written is reported
  as ``not_recorded`` and the import goes on.
* **Off means off.** With ``HD_EVENTS`` off the file is still checked and matched to the book (so a
  feed can be tried out), but nothing is written: every good row is ``not_recorded``.
* The hold-out group is not special: a renewal in either group is relayed the same way.
"""

from __future__ import annotations

import csv
import io
import logging
from dataclasses import dataclass, field
from datetime import date, datetime, time
from typing import Any

from app import clock, db
from app.hd_events import contract, outbox, settings

log = logging.getLogger("renewals.hd_events")

MAX_BYTES = 5 * 1024 * 1024
"""The largest feed file taken in one import (about 50,000 rows of the columns above)."""
MAX_ROWS = 50_000
TOO_LARGE = f"The file is larger than {MAX_BYTES // (1024 * 1024)} MB. Split it and import each part."
"""Why a file over ``MAX_BYTES`` is refused (413 on the route, which the app's body cap also answers)."""
SAMPLE_WRITTEN_FOR = date(2026, 11, 25)
"""The day the sample feed's dates were written for. A download moves them by the days since, as the
demo book's end dates move with today."""
MAX_DAYS_FROM_END_DATE = 400
"""A renewal date more than this many days before or after the policy's end date is refused: it is not
this renewal (the contract's own range for ``days_after_end_date``)."""

COLUMNS = ("policy_number", "renewal_ref", "renewed_on", "basis", "payment_confirmed_by", "person_involved")
COLUMN_ALIASES = {
    "policy_no": "policy_number",
    "renewal_id": "renewal_ref",
    "renewal_reference": "renewal_ref",
    "renewed_at": "renewed_on",
}
"""Other names taken for the provisional columns. Map a real feed's names here."""

YES = frozenset({"yes", "y", "true", "1"})
NO = frozenset({"no", "n", "false", "0"})

OUTCOMES = ("recorded", "already_completed", "not_in_book", "invalid", "not_recorded")
"""What can happen to one row, in the order the report counts them."""

EVENTS_OFF = "Outcome events are off (HD_EVENTS), so nothing was recorded."
NO_SECRET = "This tenant sends no outcome events (its hash secret is not set), so nothing was recorded."
NOT_WRITTEN = "The renewal could not be recorded; the log says why. Import the file again later."


class FeedRefused(ValueError):
    """The whole file is refused (too large, not CSV text, missing columns). Nothing was read into the book."""


@dataclass
class Row:
    line: int
    policy_number: str = ""
    renewal_ref: str = ""
    renewed_at: datetime | None = None
    basis: str = "issued"
    payment_confirmed_by: str | None = None
    person_involved: bool = True
    problems: list[str] = field(default_factory=list)


def _header_name(raw: str) -> str:
    name = raw.strip().lower().replace(" ", "_").replace("-", "_")
    return COLUMN_ALIASES.get(name, name)


def _parse_moment(text: str) -> datetime | None:
    """A date or a date and time; no offset means India time.

    A date alone is the end of that day (now, when it is today): the collector credits a policy to its
    earliest ``renewal.completed``, and a Ria channel that closed it the same day must come first.
    """
    try:
        if len(text) == 10:
            day = date.fromisoformat(text)
            end_of_day = datetime.combine(day, time(23, 59, 59), tzinfo=clock.IST)
            return min(end_of_day, clock.now().replace(microsecond=0)) if day <= clock.today() else end_of_day
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return clock.to_ist(moment if moment.tzinfo is not None else moment.replace(tzinfo=clock.IST))


def _read_row(line: int, cells: dict[str, str]) -> Row:
    row = Row(line=line)
    row.policy_number = cells.get("policy_number", "")
    row.renewal_ref = cells.get("renewal_ref", "")
    if not contract.normalise(row.policy_number) and not row.renewal_ref:
        row.problems.append("policy_number or renewal_ref: one of the two is needed")
    renewed = cells.get("renewed_on", "")
    if not renewed:
        row.problems.append("renewed_on: missing")
    else:
        row.renewed_at = _parse_moment(renewed)
        if row.renewed_at is None:
            row.problems.append("renewed_on: not a date like 2026-12-03 or a date and time")
        elif row.renewed_at > clock.now():
            row.problems.append("renewed_on: in the future")
    basis = cells.get("basis", "").lower()
    if basis:
        if basis in contract.BASIS:
            row.basis = basis
        else:
            row.problems.append("basis: must be issued or paid")
    confirmed = cells.get("payment_confirmed_by", "").lower()
    if confirmed:
        if confirmed in contract.PAYMENT_CONFIRMED_BY:
            row.payment_confirmed_by = confirmed
        else:
            row.problems.append("payment_confirmed_by: must be gateway, insurer or staff")
    person = cells.get("person_involved", "").lower()
    if person:
        if person in YES or person in NO:
            row.person_involved = person in YES
        else:
            row.problems.append("person_involved: must be yes or no")
    return row


def parse(raw: bytes | str) -> tuple[list[Row], list[str]]:
    """The rows of a feed file and the names of the columns that were ignored. Raises FeedRefused."""
    if isinstance(raw, bytes):
        if len(raw) > MAX_BYTES:
            raise FeedRefused(TOO_LARGE)
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise FeedRefused("The file is not UTF-8 text. Save it as CSV (UTF-8) and try again.") from None
    else:
        text = raw.lstrip("﻿")
    if "\0" in text:
        raise FeedRefused("The file is not CSV text.")
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    try:
        header = next(reader)
    except StopIteration:
        raise FeedRefused("The file is empty. The first line must name the columns.") from None
    except csv.Error:
        raise FeedRefused("The first line of the file is not CSV.") from None
    names = [_header_name(cell) for cell in header]
    if "renewed_on" not in names or not {"policy_number", "renewal_ref"} & set(names):
        raise FeedRefused("The first line must name the columns: renewed_on, and policy_number or renewal_ref.")
    doubled = sorted({name for name in names if name in COLUMNS and names.count(name) > 1})
    if doubled:
        raise FeedRefused(f"These columns are named twice: {', '.join(doubled)}.")
    ignored = sorted({header[i].strip() for i, name in enumerate(names) if name not in COLUMNS and header[i].strip()})
    rows: list[Row] = []
    try:
        for cells in reader:
            if not any(cell.strip() for cell in cells):
                continue  # a blank line
            if len(rows) >= MAX_ROWS:
                raise FeedRefused(f"The file has more than {MAX_ROWS} rows. Split it and import each part.")
            line = reader.line_num
            if any(cell.strip() for cell in cells[len(names):]):
                rows.append(Row(line=line, problems=["the row has more cells than the first line names"]))
                continue
            values = {name: cells[i].strip() for i, name in enumerate(names) if i < len(cells) and name in COLUMNS}
            rows.append(_read_row(line, values))
    except csv.Error:
        raise FeedRefused(f"Line {reader.line_num} is not CSV (an open quote?). Nothing was imported.") from None
    return rows, ignored


class _Book:
    """The renewals of this database, found by policy number or by reference."""

    def __init__(self, conn: Any) -> None:
        self.by_number: dict[str, list[dict[str, Any]]] = {}
        self.by_ref: dict[str, dict[str, Any]] = {}
        for found in conn.execute("SELECT id, v2_renewal_id, record, expiry_date, state FROM renewals ORDER BY id"):
            renewal = dict(found)
            record = db.from_json(renewal.pop("record"), {}) or {}
            number = (record.get("policy") or {}).get("policy_number")
            renewal["policy_number"] = contract.normalise(number) if isinstance(number, str) else ""
            self.by_ref[str(renewal["v2_renewal_id"]).strip().upper()] = renewal
            if renewal["policy_number"]:
                self.by_number.setdefault(renewal["policy_number"], []).append(renewal)

    def find(self, row: Row) -> tuple[dict[str, Any] | None, str | None]:
        """The renewal a row names, or None with the problem (None again when it is simply not in the book)."""
        number = contract.normalise(row.policy_number)
        if row.renewal_ref:
            renewal = self.by_ref.get(row.renewal_ref.strip().upper())
            if renewal is None:
                return None, None
            if number and renewal["policy_number"] != number:
                return None, "policy_number: not the policy of that renewal_ref"
            return renewal, None
        matches = self.by_number.get(number, [])
        if len(matches) > 1:
            return None, "policy_number: more than one renewal in the book has it; give renewal_ref too"
        return (matches[0], None) if matches else (None, None)


def _completed_by(conn: Any, renewal: dict[str, Any], has_tables: bool) -> str | None:
    """Who completed this renewal, when that is known already; else None.

    Issued here (a stored policy, or the state ``issued``: the demo's sample history has no policy rows)
    is ``whatsapp``. So is a payment confirmed through Ria's gateway with no policy yet (held for a
    person, or not issued yet): the sale is Ria's, and ``on_policy_issued`` reports it when the policy
    is issued here. Otherwise the stored fact, if any.
    """
    renewal_id = int(renewal["id"])
    if renewal["state"] == "issued" or conn.execute(
            "SELECT 1 FROM policies WHERE renewal_id = ?", (renewal_id,)).fetchone() or conn.execute(
            "SELECT 1 FROM payments WHERE renewal_id = ? AND status = 'paid'", (renewal_id,)).fetchone():
        return "whatsapp"
    facts = outbox.facts_of(conn, str(renewal["v2_renewal_id"])) if has_tables else None
    return str(facts["completed_by"]) if facts and facts["completed_by"] else None


def _group(conn: Any, renewal: dict[str, Any], has_tables: bool) -> str | None:
    facts = outbox.facts_of(conn, str(renewal["v2_renewal_id"])) if has_tables else None
    return str(facts["assigned_group"]) if facts and facts["assigned_group"] else None


def import_feed(conn: Any, raw: bytes | str) -> dict[str, Any]:
    """Read a feed file and relay each renewal it lists. Raises FeedRefused for a file it cannot read.

    ``conn`` must not be inside a transaction: each row is written in its own one, so a row that fails
    never takes the others with it. Returns the report: the counts by outcome, the counts recorded by
    group, the ignored columns and one result per row (line, outcome, and the reference, group and
    problems where there are some). No policy number is ever in the report.
    """
    from app import hd_events

    rows, ignored = parse(raw)
    events_on = settings.enabled()
    scope = hd_events._scope(conn) if events_on else None
    blocked = EVENTS_OFF if not events_on else (NO_SECRET if scope is None else None)
    book = _Book(conn)
    counts = {outcome: 0 for outcome in OUTCOMES}
    by_group = {"ria": 0, "holdout": 0, "none": 0}
    results: list[dict[str, Any]] = []

    for row in rows:
        result: dict[str, Any] = {"line": row.line}
        renewal, problem = (None, None) if row.problems else book.find(row)
        if problem:
            row.problems.append(problem)
        if row.problems:
            result.update(outcome="invalid", problems=row.problems)
        elif renewal is None:
            result.update(outcome="not_in_book")
        else:
            result["renewal_ref"] = renewal["v2_renewal_id"]
            end = date.fromisoformat(str(renewal["expiry_date"])[:10])
            if row.renewed_at is None or abs((row.renewed_at.date() - end).days) > MAX_DAYS_FROM_END_DATE:
                result.update(outcome="invalid", problems=[
                    f"renewed_on: more than {MAX_DAYS_FROM_END_DATE} days from this policy's end date"])
            else:
                result.update(_relay(conn, renewal, row, blocked, by_group))
        counts[result["outcome"]] += 1
        results.append(result)

    log.info("Outcome feed imported: %s.", ", ".join(f"{name} {counts[name]}" for name in OUTCOMES))
    return {
        "events": "on" if events_on else "off",
        "rows": len(rows),
        **counts,
        "recorded_by_group": by_group,
        "ignored_columns": ignored,
        "note": blocked,
        "results": results,
    }


def _relay(conn: Any, renewal: dict[str, Any], row: Row, blocked: str | None, by_group: dict[str, int]) -> dict[str, Any]:
    """One matched, valid row: relay it unless it is known to be completed. Never raises."""
    from app import hd_events

    try:
        has_tables = outbox.has_tables(conn)
        done_by = _completed_by(conn, renewal, has_tables)
        group = _group(conn, renewal, has_tables)
    except Exception as error:  # noqa: BLE001 - one row must never stop the import
        log.error("Outcome feed: a row could not be checked (%s).", type(error).__name__)
        return {"outcome": "not_recorded", "problems": [NOT_WRITTEN]}
    found: dict[str, Any] = {"group": group}
    if done_by is not None:
        return {**found, "outcome": "already_completed", "completed_by": done_by}
    if blocked is not None:
        return {**found, "outcome": "not_recorded", "problems": [blocked]}
    try:
        with db.transaction(conn):
            recorded = hd_events.record_outside_renewal(
                conn, int(renewal["id"]), closed_by="customer_process", completed_at=row.renewed_at,
                person_involved=row.person_involved, basis=row.basis, payment_confirmed_by=row.payment_confirmed_by,
            )
    except Exception as error:  # noqa: BLE001 - e.g. the database is locked; the row is reported, the import goes on
        log.error("Outcome feed: a row could not be recorded (%s).", type(error).__name__)
        recorded = False
    if not recorded:
        # Another import may have recorded it after the check above (first one wins): not a failure.
        try:
            done_by = _completed_by(conn, renewal, outbox.has_tables(conn))
        except Exception:  # noqa: BLE001 - the row is reported either way
            done_by = None
        if done_by is not None:
            return {**found, "outcome": "already_completed", "completed_by": done_by}
        return {**found, "outcome": "not_recorded", "problems": [NOT_WRITTEN]}
    by_group[group or "none"] += 1
    return {**found, "outcome": "recorded"}


def sample_for_today(text: str) -> str:
    """The sample feed with its dates moved by the days since ``SAMPLE_WRITTEN_FOR``, so the rows stay
    near the demo book's end dates (which move with today). Values that are not dates stay as they are."""
    shift = clock.today() - SAMPLE_WRITTEN_FOR
    if not shift:
        return text
    rows = list(csv.reader(io.StringIO(text, newline="")))
    names = [_header_name(cell) for cell in rows[0]] if rows else []
    column = names.index("renewed_on") if "renewed_on" in names else None
    for cells in rows[1:]:
        if column is None or column >= len(cells):
            continue
        value = cells[column]
        try:
            moved = date.fromisoformat(value[:10]) + shift
        except ValueError:
            continue
        cells[column] = moved.isoformat() + value[10:]
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows(rows)
    return out.getvalue()
