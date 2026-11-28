"""When a reminder is due (PRD 4.3): the arithmetic of the schedule. Pure: it reads no database.

The schedule counts days from the policy end date. A step is due from ``send_time`` (India time,
from the schedule file) on its day. Which step is next is the same count the console uses:
``renewals.reminders_sent``. So the console and the scheduler never disagree about the next step,
and the count stays what it says, the number of reminders really sent.

The scheduler sends the next step when all of these hold:

1. the step's own day has come;
2. nothing has been done for this owner since the latest day of the schedule that has come: no
   reminder sent (``last_reminder_at``), none queued and none dropped (``reminder_queue``); and
3. it is ``send_time`` or later today. A step on its own day meets this by rule 1; a step that is
   overdue (the renewal arrived late, or the process was down) waits for it like any other.

Rule 2 is what makes a tick safe to repeat, and what keeps a renewal that arrives late from
getting a burst: with three steps already overdue it gets one reminder now, in step order, and the
next one on the next day of the schedule. Each message is written on the day it goes out, so it is
true on that day whatever the step.

An owner who tapped a "Remind me later" choice is due at the moment they asked for, once. The gate
decides everything else (``app.engine.reminders.blocked``); nothing here sends or refuses.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any, Mapping

from app import clock
from app.engine import reminders


@dataclass(frozen=True)
class Schedule:
    """One read of the schedule file: the steps in order, and the time of day a step is due."""

    steps: tuple[dict[str, Any], ...]
    send_time: time

    @classmethod
    def load(cls) -> "Schedule":
        return cls(steps=tuple(reminders.load_schedule()), send_time=reminders.send_time())

    def next_step(self, renewal_row: Mapping[str, Any]) -> dict[str, Any] | None:
        """The step the console would send next: the same count, ``reminders_sent``."""
        index = int(renewal_row["reminders_sent"] or 0)
        return self.steps[index] if index < len(self.steps) else None

    def due_at(self, expiry: date, step: Mapping[str, Any]) -> datetime:
        """The moment from which this step is due for a policy that ends on ``expiry``."""
        day = expiry + timedelta(days=int(step["days_from_expiry"]))
        return datetime.combine(day, self.send_time, tzinfo=clock.IST)

    def latest_day(self, expiry: date, now: datetime) -> datetime | None:
        """The latest due moment of any step that has come, or None before the first one."""
        come = [moment for moment in (self.due_at(expiry, step) for step in self.steps) if moment <= now]
        return max(come) if come else None


def due_step(
    renewal_row: Mapping[str, Any], now: datetime, schedule: Schedule, last_queued_at: datetime | None = None
) -> dict[str, Any] | None:
    """The step to send for this renewal now, or None when nothing is due.

    ``last_queued_at`` is when the scheduler last queued or dropped a reminder for this renewal.
    This says only whether the schedule asks for a reminder; whether one may go out is the gate's.
    """
    step = schedule.next_step(renewal_row)
    if step is None:
        return None
    asked = reminders.snooze_end(renewal_row["snooze_until"])
    if asked is not None:
        if now < asked:
            return None
        day = asked  # the one reminder the owner asked for, at the moment they asked for
    else:
        expiry = date.fromisoformat(str(renewal_row["expiry_date"])[:10])
        if now < schedule.due_at(expiry, step):
            return None
        if now.time().replace(tzinfo=None) < schedule.send_time:
            return None  # an overdue step waits for the time of day too: nothing goes out at three in the night
        day = schedule.latest_day(expiry, now) or schedule.due_at(expiry, step)
    dealt_with = [moment for moment in (clock.parse(renewal_row["last_reminder_at"]), last_queued_at) if moment]
    if dealt_with and max(dealt_with) >= day:
        return None
    return step

