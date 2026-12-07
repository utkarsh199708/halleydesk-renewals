"""The reminder gate and the Send reminder action (PRD 4.2 and 4.3, rule R-7, FR-1 to FR-4).

``can_send`` is the gate: consent, opt-out, state, a person holding the conversation, a reply
from the owner, cap, snooze and quiet hours, in that order. ``send_reminder`` sends exactly
the next step of the schedule through the gate; the console's button calls it. The background
scheduler (``app.scheduler``, RR-16) sends the same next step on the day the schedule gives it,
through the same gate and the same ``deliver``, so a reminder leaves one audit trail whoever
started it.

A reply from the owner stops the schedule (PRD 4.3). The one exception is an owner who tapped
a "Remind me later" choice: once that moment has passed, the one reminder they asked for goes out.

Quiet hours are the last check of the gate. With the scheduler off, a reminder they block is
refused with the reason, as in the first build. With the scheduler on, a reminder that nothing
but quiet hours blocks is queued (``app.scheduler.queue``) and goes out when they end.

The schedule is data (``app/data/reminder_schedule.json``) and is read on every send, so
editing the file changes the next step with no restart.
"""

from __future__ import annotations

import json
import logging
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Mapping

from app import audit, clock, db, hd_events
from app.channel import templates
from app.config import ROOT, get_settings
from app.engine import rm_route
from app.engine import send as outbound
from app.engine import state
from app.models import SendResult
from app.quotes import rules

log = logging.getLogger("renewals.engine")

SCHEDULE_PATH: Path = ROOT / "app" / "data" / "reminder_schedule.json"
DEFAULT_SEND_TIME = time(10, 0)
"""The time of day a step is due on its day (India time) when the schedule file names none."""
LAPSED_TEMPLATE = "renewal_lapsed"
NOT_LAPSED_FALLBACK = "renewal_last_week"

NO_CONSENT = "No consent, not contacted"
OPTED_OUT = "Opted out"
_STATE_REASONS = {
    "paid": "Payment confirmed, the policy is being issued",
    "issued": "Policy already issued",
}
OWNER_REPLIED = "The owner has replied, so reminders have stopped"
WITH_A_PERSON = "A person has this conversation, so no reminder is sent"
SENT_JUST_NOW = "A reminder was sent less than a minute ago"
MIN_GAP_SECONDS = 60
"""A second press of Send reminder within this time is refused: it is a double click, not a follow-up."""
_BROWSING = ("engaged", "quotes_shown")
_MID_PURCHASE = ("insurer_chosen", "payment_pending")
_CLOSED_REASONS = {
    "not_my_car": "Closed: the owner said this is not their car",
    "sold": "Closed: the owner sold the car",
    "renewed_elsewhere": "Closed: the owner already renewed",
}


def load_schedule() -> list[dict[str, Any]]:
    """The reminder steps from the schedule file, in step order."""
    steps = json.loads(SCHEDULE_PATH.read_text(encoding="utf-8"))["steps"]
    return sorted(steps, key=lambda step: int(step["step"]))


def send_time() -> time:
    """The time of day, India time, from which a step is due on its day: ``send_time`` in the schedule file.

    The scheduler uses it, and so does the "A day before it ends" choice of Remind me later. A file
    with no ``send_time``, or one that is not ``HH:MM``, gives ``DEFAULT_SEND_TIME``.
    """
    text = json.loads(SCHEDULE_PATH.read_text(encoding="utf-8")).get("send_time")
    if not text:
        return DEFAULT_SEND_TIME
    try:
        hour, minute = (int(part) for part in str(text).split(":"))
        return time(hour, minute)
    except ValueError:
        log.warning("send_time in the reminder schedule is %r, not HH:MM. Using %s.", text, DEFAULT_SEND_TIME)
        return DEFAULT_SEND_TIME


