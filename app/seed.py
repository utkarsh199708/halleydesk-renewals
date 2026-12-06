"""The demo's starting state: sixty renewals, twelve of them with real chats (PRD 13, D-26).

Two entry points, each opening its own connection:

* ``reset()``          empty every table and build the demo again. The only thing it keeps is
                       ``var/secret``, so links made before a reset still verify.
* ``seed_if_empty()``  do the same, but only when the book has no renewals yet.

How the data is made:

1. The platform feed is loaded with ``app.v2.importer.import_due`` (all sixty renewals, state ``due``).
2. The 48 background rows get their state, reminder count and window from the feed's ``_demo`` block,
   and audit rows at past times with the engine's action names. They have no messages, payments or
   policies. Their quote and policy ids are samples that point at no stored row.
3. The 12 cast members are created by driving the real engine under a fixed clock set to the
   past: reminders, taps, typed text (answered by the rule-based assistant, never Claude) and signed
   payment events. Nothing about their chats is written by hand.
4. Each cast member's 24-hour window is then set explicitly, the clock is put back, and the last
   thing written is the ``demo_reset`` audit row.

While a reset runs the process clock is held in the past, so other requests should wait for it
(it takes a few seconds). Dates are relative to the day of the reset; everything else is the same
on every run.
"""

from __future__ import annotations

import asyncio
import contextvars
import json
import logging
import threading
from datetime import date, datetime, time, timedelta
from typing import Any, Awaitable

from app import audit, clock, db
from app.channel import simulator_only  # RR-18: seeding never reaches a real channel
from app.config import get_settings
from app.models import InboundMessage

log = logging.getLogger("renewals.seed")

_lock = threading.Lock()
_builds = 0  # demo builds in this process; part of the phone's reset mark (two resets can share a second)

DEFAULT_FIRST_REMINDER = "10:30"
OPEN_WINDOW_HOURS = 21
CLOSED_WINDOW_HOURS = 2
SAMPLE_QUOTE_SET_ID = 0
"""Background rows have no stored quote set. Their quote ids read ``q-0-<INSURER_CODE>``."""
SAMPLE_PAY_BASE = 0xB00000
CAST_PAY_BASE = 0xC00000  # the seeded receipts of the cast: fixed, so every reset reads the same
SAMPLE_SERIAL_BASE = 900000  # real policies count up from 101, so these never meet them

HANDOFF_TEXT = "I want a higher insured value"
STOP_TEXT = "STOP"


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------


def _run(coro: Awaitable[Any]) -> Any:
    """Run a coroutine to the end, also when called from code that already has an event loop."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)  # type: ignore[arg-type]
    box: dict[str, Any] = {}

    def work() -> None:
        try:
            box["value"] = asyncio.run(coro)  # type: ignore[arg-type]
        except BaseException as error:  # handed back to the caller below
            box["error"] = error

    # A new thread starts with an empty context: run it under the caller's, so the premium-hold switch (RR-80)
    # and the tenant scope (RR-82) follow.
    context = contextvars.copy_context()
    thread = threading.Thread(target=context.run, args=(work,), name="seed-cast")
    thread.start()
    thread.join()
    if "error" in box:
        raise box["error"]
    return box["value"]


def _first_reminder_time() -> time:
    """The clock time of every first reminder, from this tenant's feed file."""
    try:
        text = json.loads(get_settings().renewals_feed_path.read_text(encoding="utf-8")).get("first_reminder_time")
    except (OSError, ValueError):
        text = None
    hour, minute = (text or DEFAULT_FIRST_REMINDER).split(":")
    return time(int(hour), int(minute))


def _at(day: date, clock_time: time) -> datetime:
    return datetime.combine(day, clock_time, tzinfo=clock.IST)


def _window_expires(kind: str | None, reset_at: datetime) -> str | None:
    """The 24-hour window at the moment of the reset: ``never`` -> none, ``open`` -> 21 more hours, ``closed`` -> ended 2 hours ago."""
    if kind == "open":
        return clock.iso(reset_at + timedelta(hours=OPEN_WINDOW_HOURS))
    if kind == "closed":
        return clock.iso(reset_at - timedelta(hours=CLOSED_WINDOW_HOURS))
    return None


def _empty(conn: Any) -> None:
    """Delete every row of every table (children first). ``var/secret`` is a file and is not touched."""
    for table in reversed(db.TABLES):
        conn.execute(f"DELETE FROM {table}")


# --------------------------------------------------------------------------
# The 48 background rows: events only
# --------------------------------------------------------------------------


