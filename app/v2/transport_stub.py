"""A local stub of v2.0 for the proposed calls, and test doubles (RR-20). No real system is called.

* ``V2ContractStub`` answers the proposed calls ``get_renewal_quotes``, ``request_issuance`` and
  ``get_issuance_result`` the way the contract proposal describes them. It prices with the sample
  rate card (so its prices are sample figures, not real ones) and keeps everything in memory.
  ``complete`` plays the owner paying on v2.0's page; ``sign_v2_event`` builds v2.0's signed result.
* ``StubServer`` serves the stub over HTTP on 127.0.0.1, only on a port from 4650 to 4699.
* ``CannedTransport`` gives recorded answers (the synthetic fixtures) without any network.
* ``store_quote_set`` stores a priced set the way ``app.quotes.store.current_quote_set`` does, with the
  price hold capped at v2.0's own ``valid_until``; it is what the store hook would do (see the report).

RR-19's transport and stub will live in this file too; this part only adds the calls above.
"""

from __future__ import annotations

import copy
import hashlib
import itertools
import json
import secrets
import threading
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Iterable

from app import clock, db
from app.config import get_settings
from app.models import QuoteSet, make_quote_id
from app.quotes import pricing
from app.v2.payment_link_client import V2_SIGNATURE_HEADER, V2_TIMESTAMP_HEADER, v2_signature
from app.v2.pricing_client import V2Unavailable

STUB_LABEL = "Local v2.0 contract stub. Sample prices. No real system called."
STUB_PORTS = range(4650, 4700)
STUB_HOST = "127.0.0.1"
MAX_REQUEST_BYTES = 64 * 1024


def sign_v2_event(secret: str, body: dict[str, Any], *, at: datetime | None = None) -> tuple[dict[str, str], bytes]:
    """v2.0's signed result event as (headers, raw body), signed with ``secret`` at ``at`` (default now)."""
    raw = json.dumps(body, separators=(",", ":"), sort_keys=True).encode("utf-8")
    timestamp = str(int((at or clock.now()).timestamp()))
    return {
        V2_TIMESTAMP_HEADER: timestamp,
        V2_SIGNATURE_HEADER: v2_signature(secret, timestamp, raw),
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


class V2ContractStub:
    """In-memory v2.0 for the proposed calls. Prices are the sample rate card's, labelled as the stub's."""

    def __init__(
        self, records: Iterable[dict[str, Any]] | None = None, *, base_url: str = f"http://{STUB_HOST}:4650",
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
                "premium": {"own_damage": p.own_damage, "ncb_discount": -p.ncb_discount, "addons": p.addons,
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


class StubServer:
    """Serves a ``V2ContractStub`` on 127.0.0.1, on a port from 4650 to 4699 only."""

    def __init__(self, stub: V2ContractStub, port: int | None = None) -> None:
        if port is not None and port not in STUB_PORTS:
            raise ValueError("The v2.0 stub uses only ports 4650-4699 on 127.0.0.1.")
        self.stub = stub
        self.port = port
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def address(self) -> tuple[str, int]:
        if self._server is None:
            raise RuntimeError("The stub server is not running.")
        return self._server.server_address[0], self._server.server_address[1]

    @property
    def base_url(self) -> str:
        host, port = self.address
        return f"http://{host}:{port}"

    def start(self) -> "StubServer":
        handler = _handler_for(self.stub)
        ports = [self.port] if self.port is not None else list(STUB_PORTS)
        for port in ports:
            try:
                self._server = ThreadingHTTPServer((STUB_HOST, port), handler)
                break
            except OSError:
                continue
        if self._server is None:
            raise OSError("No free port from 4650 to 4699 on 127.0.0.1.")
        self._server.daemon_threads = True
        self.stub.base_url = self.base_url
        self._thread = threading.Thread(target=self._server.serve_forever, name="v2-contract-stub", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None


def _handler_for(stub: V2ContractStub) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: Any) -> None:  # quiet: nothing about requests is printed
            return

        def _send(self, status: int, raw: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:  # noqa: N802 - http.server names
            self._send(404, b'{"error": {"code": "UNKNOWN_CALL"}}')

        def do_POST(self) -> None:  # noqa: N802 - http.server names
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_REQUEST_BYTES:
                self._send(413, b'{"error": {"code": "TOO_LARGE"}}')
                return
            raw = self.rfile.read(length)
            if stub.fail_next is not None:
                status, body = stub.fail_next
                stub.fail_next = None
                self._send(status, body)
                return
            if not self.path.startswith("/v2/"):
                self._send(404, b'{"error": {"code": "UNKNOWN_CALL"}}')
                return
            try:
                payload = json.loads(raw or b"null")
            except ValueError:
                payload = None
            status, body = stub.handle(self.path[len("/v2/"):], payload)
            self._send(status, json.dumps(body).encode("utf-8"))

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


class InProcessTransport:
    """Calls a ``V2ContractStub`` directly. ``down = True`` plays v2.0 being unreachable."""

    def __init__(self, stub: V2ContractStub) -> None:
        self.stub = stub
        self.down = False
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def call(self, operation: str, payload: dict[str, Any]) -> Any:
        self.calls.append((operation, copy.deepcopy(payload)))
        if self.down:
            raise V2Unavailable(operation, "not reached")
        status, body = self.stub.handle(operation, copy.deepcopy(payload))
        if status != 200:
            from app.v2.pricing_client import V2ResponseRefused

            raise V2ResponseRefused(operation, f"v2.0 refused the call ({status} {body['error']['code']})")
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
