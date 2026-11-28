"""The v2.0 contract stub and its synthetic fixtures (RR-19). Test and rehearsal infrastructure only.

Stands in for the customer's platform so the real-transport adapter (``app/v2/client.py``) can be exercised
end to end with no real system: every server here binds 127.0.0.1 on a port in 4650-4699, every record comes
from ``tests/fixtures/v2_contract`` (synthetic), and every secret is a throwaway value a test puts in an
environment variable. **Simulated: no real v2.0 is called.**

* ``ContractStub``         v2.0's side of the three calls, in memory: pages the renewals due, stores each push
                           once per idempotency key, answers with the contract's Ack, and can be told to fail
                           the next calls (``fail_next``) the ways a real network does;
* ``InProcessTransport``   the stub as a ``Transport``, with no socket;
* ``StubServer``           the stub over HTTP on loopback (the "API we call" option);
* ``WebhookReceiverServer`` + ``send_webhook``  the "webhook they call" option: v2.0 signing and posting a
                           delivery to our ``WebhookInbox``;
* ``FileDropStub``         the "scheduled file" option: v2.0 writing the nightly file and reading ours;
* ``FakeClock``            an injectable clock that records every wait instead of sleeping.

RR-20 adds the two proposed calls (``get_renewal_quotes``, ``request_issuance``, plus the poll
``get_issuance_result``), in the section at the end of this file:

* ``ProposedCallsStub``      v2.0's side of the proposed calls, in memory. It prices with the sample rate card,
                           so its prices are sample figures, never real ones; ``complete`` plays the owner paying
                           on v2.0's page and v2.0 issuing;
* ``ProposedCallsServer``    the same over HTTP on loopback (``POST /v2/<call>``);
* ``ProposedCallsTransport`` the same with no socket; ``CannedTransport`` gives recorded synthetic answers;
* ``sign_v2_event``          v2.0's signed result event, signed like a webhook delivery (``sign``);
* ``store_quote_set``        stores a priced set as the store does, held no longer than v2.0's ``valid_until``.
"""

from __future__ import annotations

import collections
import json
import os
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Iterable

from app import clock
from app.config import ROOT
from app.v2 import validate
from app.v2.client import (
    PATHS,
    WEBHOOK_PATH,
    PermanentError,
    TransientError,
    WebhookInbox,
    _page_of,
    check_local_url,
    no_proxy_opener,
    sign,
)

FIXTURE_DIR = ROOT / "tests" / "fixtures" / "v2_contract"
HOST = "127.0.0.1"
PORT_RANGE = (4650, 4699)
SIMULATED_LABEL = "Contract stub of v2.0. Simulated: no real system called."
FAILURES = ("unavailable", "timeout", "rate_limited", "lose_ack", "bad_request")
TIMEOUT_DELAY_SECONDS = 0.6  # how long the HTTP stub stalls for a "timeout": longer than the tests' client timeout
ACK_STATUS = {None: 200, "DUPLICATE": 409, "VALIDATION": 422, "UNKNOWN_RENEWAL": 404}


def load_fixture(name: str) -> Any:
    """One synthetic fixture file, parsed."""
    return json.loads((FIXTURE_DIR / name).read_text(encoding="utf-8"))


def load_fixture_items() -> list[dict[str, Any]]:
    """The seven synthetic renewals due (a fresh copy each call)."""
    return list(load_fixture("renewals_due.json")["items"])


class FakeClock:
    """A ``RetryClock`` that never sleeps: ``sleep`` moves time on and is recorded in ``sleeps``."""

    def __init__(self, start: float = 1000.0) -> None:
        self.now = float(start)
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(float(seconds))
        self.now += float(seconds)


# --------------------------------------------------------------------------
# v2.0's side, in memory
# --------------------------------------------------------------------------


