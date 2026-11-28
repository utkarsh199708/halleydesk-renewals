"""The real-transport v2.0 adapter (RR-19), with a pluggable transport.

The customer has not yet chosen how the three calls of the contract travel, so all three ways are built
behind one small ``Transport`` interface and tested against the contract stub (``app/v2/transport_stub.py``):

* ``HttpTransport``     an API we call (GET the renewals due, POST each push);
* ``WebhookTransport``  a webhook they call (v2.0 posts renewals due to our ``WebhookInbox``) and an address
                        of theirs that we post our pushes to;
* ``FileTransport``     a scheduled file: a nightly file in, a file of pushes out, an ack file back.

``V2Client`` implements ``PlatformAdapter`` on top of any of them:

* every IN page and record is checked strictly (``app.v2.validate``); a bad record is set aside and listed,
  never half-imported; unknown extra fields are kept on the record and listed;
* every OUT payload is checked strictly before it leaves, and carries its ``idempotency_key`` on every attempt;
* a transient failure (timeout, dropped connection, 5xx, 429) is retried with exponential backoff on an
  injectable clock, honouring ``Retry-After``, within a total time budget;
* nothing is sent twice: the ``v2_outbox`` row for a key is the ledger. A key already acknowledged is answered
  from the ledger without sending; a DUPLICATE answer after a retry means "an earlier attempt got through";
  a push that ran out of attempts stays pending in the outbox and ``retry_pending()`` sends it again, same key.

**This build talks only to the local contract stub.** ``HttpTransport`` refuses any address that is not
loopback (and the founder's demo port), and secrets are read from environment variable NAMES at call time;
no value is stored here. The demo keeps the file-based mock: ``app.v2.get_adapter()`` is unchanged.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import logging
import math
import os
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import date, datetime
from http.client import HTTPException
from pathlib import Path
from typing import Any, Callable, Mapping, Protocol, runtime_checkable

from pydantic import BaseModel

from app import audit, clock, db
from app.models import Ack, RenewalDue, RenewedPolicy, StatusUpdate
from app.v2 import validate
from app.v2.validate import ContractError

log = logging.getLogger(__name__)

# Environment variable NAMES. Values are never written in the repository.
TRANSPORT_ENV = "RENEWALS_V2_TRANSPORT"  # http | webhook | file; unset or "mock" keeps the mock
BASE_URL_ENV = "RENEWALS_V2_BASE_URL"  # http: v2.0's API address (loopback stub only in this build)
OUTBOUND_URL_ENV = "RENEWALS_V2_OUTBOUND_URL"  # webhook: v2.0's address for our pushes
API_TOKEN_ENV = "RENEWALS_V2_API_TOKEN"  # bearer token sent to v2.0
WEBHOOK_SECRET_ENV = "RENEWALS_V2_WEBHOOK_SECRET"  # shared secret that signs v2.0's deliveries to us
FILE_IN_ENV = "RENEWALS_V2_FILE_IN"  # file: folder v2.0 drops the nightly file in
FILE_OUT_ENV = "RENEWALS_V2_FILE_OUT"  # file: folder we write pushes to
TIMEOUT_ENV = "RENEWALS_V2_TIMEOUT_SECONDS"
MAX_ATTEMPTS_ENV = "RENEWALS_V2_MAX_ATTEMPTS"
BASE_DELAY_ENV = "RENEWALS_V2_BASE_DELAY_SECONDS"

PATHS = {"fetch": "/v2/renewals-due", "status": "/v2/status", "renewed_policy": "/v2/renewed-policy"}
WEBHOOK_PATH = "/v2/webhook/renewals-due"
LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")
FORBIDDEN_PORTS = (4300,)  # the founder's demo
INBOUND_GLOB = "renewals_due_*.json"
OUTBOUND_PREFIX = "v2_out_"
ACK_GLOB = "v2_acks_*.json"


# --------------------------------------------------------------------------
# Errors, clock and retry policy
# --------------------------------------------------------------------------


class TransientError(RuntimeError):
    """The call may work if tried again (timeout, dropped connection, 5xx, 429). ``retry_after`` in seconds."""

    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class PermanentError(RuntimeError):
    """Trying again will not help (refused, unauthorised, not found, unreadable file). Not retried."""


class V2Unavailable(RuntimeError):
    """Every attempt failed with a transient error, or the retry budget ran out."""

    def __init__(self, message: str, attempts: int) -> None:
        super().__init__(message)
        self.attempts = attempts


@runtime_checkable
class RetryClock(Protocol):
    """What the retry loop needs from a clock. Tests pass ``transport_stub.FakeClock``."""

    def monotonic(self) -> float: ...

    def sleep(self, seconds: float) -> None: ...


class SystemClock:
    def monotonic(self) -> float:
        return time.monotonic()

    def sleep(self, seconds: float) -> None:
        """Sleep; a non-finite or negative wait is taken as no wait (``time.sleep`` would raise on NaN)."""
        seconds = float(seconds)
        time.sleep(seconds if math.isfinite(seconds) and seconds > 0 else 0.0)


@dataclass(frozen=True)
class RetryPolicy:
    """Exponential backoff: ``base_delay * multiplier ** (attempt - 1)``, capped at ``max_delay``.

    A ``Retry-After`` from v2.0 replaces the computed wait, still capped. The whole call never waits more than
    ``max_total_seconds`` in all. No random jitter, so a test can name every wait.
    """

    max_attempts: int = 4
    base_delay: float = 1.0
    multiplier: float = 2.0
    max_delay: float = 30.0
    max_total_seconds: float = 60.0

    def delay(self, attempt: int, retry_after: float | None = None) -> float:
        """The wait after failed attempt number ``attempt`` (1-based)."""
        computed = self.base_delay * self.multiplier ** (attempt - 1)
        usable = retry_after is not None and math.isfinite(float(retry_after)) and float(retry_after) >= 0
        wait = float(retry_after) if usable else computed  # a non-finite or negative Retry-After is ignored
        return float(min(max(wait, 0.0), self.max_delay))


# --------------------------------------------------------------------------
# The transport interface
# --------------------------------------------------------------------------


@runtime_checkable
class Transport(Protocol):
    """How the three calls travel. Raw JSON in and out; the client does every check.

    Raise ``TransientError`` for what is worth retrying and ``PermanentError`` for what is not.
    ``send`` must carry ``idempotency_key`` with the payload, and returns v2.0's Ack as raw JSON.
    """

    name: str

    def fetch_page(self, due_from: date, due_to: date, cursor: str | None, limit: int) -> dict[str, Any]: ...

    def send(self, kind: str, payload: dict[str, Any], idempotency_key: str) -> dict[str, Any]: ...


def _page_of(items: list[dict[str, Any]], due_from: date, due_to: date, cursor: str | None, limit: int) -> dict[str, Any]:
    """One page of raw items in the window, in expiry order, with an offset cursor.

    An item whose expiry date cannot be read is kept (not silently dropped), so the client lists it as rejected.
    """
    try:
        offset = int(cursor) if cursor else 0
        if offset < 0:
            raise ValueError
    except ValueError:
        raise ValueError("The cursor is not one this transport gave out.") from None
    limit = max(1, min(int(limit), 500))

    def expiry(item: Any) -> date | None:
        try:
            return date.fromisoformat(item["policy"]["expiry_date"])
        except (KeyError, TypeError, ValueError):
            return None

    due = [item for item in items if (found := expiry(item)) is None or due_from <= found <= due_to]
    due.sort(key=lambda item: ((expiry(item) or date.min).isoformat(),
                               str(item.get("renewal_id", "")) if isinstance(item, dict) else ""))
    page = due[offset: offset + limit]
    return {"items": page, "next_cursor": str(offset + limit) if offset + limit < len(due) else None}


# --------------------------------------------------------------------------
# HTTP: an API we call
# --------------------------------------------------------------------------


def check_local_url(url: str) -> urllib.parse.ParseResult:
    """The address, if it is the local contract stub. Anything else is refused in this build."""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "http" or not parsed.hostname:
        raise ValueError("Only a plain http address on this machine (the contract stub) is allowed in this build.")
    host = parsed.hostname
    try:
        loopback = host in LOOPBACK_HOSTS or ipaddress.ip_address(host).is_loopback
    except ValueError:
        loopback = False
    if not loopback:
        raise ValueError("Only the local contract stub (127.0.0.1) is allowed in this build; no external host.")
    if parsed.port in FORBIDDEN_PORTS:
        raise ValueError("That port belongs to the demo; the contract stub uses 4650-4699.")
    return parsed


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never follow a redirect: the address it names was not checked, and the token would go with it.

    Replaces urllib's default redirect handler. A 3xx answer then surfaces as an HTTPError, which
    ``HttpTransport`` turns into a PermanentError.
    """

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401 - urllib's name
        return None


