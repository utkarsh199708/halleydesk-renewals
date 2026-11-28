"""Owner self-service after issue (RR-85): a policy copy on request, next year's renewal record, a rating.

* The policy copy reuses the signed link path (``app.api.policy.pdf_link``); there is no other URL.
* Next year's renewal is a data record only: the policy end date plus one year, and the day 30 days
  before it. The base scheduler has no API for a future renewal, so nothing here sends or queues.
* The rating is one tap, 1 to 5, kept once per renewal (a later tap replaces it).
* Both records live in the ``settings`` table under ``self_service.*`` keys (JSON values): the tests
  that pin the table set of the database stay true. ``rating_of`` and ``next_renewal_of`` read them.
* Typed requests for the policy document stay with the assistant (it already answers them from the
  signed link); this file adds the tap ``policy_copy`` and the typed word "rate".
START after an opt-out already exists (RR-23) and is not touched.

The fixed lines are listed in ``cards_self.LINES``.
"""

from __future__ import annotations

import logging
import re
import sqlite3
from datetime import date, timedelta
from typing import Any

from app import audit, clock, db
from app.engine import cards_self, registry
from app.engine import send as outbound
from app.engine.registry import on_tap

log = logging.getLogger("renewals.engine")

REMIND_DAYS_BEFORE = 30
NEXT_PREFIX = "self_service.next_renewal."
RATING_PREFIX = "self_service.rating."


def _key(prefix: str, renewal_id: int) -> str:
    return f"{prefix}{int(renewal_id)}"


def _read(conn: sqlite3.Connection, prefix: str, renewal_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (_key(prefix, renewal_id),)).fetchone()
    return db.from_json(row["value"], None) if row else None


def next_renewal_of(conn: sqlite3.Connection, renewal_id: int) -> dict[str, Any] | None:
    """The recorded next-year renewal ({policy_id, policy_end, next_end, remind_on}), or None."""
    return _read(conn, NEXT_PREFIX, renewal_id)


def rating_of(conn: sqlite3.Connection, renewal_id: int) -> int | None:
    """The stars the owner gave (1 to 5), or None."""
    record = _read(conn, RATING_PREFIX, renewal_id)
    return int(record["stars"]) if record else None

_COPY = re.compile(
    r"\b(?:send|share|resend|give|need|want|get|download|show|forward)\b.*\b(?:policy|policies)\b.*\b(?:copy|document|pdf|again|file)\b"
    r"|\b(?:policy|policies)\b.*\b(?:copy|document|pdf)\b.*\b(?:again|please|pls|send)\b"
    r"|\b(?:policy|insurance) (?:copy|document|pdf)\b"
)
_RATE = re.compile(r"^(?:please |i want to |let me )?(?:rate|rating|feedback|review)(?: us| you| this| the service)?[.!]?$")


def wants_policy_copy(text: str | None) -> bool:
    plain = re.sub(r"[^a-z0-9? ]+", " ", (text or "").lower())
    plain = " ".join(plain.split())
    return bool(plain) and bool(_COPY.search(plain))


def wants_to_rate(text: str | None) -> bool:
    return bool(_RATE.match(" ".join((text or "").lower().split())))


def next_end_date(end: date) -> date:
    try:
        return end.replace(year=end.year + 1)
    except ValueError:  # 29 Feb
        return end.replace(year=end.year + 1, day=28)


def record_next_renewal(conn: sqlite3.Connection, renewal_id: int, policy: dict[str, Any]) -> bool:
    """Record next year's renewal (data only). Never raises; one row per renewal. Returns True when a row was added."""
    try:
        end = date.fromisoformat(str(policy["end_date"])[:10])
        new_end = next_end_date(end)
        remind_on = new_end - timedelta(days=REMIND_DAYS_BEFORE)
        cursor = conn.execute(
            "INSERT OR IGNORE INTO settings (key, value, updated_at) VALUES (?, ?, ?)",
            (_key(NEXT_PREFIX, renewal_id),
             db.to_json({"policy_id": policy["id"], "policy_end": end.isoformat(), "next_end": new_end.isoformat(),
                         "remind_on": remind_on.isoformat()}),
             clock.iso(clock.now())),
        )
        if cursor.rowcount:
            audit.record(conn, renewal_id, "system", "next_renewal_scheduled",
                         {"next_end": new_end.isoformat(), "remind_on": remind_on.isoformat()})
        return bool(cursor.rowcount)
    except Exception:
        log.exception("Next year's renewal could not be recorded for renewal %s.", renewal_id)
        return False