class ContractStub:
    """v2.0 as the contract describes it. Thread-safe; one instance per test."""

    def __init__(self, items: Iterable[dict[str, Any]] | None = None) -> None:
        self.items: list[dict[str, Any]] = list(items or [])
        self.page_override: dict[str, Any] | None = None  # answer every fetch with this page
        self.ack_override: dict[str, Any] | None = None  # answer every push with this (to test bad acks)
        self.deliveries: list[tuple[str, str]] = []  # (kind, key) for every push attempt that reached the stub
        self.fetch_calls = 0
        self._stored: dict[str, tuple[str, dict[str, Any], dict[str, Any]]] = {}
        self._store_counts: collections.Counter[str] = collections.Counter()
        self._failures: collections.deque[tuple[str, float | None]] = collections.deque()
        self._lock = threading.RLock()

    # -------------------------------------------------- scripting failures

    def fail_next(self, count: int = 1, how: str = "unavailable", retry_after: float | str | None = None) -> None:
        """Make the next ``count`` calls (fetch or push) fail in this way. See ``FAILURES``.

        ``retry_after`` given as text is sent as the ``Retry-After`` header exactly as written (``"nan"``, a date),
        so a test can send what a misbehaving platform might.
        """
        if how not in FAILURES:
            raise ValueError(f"how must be one of {', '.join(FAILURES)}")
        with self._lock:
            self._failures.extend([(how, retry_after)] * int(count))

    def take_failure(self) -> tuple[str, float | None] | None:
        with self._lock:
            return self._failures.popleft() if self._failures else None

    # -------------------------------------------------- the calls

    def page(self, due_from: date, due_to: date, cursor: str | None, limit: int) -> dict[str, Any]:
        if self.page_override is not None:
            return json.loads(json.dumps(self.page_override))
        return json.loads(json.dumps(_page_of(self.items, due_from, due_to, cursor, limit)))

    def receive(self, kind: str, payload: Any, idempotency_key: str | None) -> dict[str, Any]:
        """Store one push once per key and answer with an Ack (raw JSON)."""
        if self.ack_override is not None:
            return dict(self.ack_override)
        check = validate.CHECKS.get(kind)
        if check is None:
            return {"accepted": False, "code": "VALIDATION", "message": "Unknown push kind."}
        report = check(payload)
        if not report.ok:
            return {"accepted": False, "code": "VALIDATION", "message": report.summary()}
        if idempotency_key != payload.get("idempotency_key"):
            return {"accepted": False, "code": "VALIDATION",
                    "message": "The Idempotency-Key header and the payload's idempotency_key differ."}
        if payload["renewal_id"] not in {item.get("renewal_id") for item in self.items if isinstance(item, dict)}:
            return {"accepted": False, "code": "UNKNOWN_RENEWAL", "message": "renewal_id is not one v2.0 sent."}
        with self._lock:
            if idempotency_key in self._stored:
                first = self._stored[idempotency_key][2]
                return {"accepted": False, "code": "DUPLICATE", "v2_reference": first["v2_reference"],
                        "message": "This idempotency key was already received. Nothing was stored again."}
            self._store_counts[idempotency_key] += 1
            ack = {"accepted": True, "v2_reference": f"V2-ACK-{len(self._stored) + 1:06d}",
                   "received_at": clock.iso(clock.now())}
            self._stored[idempotency_key] = (kind, json.loads(json.dumps(payload)), ack)
            return dict(ack)

    # -------------------------------------------------- what the tests read

    def stored_count(self, idempotency_key: str) -> int:
        """How many times a push with this key was stored. The contract says at most once."""
        with self._lock:
            return self._store_counts[idempotency_key]

    def stored(self) -> dict[str, tuple[str, dict[str, Any]]]:
        with self._lock:
            return {key: (kind, payload) for key, (kind, payload, _ack) in self._stored.items()}

    def note_delivery(self, kind: str, key: str) -> None:
        with self._lock:
            self.deliveries.append((kind, key))

    def note_fetch(self) -> None:
        with self._lock:
            self.fetch_calls += 1


class InProcessTransport:
    """The stub as a ``Transport``, with failures raised the way a real transport raises them."""

    name = "stub"

    def __init__(self, stub: ContractStub) -> None:
        self.stub = stub

    def _fail(self, failure: tuple[str, float | None] | None, after: Callable[[], Any] | None = None) -> None:
        if failure is None:
            return
        how, retry_after = failure
        if how == "bad_request":
            raise PermanentError("v2.0 refused the request with HTTP 400.")
        if how == "lose_ack" and after is not None:
            after()  # v2.0 did the work; the answer is lost on the way back
        if how == "rate_limited" and isinstance(retry_after, str):
            from app.v2.client import parse_retry_after

            retry_after = parse_retry_after(retry_after)
        raise TransientError(f"simulated {how}", retry_after if how == "rate_limited" else None)

    def fetch_page(self, due_from: date, due_to: date, cursor: str | None, limit: int) -> dict[str, Any]:
        self.stub.note_fetch()
        self._fail(self.stub.take_failure())
        return self.stub.page(due_from, due_to, cursor, limit)

    def send(self, kind: str, payload: dict[str, Any], idempotency_key: str) -> dict[str, Any]:
        self.stub.note_delivery(kind, idempotency_key)
        self._fail(self.stub.take_failure(), after=lambda: self.stub.receive(kind, payload, idempotency_key))
        return self.stub.receive(kind, payload, idempotency_key)