def no_proxy_opener() -> urllib.request.OpenerDirector:
    """An opener that ignores proxy settings and follows no redirect, so a call never leaves the machine."""
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())


def parse_retry_after(value: str | None) -> float | None:
    """Seconds from a ``Retry-After`` header, or None when it is absent, not a number, not finite or negative.

    An HTTP-date form is not read either: the computed backoff is used instead, which is the safe side.
    """
    if value is None:
        return None
    try:
        seconds = float(str(value).strip())
    except ValueError:
        return None
    return seconds if math.isfinite(seconds) and seconds >= 0 else None


def _retry_after(headers: Mapping[str, str] | None) -> float | None:
    return parse_retry_after(headers.get("Retry-After")) if headers is not None else None


class HttpTransport:
    """The three calls over HTTP. The bearer token is read from ``token_env`` at each call, never kept."""

    name = "http"

    def __init__(self, base_url: str, *, token_env: str = API_TOKEN_ENV, timeout: float = 10.0,
                 paths: Mapping[str, str] | None = None) -> None:
        check_local_url(base_url)
        self.base_url = base_url.rstrip("/")
        self.token_env = token_env
        self.timeout = float(timeout)
        self.paths = dict(PATHS, **(paths or {}))
        self._opener = no_proxy_opener()

    def __repr__(self) -> str:
        return f"HttpTransport({self.base_url!r}, token_env={self.token_env!r})"

    def _headers(self, extra: Mapping[str, str] | None = None) -> dict[str, str]:
        headers = {"Accept": "application/json", **(extra or {})}
        token = os.environ.get(self.token_env)
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return headers

    def _call(self, request: urllib.request.Request, what: str) -> dict[str, Any]:
        try:
            with self._opener.open(request, timeout=self.timeout) as response:
                raw = response.read()
        except urllib.error.HTTPError as error:
            body = error.read()
            status = error.code
            if 300 <= status < 400:
                raise PermanentError(
                    f"v2.0 answered {what} with a redirect (HTTP {status}). Redirects are not followed, "
                    "so nothing was sent to another address.") from None
            if status in (408, 425, 429) or status >= 500:
                raise TransientError(f"v2.0 answered {what} with HTTP {status}.", _retry_after(error.headers)) from None
            parsed = _json_or_none(body)
            if isinstance(parsed, dict) and "accepted" in parsed:
                return parsed  # an Ack that refuses (DUPLICATE, VALIDATION, UNKNOWN_RENEWAL)
            raise PermanentError(f"v2.0 refused {what} with HTTP {status}.") from None
        except (urllib.error.URLError, HTTPException, OSError) as error:  # timeouts, refused or dropped connections
            raise TransientError(f"v2.0 did not answer {what} ({type(error).__name__}).") from None
        parsed = _json_or_none(raw)
        if not isinstance(parsed, dict):
            return {"_unreadable_answer": True}  # fails the Ack check: kept pending, never assumed stored
        return parsed

    def fetch_page(self, due_from: date, due_to: date, cursor: str | None, limit: int) -> dict[str, Any]:
        query = {"due_from": due_from.isoformat(), "due_to": due_to.isoformat(), "limit": str(int(limit))}
        if cursor is not None:
            query["cursor"] = cursor
        url = f"{self.base_url}{self.paths['fetch']}?{urllib.parse.urlencode(query)}"
        answer = self._call(urllib.request.Request(url, headers=self._headers(), method="GET"), "the renewals due")
        if answer.get("_unreadable_answer"):
            raise PermanentError("v2.0 answered the renewals due with something that is not JSON.")
        return answer

    def send(self, kind: str, payload: dict[str, Any], idempotency_key: str) -> dict[str, Any]:
        if kind not in ("status", "renewed_policy"):
            raise PermanentError(f"Unknown push kind {kind!r}.")
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        headers = self._headers({"Content-Type": "application/json", "Idempotency-Key": idempotency_key})
        request = urllib.request.Request(f"{self.base_url}{self.paths[kind]}", data=body, headers=headers, method="POST")
        return self._call(request, f"the {kind.replace('_', ' ')} push")


