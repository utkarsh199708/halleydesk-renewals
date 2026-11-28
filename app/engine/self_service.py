"""Owner self-service after issue (RR-85): a policy copy on request, the next renewal record, a rating.

* The policy copy reuses the signed link path (``app.api.policy.pdf_link``); there is no other URL.
  Typed words ("policy copy", "policy pdf", "send again") and the ``policy_copy`` tap resend it.
* The next renewal is a data record only: 30 days before the issued policy's own end date (that date
  is already the end of the new term). The base scheduler has no API for it, so nothing is sent.
* The rating is one tap, ``rate:1`` to ``rate:5`` (ASCII only), or typed "rate 5"; one per renewal,
  a later one replaces it. The card is offered once after issue unless RENEWALS_OFFER_RATING is
  0 or off (default on); typing rate, rating, feedback or review always shows it.
* Both records live in the ``settings`` table under ``self_service.*`` keys (JSON values), so the
  tests that pin the table set stay true.
START after an opt-out already exists (RR-23) and is not touched.

The fixed lines are listed in ``cards_self.LINES``.
"""

from __future__ import annotations

import logging
import os
import re
import sqlite3
from datetime import date, timedelta
from typing import Any

from app import audit, clock, db
from app.engine import cards_self
from app.engine import send as outbound
from app.engine.registry import on_tap

log = logging.getLogger("renewals.engine")

REMIND_DAYS_BEFORE = 30
NEXT_PREFIX = "self_service.next_renewal."
RATING_PREFIX = "self_service.rating."
OFFERED_PREFIX = "self_service.rating_offered."

_COPY = re.compile(
    r"\bpolicy (?:copy|document|pdf|file|link)\b|\b(?:copy|document|pdf|link) of (?:my|the|our) policy\b"
    r"|\bsend (?:it |that |the policy |my policy )?again\b|\bresend\b.*\bpolicy\b"
)
_NOT_A_REQUEST = re.compile(r"^(?:what|why|which|does|do|how|is|are|who|when|i don t|i don't|i do not|i dont|no need|dont|don t|don't|not)\b")
_RATE = re.compile(r"(?:please |i want to |let me )?(?:rate|rating|feedback|review)(?: us| you| this| the service)?[.!]?")
_RATE_N = re.compile(
    r"(?:please |i want to |let me )?(?:rate (?:us |you )?(\d+)(?: ?/ ?5| stars?| out of 5)?|(\d+)(?: ?/ ?5| stars?| out of 5))"
)
_RATE_TAP = re.compile(r"rate:([1-5])")


def _key(prefix: str, renewal_id: int) -> str:
    return f"{prefix}{int(renewal_id)}"


def _read(conn: sqlite3.Connection, prefix: str, renewal_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (_key(prefix, renewal_id),)).fetchone()
    return db.from_json(row["value"], None) if row else None


def next_renewal_of(conn: sqlite3.Connection, renewal_id: int) -> dict[str, Any] | None:
    """The recorded next renewal ({policy_id, policy_end, remind_on}), or None."""
    return _read(conn, NEXT_PREFIX, renewal_id)


def rating_of(conn: sqlite3.Connection, renewal_id: int) -> int | None:
    """The stars the owner gave (1 to 5), or None."""
    record = _read(conn, RATING_PREFIX, renewal_id)
    return int(record["stars"]) if record else None


def offer_rating_after_issue_enabled() -> bool:
    """RENEWALS_OFFER_RATING (default on; 0, false, no or off turns it off): offer the rating card right after the policy message."""
    return os.environ.get("RENEWALS_OFFER_RATING", "").strip().lower() not in ("0", "false", "no", "off")


def _plain(text: str | None) -> str:
    return " ".join(re.sub(r"[^a-z0-9?:'/ ]+", " ", (text or "").lower()).split())


def wants_policy_copy(text: str | None) -> bool:
    plain = _plain(text)
    return bool(plain) and not _NOT_A_REQUEST.match(plain) and bool(_COPY.search(plain))


def wants_to_rate(text: str | None) -> bool:
    return bool(_RATE.fullmatch(_plain(text)))


def typed_stars(text: str | None) -> int | None:
    """The number in a typed "rate 5", "5 stars" or "5/5": 1 to 5, or 0 when it is out of range. None when it is no rating."""
    found = _RATE_N.fullmatch(_plain(text))
    if not found:
        return None
    digits = found.group(1) or found.group(2)
    return int(digits) if digits.isascii() and len(digits) == 1 and digits in "12345" else 0