def day_before_end(
    renewal_row: Mapping[str, Any], now: datetime | None = None, at_time: time | None = None
) -> datetime | None:
    """``send_time`` on the day before the policy ends, while that moment is still ahead; else None.

    It is the "A day before it ends" choice of Remind me later. None once it has passed: the policy
    ends tomorrow and the time has gone by, ends today, or has ended. ``at_time`` lets a caller that
    already read the schedule's time of day pass it in, so the file is not read again.
    """
    now = clock.to_ist(now) if now is not None else clock.now()
    expiry = date.fromisoformat(str(renewal_row["expiry_date"])[:10])
    moment = datetime.combine(expiry - timedelta(days=1), send_time() if at_time is None else at_time, tzinfo=clock.IST)
    return moment if now < moment else None


def next_step(renewal_row: Mapping[str, Any]) -> dict[str, Any] | None:
    """The step that would be sent next for this renewal, or None when the schedule is used up."""
    steps = load_schedule()
    index = int(renewal_row["reminders_sent"] or 0)
    return steps[index] if index < len(steps) else None


def snooze_end(value: str | None) -> datetime | None:
    """When a "remind me later" ends. A plain date means the start of that day."""
    if not value:
        return None
    if len(value) <= 10:
        return clock.to_ist(datetime.combine(date.fromisoformat(value), datetime.min.time()))
    return clock.parse(value)


def blocked(renewal_row: Mapping[str, Any], now: datetime | None = None) -> str | None:
    """Every check of the gate except quiet hours: the reason a reminder may not be sent, or None.

    Checks, in order: a phone number and a recorded consent; no opt-out; the premium hold (RR-80: a premium
    owner who has had no message is left to the relationship manager); the renewal is not
    paid, issued or closed; no person holds the conversation; the owner has not replied (a reply
    stops the schedule, unless the owner asked to be reminded later and has not yet chosen an
    insurer); the reminder cap; a "remind me later" date; no reminder in the last minute.
    """
    now = clock.to_ist(now) if now is not None else clock.now()
    settings = get_settings()

    has_consent = renewal_row["consent_opted_in"] and renewal_row["consent_at"] and renewal_row["consent_source"]
    if not has_consent or not renewal_row["mobile"]:
        return NO_CONSENT
    if renewal_row["opted_out_at"]:
        return OPTED_OUT
    held_out = hd_events.holdout_reason(renewal_row)  # X-10: None while HD_EVENTS is off
    if held_out is not None:
        return held_out

    held, held_reason = rm_route.can_send_automated(renewal_row)  # RR-80: after consent and opt-out
    if not held:
        return held_reason

    current = renewal_row["state"]
    if current == "closed":
        return _CLOSED_REASONS.get(renewal_row["closed_reason"], "Closed")
    if current in _STATE_REASONS:
        return _STATE_REASONS[current]

    if renewal_row["handled_by"] == "operator":
        return WITH_A_PERSON
    snooze = snooze_end(renewal_row["snooze_until"])
    if current in _MID_PURCHASE or (current in _BROWSING and snooze is None):
        return OWNER_REPLIED

    sent = int(renewal_row["reminders_sent"] or 0)
    if sent >= settings.reminder_cap:
        return f"Reminder cap reached ({sent} of {settings.reminder_cap} sent)"

    if snooze is not None and now < snooze:
        return f"The owner asked to be reminded later, not before {templates.format_date(snooze.date())}"

    last = clock.parse(renewal_row["last_reminder_at"])
    if last is not None and 0 <= (now - last).total_seconds() < MIN_GAP_SECONDS:
        return SENT_JUST_NOW
    return None


def quiet_hours_reason(now: datetime | None = None) -> str | None:
    """The refusal for a moment inside quiet hours (it names RENEWALS_QUIET_HOURS), or None outside them."""
    now = clock.to_ist(now) if now is not None else clock.now()
    settings = get_settings()
    if settings.in_quiet_hours(now):
        return f"Quiet hours ({settings.quiet_hours} India time) are on: RENEWALS_QUIET_HOURS"
    return None


def can_send(renewal_row: Mapping[str, Any], now: datetime | None = None) -> tuple[bool, str | None]:
    """May a reminder be sent for this renewal now? Returns ``(ok, reason)``; the reason is in plain words.

    The checks of ``blocked``, in its order, and then quiet hours when they are set (the reason
    then names RENEWALS_QUIET_HOURS).
    """
    reason = blocked(renewal_row, now) or quiet_hours_reason(now)
    return reason is None, reason