def _json_or_none(raw: bytes) -> Any:
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None


# --------------------------------------------------------------------------
# Webhook: v2.0 calls us; we call their address
# --------------------------------------------------------------------------


def sign(secret: str, timestamp: str, body: bytes) -> str:
    """The signature v2.0 puts on a delivery: ``sha256=`` HMAC of ``<timestamp>.<body>``."""
    digest = hmac.new(secret.encode("utf-8"), timestamp.encode("utf-8") + b"." + body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


class WebhookInbox:
    """Receives v2.0's deliveries of renewals due. Mount ``receive`` on an address of ours.

    Headers: ``X-V2-Timestamp`` (ISO date-time with offset), ``X-V2-Signature`` (see ``sign``) and
    ``X-V2-Delivery`` (unique per delivery). The secret is read from ``secret_env`` at each delivery; with no
    secret set every delivery is refused. A delivery older than ``max_age_seconds`` is refused (replay), and a
    repeated delivery id is answered as a duplicate and stored once. Each record is checked strictly: good ones
    are kept (the newest copy of a renewal wins), bad ones are listed in the answer and in ``rejected``.
    """

    def __init__(self, *, secret_env: str = WEBHOOK_SECRET_ENV, max_age_seconds: int = 300) -> None:
        self.secret_env = secret_env
        self.max_age_seconds = max_age_seconds
        self.deliveries: list[str] = []
        self.rejected: list[dict[str, Any]] = []
        self._items: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()

    def receive(self, headers: Mapping[str, str], raw_body: bytes) -> tuple[int, dict[str, Any]]:
        """Handle one delivery. Returns (HTTP status, JSON answer). Never repeats a value from the body."""
        lowered = {str(key).lower(): str(value) for key, value in headers.items()}
        secret = os.environ.get(self.secret_env)
        timestamp = lowered.get("x-v2-timestamp", "")
        signature = lowered.get("x-v2-signature", "")
        delivery = lowered.get("x-v2-delivery", "")
        if not secret or not timestamp or not signature:
            return 401, {"error": "The delivery is not signed, or this receiver has no secret set."}
        if not hmac.compare_digest(sign(secret, timestamp, raw_body), signature):
            return 401, {"error": "The signature does not match."}
        try:
            sent_at = datetime.fromisoformat(timestamp)
            if sent_at.utcoffset() is None:
                raise ValueError
        except ValueError:
            return 401, {"error": "The timestamp is not an ISO date-time with an offset."}
        if abs((clock.now() - sent_at).total_seconds()) > self.max_age_seconds:
            return 401, {"error": "The delivery is too old or from the future."}
        if not delivery:
            return 400, {"error": "X-V2-Delivery is missing."}
        body = _json_or_none(raw_body)
        if not isinstance(body, dict) or not isinstance(body.get("items"), list):
            return 400, {"error": "The body must be a JSON object with an items list."}
        with self._lock:
            if delivery in self.deliveries:
                return 200, {"duplicate": True, "accepted": 0, "rejected": [], "extra_fields": []}
            accepted, rejected, reports = 0, [], []
            for raw in body["items"]:
                report = validate.check_renewal_due(raw)
                if report.ok:
                    self._items[raw["renewal_id"]] = raw
                    reports.append(report)
                    accepted += 1
                else:
                    rejected.append(_rejection(raw, report))
            self.deliveries.append(delivery)
            self.rejected += rejected
        return 202, {"duplicate": False, "accepted": accepted, "rejected": rejected,
                     "extra_fields": validate.list_paths(reports)}

    def items(self) -> list[dict[str, Any]]:
        with self._lock:
            return [json.loads(json.dumps(item)) for item in self._items.values()]


class WebhookTransport:
    """IN from a ``WebhookInbox``; OUT over HTTP to v2.0's own address (``outbound``)."""

    name = "webhook"

    def __init__(self, inbox: WebhookInbox, *, outbound: HttpTransport | None = None) -> None:
        self.inbox = inbox
        self.outbound = outbound

    def fetch_page(self, due_from: date, due_to: date, cursor: str | None, limit: int) -> dict[str, Any]:
        return _page_of(self.inbox.items(), due_from, due_to, cursor, limit)

    def send(self, kind: str, payload: dict[str, Any], idempotency_key: str) -> dict[str, Any]:
        if self.outbound is None:
            raise PermanentError("No outbound address is set for v2.0, so the push cannot be sent.")
        return self.outbound.send(kind, payload, idempotency_key)


# --------------------------------------------------------------------------
# Scheduled file
# --------------------------------------------------------------------------


class FileTransport:
    """IN: every ``renewals_due_<YYYYMMDD>.json`` in ``inbound_dir`` (``{"items": [...]}``); a later file wins
    for a renewal sent twice, and a file still being written (any other name, such as ``.part``) is not read.

    OUT: one JSON line per push in ``outbound_dir/v2_out_<YYYYMMDD>.jsonl``. The files themselves are the
    ledger: a key already written is answered DUPLICATE and not written again. The Ack means "written to the
    file"; v2.0's own answers come back in ``v2_acks_<YYYYMMDD>.json`` and are read with ``read_acks()``.
    """

    name = "file"

    def __init__(self, inbound_dir: Path | str, outbound_dir: Path | str) -> None:
        self.inbound_dir = Path(inbound_dir)
        self.outbound_dir = Path(outbound_dir)
        self._lock = threading.Lock()

    def _read_json(self, path: Path) -> Any:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, ValueError):
            raise PermanentError(f"The file {path.name} could not be read as JSON; nothing from it was used.") from None

    def fetch_page(self, due_from: date, due_to: date, cursor: str | None, limit: int) -> dict[str, Any]:
        merged: dict[str, Any] = {}
        unnamed: list[Any] = []
        for path in sorted(self.inbound_dir.glob(INBOUND_GLOB)) if self.inbound_dir.is_dir() else []:
            document = self._read_json(path)
            if not isinstance(document, dict) or not isinstance(document.get("items"), list):
                raise PermanentError(f"The file {path.name} has no items list; nothing from it was used.")
            for item in document["items"]:
                key = item.get("renewal_id") if isinstance(item, dict) else None
                if isinstance(key, str) and key:
                    merged[key] = item
                else:
                    unnamed.append(item)
        return _page_of(list(merged.values()) + unnamed, due_from, due_to, cursor, limit)

    def _outbound_files(self) -> list[Path]:
        return sorted(self.outbound_dir.glob(f"{OUTBOUND_PREFIX}*.jsonl")) if self.outbound_dir.is_dir() else []

    def _written_keys(self) -> set[str]:
        """The keys of every complete, readable line. Raises OSError when a file cannot be read.

        Each line is decoded on its own, so a line torn by a crash (cut mid-write, perhaps inside a multi-byte
        character) is skipped and never stops the rest: its key was never confirmed, so it is written again.
        """
        keys: set[str] = set()
        for path in self._outbound_files():
            for raw in path.read_bytes().split(b"\n"):
                if not raw.strip():
                    continue
                try:
                    keys.add(json.loads(raw.decode("utf-8"))["idempotency_key"])
                except (UnicodeDecodeError, ValueError, KeyError, TypeError):
                    continue  # a torn line from a crash
        return keys

    def send(self, kind: str, payload: dict[str, Any], idempotency_key: str) -> dict[str, Any]:
        now = clock.now().replace(microsecond=0)
        day = now.strftime("%Y%m%d")
        with self._lock:
            try:
                if idempotency_key in self._written_keys():
                    return {"accepted": False, "code": "DUPLICATE",
                            "message": "This idempotency key is already in an outbound file. Nothing was written again."}
                self.outbound_dir.mkdir(parents=True, exist_ok=True)
                path = self.outbound_dir / f"{OUTBOUND_PREFIX}{day}.jsonl"
                line = json.dumps({"kind": kind, "idempotency_key": idempotency_key, "written_at": clock.iso(now),
                                   "payload": payload}, ensure_ascii=False, separators=(",", ":"))
                data = line.encode("utf-8") + b"\n"
                with path.open("ab") as handle:
                    if handle.tell() > 0:
                        with path.open("rb") as reader:
                            reader.seek(-1, os.SEEK_END)
                            if reader.read(1) != b"\n":
                                data = b"\n" + data  # close off a torn last line so this one stands alone
                    handle.write(data)
                    handle.flush()
                    os.fsync(handle.fileno())
                number = path.read_bytes().count(b"\n")
            except OSError as error:
                raise TransientError(f"The outbound file could not be read or written ({type(error).__name__}).") from None
        return {"accepted": True, "v2_reference": f"FILE-{day}-{number:06d}", "received_at": clock.iso(now)}

    def read_acks(self) -> dict[str, Ack]:
        """v2.0's answers from the ack files, by idempotency key. A line that breaks the contract is skipped."""
        acks: dict[str, Ack] = {}
        for path in sorted(self.inbound_dir.glob(ACK_GLOB)) if self.inbound_dir.is_dir() else []:
            document = self._read_json(path)
            for entry in document.get("acks", []) if isinstance(document, dict) else []:
                if not isinstance(entry, dict) or not isinstance(entry.get("idempotency_key"), str):
                    continue
                raw = {key: value for key, value in entry.items() if key != "idempotency_key"}
                if validate.check_ack(raw).ok:
                    acks[entry["idempotency_key"]] = Ack.model_validate(raw)
        return acks