def _template_for_step(step: int, schedule: list[dict[str, Any]], sent_on: date, expiry: date) -> str:
    """The template of a reminder step, as the engine would choose it for that date."""
    from app.engine import reminders

    name = str(schedule[min(step, len(schedule)) - 1]["template"])
    if name == reminders.LAPSED_TEMPLATE and sent_on <= expiry:
        return reminders.NOT_LAPSED_FALLBACK
    return name


def _chosen_quote(record: dict[str, Any], insurer_code: str, when: datetime) -> tuple[str, int]:
    """The insurer and premium of a sample choice, priced by the rate card on the day of the choice."""
    from app.quotes import pricing

    quote_set = pricing.price_renewal(record, today=when.date())
    by_code = {quote.insurer_code: quote for quote in quote_set.quotes}
    quote = by_code.get(insurer_code) or min(quote_set.quotes, key=lambda item: item.premium.total or 0)
    return quote.insurer_code, int(quote.premium.total or 0)


def _write_background(conn: Any, row: dict[str, Any], reset_at: datetime, first_time: time, schedule: list[dict[str, Any]]) -> None:
    """Set one background renewal's state and write its history as audit rows at the computed past times."""
    record = db.from_json(row["record"], {})
    demo = record.get("_demo") or {}
    history = demo.get("history") or {}
    renewal_id = int(row["id"])
    expiry = date.fromisoformat(row["expiry_date"])
    current_code = record["policy"]["insurer_code"]
    first = _at(expiry - timedelta(days=30), first_time)

    def when(minutes: int) -> datetime:
        return first + timedelta(minutes=int(minutes))

    reminder_minutes = list(history.get("reminders_min") or [])
    last_reminder = None
    for number, minutes in enumerate(reminder_minutes, start=1):
        sent_at = when(minutes)
        template = _template_for_step(number, schedule, sent_at.date(), expiry)
        audit.record(conn, renewal_id, "system", "reminder_sent", {"step": number, "template": template}, at=sent_at)
        last_reminder = sent_at

    if history.get("replied_min") is not None:
        audit.record(conn, renewal_id, "owner", "owner_replied", {"kind": "text"}, at=when(history["replied_min"]))
    if history.get("quotes_min") is not None:
        audit.record(
            conn, renewal_id, "owner", "quotes_shown",
            {"quote_set_id": SAMPLE_QUOTE_SET_ID, "via": "tap"}, at=when(history["quotes_min"]),
        )
    insurer_code, premium = current_code, 0
    if history.get("chosen_min") is not None:
        chosen_at = when(history["chosen_min"])
        insurer_code, premium = _chosen_quote(record, history.get("chosen_insurer_code") or current_code, chosen_at)
        audit.record(
            conn, renewal_id, "owner", "insurer_chosen",
            {
                "quote_id": f"q-{SAMPLE_QUOTE_SET_ID}-{insurer_code}",
                "insurer_code": insurer_code,
                "current_insurer_code": current_code,
                "premium": premium,
            },
            at=chosen_at,
        )
    if history.get("paid_min") is not None:
        audit.record(
            conn, renewal_id, "payment_provider", "payment_confirmed",
            {
                "payment_id": None,
                "provider_ref": f"DEMO-PAY-{SAMPLE_PAY_BASE + renewal_id * 257:06X}",
                "amount": premium,
            },
            at=when(history["paid_min"]),
        )
    if history.get("issued_min") is not None:
        issued_at = when(history["issued_min"])
        audit.record(
            conn, renewal_id, "system", "policy_issued",
            {
                "policy_id": None,
                "policy_number": f"DEMO-{insurer_code}-{issued_at.year}-{SAMPLE_SERIAL_BASE + renewal_id:06d}",
                "insurer_code": insurer_code,
            },
            at=issued_at,
        )

    conn.execute(
        "UPDATE renewals SET state = ?, reminders_sent = ?, last_reminder_at = ?, window_expires_at = ?,"
        " is_sample_history = 1 WHERE id = ?",
        (
            demo.get("state_at_reset") or "reminded",
            len(reminder_minutes),
            clock.iso(last_reminder) if last_reminder else None,
            _window_expires(demo.get("window_at_reset"), reset_at),
            renewal_id,
        ),
    )


def _build_background(conn: Any, reset_at: datetime) -> int:
    """All rows whose feed scenario is ``background``. Returns how many were written."""
    from app.engine import reminders

    schedule = reminders.load_schedule()
    first_time = _first_reminder_time()
    rows = conn.execute("SELECT * FROM renewals WHERE scenario = 'background' ORDER BY id").fetchall()
    with db.transaction(conn):
        for row in rows:
            _write_background(conn, dict(row), reset_at, first_time, schedule)
    return len(rows)