def record_next_renewal(conn: sqlite3.Connection, renewal_id: int, policy: dict[str, Any]) -> bool:
    """Record the next renewal (data only). Never raises; one row per renewal. True when a row was added."""
    try:
        end = date.fromisoformat(str(policy["end_date"])[:10])
        remind_on = end - timedelta(days=REMIND_DAYS_BEFORE)
        cursor = conn.execute(
            "INSERT OR IGNORE INTO settings (key, value, updated_at) VALUES (?, ?, ?)",
            (_key(NEXT_PREFIX, renewal_id),
             db.to_json({"policy_id": policy["id"], "policy_end": end.isoformat(), "remind_on": remind_on.isoformat()}),
             clock.iso(clock.now())),
        )
        if cursor.rowcount:
            audit.record(conn, renewal_id, "system", "next_renewal_scheduled",
                         {"policy_end": end.isoformat(), "remind_on": remind_on.isoformat()})
        return bool(cursor.rowcount)
    except Exception:
        log.exception("The next renewal could not be recorded for renewal %s.", renewal_id)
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
    outbound.send(conn, renewal_id, message, detail={"policy_number": policy["policy_number"], "reason": "policy_copy"})
    audit.record(conn, renewal_id, "owner", "policy_copy_sent", {"policy_id": policy["id"]})
    offer_rating(conn, renewal_id, once=True)


def offer_rating(conn: sqlite3.Connection, renewal_id: int, *, once: bool = False) -> None:
    """The rating card. ``once`` (after the policy message and the policy copy) sends it only the first time."""
    if _issued_policy(conn, renewal_id) is None:
        outbound.send(conn, renewal_id, cards_self.rating_not_yet())
        return
    if once:
        # An automatic offer: silent when already rated or already offered.
        if rating_of(conn, renewal_id) is not None:
            return
        if conn.execute("SELECT 1 FROM settings WHERE key = ?", (_key(OFFERED_PREFIX, renewal_id),)).fetchone():
            return
    # A typed request always gets a reply: the card again, so a rating can be given or changed.
    outcome = outbound.send(conn, renewal_id, cards_self.rating_card())
    if once and outcome.ok:  # a refused send (opted out, window) does not use up the one offer
        conn.execute("INSERT OR IGNORE INTO settings (key, value, updated_at) VALUES (?, ?, ?)",
                     (_key(OFFERED_PREFIX, renewal_id), "1", clock.iso(clock.now())))


def offer_rating_after_issue(conn: sqlite3.Connection, renewal_id: int) -> None:
    """Hook at the end of the issue announcement. Does nothing when RENEWALS_OFFER_RATING is 0 or off."""
    if not offer_rating_after_issue_enabled():
        return
    row = conn.execute("SELECT window_expires_at FROM renewals WHERE id = ?", (renewal_id,)).fetchone()
    opens = clock.parse(row["window_expires_at"]) if row and row["window_expires_at"] else None
    if opens is None or opens <= clock.now():
        return  # a card is a session message: outside the 24-hour window it would only be refused
    offer_rating(conn, renewal_id, once=True)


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
    found = _RATE_TAP.fullmatch(tap_id)  # strict: only rate:1 to rate:5, ASCII
    stars = int(found.group(1)) if found else 0
    if _issued_policy(conn, renewal_id) is None:
        outbound.send(conn, renewal_id, cards_self.rating_not_yet())
    elif stars and store_rating(conn, renewal_id, stars):
        outbound.send(conn, renewal_id, cards_self.rating_thanks(stars))
    else:
        outbound.send(conn, renewal_id, cards_self.rating_card())


def handle_typed(conn: sqlite3.Connection, renewal_id: int, text: str) -> bool:
    """Typed self-service requests, answered by fixed lines: "rate 5", the policy copy, "rate". Else False."""
    stars = typed_stars(text)
    if stars is not None:
        if stars and store_rating(conn, renewal_id, stars):
            outbound.send(conn, renewal_id, cards_self.rating_thanks(stars))
        else:
            offer_rating(conn, renewal_id)  # out of range: the card, never an escalation
        return True
    if wants_policy_copy(text):
        send_policy_copy(conn, renewal_id)
        return True
    if wants_to_rate(text):
        offer_rating(conn, renewal_id)
        return True
    return False
