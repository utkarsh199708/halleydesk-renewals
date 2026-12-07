"""The background sender of outcome events (X-10, RR-155).

``send_due`` reads the outbox of the current tenant's database and posts each event that is due to
``{HD_EVENTS_URL}/v1/events``, one event per call. ``send_all`` does that for every tenant of this
deployment. ``Runner`` is the loop the web app starts when ``HD_EVENTS`` is on: a pass every
``PASS_SECONDS``, each in a worker thread, so nothing here is ever on the path of a request or a
conversation.

What the collector's answer means:

* 201 accepted, 200 duplicate (same id, same content): the row is ``delivered``.
* 409 (same id, different content), 422 (malformed) and 403: trying again cannot help. The row is
  ``failed`` and kept.
* 401, any 5xx, any other answer, a time-out or no connection: the row stays ``pending`` and is tried
  again after a growing wait (30 seconds, doubling, at most an hour). Seven days after the first try
  it is kept, marked ``failed``.

A pass stops at the first event that could not reach the collector at all, so a collector that is
down is asked once per pass, not once per event. Redirects are not followed. The log names the event,
its id and the answer code: never the event body and never the credential. From a 422 the row keeps
the names of the contract fields the collector's answer mentions, and nothing else of that answer.

The demo seeder holds the product clock at past moments while it builds the book, under its lock
(``app.seed._lock``), and the scheduler's tick and a demo reset take the same lock. The sender takes it
only around its own short database work (taking a row, recording an answer), so the times it writes
are real ones, and never while it waits for the collector: a slow collector holds up neither a tick
nor a reset. While a reset runs the pass stops taking rows; an answer that arrives then is recorded
when the reset is over (``FINISH_WAIT_SECONDS``).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from typing import Any, Awaitable, Callable, Iterator

import httpx

from app import clock, db, tenancy
from app.config import ConfigError, get_settings
from app.hd_events import contract, outbox, settings

log = logging.getLogger("renewals.hd_events")

PASS_SECONDS = 15.0
BATCH = 100
TIMEOUT = httpx.Timeout(5.0, connect=3.0)
"""A few seconds for each part of a call (connect, send, wait for the answer)."""
EVENTS_PATH = "/v1/events"

FINISH_WAIT_SECONDS = 10.0
"""How long the sender waits to record an answer while the demo seeder holds the clock. Past that the
row keeps its lease (``outbox.LEASE_SECONDS``) and is sent again after it; the collector then answers
200, duplicate, for an event it had accepted."""

DELIVERED = {201: "accepted", 200: "duplicate, already delivered"}
REFUSED = {409: "refused: same id, different content", 422: "refused: malformed", 403: "refused: not allowed"}
_MAX_ANSWER_BYTES = 64 * 1024


def new_client(timeout: httpx.Timeout | float | None = None) -> httpx.Client:
    """The HTTP client of one pass: a short time-out, no redirects."""
    return httpx.Client(timeout=TIMEOUT if timeout is None else timeout, follow_redirects=False)


def _seeder_lock() -> Any:
    """The demo seeder's lock (the one the scheduler's tick takes), or None when there is no seeder."""
    from app.scheduler.tick import _seeder_lock as seeder_lock

    return seeder_lock()


@contextlib.contextmanager
def _clock_steady(lock: Any, wait: float = 0.0) -> Iterator[bool]:
    """Hold the seeder's lock around one short piece of database work, so that ``clock.now()`` is the
    real time and not a past moment the seeder holds. Yields False, holding nothing, when the lock is
    not free within ``wait`` seconds. Never used around a call to the collector."""
    if lock is None:
        yield True
        return
    got = lock.acquire(timeout=wait) if wait > 0 else lock.acquire(blocking=False)
    try:
        yield got
    finally:
        if got:
            lock.release()


def _fields_named(answer: httpx.Response) -> list[str]:
    """The contract field names a 422 answer mentions. Only names from the contract are kept: nothing
    else of the answer is stored or logged."""
    try:
        if len(answer.content) > _MAX_ANSWER_BYTES:
            return []
        body = json.loads(answer.content)
    except ValueError:
        return []
    found: set[str] = set()

    def note(text: str) -> None:
        if len(text) <= 80 and text.split(".")[-1] in contract.FIELD_NAMES:
            found.add(text)

    def walk(node: Any, depth: int = 0) -> None:
        if depth > 6:
            return
        if isinstance(node, dict):
            for key, value in node.items():
                if isinstance(key, str):
                    note(key)
                walk(value, depth + 1)
        elif isinstance(node, list):
            for value in node[:50]:
                walk(value, depth + 1)
        elif isinstance(node, str):
            note(node)

    walk(body)
    return sorted(found)


def _post(client: httpx.Client, url: str, credential: str, row: dict[str, Any]) -> tuple[str, int | None, str, bool]:
    """Post one event. Returns ``(verdict, answer code, note, reached)``; ``reached`` is False when the
    collector gave no usable answer (down, slow, a server error), which ends the pass."""
    try:
        answer = client.post(
            url, content=row["body"].encode("utf-8"),
            headers={"Authorization": f"Bearer {credential}", "Content-Type": "application/json"},
        )
    except httpx.TimeoutException:
        return "retry", None, "no answer in time", False
    except httpx.HTTPError:
        return "retry", None, "no connection", False
    code = answer.status_code
    if code in DELIVERED:
        return "delivered", code, DELIVERED[code], True
    if code in REFUSED:
        note = REFUSED[code]
        if code == 422:
            fields = _fields_named(answer)
            if fields:
                note += " (fields: " + ", ".join(fields) + ")"
        return "failed", code, note, True
    return "retry", code, f"answer {code}, will try again", code < 500


def send_due(client: httpx.Client | None = None, *, limit: int = BATCH) -> dict[str, int]:
    """Send what is due in the current tenant's outbox. Returns how many rows ended in each state.

    Never raises for a collector that is down, slow or refusing. With events off, or with the URL or
    the credential missing, nothing is read and nothing is sent. The seeder's lock is held for taking a
    row and for recording its answer, never while the collector is asked (see the module's notes).
    """
    done = {"delivered": 0, "failed": 0, "retry": 0}
    if not settings.enabled():
        return done
    try:
        url = settings.events_url() + EVENTS_PATH
        credential = settings.credential()
    except ConfigError as error:
        settings.log_once("sender-settings", "Outcome events are not being sent: %s", str(error))
        return done
    from app import storage

    if storage.database_url() is None and not get_settings().db_path.is_file():
        return done  # this tenant has no database yet; never create one just to look
    seeder = _seeder_lock()
    conn = db.connect()
    own_client = client is None
    client = client or new_client()
    try:
        if not outbox.has_tables(conn):
            return done
        last_id = 0
        for _ in range(max(1, int(limit))):
            with _clock_steady(seeder) as steady:
                row = outbox.claim_next(conn, clock.now(), last_id) if steady else None
            if row is None:
                break  # nothing (more) is due, or a demo reset is running: the next pass goes on
            last_id = int(row["id"])
            verdict, code, note, reached = _post(client, url, credential, row)  # no lock is held here
            with _clock_steady(seeder, FINISH_WAIT_SECONDS) as steady:
                status = outbox.finish(conn, row, verdict, code, note, clock.now()) if steady else None
            if status is None:
                log.warning("Outcome event %s %s: collector answer %s, not recorded while the demo is rebuilt; "
                            "it is sent again after its lease.", row["event_name"], row["event_id"],
                            code if code is not None else "none")
                break
            done[verdict if status != "failed" else "failed"] += 1
            log.info("Outcome event %s %s: collector answer %s, now %s.",
                     row["event_name"], row["event_id"], code if code is not None else "none", status)
            if not reached:
                break
        return done
    finally:
        if own_client:
            client.close()
        conn.close()


def send_all(client: httpx.Client | None = None) -> dict[str, int]:
    """One pass over every tenant of this deployment. Takes the seeder's lock only inside ``send_due``,
    for its database work, so a slow collector never makes the scheduler skip a tick or a demo reset wait."""
    total = {"delivered": 0, "failed": 0, "retry": 0}
    if not settings.enabled():
        return total
    from app import storage

    one_book = tenancy.pinned_tenant_id() is not None or storage.database_url() is not None
    tenant_ids = (tenancy.deployment_tenant_id(),) if one_book else tenancy.configured_tenant_ids()
    for tenant_id in tenant_ids:
        try:
            with tenancy.tenant_scope(tenant_id):
                for key, value in send_due(client).items():
                    total[key] += value
        except Exception as error:  # noqa: BLE001 - one tenant's trouble must not stop the others
            log.error("Outcome events: the pass for one tenant failed (%s).", type(error).__name__)
    return total


class Runner:
    """The loop: a pass, a wait, a pass, until stopped. The same shape as ``app.scheduler.Runner``."""

    def __init__(self, *, interval: float | None = None, sleep: Callable[[float], Awaitable[Any]] | None = None,
                 one_pass: Callable[[], Any] | None = None) -> None:
        self._interval = interval
        self._sleep = sleep
        self._pass = one_pass
        self._stop = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self.passes = 0

    @property
    def interval(self) -> float:
        """Seconds between passes: the one given, else ``PASS_SECONDS``."""
        return self._interval if self._interval is not None else PASS_SECONDS

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    def _run_pass(self) -> Any:
        return self._pass() if self._pass is not None else send_all()

    async def _wait(self, seconds: float) -> None:
        if self._sleep is not None:
            await self._sleep(seconds)
            return
        try:  # a wait that a stop cuts short
            await asyncio.wait_for(self._stop.wait(), timeout=seconds)
        except asyncio.TimeoutError:
            pass

    async def run(self) -> None:
        """Pass, then wait, until ``request_stop``. A pass that fails is logged and the loop goes on."""
        while not self._stop.is_set():
            try:
                await asyncio.to_thread(self._run_pass)
            except Exception as error:  # noqa: BLE001
                log.error("Outcome events: a sending pass failed (%s). The next one runs as usual.", type(error).__name__)
            self.passes += 1
            if self._stop.is_set():
                break
            await self._wait(self.interval)

    def start(self) -> None:
        """Start the loop on the running event loop. Does nothing when it is running already."""
        if not self.running:
            self._stop.clear()
            self._task = asyncio.get_running_loop().create_task(self.run(), name="renewals-hd-events")

    def request_stop(self) -> None:
        self._stop.set()

    async def stop(self) -> None:
        """End the loop and wait until it has ended. A pass that is running finishes first."""
        self.request_stop()
        task, self._task = self._task, None
        if task is not None:
            try:
                await task
            except Exception as error:  # noqa: BLE001
                log.error("Outcome events: the sending loop ended with an error (%s).", type(error).__name__)