# --------------------------------------------------------------------------
# The cast: the real engine under a fixed clock
# --------------------------------------------------------------------------


class _Cast:
    """Drives one cast member's journey through the engine at chosen past moments."""

    def __init__(self, reset_at: datetime, first_time: time) -> None:
        from app.ai.simulated import SimulatedAssistant  # never get_assistant(): seeding must not reach Claude

        self.reset_at = reset_at
        self.first_time = first_time
        self.assistant = SimulatedAssistant()

    def ago(self, **delta: float) -> datetime:
        return self.reset_at - timedelta(**delta)

    def row(self, renewal_id: int) -> dict[str, Any]:
        conn = db.connect()
        try:
            return dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone())
        finally:
            conn.close()

    def reminders(self, renewal_id: int, count: int) -> None:
        """Send the first ``count`` steps of the schedule, each at its own day (10:30 India time)."""
        from app.engine import reminders as gate

        renewal = self.row(renewal_id)
        expiry = date.fromisoformat(renewal["expiry_date"])
        steps = gate.load_schedule()
        latest = self.ago(hours=6)
        previous: datetime | None = None
        for step in steps[:count]:
            moment = min(_at(expiry + timedelta(days=int(step["days_from_expiry"])), self.first_time), latest)
            if previous is not None and moment <= previous:
                moment = previous + timedelta(minutes=1)
            clock.set_fixed(moment)
            result = gate.send_reminder(renewal_id, "system")
            if not result.sent:
                raise RuntimeError(f"Seeding: reminder {step['step']} for renewal {renewal_id} was refused: {result.reason}")
            previous = moment

    async def tap(self, renewal_id: int, when: datetime, tap_id: str, title: str = "") -> list[dict[str, Any]]:
        from app.engine.conversation import handle_inbound

        clock.set_fixed(when)
        kind = "list" if tap_id.startswith("choose:") else "button"
        message = InboundMessage(kind=kind, id=tap_id, text=title)
        return await handle_inbound(renewal_id, message, assistant=self.assistant)

    async def say(self, renewal_id: int, when: datetime, text: str) -> list[dict[str, Any]]:
        from app.engine.conversation import handle_inbound

        clock.set_fixed(when)
        return await handle_inbound(renewal_id, InboundMessage(kind="text", text=text), assistant=self.assistant)

    async def pay(self, renewal_id: int, when: datetime) -> None:
        """A signed 'paid' event from the simulated provider, checked and applied as the callback route does."""
        from app.engine.conversation import handle_payment_event
        from app.payments import get_provider
        from app.payments.service import apply_event

        clock.set_fixed(when)
        provider = get_provider()
        conn = db.connect()
        try:
            payment = dict(
                conn.execute("SELECT * FROM payments WHERE renewal_id = ? ORDER BY id DESC LIMIT 1", (renewal_id,)).fetchone()
            )
            # A fixed reference, so the seeded receipts read the same after every reset (FR-47).
            reference = f"DEMO-PAY-{CAST_PAY_BASE + renewal_id * 257:06X}"
            headers, raw_body = provider.build_event(payment, "paid", provider_ref=reference)
            event = provider.verify_callback(headers, raw_body)
            with db.transaction(conn):
                apply_event(conn, event)
        finally:
            conn.close()
        await handle_payment_event(event)

    async def full_journey(self, renewal_id: int, issued_ago: timedelta) -> None:
        """Reminder, see options, choose the current insurer, confirm and pay: a policy issued ``issued_ago`` before the reset."""
        paid_at = self.reset_at - issued_ago
        current = db.from_json(self.row(renewal_id)["record"], {})["policy"]["insurer_code"]
        prices = await self.tap(renewal_id, paid_at - timedelta(minutes=12), "see_options", "View policy details")
        picked = await self.tap(renewal_id, paid_at - timedelta(minutes=9), _choose_id(prices, current), "Choose")
        if not picked:
            raise RuntimeError(f"Seeding: no summary came back for renewal {renewal_id}.")
        await self.tap(renewal_id, paid_at - timedelta(minutes=6), "confirm_pay", "Confirm and pay")
        await self.pay(renewal_id, paid_at)


def _choose_id(messages: list[dict[str, Any]], insurer_code: str) -> str:
    """The Choose row for this insurer on the prices card just sent; the first Choose row when it is not listed."""
    ids = [
        str(item["id"])
        for message in messages
        for item in (message.get("body") or {}).get("rows", [])
        if str(item.get("id", "")).startswith("choose:")
    ]
    if not ids:
        raise RuntimeError("Seeding: the prices card has no Choose row.")
    return next((item for item in ids if item.endswith(f"-{insurer_code}")), ids[0])