def held_by_quiet_hours(renewal_row: Mapping[str, Any], now: datetime | None = None) -> str | None:
    """The quiet-hours reason when quiet hours are the only thing in the way of a reminder; else None."""
    if blocked(renewal_row, now) is not None:
        return None
    return quiet_hours_reason(now)


def _template_for(renewal_row: Mapping[str, Any], step: Mapping[str, Any]) -> tuple[str, dict[str, Any]]:
    """The template for this step and its parameters, chosen so that the message is true today.

    A lapsed policy always gets the lapsed template. A policy that is still running never
    does, whatever the step says: it gets the template of the latest earlier step.
    RR-169: NCB countdown and rupee stake come from ``ncb_rescue.reminder_params``.
    """
    from app.quotes import ncb_rescue

    record = db.from_json(renewal_row["record"], {})
    if not rules.is_lapsed(record):
        name = str(step["template"])
        if name == LAPSED_TEMPLATE:
            earlier = [
                str(item["template"]) for item in load_schedule()
                if int(item["step"]) < int(step["step"]) and item["template"] != LAPSED_TEMPLATE
            ]
            name = earlier[-1] if earlier else NOT_LAPSED_FALLBACK
        # RR-142 / RR-169: last-week and follow-up get NCB params so copy never claims a lost bonus.
        params = ncb_rescue.reminder_params(record) if name in ("renewal_last_week", "renewal_followup") else {}
        return name, params
    # The bonus line is printed only while the bonus can still be kept (worked out in code, FR-6 / RR-169).
    return LAPSED_TEMPLATE, ncb_rescue.reminder_params(record)


def preview(renewal_row: Mapping[str, Any]) -> dict[str, Any] | None:
    """The next reminder as it would be sent (step, template name and text), or None. Sends nothing."""
    step = next_step(renewal_row)
    if step is None:
        return None
    name, params = _template_for(renewal_row, step)
    message = templates.render(name, renewal_row, **params)
    return {"step": int(step["step"]), "template_name": name, "text": message.text}


def _refused(conn: Any, renewal_id: int, actor: str, reason: str, step: Mapping[str, Any] | None) -> SendResult:
    number = int(step["step"]) if step else None
    audit.record(conn, renewal_id, actor, "reminder_refused", {"reason": reason, "step": number})
    return SendResult(sent=False, reason=reason, step=number)


def deliver(
    conn: Any, renewal: Mapping[str, Any], step: Mapping[str, Any], actor: str, *,
    now: datetime | None = None, trail: Mapping[str, Any] | None = None,
) -> SendResult:
    """Send this step now. The caller has asked the gate. Takes ``conn`` and never commits.

    The one place a reminder is sent from, for the console and the scheduler alike. On success:
    one template message is stored (audited ``message_out``), ``reminders_sent`` goes up by one,
    the first reminder moves the renewal from ``due`` to ``reminded``, ``reminder_sent`` is audited
    with ``{step, template}`` and the status ``reminded`` is pushed. ``trail`` adds keys to the
    ``reminder_sent`` row only (the scheduler says where the reminder came from). A message the
    channel refuses is audited ``reminder_refused`` and changes nothing else.
    """
    if actor not in state.ACTORS_FOR["reminder_sent"]:
        raise ValueError("A reminder is sent by 'operator' (the console) or 'system' (the scheduler, the seeder).")
    renewal_id = int(renewal["id"])
    now = clock.to_ist(now) if now is not None else clock.now()
    held_out = hd_events.holdout_reason(renewal, conn)  # X-10: the stored group, read in this transaction
    if held_out is not None:
        return _refused(conn, renewal_id, actor, held_out, step)
    name, params = _template_for(renewal, step)
    message = templates.render(name, renewal, **params)
    outcome = outbound.send(conn, renewal_id, message)
    if not outcome.ok:
        return _refused(conn, renewal_id, actor, outcome.reason or "The message was refused", step)

    number = int(step["step"])
    # A "remind me later" is used up by the reminder it asked for.
    conn.execute(
        "UPDATE renewals SET reminders_sent = reminders_sent + 1, last_reminder_at = ?, snooze_until = NULL"
        " WHERE id = ?",
        (clock.iso(now), renewal_id),
    )
    detail = {"step": number, "template": name}
    audited = {**detail, **dict(trail or {})}
    if state.can(renewal["state"], "reminder_sent"):
        state.transition(conn, renewal_id, "reminder_sent", actor, audited)  # due -> reminded, audited
    else:
        audit.record(conn, renewal_id, actor, "reminder_sent", audited)
    outbound.push_status(conn, renewal_id, "reminded", detail)
    hd_events.on_reminder_sent(conn, renewal, now, actor)  # X-10: the first is the contact; a person's is an action
    return SendResult(
        sent=True, message_id=outcome.message_id, step=number, template_name=name,
        message=outbound.get_message(conn, outcome.message_id),
    )


