"""The reminder gate and the Send reminder action (PRD 4.2 and 4.3, rule R-7, FR-1 to FR-4).

``can_send`` is the gate: consent, opt-out, state, a person holding the conversation, a reply
from the owner, cap, snooze and quiet hours, in that order. ``send_reminder`` sends exactly
the next step of the schedule through the gate. There is no background scheduler: the
console's button calls ``send_reminder``.

A reply from the owner stops the schedule (PRD 4.3). The one exception is an owner who tapped
"Remind me in 3 days": once that date has passed, the one reminder they asked for goes out.

The schedule is data (``app/data/reminder_schedule.json``) and is read on every send, so
editing the file changes the next step with no restart.
"""

from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path
from typing import Any, Mapping

from app import audit, clock, db
from app.channel import templates
from app.config import ROOT, get_settings
from app.engine import rm_route
from app.engine import send as outbound
from app.engine import state
from app.models import SendResult
from app.quotes import rules

SCHEDULE_PATH: Path = ROOT / "app" / "data" / "reminder_schedule.json"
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


def next_step(renewal_row: Mapping[str, Any]) -> dict[str, Any] | None:
    """The step that would be sent next for this renewal, or None when the schedule is used up."""
    steps = load_schedule()
    index = int(renewal_row["reminders_sent"] or 0)
    return steps[index] if index < len(steps) else None


def _snooze_end(value: str | None) -> datetime | None:
    """When a "remind me later" ends. A plain date means the start of that day."""
    if not value:
        return None
    if len(value) <= 10:
        return clock.to_ist(datetime.combine(date.fromisoformat(value), datetime.min.time()))
    return clock.parse(value)


def can_send(renewal_row: Mapping[str, Any], now: datetime | None = None) -> tuple[bool, str | None]:
    """May a reminder be sent for this renewal now? Returns ``(ok, reason)``; the reason is in plain words.

    Checks, in order: a phone number and a recorded consent; no opt-out; the renewal is not
    paid, issued or closed; no person holds the conversation; the owner has not replied (a reply
    stops the schedule, unless the owner asked to be reminded later and has not yet chosen an
    insurer); the reminder cap; a "remind me later" date; no reminder in the last minute; quiet
    hours when they are set (the reason then names RENEWALS_QUIET_HOURS).
    """
    now = clock.to_ist(now) if now is not None else clock.now()
    settings = get_settings()

    has_consent = renewal_row["consent_opted_in"] and renewal_row["consent_at"] and renewal_row["consent_source"]
    if not has_consent or not renewal_row["mobile"]:
        return False, NO_CONSENT
    if renewal_row["opted_out_at"]:
        return False, OPTED_OUT

    held, held_reason = rm_route.can_send_automated(renewal_row)  # RR-80: after consent and opt-out
    if not held:
        return False, held_reason

    current = renewal_row["state"]
    if current == "closed":
        return False, _CLOSED_REASONS.get(renewal_row["closed_reason"], "Closed")
    if current in _STATE_REASONS:
        return False, _STATE_REASONS[current]

    if renewal_row["handled_by"] == "operator":
        return False, WITH_A_PERSON
    snooze = _snooze_end(renewal_row["snooze_until"])
    if current in _MID_PURCHASE or (current in _BROWSING and snooze is None):
        return False, OWNER_REPLIED

    sent = int(renewal_row["reminders_sent"] or 0)
    if sent >= settings.reminder_cap:
        return False, f"Reminder cap reached ({sent} of {settings.reminder_cap} sent)"

    if snooze is not None and now < snooze:
        return False, f"The owner asked to be reminded later, not before {templates.format_date(snooze.date())}"

    last = clock.parse(renewal_row["last_reminder_at"])
    if last is not None and 0 <= (now - last).total_seconds() < MIN_GAP_SECONDS:
        return False, SENT_JUST_NOW

    if settings.in_quiet_hours(now):
        return False, f"Quiet hours ({settings.quiet_hours} India time) are on: RENEWALS_QUIET_HOURS"
    return True, None


def _template_for(renewal_row: Mapping[str, Any], step: Mapping[str, Any]) -> tuple[str, dict[str, Any]]:
    """The template for this step and its parameters, chosen so that the message is true today.

    A lapsed policy always gets the lapsed template. A policy that is still running never
    does, whatever the step says: it gets the template of the latest earlier step.
    """
    record = db.from_json(renewal_row["record"], {})
    if not rules.is_lapsed(record):
        name = str(step["template"])
        if name == LAPSED_TEMPLATE:
            earlier = [
                str(item["template"]) for item in load_schedule()
                if int(item["step"]) < int(step["step"]) and item["template"] != LAPSED_TEMPLATE
            ]
            name = earlier[-1] if earlier else NOT_LAPSED_FALLBACK
        return name, {}
    # The bonus line is printed only while the bonus can still be kept (worked out in code, FR-6).
    params: dict[str, Any] = {}
    if rules.renewal_ncb(record) == 0:
        params["ncb_percent"] = 0
    else:
        grace = get_settings().ncb_grace_days
        params["days_left_for_bonus"] = max(grace - rules.days_since_expiry(record), 0)
    return LAPSED_TEMPLATE, params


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


def send_reminder(renewal_id: int, actor: str = "operator") -> SendResult:
    """Send the next reminder for this renewal, if the gate allows it. An entry point: opens its own connection.

    On success: one template message is stored, ``reminders_sent`` goes up by one, the first
    reminder moves the renewal from ``due`` to ``reminded``, ``reminder_sent`` is audited with
    ``{step, template}`` and the status ``reminded`` is pushed. On refusal nothing is sent and
    ``reminder_refused`` is audited with the reason.
    """
    if actor not in state.ACTORS_FOR["reminder_sent"]:
        raise ValueError("A reminder is sent by 'operator' (the console) or 'system' (the seeder).")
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
                return _refused(conn, renewal_id, actor, reason or "Refused", step)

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
            if state.can(renewal["state"], "reminder_sent"):
                state.transition(conn, renewal_id, "reminder_sent", actor, detail)  # due -> reminded, audited
            else:
                audit.record(conn, renewal_id, actor, "reminder_sent", detail)
            outbound.push_status(conn, renewal_id, "reminded", detail)
            return SendResult(
                sent=True, message_id=outcome.message_id, step=number, template_name=name,
                message=outbound.get_message(conn, outcome.message_id),
            )
    finally:
        conn.close()