# --------------------------------------------------------------------------
# Loopback HTTP servers
# --------------------------------------------------------------------------


class _ExclusiveServer(ThreadingHTTPServer):
    """A loopback server that owns its port alone.

    ``HTTPServer`` sets SO_REUSEADDR. On POSIX that only lets a port in TIME_WAIT be bound again (two
    listeners are still refused), so it stays on: without it, a test run uses up 4650-4699. On Windows it
    lets a second server bind a port that is already listening, so two stubs in one test could share a
    port and one would get the other's requests. There reuse is off and the port is claimed with
    SO_EXCLUSIVEADDRUSE.
    """

    allow_reuse_address = not hasattr(socket, "SO_EXCLUSIVEADDRUSE")
    allow_reuse_port = False
    daemon_threads = True

    def server_bind(self) -> None:
        exclusive = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)  # Windows only
        if exclusive is not None:
            self.socket.setsockopt(socket.SOL_SOCKET, exclusive, 1)
        super().server_bind()


def _bind(handler: type[BaseHTTPRequestHandler], port: int | None) -> ThreadingHTTPServer:
    """A server on 127.0.0.1, on ``port`` or the first free port in 4650-4699, never shared with another."""
    ports = [port] if port is not None else list(range(PORT_RANGE[0], PORT_RANGE[1] + 1))
    for candidate in ports:
        if not PORT_RANGE[0] <= candidate <= PORT_RANGE[1]:
            raise ValueError("The contract stub only binds ports 4650-4699.")
        try:
            return _ExclusiveServer((HOST, candidate), handler)
        except OSError:
            continue
    raise OSError("No free port in 4650-4699 for the contract stub.")


class _Running:
    """Start a server in a thread; stop it on exit."""

    server: ThreadingHTTPServer

    def __enter__(self):
        self._thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc: Any) -> None:
        self.server.shutdown()
        self.server.server_close()
        self._thread.join(timeout=2)

    @property
    def host(self) -> str:
        return HOST

    @property
    def port(self) -> int:
        return int(self.server.server_address[1])

    @property
    def base_url(self) -> str:
        return f"http://{HOST}:{self.port}"


class _QuietHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - the base class names it
        return

    def _json(self, status: int, body: Any, headers: dict[str, str] | None = None) -> None:
        raw = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(raw)

    def _body(self) -> bytes:
        return self.rfile.read(int(self.headers.get("Content-Length") or 0))


