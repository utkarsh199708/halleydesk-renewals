"""The scheduler inside the web process (RR-16): ``tick()`` every RENEWALS_SCHEDULER_INTERVAL_SECONDS.

The web app starts one ``Runner`` at start-up when RENEWALS_SCHEDULER is on, and stops it at
shut-down. The first tick runs at once, so whatever a restart interrupted is picked up without
waiting. A tick runs in a worker thread (it is plain database work and must not hold the event
loop); a tick that fails is logged and the next one still runs. Stopping cuts the wait short and
lets a tick that is running finish, so its work is never left half done.

A tick that comes while the demo data is being built or reset does nothing (``tick()`` takes the
seeder's lock or is skipped); the loop simply ticks again after the interval.

``sleep`` and ``tick`` can be replaced, so a test runs the loop with no real waiting.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Awaitable, Callable

from app.config import get_settings

log = logging.getLogger("renewals.scheduler")


class Runner:
    """The loop: tick, wait, tick, until stopped."""

    def __init__(
        self,
        *,
        interval: float | None = None,
        sleep: Callable[[float], Awaitable[Any]] | None = None,
        tick: Callable[[], Any] | None = None,
    ) -> None:
        self._interval = interval
        self._sleep = sleep
        self._tick = tick
        self._stop = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self.ticks = 0

    @property
    def interval(self) -> float:
        """Seconds between ticks: the one given, else RENEWALS_SCHEDULER_INTERVAL_SECONDS."""
        return self._interval if self._interval is not None else get_settings().scheduler_interval_seconds

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    def _run_tick(self) -> Any:
        if self._tick is not None:
            return self._tick()
        from app.scheduler.tick import tick

        return tick()

    async def _wait(self, seconds: float) -> None:
        if self._sleep is not None:
            await self._sleep(seconds)
            return
        try:  # a wait that a stop cuts short
            await asyncio.wait_for(self._stop.wait(), timeout=seconds)
        except asyncio.TimeoutError:
            pass

    async def run(self) -> None:
        """Tick, then wait, until ``request_stop``. A failing tick is logged and the loop goes on."""
        while not self._stop.is_set():
            try:
                await asyncio.to_thread(self._run_tick)
            except Exception:
                log.exception("A scheduler tick failed. The next one will run as usual.")
            self.ticks += 1
            if self._stop.is_set():
                break
            await self._wait(self.interval)

    def start(self) -> None:
        """Start the loop on the running event loop. Does nothing when it is running already."""
        if not self.running:
            self._stop.clear()
            self._task = asyncio.get_running_loop().create_task(self.run(), name="renewals-scheduler")

    def request_stop(self) -> None:
        """Ask the loop to end after the tick that is running, without waiting for it."""
        self._stop.set()

    async def stop(self) -> None:
        """End the loop and wait until it has ended. A tick that is running finishes first."""
        self.request_stop()
        task, self._task = self._task, None
        if task is not None:
            try:
                await task
            except Exception:
                log.exception("The scheduler loop ended with an error.")
