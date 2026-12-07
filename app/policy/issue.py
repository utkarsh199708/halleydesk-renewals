"""Policy issue: the simulated stand-in for the platform's issuance (PRD 10 R-4, D-23).

``issue_policy`` is a building block: it takes ``conn`` and never commits. A policy
exists only for a payment in status ``paid``, once per renewal (unique keys back this up).
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from typing import Any

from app import audit, clock, db
from app.db import from_json, to_json
from app.payments.service import get_payment, stored_quote
from app.policy.posp import REFUSAL as NO_PERSON, resolve_person

PREMIUM_LINES = ("own_damage", "ncb_discount", "addons", "third_party", "net", "gst", "total")
FIRST_SERIAL = 100


_issued_at: dict[int, str] = {}
"""The ``issued_at`` of policies issued in this process, by id, for a link signed before the commit (RR-101)."""


def policy_stamp(policy_id: int) -> str:
    """The stamp a document link is bound to: the policy's ``issued_at`` (RR-101). A committed row wins."""
    conn = db.connect()
    try:
        row = conn.execute("SELECT issued_at FROM policies WHERE id = ?", (int(policy_id),)).fetchone()
    finally:
        conn.close()
    if row is not None:
        return row["issued_at"] or ""
    return _issued_at.get(int(policy_id), "")


class PolicyRefused(ValueError):
    """The policy cannot be issued (the payment is not paid, its records are missing, or no qualified person is named)."""


def get_policy(conn: sqlite3.Connection, policy_id: int) -> dict[str, Any] | None:
    """A stored policy by its id, in the shape ``issue_policy`` returns, or None."""
    row = conn.execute("SELECT * FROM policies WHERE id = ?", (int(policy_id),)).fetchone()
    return _from_row(row) if row is not None else None


def _from_row(row: sqlite3.Row) -> dict[str, Any]:
    body = from_json(row["policy"], {})
    return {
        **body,
        "id": row["id"],
        "renewal_id": row["renewal_id"],
        "payment_id": row["payment_id"],
        "policy_number": row["policy_number"],
        "issued_at": row["issued_at"],
    }


def _next_number(conn: sqlite3.Connection, insurer_code: str, year: int) -> str:
    """DEMO-<INSURER_CODE>-<YEAR>-<6 digits>, one more than the highest used for this insurer and year."""
    prefix = f"DEMO-{insurer_code}-{year}-"
    # The prefix is built from our own insurer code, so it holds no characters that LIKE treats specially
    # except the underscore, which also matches itself; the exact-prefix check below settles it.
    highest = FIRST_SERIAL
    for row in conn.execute("SELECT policy_number FROM policies WHERE policy_number LIKE ?", (prefix + "%",)):
        number = row["policy_number"]
        if number.startswith(prefix) and number[len(prefix):].isdigit():
            highest = max(highest, int(number[len(prefix):]))
    return f"{prefix}{highest + 1:06d}"


def _period(inputs: dict[str, Any], record: dict[str, Any]) -> tuple[str, str]:
    """Start and end of the new term: from the stored quote set, else the day after the old policy ends, for a year."""
    start, end = inputs.get("period_start"), inputs.get("period_end")
    if start and end:
        return str(start)[:10], str(end)[:10]
    old_end = date.fromisoformat(record["policy"]["expiry_date"])
    first = old_end + timedelta(days=1)
    try:
        last = first.replace(year=first.year + 1) - timedelta(days=1)
    except ValueError:  # 29 February
        last = first.replace(year=first.year + 1, day=28)
    return first.isoformat(), last.isoformat()


def issue_policy(conn: sqlite3.Connection, payment_id: int) -> dict[str, Any]:
    """Issue the policy for a paid payment and return it. Called again, it returns the same policy.

    Raises ``PolicyRefused`` unless the payment exists and is ``paid``, and unless the v2.0 data
    names the renewal's qualified person (POSP or BQP, RR-68): nobody is made up, the engine brings
    in a person instead. The person is copied onto the policy. Writes the audit row
    ``policy_issued``. Does not commit and does not change the renewal's state.
    """
    payment = get_payment(conn, payment_id)
    if payment is None:
        raise PolicyRefused("There is no such payment.")
    if payment["status"] != "paid":
        raise PolicyRefused("A policy is issued only for a payment that is paid.")

    existing = conn.execute("SELECT * FROM policies WHERE renewal_id = ?", (payment["renewal_id"],)).fetchone()
    if existing is not None:
        return _from_row(existing)

    renewal = conn.execute("SELECT * FROM renewals WHERE id = ?", (payment["renewal_id"],)).fetchone()
    quote = stored_quote(conn, payment)
    if renewal is None or quote is None:
        raise PolicyRefused("The renewal or the quote behind this payment is missing.")
    record = from_json(renewal["record"], {})
    person = resolve_person(record)
    if person is None:
        raise PolicyRefused(NO_PERSON)
    quote_set = conn.execute("SELECT inputs FROM quote_sets WHERE id = ?", (payment["quote_set_id"],)).fetchone()
    inputs = from_json(quote_set["inputs"], {}) if quote_set is not None else {}
    start, end = _period(inputs if isinstance(inputs, dict) else {}, record)

    insurer_code = payment["insurer_code"]
    premium = quote.get("premium") or {}
    number = _next_number(conn, insurer_code, clock.now().year)
    vehicle, customer, dealer = record.get("vehicle", {}), record.get("customer", {}), record.get("dealer", {})
    body: dict[str, Any] = {
        "policy_number": number,
        "insurer_code": insurer_code,
        "insurer_name": quote.get("insurer_name", insurer_code),
        "cover_type": quote["cover_type"],
        "start_date": start,
        "end_date": end,
        "idv": quote["idv"],
        "ncb_percent": quote.get("ncb_percent", 0),
        "addons": list(quote.get("addons", [])),
        "premium": {line: int(premium.get(line, 0) or 0) for line in PREMIUM_LINES},
        "previous_policy_number": record.get("policy", {}).get("policy_number", ""),
        "owner": {
            "name": customer.get("full_name", renewal["owner_name"]),
            "mobile": customer.get("mobile_e164", renewal["mobile"]),
            "email": customer.get("email"),
        },
        "vehicle": {key: vehicle.get(key) for key in (
            "registration_number", "make", "model", "variant", "fuel", "manufacture_year")},
        "dealer": {key: dealer.get(key) for key in ("dealer_code", "dealer_name", "city")},
        "qualified_person": person,
    }
    try:
        cursor = conn.execute(
            "INSERT INTO policies (renewal_id, payment_id, policy_number, policy, issued_at) VALUES (?, ?, ?, ?, ?)",
            (payment["renewal_id"], payment["id"], number, to_json(body), clock.iso()),
        )
    except sqlite3.IntegrityError:
        existing = conn.execute("SELECT * FROM policies WHERE renewal_id = ?", (payment["renewal_id"],)).fetchone()
        if existing is None:
            raise
        return _from_row(existing)
    policy_id = int(cursor.lastrowid)
    _issued_at[policy_id] = conn.execute("SELECT issued_at FROM policies WHERE id = ?", (policy_id,)).fetchone()[0]
    audit.record(
        conn, payment["renewal_id"], "system", "policy_issued",
        {"policy_id": policy_id, "policy_number": number, "insurer_code": insurer_code},
    )
    issued = get_policy(conn, policy_id)
    from app import hd_events  # X-10: reported once per renewal; does nothing while HD_EVENTS is off

    hd_events.on_policy_issued(conn, payment["renewal_id"], issued or {})
    return issued  # type: ignore[return-value]