class StubServer(_Running):
    """The stub over HTTP: ``GET /v2/renewals-due``, ``POST /v2/status``, ``POST /v2/renewed-policy``.

    When ``token_env`` is given, the token in that variable **when the server starts** is the only one taken
    (``Authorization: Bearer ...``); with the variable unset, every call is refused. ``requests`` records
    every call (method, path, status, lower-cased headers, body) so a test can see what was sent.
    """

    def __init__(self, stub: ContractStub, *, port: int | None = None, token_env: str | None = None) -> None:
        self.stub = stub
        self.requests: list[dict[str, Any]] = []
        expected = os.environ.get(token_env) if token_env else None
        guard = token_env is not None
        outer = self

        class Handler(_QuietHandler):
            def _authorised(self) -> bool:
                if not guard:
                    return True
                return bool(expected) and self.headers.get("Authorization") == f"Bearer {expected}"

            def _note(self, status: int | None, body: bytes = b"") -> None:
                outer.requests.append({
                    "method": self.command, "path": urllib.parse.urlparse(self.path).path, "status": status,
                    "headers": {key.lower(): value for key, value in self.headers.items()},
                    "body": body.decode("utf-8", errors="replace"),
                })

            def _failure(self, failure: tuple[str, float | None] | None, body: bytes) -> bool:
                """Answer a scripted failure. True when the request is finished."""
                if failure is None:
                    return False
                how, retry_after = failure
                if how == "unavailable":
                    self._note(503, body)
                    self._json(503, {"error": "simulated outage"})
                elif how == "rate_limited":
                    self._note(429, body)
                    self._json(429, {"error": "simulated rate limit"}, {"Retry-After": retry_after if isinstance(retry_after, str) else str(int(retry_after or 1))})
                elif how == "bad_request":
                    self._note(400, body)
                    self._json(400, {"error": "simulated refusal"})
                elif how == "timeout":
                    time.sleep(TIMEOUT_DELAY_SECONDS)  # the client has given up by now
                    return False
                return how != "timeout"

            def do_GET(self) -> None:  # noqa: N802 - the base class names it
                url = urllib.parse.urlparse(self.path)
                if url.path != PATHS["fetch"]:
                    self._note(404)
                    return self._json(404, {"error": "not found"})
                if not self._authorised():
                    self._note(401)
                    return self._json(401, {"error": "unauthorised"})
                outer.stub.note_fetch()
                failure = outer.stub.take_failure()
                if failure is not None and failure[0] == "lose_ack":
                    self._note(None)
                    self.close_connection = True
                    return None
                if self._failure(failure, b""):
                    return None
                query = urllib.parse.parse_qs(url.query)
                try:
                    page = outer.stub.page(
                        date.fromisoformat(query["due_from"][0]), date.fromisoformat(query["due_to"][0]),
                        query.get("cursor", [None])[0], int(query.get("limit", ["200"])[0]),
                    )
                except (KeyError, ValueError):
                    self._note(400)
                    return self._json(400, {"error": "bad query"})
                self._note(200)
                return self._json(200, page)

            def do_POST(self) -> None:  # noqa: N802
                url = urllib.parse.urlparse(self.path)
                kind = {PATHS["status"]: "status", PATHS["renewed_policy"]: "renewed_policy"}.get(url.path)
                body = self._body()
                if kind is None:
                    self._note(404, body)
                    return self._json(404, {"error": "not found"})
                if not self._authorised():
                    self._note(401, body)
                    return self._json(401, {"error": "unauthorised"})
                key = self.headers.get("Idempotency-Key")
                outer.stub.note_delivery(kind, key or "")
                try:
                    payload = json.loads(body.decode("utf-8"))
                except (UnicodeDecodeError, ValueError):
                    self._note(400, body)
                    return self._json(400, {"error": "not JSON"})
                failure = outer.stub.take_failure()
                if failure is not None and failure[0] == "lose_ack":
                    outer.stub.receive(kind, payload, key)  # stored, then the connection drops with no answer
                    self._note(None, body)
                    self.close_connection = True
                    return None
                if self._failure(failure, body):
                    return None
                ack = outer.stub.receive(kind, payload, key)
                status = 200 if ack.get("accepted") or outer.stub.ack_override else ACK_STATUS.get(ack.get("code"), 422)
                self._note(status, body)
                try:
                    return self._json(status, ack)
                except OSError:
                    return None  # the client gave up (timeout); the push is stored all the same

        self.server = _bind(Handler, port)


class WebhookReceiverServer(_Running):
    """Our side of the webhook option, on loopback: ``POST /v2/webhook/renewals-due`` into a ``WebhookInbox``."""

    def __init__(self, inbox: WebhookInbox, *, port: int | None = None) -> None:
        self.inbox = inbox
        outer = self

        class Handler(_QuietHandler):
            def do_POST(self) -> None:  # noqa: N802
                body = self._body()
                if urllib.parse.urlparse(self.path).path != WEBHOOK_PATH:
                    return self._json(404, {"error": "not found"})
                status, answer = outer.inbox.receive(dict(self.headers.items()), body)
                return self._json(status, answer)

        self.server = _bind(Handler, port)

    @property
    def url(self) -> str:
        return f"{self.base_url}{WEBHOOK_PATH}"


def send_webhook(url: str, items: list[dict[str, Any]], secret: str, *, delivery_id: str,
                 at: datetime | None = None) -> tuple[int, dict[str, Any]]:
    """v2.0 posting one signed delivery of renewals due to our receiver. Loopback only."""
    check_local_url(url)
    body = json.dumps({"items": items}, ensure_ascii=False).encode("utf-8")
    timestamp = clock.iso(at or clock.now())
    request = urllib.request.Request(url, data=body, method="POST", headers={
        "Content-Type": "application/json", "X-V2-Timestamp": timestamp,
        "X-V2-Signature": sign(secret, timestamp, body), "X-V2-Delivery": delivery_id,
    })
    try:
        with no_proxy_opener().open(request, timeout=5) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read().decode("utf-8") or "{}")


# --------------------------------------------------------------------------
# Scheduled file
# --------------------------------------------------------------------------