async def _drive(cast: _Cast, scenario: str, renewal_id: int) -> None:
    """The scripted journey of one scenario of PRD section 13."""
    if scenario in ("hero_english", "no_consent"):
        return  # Rohan and Leela: nothing is sent
    # RR-168: Section II campaign targets stay at due with no scripted conversation.
    if scenario.startswith("section_ii_"):
        return
    if scenario == "hero_hinglish":
        cast.reminders(renewal_id, 3)
    elif scenario == "lapsed":
        cast.reminders(renewal_id, 5)
    elif scenario == "luxury_handoff":
        cast.reminders(renewal_id, 1)
        await cast.tap(renewal_id, cast.ago(hours=3, minutes=4), "see_options", "View policy details")
        await cast.say(renewal_id, cast.ago(hours=3), HANDOFF_TEXT)
    elif scenario == "luxury_issued":
        cast.reminders(renewal_id, 1)
        await cast.full_journey(renewal_id, timedelta(days=4))
    elif scenario == "own_damage_issued":
        cast.reminders(renewal_id, 1)
        await cast.full_journey(renewal_id, timedelta(days=3))
    elif scenario == "fail_first_payment":
        cast.reminders(renewal_id, 1)
        prices = await cast.tap(renewal_id, cast.ago(days=1, minutes=6), "see_options", "View policy details")
        current = db.from_json(cast.row(renewal_id)["record"], {})["policy"]["insurer_code"]
        await cast.tap(renewal_id, cast.ago(days=1, minutes=3), _choose_id(prices, current), "Choose")
        await cast.tap(renewal_id, cast.ago(days=1), "confirm_pay", "Confirm and pay")
    elif scenario == "opted_out":
        cast.reminders(renewal_id, 1)
        await cast.say(renewal_id, cast.ago(days=5), STOP_TEXT)
    elif scenario == "top_of_funnel":
        cast.reminders(renewal_id, 1)
    elif scenario == "mid_funnel":
        cast.reminders(renewal_id, 1)
        await cast.tap(renewal_id, cast.ago(days=2), "see_options", "View policy details")
    elif scenario == "closed_sold":
        cast.reminders(renewal_id, 1)
        await cast.tap(renewal_id, cast.ago(days=1, minutes=1), "remind_later", "Remind me later")  # sold is on that list (RR-102)
        await cast.tap(renewal_id, cast.ago(days=1), "sold", "I sold the car")
    else:
        raise RuntimeError(f"Seeding: no journey is written for the scenario {scenario!r}.")


async def _drive_cast(reset_at: datetime, first_time: time, members: list[tuple[int, str, str | None]]) -> None:
    """All cast journeys on one event loop; each ends with its window set explicitly."""
    cast = _Cast(reset_at, first_time)
    for renewal_id, scenario, window in members:
        await _drive(cast, scenario, renewal_id)
        conn = db.connect()
        try:
            conn.execute(
                "UPDATE renewals SET window_expires_at = ? WHERE id = ?", (_window_expires(window, reset_at), renewal_id)
            )
        finally:
            conn.close()


def _build_cast(conn: Any, reset_at: datetime) -> int:
    """Create the cast through the engine. Returns how many members there are."""
    members: list[tuple[int, str, str | None]] = []
    for row in conn.execute("SELECT id, scenario, record FROM renewals WHERE scenario != 'background' ORDER BY id"):
        demo = db.from_json(row["record"], {}).get("_demo") or {}
        members.append((int(row["id"]), str(row["scenario"]), demo.get("window_at_reset")))
    _run(_drive_cast(reset_at, _first_reminder_time(), members))
    return len(members)


def _check_states(conn: Any) -> None:
    """Warn when a renewal did not end up in the state its feed block promises."""
    for row in conn.execute("SELECT id, state, owner_name, record FROM renewals"):
        wanted = (db.from_json(row["record"], {}).get("_demo") or {}).get("state_at_reset")
        if wanted and wanted != row["state"]:
            log.warning("Seeding: %s is in state %s, the feed says %s.", row["owner_name"], row["state"], wanted)