def _queue(conn: Any, renewal: Mapping[str, Any], step: Mapping[str, Any], actor: str, reason: str, now: datetime) -> SendResult:
    """Quiet hours are the only thing in the way and the scheduler is on: keep the reminder for the morning."""
    from app.engine import cards
    from app.scheduler import queue

    number = int(step["step"])
    waiting = queue.waiting_for(conn, int(renewal["id"]))
    if waiting is not None:
        when = cards.hold_text(waiting["release_at"])
        return SendResult(
            sent=False, step=int(waiting["step"]),
            reason=f"{reason}. A reminder is already queued and goes out at {when}, unless the owner replies first.",
        )
    held = queue.hold(conn, renewal, number, by="operator" if actor == "operator" else "scheduler", reason=reason, now=now)
    when = cards.hold_text(held["release_at"])
    return SendResult(
        sent=False, step=number,
        reason=f"{reason}. The reminder is queued and goes out at {when}, unless the owner replies first.",
    )


def send_reminder(renewal_id: int, actor: str = "operator") -> SendResult:
    """Send the next reminder for this renewal, if the gate allows it. An entry point: opens its own connection.

    On success: see ``deliver``. On refusal nothing is sent and ``reminder_refused`` is audited with
    the reason. With the scheduler on (RENEWALS_SCHEDULER), a reminder that only quiet hours hold
    back is not refused: it is queued (audited ``reminder_queued``) and the scheduler sends it when
    quiet hours end, unless the owner has replied, chosen, paid or opted out, or a person has taken
    over, by then. The result then has ``sent`` false and a reason that says when it goes out. While
    a stop condition pauses sending nothing is queued: the reminder is refused with the pause as the
    reason, in quiet hours as outside them.
    """
    if actor not in state.ACTORS_FOR["reminder_sent"]:
        raise ValueError("A reminder is sent by 'operator' (the console) or 'system' (the scheduler, the seeder).")
    conn = db.connect()
    try:
        with db.transaction(conn):
            renewal = outbound.get_renewal(conn, renewal_id)
            if renewal is None:
                return SendResult(sent=False, reason="There is no such renewal.")
            now = clock.now()
            step = next_step(renewal)
            ok, reason = can_send(renewal, now)
            if ok and step is None:
                ok, reason = False, "Every reminder in the schedule has been sent"
            if not ok:
                if step is not None and get_settings().scheduler and held_by_quiet_hours(renewal, now):
                    from app.engine import pause

                    stopped = pause.current(conn)
                    if stopped is not None:
                        # Sending is paused by a stop condition (RR-25). Nothing would go out when quiet hours
                        # end, so the answer is the pause, as it is outside quiet hours, and nothing is queued.
                        return _refused(conn, renewal_id, actor, pause.refusal_reason(stopped), step)
                    return _queue(conn, renewal, step, actor, reason or "Quiet hours", now)
                return _refused(conn, renewal_id, actor, reason or "Refused", step)
            return deliver(conn, renewal, step, actor, now=now)
    finally:
        conn.close()