class FileDropStub:
    """v2.0's side of the scheduled-file option: it writes the nightly file and reads ours."""

    def __init__(self, inbound_dir: Path | str, outbound_dir: Path | str) -> None:
        self.inbound_dir = Path(inbound_dir)  # where v2.0 drops files for us
        self.outbound_dir = Path(outbound_dir)  # where we write files for v2.0

    def write_nightly(self, items: list[dict[str, Any]], day: date) -> Path:
        """Write ``renewals_due_<YYYYMMDD>.json`` atomically (a ``.part`` file, then a rename)."""
        self.inbound_dir.mkdir(parents=True, exist_ok=True)
        final = self.inbound_dir / f"renewals_due_{day.strftime('%Y%m%d')}.json"
        part = final.with_name(final.name + ".part")
        part.write_text(json.dumps({"items": items}, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(part, final)
        return final

    def read_outbound(self) -> list[dict[str, Any]]:
        """Every complete line of every outbound file, oldest file first. A line torn by a crash is skipped."""
        lines = []
        for path in sorted(self.outbound_dir.glob("v2_out_*.jsonl")) if self.outbound_dir.is_dir() else []:
            for raw in path.read_bytes().split(b"\n"):
                try:
                    lines.append(json.loads(raw.decode("utf-8"))) if raw.strip() else None
                except ValueError:  # UnicodeDecodeError is one too
                    continue
        return lines

    def count_key(self, idempotency_key: str) -> int:
        return sum(1 for line in self.read_outbound() if line.get("idempotency_key") == idempotency_key)

    def write_acks(self, day: date | None = None) -> Path:
        """v2.0's nightly answer: one accepted Ack per outbound line, in ``v2_acks_<YYYYMMDD>.json``."""
        day = day or clock.today()
        acks = [{"idempotency_key": line["idempotency_key"], "accepted": True,
                 "v2_reference": f"V2-ACK-{number:06d}", "received_at": clock.iso(clock.now())}
                for number, line in enumerate(self.read_outbound(), start=1)]
        self.inbound_dir.mkdir(parents=True, exist_ok=True)
        path = self.inbound_dir / f"v2_acks_{day.strftime('%Y%m%d')}.json"
        path.write_text(json.dumps({"acks": acks}, indent=1), encoding="utf-8")
        return path


def free_port() -> int:
    """A free port in 4650-4699 (for a caller that binds its own server)."""
    for candidate in range(PORT_RANGE[0], PORT_RANGE[1] + 1):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            exclusive = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
            if exclusive is not None:
                probe.setsockopt(socket.SOL_SOCKET, exclusive, 1)
            try:
                probe.bind((HOST, candidate))
            except OSError:
                continue
            return candidate
    raise OSError("No free port in 4650-4699.")


__all__ = [
    "FAILURES", "FIXTURE_DIR", "FakeClock", "FileDropStub", "HOST", "InProcessTransport", "PORT_RANGE",
    "SIMULATED_LABEL", "ContractStub", "StubServer", "WebhookReceiverServer", "free_port", "load_fixture",
    "load_fixture_items", "send_webhook",
]


# --------------------------------------------------------------------------
# RR-20: the two proposed calls (prices; payment link and issuance)
# --------------------------------------------------------------------------

from datetime import timedelta  # noqa: E402 - RR-20's part keeps its imports with it
import copy  # noqa: E402
import hashlib  # noqa: E402
import itertools  # noqa: E402
import secrets  # noqa: E402

from app import db  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.models import QuoteSet, make_quote_id  # noqa: E402
from app.quotes import pricing  # noqa: E402
from app.v2.payment_link_client import V2_SIGNATURE_HEADER, V2_TIMESTAMP_HEADER  # noqa: E402

STUB_LABEL = "Local v2.0 stub of the proposed calls. Sample prices. No real system called."
STUB_PORTS = range(PORT_RANGE[0], PORT_RANGE[1] + 1)
MAX_REQUEST_BYTES = 64 * 1024


def sign_v2_event(secret: str, body: dict[str, Any], *, at: datetime | None = None) -> tuple[dict[str, str], bytes]:
    """v2.0's signed result event as (headers, raw body), signed at ``at`` (default now) like a webhook delivery."""
    raw = json.dumps(body, separators=(",", ":"), sort_keys=True).encode("utf-8")
    timestamp = clock.iso(at or clock.now())
    return {
        V2_TIMESTAMP_HEADER: timestamp,
        V2_SIGNATURE_HEADER: sign(secret, timestamp, raw),
        "Content-Type": "application/json",
    }, raw


class _Refusal(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def _text(payload: dict[str, Any], name: str) -> str:
    value = payload.get(name)
    if not isinstance(value, str) or not value:
        raise _Refusal(400, "VALIDATION", f"{name} is required.")
    return value


class ProposedCallsStub:
    """In-memory v2.0 for the proposed calls. Prices are the sample rate card's, labelled as the stub's."""

    def __init__(
        self, records: Iterable[dict[str, Any]] | None = None, *, base_url: str = f"http://{HOST}:4650",
        link_minutes: int = 15, quote_hours: int = 24,
    ) -> None:
        if records is None:
            from app.v2.mock import load_feed, rebase_item

            records = [rebase_item(item) for item in load_feed()]
        self.records = {item["renewal_id"]: copy.deepcopy(item) for item in records}
        self.base_url = base_url
        self.link_minutes = link_minutes
        self.quote_hours = quote_hours
        self.quotes: dict[str, dict[str, Any]] = {}
        self.issuances: dict[str, dict[str, Any]] = {}
        self.fail_next: tuple[int, bytes] | None = None  # the HTTP server's next raw answer, for tests
        self._payment_serial = itertools.count(1)
        self._policy_serial = itertools.count(101)
        self._event_serial = itertools.count(1)
        self._lock = threading.Lock()

    # ------------------------------------------------------------------------------------------------ dispatch

    def handle(self, operation: str, payload: Any) -> tuple[int, dict[str, Any]]:
        """(HTTP status, JSON body) for one call."""
        calls = {
            "get_renewal_quotes": self.get_renewal_quotes,
            "request_issuance": self.request_issuance,
            "get_issuance_result": self.get_issuance_result,
        }
        if operation not in calls:
            return 404, {"error": {"code": "UNKNOWN_CALL", "message": "The stub has no such call."}}
        if not isinstance(payload, dict):
            return 400, {"error": {"code": "VALIDATION", "message": "The body must be a JSON object."}}
        try:
            with self._lock:
                return 200, calls[operation](payload)
        except _Refusal as refusal:
            return refusal.status, {"error": {"code": refusal.code, "message": refusal.message}}

    # --------------------------------------------------------------------------------------------------- calls

    def get_renewal_quotes(self, payload: dict[str, Any]) -> dict[str, Any]:
        renewal_id = _text(payload, "renewal_id")
        record = self.records.get(renewal_id)
        if record is None:
            raise _Refusal(404, "UNKNOWN_RENEWAL", "No renewal with this reference.")
        cover = _text(payload, "cover_type")
        addons = payload.get("addons")
        if not isinstance(addons, list) or not all(isinstance(code, str) for code in addons):
            raise _Refusal(400, "VALIDATION", "addons must be a list of add-on codes.")
        try:
            priced = pricing.price_renewal(record, cover_type=cover, addons=addons, today=clock.today())
        except (ValueError, KeyError):
            raise _Refusal(400, "VALIDATION", "The cover type or an add-on is not known.") from None
        now = clock.now().replace(microsecond=0)
        valid_until = clock.iso(now + timedelta(hours=self.quote_hours))
        tag = hashlib.sha256(f"{renewal_id}|{cover}|{sorted(addons)}|{clock.today()}".encode()).hexdigest()[:6].upper()
        quotes = []
        for quote in priced.quotes:
            ref = f"V2Q-{renewal_id}-{quote.insurer_code}-{tag}"
            p = quote.premium
            quotes.append({
                "v2_quote_ref": ref, "insurer_code": quote.insurer_code, "cover_type": quote.cover_type,
                "idv": quote.idv, "addons": list(quote.addons), "ncb_percent": quote.ncb_percent,
                "premium": {"own_damage": p.own_damage, "ncb_discount": p.ncb_discount, "addons": p.addons,
                            "third_party": p.third_party, "net": p.net, "gst": p.gst, "total": p.total},
                "valid_until": valid_until,
            })
            self.quotes[ref] = {"renewal_id": renewal_id, "insurer_code": quote.insurer_code, "total": p.total}
        return {"renewal_id": renewal_id, "priced_at": clock.iso(now), "quotes": quotes,
                "unanswered": list(priced.unanswered), "_stub": STUB_LABEL}

    def request_issuance(self, payload: dict[str, Any]) -> dict[str, Any]:
        renewal_id = _text(payload, "renewal_id")
        quote_ref = _text(payload, "v2_quote_ref")
        key = _text(payload, "idempotency_key")
        quote = self.quotes.get(quote_ref)
        if quote is None or quote["renewal_id"] != renewal_id:
            raise _Refusal(404, "UNKNOWN_QUOTE", "No such quote for this renewal.")
        now = clock.now().replace(microsecond=0)
        issuance = self.issuances.get(key)
        if issuance is not None and issuance["v2_quote_ref"] != quote_ref:
            raise _Refusal(409, "KEY_REUSED", "This idempotency key was used for another quote.")
        if issuance is None:
            payment_ref = f"DEMO-PAY-{next(self._payment_serial):06X}"
            issuance = {
                "renewal_id": renewal_id, "v2_quote_ref": quote_ref, "idempotency_key": key,
                "payment_ref": payment_ref, "amount": quote["total"], "insurer_code": quote["insurer_code"],
                "token": secrets.token_urlsafe(8), "expires_at": now + timedelta(minutes=self.link_minutes),
                "status": "pending", "policy_number": None, "policy_pdf_url": None, "occurred_at": None, "event_id": None,
            }
            self.issuances[key] = issuance
        elif issuance["status"] == "pending" and issuance["expires_at"] <= now:
            # The same key after the link expired: the same payment, a fresh link (an assumption about v2.0).
            issuance["token"] = secrets.token_urlsafe(8)
            issuance["expires_at"] = now + timedelta(minutes=self.link_minutes)
        return {
            "renewal_id": renewal_id, "idempotency_key": key, "payment_ref": issuance["payment_ref"],
            "payment_url": f"{self.base_url}/v2-stub/pay/{issuance['payment_ref']}?t={issuance['token']}",
            "amount": issuance["amount"], "expires_at": clock.iso(issuance["expires_at"]),
        }

    def get_issuance_result(self, payload: dict[str, Any]) -> dict[str, Any]:
        renewal_id = _text(payload, "renewal_id")
        issuance = self._by_ref(_text(payload, "payment_ref"))
        if issuance is None or issuance["renewal_id"] != renewal_id:
            raise _Refusal(404, "UNKNOWN_PAYMENT", "No such payment for this renewal.")
        return self._result(issuance)

    # ------------------------------------------------------------------------------------------- the owner pays

    def complete(self, payment_ref: str, outcome: str = "paid", *, issue: bool = True) -> dict[str, Any]:
        """Play the owner paying (or failing to pay) on v2.0's page. Returns v2.0's result body."""
        if outcome not in ("paid", "failed"):
            raise ValueError("The outcome must be 'paid' or 'failed'.")
        with self._lock:
            issuance = self._by_ref(payment_ref)
            if issuance is None:
                raise KeyError(payment_ref)
            issuance["status"] = outcome
            issuance["occurred_at"] = clock.iso(clock.now().replace(microsecond=0))
            issuance["event_id"] = f"V2-EVT-{next(self._event_serial):06d}"
            if outcome == "paid" and issue and issuance["policy_number"] is None:
                number = f"DEMO-{issuance['insurer_code']}-{clock.now().year}-{next(self._policy_serial):06d}"
                issuance["policy_number"] = number
                issuance["policy_pdf_url"] = f"{self.base_url}/v2-stub/policies/{number}.pdf"
            return self._result(issuance)

    def _by_ref(self, payment_ref: str) -> dict[str, Any] | None:
        return next((item for item in self.issuances.values() if item["payment_ref"] == payment_ref), None)

    @staticmethod
    def _result(issuance: dict[str, Any]) -> dict[str, Any]:
        body = {key: issuance[key] for key in ("renewal_id", "idempotency_key", "payment_ref", "status", "amount", "insurer_code")}
        for key in ("event_id", "occurred_at", "policy_number", "policy_pdf_url"):
            if issuance[key] is not None:
                body[key] = issuance[key]
        return body


# ------------------------------------------------------------------------------------------------------ HTTP server


class ProposedCallsServer(_Running):
    """Serves a ``ProposedCallsStub`` over HTTP with RR-19's binding: 127.0.0.1, a port from 4650 to 4699 only.

    ``POST /v2/<call>`` for the proposed calls. ``start``/``stop``, or use it as a context manager.
    """

    def __init__(self, stub: ProposedCallsStub, port: int | None = None) -> None:
        self.stub = stub
        self.server = _bind(_handler_for(stub), port)  # RR-19's: refuses a port outside 4650-4699
        self.stub.base_url = self.base_url

    @property
    def address(self) -> tuple[str, int]:
        return self.host, self.port

    def start(self) -> "ProposedCallsServer":
        return self.__enter__()

    def stop(self) -> None:
        self.__exit__(None, None, None)


def _handler_for(stub: ProposedCallsStub) -> type[BaseHTTPRequestHandler]:
    class Handler(_QuietHandler):
        def _raw(self, status: int, raw: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:  # noqa: N802 - http.server names
            self._json(404, {"error": {"code": "UNKNOWN_CALL"}})

        def do_POST(self) -> None:  # noqa: N802 - http.server names
            if int(self.headers.get("Content-Length") or 0) > MAX_REQUEST_BYTES:
                self.close_connection = True
                return self._json(413, {"error": {"code": "TOO_LARGE"}})
            raw = self._body()
            if stub.fail_next is not None:
                status, body = stub.fail_next
                stub.fail_next = None
                return self._raw(status, body)
            if not self.path.startswith("/v2/"):
                return self._json(404, {"error": {"code": "UNKNOWN_CALL"}})
            try:
                payload = json.loads(raw or b"null")
            except ValueError:
                payload = None
            status, body = stub.handle(self.path[len("/v2/"):], payload)
            return self._json(status, body)

    return Handler


# ---------------------------------------------------------------------------------------------------- test doubles


class CannedTransport:
    """Recorded answers per call, without any network.

    ``answers[call]`` is one answer (given every time) or a list (given in order). An exception in
    place of an answer is raised. Each call is recorded in ``calls`` as (call, payload).
    """

    def __init__(self, answers: dict[str, Any]) -> None:
        self.answers = {name: (list(value) if isinstance(value, list) else value) for name, value in answers.items()}
        self._queued = {name for name, value in answers.items() if isinstance(value, list)}
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def call(self, operation: str, payload: dict[str, Any]) -> Any:
        self.calls.append((operation, copy.deepcopy(payload)))
        if operation not in self.answers:
            raise LookupError(f"No recorded answer for {operation}.")
        if operation in self._queued:
            if not self.answers[operation]:
                raise LookupError(f"No recorded answer left for {operation}.")
            answer = self.answers[operation].pop(0)
        else:
            answer = self.answers[operation]
        if isinstance(answer, BaseException):
            raise answer
        return copy.deepcopy(answer)


class ProposedCallsTransport:
    """Calls a ``ProposedCallsStub`` directly, raising RR-19's errors. ``down = True`` plays v2.0 being unreachable."""

    def __init__(self, stub: ProposedCallsStub) -> None:
        self.stub = stub
        self.down = False
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def call(self, operation: str, payload: dict[str, Any]) -> Any:
        self.calls.append((operation, copy.deepcopy(payload)))
        if self.down:
            raise TransientError(f"v2.0 did not answer the {operation} call (simulated outage).")
        status, body = self.stub.handle(operation, copy.deepcopy(payload))
        if status != 200:
            raise PermanentError(f"v2.0 refused the {operation} call with HTTP {status} ({body['error']['code']}).")
        return body


def store_quote_set(conn: Any, renewal_id: int, quote_set: QuoteSet) -> QuoteSet:
    """Store a priced set as ``app.quotes.store.current_quote_set`` does, holding it no longer than v2.0 allows.

    Takes ``conn`` and never commits. Returns the set with its id and quote ids.
    """
    now = clock.now()
    valid_until = now + timedelta(hours=get_settings().quote_valid_hours)
    v2_until = getattr(quote_set, "v2_valid_until", None)
    if v2_until:
        valid_until = min(valid_until, clock.parse(v2_until))
    inputs = {
        "cover_type": quote_set.cover_type, "addons": quote_set.addons, "idv": quote_set.idv,
        "ncb_percent": quote_set.ncb_percent, "period_start": quote_set.period_start.isoformat(),
        "period_end": quote_set.period_end.isoformat(), "unanswered": quote_set.unanswered,
    }
    cursor = conn.execute(
        "INSERT INTO quote_sets (renewal_id, inputs, quotes, valid_until, created_at) VALUES (?, ?, ?, ?, ?)",
        (renewal_id, db.to_json(inputs), "[]", clock.iso(valid_until), clock.iso(now)),
    )
    set_id = int(cursor.lastrowid)
    for quote in quote_set.quotes:
        quote.quote_id = make_quote_id(set_id, quote.insurer_code)
    conn.execute(
        "UPDATE quote_sets SET quotes = ? WHERE id = ?",
        (db.to_json([q.model_dump(mode="json") for q in quote_set.quotes]), set_id),
    )
    quote_set.id, quote_set.renewal_id = set_id, renewal_id
    quote_set.valid_until, quote_set.created_at = valid_until, now
    return quote_set


__all__ += [
    "CannedTransport", "ProposedCallsServer", "ProposedCallsStub", "ProposedCallsTransport", "STUB_PORTS",
    "sign_v2_event", "store_quote_set",
]