def _issued_policy(conn: sqlite3.Connection, renewal_id: int) -> dict[str, Any] | None:
    from app.policy.issue import get_policy

    row = conn.execute(
        "SELECT p.id FROM policies p JOIN renewals r ON r.id = p.renewal_id WHERE p.renewal_id = ? AND r.state = 'issued'",
        (renewal_id,),
    ).fetchone()
    return get_policy(conn, row["id"]) if row else None


def send_policy_copy(conn: sqlite3.Connection, renewal_id: int) -> None:
    """The policy document again, through the signed link, then the rating card (once, until rated)."""
    from app.channel.templates import render
    from app.engine.conversation import _document_link, _require

    policy = _issued_policy(conn, renewal_id)
    link = _document_link(policy["id"]) if policy else None
    if policy is None or not link:
        outbound.send(conn, renewal_id, cards_self.copy_none())
        return
    renewal = _require(conn, renewal_id)
    message = render(
        "policy_issued", renewal, insurer=policy["insurer_code"], policy_number=policy["policy_number"],
        period_start=policy["start_date"], period_end=policy["end_date"],
        document_url=link, document_name=f"{policy['policy_number']}.pdf",
    )
    # A template message, so it is valid inside or outside the 24-hour window.
    outbound.send(conn, renewal_id, message, detail={"policy_number": policy["policy_number"], "reason": "policy_copy"})
    audit.record(conn, renewal_id, "owner", "policy_copy_sent", {"policy_id": policy["id"]})
    offer_rating(conn, renewal_id)


def offer_rating(conn: sqlite3.Connection, renewal_id: int) -> None:
    if _issued_policy(conn, renewal_id) is None:
        outbound.send(conn, renewal_id, cards_self.rating_not_yet())
        return
    if rating_of(conn, renewal_id) is not None:
        return
    outbound.send(conn, renewal_id, cards_self.rating_card())


def store_rating(conn: sqlite3.Connection, renewal_id: int, stars: int) -> bool:
    policy = _issued_policy(conn, renewal_id)
    if policy is None or not 1 <= stars <= 5:
        return False
    now = clock.iso(clock.now())
    conn.execute(
        "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?)"
        " ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
        (_key(RATING_PREFIX, renewal_id), db.to_json({"policy_id": policy["id"], "stars": stars, "rated_at": now}), now),
    )
    audit.record(conn, renewal_id, "owner", "policy_rated", {"stars": stars})
    return True


@on_tap(cards_self.POLICY_COPY_TAP)
def _copy_tap(conn: sqlite3.Connection, renewal_id: int, tap_id: str) -> None:
    send_policy_copy(conn, renewal_id)


@on_tap(cards_self.RATE_PREFIX)
def _rate_tap(conn: sqlite3.Connection, renewal_id: int, tap_id: str) -> None:
    tail = tap_id[len(cards_self.RATE_PREFIX):]
    stars = int(tail) if tail.isdigit() else 0
    if _issued_policy(conn, renewal_id) is None:
        outbound.send(conn, renewal_id, cards_self.rating_not_yet())
    elif store_rating(conn, renewal_id, stars):
        outbound.send(conn, renewal_id, cards_self.rating_thanks(stars))
    else:
        outbound.send(conn, renewal_id, cards_self.rating_card())


def handle_typed(conn: sqlite3.Connection, renewal_id: int, text: str) -> bool:
    """The typed word "rate": answered here, True. Anything else: False (a typed policy request is the assistant's)."""
    if wants_to_rate(text):
        offer_rating(conn, renewal_id)
        return True
    return False
