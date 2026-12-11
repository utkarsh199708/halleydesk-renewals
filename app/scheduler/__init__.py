"""The background scheduler (RR-16; PRD 4.2, 4.3, FR-3 to FR-5): reminders on their days, with no button pressed.

It is rules and a clock. No model is called anywhere in this package.

* ``tick()`` is one pass. It first releases the reminders that quiet hours held back, in the order
  they were queued; then it sends, for every renewal, the reminder step whose day has come. Both go
  through the reminder gate (``app.engine.reminders``) and the one send path, so a scheduled
  reminder leaves the same audit rows as one sent from the console.
* ``Runner`` calls ``tick()`` every RENEWALS_SCHEDULER_INTERVAL_SECONDS inside the web process. The
  web app starts it only when RENEWALS_SCHEDULER is on. It is off by default, so the demo never
  sends a message that nobody pressed a button for.
* ``queue`` is the table ``reminder_queue``: what quiet hours held back, what waits for a retry after a
  passing channel refusal (RR-334), and what became of it.
* ``due`` is the arithmetic: when a step is due, and whether its day has been dealt with.

Everything the scheduler knows is in the database (``renewals.reminders_sent`` and
``last_reminder_at``, and ``reminder_queue``), so a restart loses nothing and sends nothing twice.
"""

from __future__ import annotations

from app.scheduler import due, queue
from app.scheduler.runner import Runner
from app.scheduler.tick import TickResult, tick

__all__ = ["Runner", "TickResult", "due", "queue", "tick"]
