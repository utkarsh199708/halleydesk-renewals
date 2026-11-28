# Runbook: stuck scheduler (reminders not going out)

Reminders that are due are not being sent. **Today, on main, there is no background scheduler:** a reminder is sent when
an operator asks for it from the console (one renewal, `POST /api/console/renewals/{renewal_id}/remind`, or many,
`POST /api/console/reminders/bulk`), and `app/engine/reminders.py` sends the next step of the schedule in
`app/data/reminder_schedule.json` through the send gate. The background scheduler is being built in RR-16; when it lands,
this runbook gains a heartbeat check (see "Instrumentation to add" in [../slos.md](../slos.md), items 4 and 5).

## Symptom

- Alert AL-10 ([../alerting.md](../alerting.md)): no `audit:reminder_sent` on a business day with renewals due.
- The console funnel's "Reminder sent" count does not grow while renewals are due (`GET /api/console/summary`).
- The broker says owners whose policy ends soon have heard nothing.

## How to confirm

1. Read the audit rows (`GET /api/console/audit`) for `audit:reminder_sent`, `audit:reminder_refused` and
   `audit:send_refused` today.
2. If there are refusals, read their reasons. Correct ones are not a stuck scheduler:
   - quiet hours (`RENEWALS_QUIET_HOURS`);
   - the reminder cap reached (`RENEWALS_REMINDER_CAP`);
   - the owner replied (a reply stops the schedule) or opted out;
   - the schedule is used up for that renewal.
3. If there are channel failures, go to [channel-outage.md](channel-outage.md).
4. If there are no rows at all: nobody asked for reminders (today), or (after RR-16) the scheduler is not running.
5. Check `/healthz` is `ok` and has no `problems`.

## Immediate action

1. Today: send the due reminders from the console with the bulk action, in batches, and check each batch's result
   (`sent` and `refused` counts; `audit:bulk_reminder_requested` records each request).
2. After RR-16: if the scheduler has stopped, restart the service; if it is ticking but sending nothing, send by hand from
   the console as above while the cause is found.
3. Never raise the cap, turn off quiet hours or bypass the opt-out gate to catch up. A late reminder is better than one
   that breaks a rule.
4. Tell the broker if renewals ending in the next 2 days were missed ([../support-desk.md](../support-desk.md)).

## Who decides

The on-call Primary sends catch-up reminders from the console. Changing the reminder schedule, the cap or quiet hours is
the broker operations contact's decision, through a release ([../release.md](../release.md)).

## How to resume

1. New `audit:reminder_sent` rows appear for due renewals; refusals are only the correct kinds listed above.
2. After RR-16: the scheduler's last tick is recent and its backlog of due steps is falling.
3. AL-10 clears the next business day.

## What to record

- When reminders stopped and restarted; how many due steps were late and by how long (from `audit:reminder_sent`
  times against the schedule).
- The cause: nobody sent (process), the scheduler stopped (after RR-16), or the channel.
- Catch-up batches sent, by whom, with their sent and refused counts.