# --------------------------------------------------------------------------
# The client
# --------------------------------------------------------------------------


def _rejection(raw: Any, report: validate.Report) -> dict[str, Any]:
    renewal_id = raw.get("renewal_id") if isinstance(raw, dict) else None
    return {"renewal_id": renewal_id if isinstance(renewal_id, str) else None, "problems": report.problem_list()}


_PUSH = {
    "status": (StatusUpdate, "v2_status_pushed"),
    "renewed_policy": (RenewedPolicy, "v2_policy_pushed"),
}


class V2Client:
    """``PlatformAdapter`` over a ``Transport``. Pushes take ``conn`` and never commit."""

    def __init__(self, transport: Transport, *, policy: RetryPolicy | None = None,
                 clock: RetryClock | None = None) -> None:
        self.transport = transport
        self.policy = policy or RetryPolicy()
        self.clock = clock or SystemClock()

    @property
    def name(self) -> str:
        return getattr(self.transport, "name", type(self.transport).__name__)

    # ------------------------------------------------------------ retry

    def _with_retry(self, what: str, call: Callable[[], Any]) -> tuple[Any, int]:
        """Run ``call`` until it works, a permanent error, or the attempts or the time budget run out."""
        started = self.clock.monotonic()
        attempt = 0
        while True:
            attempt += 1
            try:
                return call(), attempt
            except TransientError as error:
                if attempt >= self.policy.max_attempts:
                    raise V2Unavailable(f"{what}: v2.0 did not answer after {attempt} attempts.", attempt) from None
                wait = self.policy.delay(attempt, error.retry_after)
                if self.clock.monotonic() - started + wait > self.policy.max_total_seconds:
                    raise V2Unavailable(f"{what}: the retry time budget ran out after {attempt} attempts.", attempt) from None
                log.info("%s: attempt %s failed (%s); waiting %.1f s.", what, attempt, error, wait)
                self.clock.sleep(wait)

    # ------------------------------------------------------------ IN

    def fetch_renewals_due(self, due_from: date, due_to: date, cursor: str | None = None,
                           limit: int = 200) -> dict[str, Any]:
        """One page: ``items`` (valid ``RenewalDue``), ``next_cursor``, plus what the strict check found:
        ``rejected`` ([{renewal_id, problems: [{path, code}]}]), ``extra_fields`` (sorted dotted paths) and
        ``extra_fields_by_renewal``. Raises ``ContractError`` when the page itself breaks the contract and
        ``V2Unavailable`` when v2.0 does not answer.
        """
        raw, _attempts = self._with_retry(
            "fetch_renewals_due", lambda: self.transport.fetch_page(due_from, due_to, cursor, limit)
        )
        page_report = validate.check_page(raw)
        if not page_report.ok:
            raise ContractError(page_report)
        items: list[RenewalDue] = []
        rejected: list[dict[str, Any]] = []
        extras: dict[str, list[str]] = {}
        for item in raw["items"]:
            try:
                record, report = validate.parse_renewal_due(item)
            except ContractError as error:
                rejected.append(_rejection(item, error.report))
                continue
            items.append(record)
            if report.extra_fields:
                extras[record.renewal_id] = report.extra_fields
        if rejected:
            log.warning("v2.0 sent %s record(s) that break the contract; they were set aside: %s",
                        len(rejected), [entry["renewal_id"] for entry in rejected])
        return {
            "items": items,
            "next_cursor": raw.get("next_cursor"),
            "rejected": rejected,
            # Fields on the page itself are listed too, as "page.<name>", apart from those inside a record.
            "extra_fields": sorted({path for paths in extras.values() for path in paths}
                                   | {f"page.{path}" for path in page_report.extra_fields}),
            "extra_fields_by_renewal": extras,
        }

    # ------------------------------------------------------------ OUT

    def push_status(self, conn: sqlite3.Connection, update: StatusUpdate | dict[str, Any]) -> Ack:
        """Send one status: checked, ledgered, retried, never twice. Never commits."""
        return self._push(conn, "status", update)

    def push_renewed_policy(self, conn: sqlite3.Connection, policy: RenewedPolicy | dict[str, Any]) -> Ack:
        """Send the renewed policy: checked, ledgered, retried, never twice. Never commits."""
        return self._push(conn, "renewed_policy", policy)

    def _push(self, conn: sqlite3.Connection, kind: str, payload: Any) -> Ack:
        data = payload.model_dump(mode="json") if isinstance(payload, BaseModel) else payload
        report = validate.CHECKS[kind](data)
        if not report.ok:
            return Ack(accepted=False, code="VALIDATION", message=report.summary() + " Nothing was sent.")
        key, v2_id = data["idempotency_key"], data["renewal_id"]
        renewal = conn.execute("SELECT id FROM renewals WHERE v2_renewal_id = ?", (v2_id,)).fetchone()
        if renewal is None:
            return Ack(accepted=False, code="UNKNOWN_RENEWAL",
                       message="No renewal with this reference is in our book. Nothing was sent.")
        row = conn.execute("SELECT id, kind, payload, ack FROM v2_outbox WHERE idempotency_key = ?", (key,)).fetchone()
        if row is not None:
            if row["kind"] != kind or db.from_json(row["payload"], None) != data:
                return Ack(accepted=False, code="VALIDATION",
                           message="This idempotency_key was already used for a different payload. Nothing was sent.")
            settled = db.from_json(row["ack"], None)
            if settled is not None:
                if settled.get("accepted"):
                    return Ack(accepted=True, code="DUPLICATE", v2_reference=settled.get("v2_reference"),
                               received_at=settled.get("received_at"),
                               message="Already delivered to v2.0 with this idempotency key. Nothing was sent again.")
                return Ack.model_validate(settled)  # a settled refusal is not sent again automatically
            outbox_id = int(row["id"])
        else:
            outbox_id = int(conn.execute(
                "INSERT INTO v2_outbox (kind, renewal_id, payload, idempotency_key, ack, at) VALUES (?, ?, ?, ?, NULL, ?)",
                (kind, renewal["id"], db.to_json(data), key, clock.iso()),
            ).lastrowid)
        return self._deliver(conn, outbox_id, int(renewal["id"]), kind, data)

    def _settle(self, conn: sqlite3.Connection, outbox_id: int, ack: Ack) -> None:
        conn.execute("UPDATE v2_outbox SET ack = ? WHERE id = ?", (db.to_json(ack.model_dump(mode="json")), outbox_id))

    def _deliver(self, conn: sqlite3.Connection, outbox_id: int, renewal_id: int, kind: str,
                 data: dict[str, Any]) -> Ack:
        key = data["idempotency_key"]
        try:
            raw, attempts = self._with_retry(f"push {kind}", lambda: self.transport.send(kind, data, key))
        except V2Unavailable as error:
            return Ack(accepted=False, message=(
                f"v2.0 did not answer after {error.attempts} attempt(s). The push is kept in the outbox; "
                "retry_pending() sends it again with the same idempotency key."))
        except PermanentError as error:
            ack = Ack(accepted=False, message=f"{error} Not retried.")
            self._settle(conn, outbox_id, ack)
            return ack
        ack_report = validate.check_ack(raw)
        if not ack_report.ok:
            return Ack(accepted=False, message=(
                f"{ack_report.summary()} Not known to be stored, so the push is kept in the outbox "
                "for retry_pending() with the same idempotency key."))
        ack = Ack.model_validate(raw)
        if not ack.accepted and ack.code == "DUPLICATE":
            ack = Ack(accepted=True, code="DUPLICATE", v2_reference=ack.v2_reference, received_at=ack.received_at,
                      message="v2.0 already had this idempotency key (an earlier attempt got through). Stored once.")
        self._settle(conn, outbox_id, ack)
        if ack.accepted:
            detail: dict[str, Any] = {"idempotency_key": key, "v2_reference": ack.v2_reference,
                                      "attempts": attempts, "transport": self.name}
            if ack.code == "DUPLICATE":
                detail["duplicate"] = True
            if kind == "status":
                detail["event"] = data["event"]
            else:
                detail["policy_number"] = data["new_policy"]["policy_number"]
            audit.record(conn, renewal_id, "v2_adapter", _PUSH[kind][1], detail)
        return ack

    def retry_pending(self, conn: sqlite3.Connection, limit: int = 100) -> list[tuple[str, Ack]]:
        """Send again every outbox row with no answer yet, oldest first, each with its own key. Never commits.

        Rows already answered (accepted or refused) are never sent again.
        """
        rows = conn.execute(
            "SELECT id, renewal_id, kind, payload, idempotency_key FROM v2_outbox WHERE ack IS NULL ORDER BY id LIMIT ?",
            (int(limit),),
        ).fetchall()
        results = []
        for row in rows:
            data = db.from_json(row["payload"], {})
            results.append((row["idempotency_key"], self._deliver(conn, int(row["id"]), int(row["renewal_id"]),
                                                                  row["kind"], data)))
        return results