def _refresh_ncb_rescue_messages(conn: Any) -> None:
    """RR-169: rewrite the last lapsed reminder for ncb_rescue cast members with today's countdown.

    Historical reminders were sent on the schedule day (a few days after expiry). The demo moment
    is "open this customer today: N days left and the rupee stake", so the chat the founder opens
    must show today's numbers, not the day-of-send ones.
    """
    from app.channel import templates
    from app.quotes import ncb_rescue

    for row in conn.execute("SELECT * FROM renewals WHERE is_sample_history = 0"):
        record = db.from_json(row["record"], {})
        flags = (record.get("_demo") or {}).get("flags") or []
        if "ncb_rescue" not in flags:
            continue
        last = conn.execute(
            "SELECT id FROM messages WHERE renewal_id = ? AND direction = 'out' AND template_name = 'renewal_lapsed' "
            "ORDER BY id DESC LIMIT 1",
            (row["id"],),
        ).fetchone()
        if last is None:
            continue
        message = templates.render("renewal_lapsed", dict(row), **ncb_rescue.reminder_params(record))
        body = {"text": message.text, "buttons": [{"id": b.id, "title": b.title} for b in message.buttons]}
        conn.execute("UPDATE messages SET body = ? WHERE id = ?", (db.to_json(body), last["id"]))


# --------------------------------------------------------------------------
# Entry points
# --------------------------------------------------------------------------


def builds() -> int:
    """How many times this process has built the demo (a reset or the first seeding)."""
    return _builds


def _build(*, empty_first: bool) -> dict[str, Any]:
    from app.engine import rm_route

    with rm_route.history_seeding():  # RR-80: sample history goes through the engine, so the premium hold is off
        return _build_inner(empty_first=empty_first)


def _build_inner(*, empty_first: bool) -> dict[str, Any]:
    """Empty (when asked), import, write the background, drive the cast, restore the clock, audit the reset."""
    global _builds
    from app import ai
    from app.v2.importer import import_due

    was_fixed = clock.is_fixed()
    held = clock.now() if was_fixed else None
    reset_at = clock.now().replace(microsecond=0)
    conn = db.connect()
    try:
        try:
            with db.transaction(conn):
                if empty_first:
                    _empty(conn)
                import_due(conn)
                # RR-168 Section II demo targets are not part of the 60-row feed; the
                # campaign console API imports them on demand (keeps cast/background counts stable).
            background = _build_background(conn, reset_at)
            cast = _build_cast(conn, reset_at)
        finally:
            if held is not None:
                clock.set_fixed(held)
            else:
                clock.reset()
        with db.transaction(conn):
            _refresh_ncb_rescue_messages(conn)  # RR-169: after the clock is back, so the countdown is today's
        _check_states(conn)
        try:
            ai.reset_status()  # the seeding turns are not live replies
            ai.forget_conversations()  # the renewal ids are reused: no miss of an earlier run is remembered
        except Exception:
            log.exception("The assistant counts could not be cleared.")

        # Last: the reset itself, at the real current time and later than every row written above.
        newest = conn.execute("SELECT MAX(at) AS at FROM audit_log").fetchone()["at"]
        moment = clock.now()
        if newest and clock.parse(newest) >= moment:
            moment = clock.parse(newest) + timedelta(seconds=1)
        with db.transaction(conn):
            audit.record(
                conn, None, "system", "demo_reset", {"renewals": background + cast, "cast": cast, "background": background},
                at=moment,
            )
        _builds += 1
        return {"renewals": background + cast, "cast": cast, "background": background, "reset_at": clock.iso(reset_at)}
    finally:
        conn.close()


def reset() -> dict[str, Any]:
    """Empty every table and build the demo again. Returns ``{renewals, cast, background, reset_at}``."""
    with _lock, simulator_only():
        if get_settings().tenant_id != "demo":
            return _build_synthetic_tenant(empty_first=True)
        return _build(empty_first=True)


def seed_if_empty() -> bool:
    """Build the demo when the book has no renewals. Returns True when it was built."""
    with _lock, simulator_only():
        conn = db.connect()
        try:
            has_rows = conn.execute("SELECT 1 FROM renewals LIMIT 1").fetchone() is not None
        finally:
            conn.close()
        if has_rows:
            return False
        if get_settings().tenant_id != "demo":
            _build_synthetic_tenant(empty_first=False)
            return True
        _build(empty_first=False)
        return True


def _build_synthetic_tenant(*, empty_first: bool) -> dict[str, Any]:
    """Import that tenant's synthetic feed without using the demo's named cast."""
    from app.v2.importer import import_due

    conn = db.connect()
    try:
        with db.transaction(conn):
            if empty_first:
                _empty(conn)
            imported = import_due(conn)
            total = int(conn.execute("SELECT COUNT(*) FROM renewals").fetchone()[0])
            audit.record(conn, None, "system", "demo_reset", {"renewals": total, "cast": 0, "background": total})
        return {"renewals": total, "cast": 0, "background": total, "imported": imported, "reset_at": clock.iso()}
    finally:
        conn.close()