# --------------------------------------------------------------------------
# Choosing a transport from the environment (names only)
# --------------------------------------------------------------------------


def _need(env: Mapping[str, str], name: str) -> str:
    value = (env.get(name) or "").strip()
    if not value:
        raise ValueError(f"{name} must be set for this transport.")
    return value


def transport_from_env(env: Mapping[str, str] | None = None) -> Transport | None:
    """The transport named by ``RENEWALS_V2_TRANSPORT``, or None for the demo's mock (unset or ``mock``)."""
    env = os.environ if env is None else env
    choice = (env.get(TRANSPORT_ENV) or "").strip().lower()
    timeout = float(env.get(TIMEOUT_ENV) or 10)
    if choice in ("", "mock"):
        return None
    if choice == "http":
        return HttpTransport(_need(env, BASE_URL_ENV), timeout=timeout)
    if choice == "webhook":
        return WebhookTransport(WebhookInbox(), outbound=HttpTransport(_need(env, OUTBOUND_URL_ENV), timeout=timeout))
    if choice == "file":
        return FileTransport(_need(env, FILE_IN_ENV), _need(env, FILE_OUT_ENV))
    raise ValueError(f"{TRANSPORT_ENV} must be one of mock, http, webhook, file.")


def client_from_env(env: Mapping[str, str] | None = None) -> V2Client | None:
    """A ``V2Client`` for the transport named in the environment, or None to keep the mock."""
    env = os.environ if env is None else env
    transport = transport_from_env(env)
    if transport is None:
        return None
    policy = RetryPolicy(max_attempts=int(env.get(MAX_ATTEMPTS_ENV) or 4),
                         base_delay=float(env.get(BASE_DELAY_ENV) or 1.0))
    return V2Client(transport, policy=policy)


__all__ = [
    "API_TOKEN_ENV", "BASE_URL_ENV", "ContractError", "FileTransport", "HttpTransport", "PermanentError",
    "RetryClock", "RetryPolicy", "SystemClock", "TRANSPORT_ENV", "Transport", "TransientError", "V2Client",
    "V2Unavailable", "WEBHOOK_SECRET_ENV", "WebhookInbox", "WebhookTransport", "check_local_url", "client_from_env",
    "no_proxy_opener", "parse_retry_after",
    "sign", "transport_from_env",
]
