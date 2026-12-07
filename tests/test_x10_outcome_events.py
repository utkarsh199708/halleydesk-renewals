"""X-10 (RR-155): Ria Renewals reports outcome events to the Halley Desk collector. Off by default.

A stand-in collector runs inside the test process (a small HTTP server on this machine). It checks
every event it is sent against the rules of contract version 1.0, written out here a second time on
purpose: the product's own checks in ``app/hd_events/contract.py`` are not used to judge the product.

Every key, secret and credential here is a throwaway value made up when the test starts. Nothing
reaches the network: the only address used is this machine.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import secrets
import socket
import threading
import time
import uuid
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import urlparse

import httpx
import pytest
from fastapi.testclient import TestClient

from app import clock, db, hd_events, tenancy
from app.config import ConfigError, check_startable
from app.engine import conversation, reminders
from app.hd_events import contract, outbox, sender, settings
from app.models import RenewalDue
from app.storage import dialect
from app.v2 import importer

ROOT = Path(__file__).resolve().parent.parent
TENANT = "demo-motors"
ROHAN_POLICY = "DEMO-HDFC_ERGO-2025-100101"
ROHAN_REF = "V2-RNW-000001"

# ==========================================================================================================
# The stand-in collector: contract version 1.0, written out independently of the product
# ==========================================================================================================

_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_STAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})$")
_TENANT = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")
_RULE_CODE = re.compile(r"^[A-Za-z0-9._:-]+$")
_ENVELOPE = ("event_id", "event_name", "schema_version", "tenant_id", "product", "occurred_at", "data")


def _key(value: Any) -> bool:
    return isinstance(value, str) and bool(_HEX64.match(value))


def _day(value: Any) -> bool:
    if not isinstance(value, str) or not _DAY.match(value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _stamp(value: Any) -> bool:
    if not isinstance(value, str) or not _STAMP.match(value):
        return False
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return True


def _flag(value: Any) -> bool:
    return value is True or value is False


def _whole(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _rupees(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        return False
    return abs(value * 100 - round(value * 100)) < 1e-9


def _among(*allowed: str):
    return lambda value: isinstance(value, str) and value in allowed


def _rule_code(value: Any) -> bool:
    return isinstance(value, str) and bool(_RULE_CODE.match(value)) and len(value) <= 40


# event name -> {field: (required, check)}
_RULES: dict[str, dict[str, tuple[bool, Any]]] = {
    "renewal.assigned": {
        "policy_key": (True, _key), "end_date": (True, _day), "group": (True, _among("ria", "holdout")),
        "assignment_rule_version": (True, _rule_code),
    },
    "renewal.contacted": {"policy_key": (True, _key), "channel": (True, _among("whatsapp"))},
    "renewal.completed": {
        "policy_key": (True, _key), "closed_by": (True, _among("whatsapp", "voice", "customer_process")),
        "completed_at": (True, _stamp), "basis": (True, _among("issued", "paid")), "person_involved": (True, _flag),
        "net_premium_inr": (False, _rupees), "total_premium_inr": (False, _rupees),
        "days_after_end_date": (False, lambda value: _whole(value) and -400 <= value <= 400),
        "payment_confirmed_by": (False, _among("gateway", "insurer", "staff")),
    },
    "renewal.closed": {
        "policy_key": (True, _key),
        "reason": (True, _among("opted_out", "sold", "renewed_elsewhere", "not_interested", "wrong_person",
                                "handed_to_person")),
    },
    "renewal.reversed": {
        "policy_key": (True, _key), "reason": (True, _among("cancelled", "refunded", "recorded_in_error")),
    },
    "case.finished": {
        "case_key": (True, _key), "case_type": (True, _among("renewal_followup")), "finished_at": (True, _stamp),
        "outcome": (True, _among("done", "rejected", "closed")), "person_involved": (True, _flag),
        "corrected": (True, _flag), "started_at": (False, _stamp),
    },
    "case.person_action": {
        "case_key": (True, _key),
        "action": (True, _among("takeover", "correction", "approval", "manual_message")),
        "actor_role": (True, _among("administrator", "operations", "finance", "compliance", "dealer", "read-only")),
    },
    "case.reopened": {
        "case_key": (True, _key), "reason": (True, _among("correction", "complaint", "error_found", "other")),
    },
}


def judge(raw: bytes) -> list[dict[str, str]]:
    """What the collector refuses in one posted body: a list of ``{field, problem}``. Empty means accepted."""
    if len(raw) > 16 * 1024:
        return [{"field": "event", "problem": "larger than 16 KB"}]
    try:
        event = json.loads(raw)
    except ValueError:
        return [{"field": "event", "problem": "not JSON"}]
    if not isinstance(event, dict):
        return [{"field": "event", "problem": "not an object"}]
    wrong: list[dict[str, str]] = []

    def bad(field: str, problem: str) -> None:
        wrong.append({"field": field, "problem": problem})

    for name in _ENVELOPE:
        if name not in event:
            bad(name, "required")
    for name in event:
        if name not in _ENVELOPE:
            bad(name, "unknown field")
    try:
        parsed = uuid.UUID(str(event.get("event_id")))
        if str(parsed) != event.get("event_id"):
            bad("event_id", "not a UUID in its usual form")
    except ValueError:
        bad("event_id", "not a UUID")
    if event.get("schema_version") != "1.0":
        bad("schema_version", "must be 1.0")
    if not isinstance(event.get("tenant_id"), str) or not _TENANT.match(event["tenant_id"]):
        bad("tenant_id", "not a tenant id")
    if event.get("product") != "renewals":
        bad("product", "must be renewals")
    if not _stamp(event.get("occurred_at")):
        bad("occurred_at", "not a date and time with an offset")
    rules = _RULES.get(event.get("event_name"))
    if rules is None:
        bad("event_name", "not an event of this product")
    data = event.get("data")
    if not isinstance(data, dict):
        bad("data", "not an object")
    elif rules is not None:
        for field, (required, check) in rules.items():
            if field not in data:
                if required:
                    bad(f"data.{field}", "required")
            elif not check(data[field]):
                bad(f"data.{field}", "wrong value")
        for field in data:
            if field not in rules:
                bad(f"data.{field}", "unknown field")
    return wrong


class Collector:
    """The stand-in collector. ``mode`` is ``ok`` (judge each event), an answer code to give to
    everything, ``slow`` (wait ``delay`` seconds, then judge) or ``redirect`` (send the caller elsewhere).
    ``during``, when set, is called on the collector's own thread for every call, before it answers:
    while the product is waiting for that answer."""

    def __init__(self) -> None:
        self.credential = secrets.token_hex(24)
        self.mode: Any = "ok"
        self.delay = 1.5
        self.hits = 0
        self.bodies: list[bytes] = []
        self.answers: list[int] = []
        self.accepted: list[dict[str, Any]] = []
        self.refusals: list[list[dict[str, str]]] = []
        self.followed_redirects = 0
        self.during: Any = None
        self._stored: dict[str, str] = {}
        self._lock = threading.Lock()
        self._server: ThreadingHTTPServer | None = None

    # the collector's own logic
    def answer(self, path: str, authorization: str | None, raw: bytes) -> tuple[int, dict[str, Any], dict[str, str]]:
        with self._lock:
            self.hits += 1
            self.bodies.append(raw)
            mode = self.mode
        if self.during is not None:
            self.during()
        if mode == "slow":
            time.sleep(self.delay)
        if path == "/elsewhere":
            with self._lock:
                self.followed_redirects += 1
            return 201, {}, {}
        if mode == "redirect":
            return 307, {}, {"Location": "/elsewhere"}
        if isinstance(mode, int):
            if mode == 422:  # an answer that also echoes a value: the product must keep the field names only
                return 422, {"problems": [{"field": "data.end_date", "problem": "not a date", "value": "ECHOED-VALUE"}]}, {}
            return mode, {"detail": "stand-in answer"}, {}
        if path != "/v1/events":
            return 404, {}, {}
        if authorization != f"Bearer {self.credential}":
            return 401, {"detail": "wrong credential"}, {}
        wrong = judge(raw)
        if wrong:
            with self._lock:
                self.refusals.append(wrong)
            return 422, {"problems": wrong}, {}
        event = json.loads(raw)
        canonical = json.dumps(event, sort_keys=True)
        with self._lock:
            known = self._stored.get(event["event_id"])
            if known is None:
                self._stored[event["event_id"]] = canonical
                self.accepted.append(event)
                return 201, {"status": "accepted"}, {}
        return (200, {"status": "duplicate"}, {}) if known == canonical else (409, {"detail": "same id, different content"}, {})

    # the HTTP server around it
    def start(self) -> str:
        collector = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802 - the name http.server asks for
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                code, body, headers = collector.answer(self.path, self.headers.get("Authorization"), raw)
                with collector._lock:
                    collector.answers.append(code)
                payload = json.dumps(body).encode("utf-8")
                try:
                    self.send_response(code)
                    for name, value in headers.items():
                        self.send_header(name, value)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                except OSError:
                    pass  # the caller gave up waiting (the slow case)

            def log_message(self, *args: Any) -> None:
                pass

        class Quiet(ThreadingHTTPServer):
            daemon_threads = True

            def handle_error(self, request: Any, client_address: Any) -> None:
                pass

        self._server = Quiet(("127.0.0.1", 0), Handler)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return f"http://127.0.0.1:{self._server.server_address[1]}"

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()

    def names(self, **match: Any) -> list[str]:
        """The names of the accepted events, in the order they arrived, whose ``data`` holds ``match``."""
        return [e["event_name"] for e in self.accepted if all(e["data"].get(k) == v for k, v in match.items())]

    def one(self, name: str, **match: Any) -> dict[str, Any]:
        found = [e for e in self.accepted
                 if e["event_name"] == name and all(e["data"].get(k) == v for k, v in match.items())]
        assert len(found) == 1, f"expected one {name} with {match}, found {len(found)}"
        return found[0]


# ==========================================================================================================
# Fixtures and helpers
# ==========================================================================================================


@pytest.fixture(autouse=True)
def _clean_slate(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """No HD_EVENTS setting leaks in from outside, and this machine is never reached through a proxy."""
    import os

    for name in list(os.environ):
        if name.startswith("HD_EVENTS"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")
    settings.forget_logged()
    hd_events._holdout_cache.clear()
    yield
    hd_events._holdout_cache.clear()


@pytest.fixture
def collector() -> Iterator[Collector]:
    stand_in = Collector()
    stand_in.url = stand_in.start()  # type: ignore[attr-defined]
    yield stand_in
    stand_in.stop()


@pytest.fixture
def hash_secret() -> str:
    return secrets.token_hex(24)


@pytest.fixture
def events_on(monkeypatch: pytest.MonkeyPatch, collector: Collector, hash_secret: str) -> Collector:
    """HD_EVENTS on, pointed at the stand-in collector, with a hash secret for the demo tenant only."""
    monkeypatch.setenv("HD_EVENTS", "on")
    monkeypatch.setenv("HD_EVENTS_URL", collector.url)  # type: ignore[attr-defined]
    monkeypatch.setenv("HD_EVENTS_KEY", collector.credential)
    monkeypatch.setenv("HD_EVENTS_HASH_SECRET_DEMO_MOTORS", hash_secret)
    return collector


@pytest.fixture
def no_background_sender(monkeypatch: pytest.MonkeyPatch) -> None:
    """The web app's own sending loop stays off, so a test decides when the outbox is sent."""
    monkeypatch.setattr(sender.Runner, "start", lambda self: None)


def keyed(secret: str, identifier: str) -> str:
    """The contract's keyed hash, worked out here without the product's code."""
    plain = identifier.strip().upper().replace(" ", "").replace("-", "")
    return hmac.new(secret.encode(), plain.encode(), hashlib.sha256).hexdigest()


class Feed:
    """A platform feed of the records given, in one page."""

    def __init__(self, records: list[dict[str, Any]]) -> None:
        self.items = [RenewalDue.model_validate(record) for record in records]

    def fetch_renewals_due(self, due_from: date, due_to: date, cursor: Any = None, limit: int = 200) -> dict[str, Any]:
        return {"items": self.items, "next_cursor": None}


def import_records(conn: Any, records: list[dict[str, Any]]) -> list[int]:
    with db.transaction(conn):
        importer.import_due(conn, adapter=Feed(records))
    return [row["id"] for row in conn.execute("SELECT id FROM renewals ORDER BY id")]


def outbox_rows(conn: Any) -> list[dict[str, Any]]:
    if not outbox.has_tables(conn):
        return []
    return [dict(row) for row in conn.execute("SELECT * FROM hd_events_outbox ORDER BY id")]


def stored_events(conn: Any) -> list[dict[str, Any]]:
    return [json.loads(row["body"]) for row in outbox_rows(conn)]


def stored_names(conn: Any) -> list[str]:
    return [row["event_name"] for row in outbox_rows(conn)]


def inbound(client: TestClient, renewal_id: int, **body: Any) -> list[dict[str, Any]]:
    response = client.post(f"/api/sim/conversations/{renewal_id}/inbound", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def remind(client: TestClient, renewal_id: int) -> dict[str, Any]:
    """The next reminder from the console button: a person's action, reported as one."""
    response = client.post(f"/api/console/renewals/{renewal_id}/remind")
    assert response.status_code == 200, response.text
    return response.json()


def remind_as_scheduler(renewal_id: int) -> dict[str, Any]:
    """The next reminder, sent the way the scheduler sends it: no person is involved."""
    return reminders.send_reminder(renewal_id, "system").model_dump(mode="json")


def renew_on_the_phone(client: TestClient, renewal_id: int) -> None:
    """See the options, choose the current insurer, confirm and pay on the simulated page."""
    prices = inbound(client, renewal_id, kind="button", id="see_options", text="View policy details")
    rows = [row["id"] for message in prices if message["kind"] == "list" for row in message["body"].get("rows", [])]
    choose = next(row for row in rows if row.startswith("choose:"))
    clock.advance(seconds=30)
    inbound(client, renewal_id, kind="list", id=choose, text="Choose")
    clock.advance(seconds=30)
    link = next(m for m in inbound(client, renewal_id, kind="button", id="confirm_pay", text="Confirm and pay")
                if m["kind"] == "link_button")
    clock.advance(seconds=30)
    paid = client.post(urlparse(link["body"]["link_url"]).path + "/submit", data={"outcome": "paid"})
    assert paid.status_code in (200, 303), paid.text


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


# ==========================================================================================================
# The stand-in really checks
# ==========================================================================================================


def _good_event() -> dict[str, Any]:
    return {
        "event_id": str(uuid.uuid5(uuid.NAMESPACE_URL, "a test fact")), "event_name": "renewal.contacted",
        "schema_version": "1.0", "tenant_id": TENANT, "product": "renewals",
        "occurred_at": "2026-11-03T10:00:00+05:30", "data": {"policy_key": "ab" * 32, "channel": "whatsapp"},
    }


def test_the_stand_in_collector_follows_the_contract(collector: Collector) -> None:
    url = collector.url + "/v1/events"  # type: ignore[attr-defined]
    good = {"Authorization": f"Bearer {collector.credential}"}
    with httpx.Client() as http:
        assert http.post(url, json=_good_event(), headers={"Authorization": "Bearer wrong"}).status_code == 401
        assert http.post(url, json=_good_event(), headers=good).status_code == 201
        assert http.post(url, json=_good_event(), headers=good).status_code == 200  # same id, same content
        changed = {**_good_event(), "occurred_at": "2026-11-04T10:00:00+05:30"}
        assert http.post(url, json=changed, headers=good).status_code == 409  # same id, different content

        def refused(change: dict[str, Any], data: dict[str, Any] | None = None) -> list[str]:
            event = {**_good_event(), **change, "event_id": str(uuid.uuid4())}
            if data is not None:
                event["data"] = {**event["data"], **data}
            answer = http.post(url, json=event, headers=good)
            assert answer.status_code == 422, answer.text
            return [problem["field"] for problem in answer.json()["problems"]]

        assert refused({"owner_name": "a name"}) == ["owner_name"]  # unknown at the top level
        assert refused({}, {"mobile": "a number"}) == ["data.mobile"]  # unknown inside data
        assert refused({}, {"policy_key": ROHAN_POLICY}) == ["data.policy_key"]  # a raw policy number is no key
        assert refused({}, {"channel": "email"}) == ["data.channel"]
        assert refused({"occurred_at": "2026-11-03T10:00:00"}) == ["occurred_at"]  # no offset
        assert refused({"tenant_id": "Demo Motors"}) == ["tenant_id"]
        assert refused({"schema_version": "2.0"}) == ["schema_version"]
        assert sorted(refused({"event_name": "renewal.assigned"})) == [
            "data.assignment_rule_version", "data.channel", "data.end_date", "data.group"]
        big = {**_good_event(), "event_id": str(uuid.uuid4()), "data": {"policy_key": "ab" * 32, "channel": "x" * 17000}}
        assert http.post(url, json=big, headers=good).status_code == 422
    assert [e["event_name"] for e in collector.accepted] == ["renewal.contacted"]


# ==========================================================================================================
# Settings
# ==========================================================================================================


def test_events_are_off_by_default_and_nothing_is_checked(monkeypatch: pytest.MonkeyPatch) -> None:
    assert hd_events.enabled() is False
    check_startable()  # nothing set, nothing asked for
    monkeypatch.setenv("HD_EVENTS", "off")
    monkeypatch.setenv("HD_EVENTS_URL", "not even a web address")
    check_startable()
    assert hd_events.enabled() is False


def test_start_up_is_refused_on_a_missing_or_wrong_setting_and_no_value_is_shown(monkeypatch: pytest.MonkeyPatch) -> None:
    key, secret = secrets.token_hex(20), secrets.token_hex(20)
    short_key, short_secret = secrets.token_hex(8), secrets.token_hex(8)

    def refusal(**env: str) -> str:
        with monkeypatch.context() as patch:
            base = {"HD_EVENTS": "on", "HD_EVENTS_URL": "https://collector.halleydesk.example", "HD_EVENTS_KEY": key,
                    "HD_EVENTS_HASH_SECRET_DEMO_MOTORS": secret}
            for name, value in {**base, **env}.items():
                if value == "":
                    patch.delenv(name, raising=False)
                else:
                    patch.setenv(name, value)
            with pytest.raises(ConfigError) as caught:
                check_startable()
        text = str(caught.value)
        for value in (key, secret, short_key, short_secret, "user:pass", "plain.example"):
            assert value not in text
        return text

    with monkeypatch.context() as patch:  # the complete set starts
        for name, value in {"HD_EVENTS": "on", "HD_EVENTS_URL": "https://collector.halleydesk.example",
                            "HD_EVENTS_KEY": key, "HD_EVENTS_HASH_SECRET_DEMO_MOTORS": secret}.items():
            patch.setenv(name, value)
        check_startable()
        assert hd_events.enabled() is True

    assert "HD_EVENTS must be on or off" in refusal(HD_EVENTS="true")
    assert "HD_EVENTS_URL is not set" in refusal(HD_EVENTS_URL="")
    assert "HD_EVENTS_URL must start with https" in refusal(HD_EVENTS_URL="http://plain.example")
    assert "HD_EVENTS_URL" in refusal(HD_EVENTS_URL="https://user:pass" + "@" + "collector.halleydesk.example")
    assert "HD_EVENTS_KEY is not set" in refusal(HD_EVENTS_KEY="")
    assert "HD_EVENTS_KEY must be at least 32" in refusal(HD_EVENTS_KEY=short_key)
    assert "HD_EVENTS_HASH_SECRET_DEMO_MOTORS must be at least 32" in refusal(HD_EVENTS_HASH_SECRET_DEMO_MOTORS=short_secret)
    assert "RENEWALS_HOLDOUT_PERCENT" in refusal(RENEWALS_HOLDOUT_PERCENT="a fifth")
    assert "RENEWALS_HOLDOUT_PERCENT" in refusal(RENEWALS_HOLDOUT_PERCENT="101")

    with monkeypatch.context() as patch:  # the web app itself refuses to be built
        patch.setenv("HD_EVENTS", "on")
        from app.main import create_app

        with pytest.raises(ConfigError, match="HD_EVENTS_URL"):
            create_app(seed_on_start=False)


def test_start_up_is_refused_when_a_tenant_this_deployment_serves_has_no_hash_secret(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    key, secret = secrets.token_hex(20), secrets.token_hex(20)
    for name, value in {"HD_EVENTS": "on", "HD_EVENTS_URL": "https://collector.halleydesk.example", "HD_EVENTS_KEY": key}.items():
        monkeypatch.setenv(name, value)

    # Serving every tenant of the registry: the demo tenant has an hd_tenant_id, so its secret is needed.
    with pytest.raises(ConfigError) as caught:
        check_startable()
    text = str(caught.value)
    assert "HD_EVENTS_HASH_SECRET_DEMO_MOTORS is not set" in text and key not in text
    # The sample tenants with no hd_tenant_id of their own are not asked for one; they send only with a secret.
    monkeypatch.setenv("HD_EVENTS_HASH_SECRET_DEMO_MOTORS", secret)
    check_startable()

    # Pinned to one tenant: that tenant is the one it serves, so its secret is needed, and only its.
    monkeypatch.setenv("RENEWALS_TENANT_ID", "cedar-auto")
    monkeypatch.delenv("HD_EVENTS_HASH_SECRET_DEMO_MOTORS")
    with pytest.raises(ConfigError) as caught:
        check_startable()
    assert "HD_EVENTS_HASH_SECRET_CEDAR_AUTO is not set" in str(caught.value)
    assert secret not in str(caught.value) and key not in str(caught.value)
    monkeypatch.setenv("HD_EVENTS_HASH_SECRET_CEDAR_AUTO", secrets.token_hex(20))
    check_startable()  # the demo tenant is not served here, so its missing secret does not matter

    # Off, nothing is asked for.
    monkeypatch.delenv("HD_EVENTS_HASH_SECRET_CEDAR_AUTO")
    monkeypatch.setenv("HD_EVENTS", "off")
    check_startable()


def test_a_database_that_matches_no_configured_tenant_sends_nothing(
    conn: Any, events_on: Collector, renewal_record: Any
) -> None:
    (renewal_id,) = import_records(conn, [renewal_record()])
    assert stored_names(conn) == ["renewal.assigned"]
    conn.execute("PRAGMA application_id = 7")  # a file that belongs to no tenant this deployment knows
    assert hd_events._scope(conn) is None
    with db.transaction(conn):
        hd_events.on_policy_issued(conn, renewal_id, {"issued_at": clock.iso(), "premium": {"net": 10000, "total": 11800}})
        hd_events.on_opted_out(conn, renewal_id)
    assert stored_names(conn) == ["renewal.assigned"]  # skipped, safely: nothing written, nothing raised


def test_plain_http_is_allowed_on_this_machine_only(monkeypatch: pytest.MonkeyPatch) -> None:
    for good in ("http://localhost:8787", "http://127.0.0.1:8787/", "https://collector.halleydesk.example/"):
        monkeypatch.setenv("HD_EVENTS_URL", good)
        assert settings.events_url() == good.rstrip("/")
    for bad in ("http://collector.halleydesk.example", "ftp://localhost", "localhost:8787", "https://"):
        monkeypatch.setenv("HD_EVENTS_URL", bad)
        with pytest.raises(ConfigError):
            settings.events_url()


def test_the_secret_name_of_a_tenant_and_the_tenant_id_mapping() -> None:
    assert settings.hash_secret_name("demo-motors") == "HD_EVENTS_HASH_SECRET_DEMO_MOTORS"
    assert settings.hash_secret_name("cedar-auto") == "HD_EVENTS_HASH_SECRET_CEDAR_AUTO"
    assert settings.hd_tenant_id("demo") == "demo-motors"  # from app/data/tenants.json
    assert settings.hd_tenant_id("cedar-auto") == "cedar-auto"
    assert settings.hd_tenant_id("no-such-tenant") is None


# ==========================================================================================================
# Keys and ids
# ==========================================================================================================


def test_the_keyed_hash_follows_the_contract(hash_secret: str) -> None:
    assert contract.normalise("  demo-hdfc_ergo-2025 100101 ") == "DEMOHDFC_ERGO2025100101"
    expected = hmac.new(hash_secret.encode(), b"DEMOHDFC_ERGO2025100101", hashlib.sha256).hexdigest()
    for spelling in (ROHAN_POLICY, " demo-hdfc_ergo-2025-100101", "DEMO HDFC_ERGO 2025 100101"):
        assert contract.keyed_hash(hash_secret, spelling) == expected
    assert re.fullmatch(r"[0-9a-f]{64}", expected)
    assert contract.keyed_hash(hash_secret + "x", ROHAN_POLICY) != expected  # another tenant's secret, another key
    assert contract.keyed_hash(hash_secret, 100101) == contract.keyed_hash(hash_secret, "100101")


def test_the_same_fact_always_gets_the_same_event_id() -> None:
    first = contract.event_id(TENANT, "renewal.assigned", ROHAN_REF)
    assert first == contract.event_id(TENANT, "renewal.assigned", ROHAN_REF)
    assert uuid.UUID(first).version == 5
    assert first == str(uuid.uuid5(contract.NAMESPACE, f"{TENANT}|renewal.assigned|{ROHAN_REF}"))
    others = {contract.event_id(TENANT, "renewal.contacted", ROHAN_REF),
              contract.event_id(TENANT, "renewal.assigned", "V2-RNW-000002"),
              contract.event_id("cedar-auto", "renewal.assigned", ROHAN_REF)}
    assert len(others) == 3 and first not in others
    moment = datetime(2026, 11, 3, 10, 0, tzinfo=clock.IST)
    one = contract.build("renewal.contacted", TENANT, ROHAN_REF, moment, {"policy_key": "ab" * 32, "channel": "whatsapp"})
    two = contract.build("renewal.contacted", TENANT, ROHAN_REF, moment, {"policy_key": "ab" * 32, "channel": "whatsapp"})
    assert one == two and contract.encode(one) == contract.encode(two)
    assert one["occurred_at"] == "2026-11-03T10:00:00+05:30" and contract.problems(one) == []


def test_the_products_own_check_names_the_fields_it_would_not_send() -> None:
    moment = datetime(2026, 11, 3, 10, 0, tzinfo=clock.IST)
    event = contract.build("renewal.assigned", TENANT, ROHAN_REF, moment,
                           {"policy_key": ROHAN_POLICY, "end_date": "25 Dec 2026", "group": "ria", "owner": "x"})
    assert contract.problems(event) == ["data.assignment_rule_version", "data.end_date", "data.owner", "data.policy_key"]
    huge = contract.build("renewal.contacted", TENANT, ROHAN_REF, moment, {"policy_key": "ab" * 32, "channel": "whatsapp"})
    huge["data"]["policy_key"] = "ab" * 9000
    assert contract.problems(huge) == ["data.policy_key"]
    assert judge(contract.encode(huge)) != []


# ==========================================================================================================
# Off: exactly as before
# ==========================================================================================================


def test_with_events_off_nothing_is_written_and_nothing_is_sent(
    client: TestClient, conn: Any, collector: Collector, monkeypatch: pytest.MonkeyPatch, hash_secret: str
) -> None:
    # Everything but the switch is set, so only the switch keeps the product quiet.
    monkeypatch.setenv("HD_EVENTS_URL", collector.url)  # type: ignore[attr-defined]
    monkeypatch.setenv("HD_EVENTS_KEY", collector.credential)
    monkeypatch.setenv("HD_EVENTS_HASH_SECRET_DEMO_MOTORS", hash_secret)
    monkeypatch.setenv("RENEWALS_HOLDOUT_PERCENT", "100")

    def no_client(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("no HTTP client may be made while events are off")

    monkeypatch.setattr(sender, "new_client", no_client)
    assert client.app.state.hd_events_sender is None  # the sending loop was never started

    summary = client.post("/api/demo/reset").json()
    assert summary["renewals"] == 60
    rohan = conn.execute("SELECT id FROM renewals WHERE v2_renewal_id = ?", (ROHAN_REF,)).fetchone()["id"]
    assert remind(client, rohan)["sent"] is True  # the hold-out percent means nothing while events are off
    renew_on_the_phone(client, rohan)
    assert conn.execute("SELECT state FROM renewals WHERE id = ?", (rohan,)).fetchone()["state"] == "issued"
    takeover = client.post(f"/api/console/conversations/{rohan}/takeover").json()
    assert takeover["ok"] is True

    tables = {row["name"] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert not any(name.startswith("hd_") for name in tables)
    assert sender.send_all() == {"delivered": 0, "failed": 0, "retry": 0}
    assert sender.send_due() == {"delivered": 0, "failed": 0, "retry": 0}
    assert collector.hits == 0
    row = dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (rohan,)).fetchone())
    assert hd_events.holdout_reason(row) is None and hd_events.holdout_reason(row, conn) is None
    assert hd_events.record_outside_renewal(
        conn, rohan, closed_by="voice", completed_at=clock.now(), person_involved=True) is False


# ==========================================================================================================
# A demo run
# ==========================================================================================================


def _feed_strings() -> set[str]:
    """Every name, phone number, email, registration, policy number and platform reference of the sample feed."""
    found: set[str] = set()
    for item in json.loads((ROOT / "app" / "data" / "v2_renewals_due.json").read_text(encoding="utf-8"))["items"]:
        found |= {item["renewal_id"], item["policy"]["policy_number"], item["vehicle"]["registration_number"],
                  item["customer"]["full_name"], item["customer"]["mobile_e164"], item["customer"]["customer_id"]}
        if item["customer"].get("email"):
            found.add(item["customer"]["email"])
    return {text for text in found if text}


def test_a_demo_run_produces_the_expected_events_in_order(
    client: TestClient, conn: Any, events_on: Collector, hash_secret: str, no_background_sender: None,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    assert client.post("/api/demo/reset").json()["renewals"] == 60
    assert events_on.hits == 0  # building the book sends nothing: sending is the background loop's work

    rohan = conn.execute("SELECT * FROM renewals WHERE v2_renewal_id = ?", (ROHAN_REF,)).fetchone()
    policy_key = keyed(hash_secret, ROHAN_POLICY)
    case_key = keyed(hash_secret, f"renewals:{ROHAN_REF}")
    assert rohan["state"] == "due"

    t_reminder = clock.now()
    assert remind_as_scheduler(rohan["id"])["sent"] is True
    clock.advance(seconds=40)
    renew_on_the_phone(client, rohan["id"])
    policy = conn.execute("SELECT * FROM policies WHERE renewal_id = ?", (rohan["id"],)).fetchone()
    assert policy is not None
    assert events_on.hits == 0

    sent = sender.send_all()
    assert sent["failed"] == 0 and sent["retry"] == 0 and sent["delivered"] == len(outbox_rows(conn))
    assert events_on.refusals == [] and set(events_on.answers) == {201}
    assert all(row["status"] == "delivered" and row["last_code"] == 201 for row in outbox_rows(conn))
    assert stored_events(conn) == events_on.accepted  # what was stored is what arrived, in the order it was stored

    # Rohan's renewal, in order.
    assert events_on.names(policy_key=policy_key) == ["renewal.assigned", "renewal.contacted", "renewal.completed"]
    assigned = events_on.one("renewal.assigned", policy_key=policy_key)
    assert assigned["tenant_id"] == TENANT and assigned["product"] == "renewals" and assigned["schema_version"] == "1.0"
    assert assigned["data"] == {"policy_key": policy_key, "end_date": rohan["expiry_date"], "group": "ria",
                                "assignment_rule_version": "sample-book.v1"}
    assert assigned["event_id"] == str(uuid.uuid5(contract.NAMESPACE, f"{TENANT}|renewal.assigned|{ROHAN_REF}"))
    contacted = events_on.one("renewal.contacted", policy_key=policy_key)
    assert contacted["data"] == {"policy_key": policy_key, "channel": "whatsapp"}
    assert contacted["occurred_at"] == clock.iso(t_reminder)
    completed = events_on.one("renewal.completed", policy_key=policy_key)
    premium = json.loads(policy["policy"])["premium"]
    assert completed["data"] == {
        "policy_key": policy_key, "closed_by": "whatsapp", "completed_at": policy["issued_at"], "basis": "issued",
        "person_involved": False, "net_premium_inr": premium["net"], "total_premium_inr": premium["total"],
        "payment_confirmed_by": "gateway",
    }  # issued before the end date, so days_after_end_date is left out
    assert completed["occurred_at"] == policy["issued_at"]
    finished = events_on.one("case.finished", case_key=case_key)
    assert finished["data"] == {
        "case_key": case_key, "case_type": "renewal_followup", "finished_at": policy["issued_at"], "outcome": "done",
        "person_involved": False, "corrected": False, "started_at": clock.iso(t_reminder),
    }
    order = [e["event_id"] for e in events_on.accepted]
    assert order.index(assigned["event_id"]) < order.index(contacted["event_id"]) < order.index(completed["event_id"])

    # The whole book: every imported policy was placed once, and the seeded cast went through the same code.
    names = [e["event_name"] for e in events_on.accepted]
    assert names.count("renewal.assigned") == 60
    assert len({e["data"]["policy_key"] for e in events_on.accepted if e["event_name"] == "renewal.assigned"}) == 60
    assert len({e["event_id"] for e in events_on.accepted}) == len(events_on.accepted)
    reasons = {e["data"]["reason"] for e in events_on.accepted if e["event_name"] == "renewal.closed"}
    assert {"opted_out", "handed_to_person", "sold"} <= reasons
    assert names.count("renewal.completed") == names.count("case.finished") - sum(
        1 for e in events_on.accepted if e["event_name"] == "case.finished" and e["data"]["outcome"] == "closed")

    # Nothing personal, in any body that was sent.
    sent_text = b"\n".join(events_on.bodies).decode("utf-8")
    for forbidden in _feed_strings():
        assert forbidden not in sent_text
    assert "example.com" not in sent_text and "+91" not in sent_text

    # The log names events, ids and answer codes: never a body, a key, the credential or the hash secret.
    logged = "\n".join(record.getMessage() for record in caplog.records)
    assert "Outcome event renewal.completed" in logged and completed["event_id"] in logged
    for forbidden in (events_on.credential, hash_secret, policy_key, case_key, ROHAN_POLICY, '"data"'):
        assert forbidden not in logged

    # A second reset replays the same sample book: the facts already stored are not stored again.
    before = len(outbox_rows(conn))
    client.post("/api/demo/reset")
    assert [name for name in stored_names(conn)[before:] if name == "renewal.assigned"] == []


def test_the_web_apps_own_loop_sends_the_outbox(
    app: Any, conn: Any, events_on: Collector, renewal_record: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sender, "PASS_SECONDS", 0.05)
    (renewal_id,) = import_records(conn, [renewal_record()])
    with TestClient(app, follow_redirects=False) as web:
        assert web.app.state.hd_events_sender.running
        assert remind_as_scheduler(renewal_id)["sent"] is True
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and outbox.counts(conn)["delivered"] < 2:
            time.sleep(0.05)
        runner = web.app.state.hd_events_sender
    assert not runner.running  # stopped with the app
    assert outbox.counts(conn) == {"pending": 0, "delivered": 2, "failed": 0}
    assert [e["event_name"] for e in events_on.accepted] == ["renewal.assigned", "renewal.contacted"]


async def test_the_loop_goes_on_after_a_pass_that_fails() -> None:
    calls: list[int] = []
    runner: sender.Runner

    def one_pass() -> None:
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("a pass that fails")
        if len(calls) == 3:
            runner.request_stop()

    async def no_wait(seconds: float) -> None:
        assert seconds == sender.PASS_SECONDS

    runner = sender.Runner(sleep=no_wait, one_pass=one_pass)
    await runner.run()
    assert len(calls) == 3 and runner.passes == 3


# ==========================================================================================================
# The hold-out group
# ==========================================================================================================


def test_a_policy_in_the_holdout_group_is_assigned_and_never_contacted(
    client: TestClient, conn: Any, events_on: Collector, hash_secret: str, renewal_record: Any,
    monkeypatch: pytest.MonkeyPatch, no_background_sender: None,
) -> None:
    monkeypatch.setenv("RENEWALS_HOLDOUT_PERCENT", "100")
    (renewal_id,) = import_records(conn, [renewal_record()])
    policy_key = keyed(hash_secret, ROHAN_POLICY)
    (assigned,) = stored_events(conn)
    assert assigned["event_name"] == "renewal.assigned"
    assert assigned["data"] == {"policy_key": policy_key, "end_date": (clock.today() + timedelta(days=30)).isoformat(),
                                "group": "holdout", "assignment_rule_version": "key-mod100.v1:h100"}

    # The gate says no, wherever it is asked: the console button, the book, the scheduler's tick, the sender itself.
    refused = remind(client, renewal_id)
    assert refused["sent"] is False and refused["reason"] == hd_events.HOLDOUT_REASON
    row = dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone())
    assert reminders.can_send(row) == (False, hd_events.HOLDOUT_REASON)
    book = client.get("/api/console/renewals").json()["rows"]
    assert book[0]["contactable"] is False and book[0]["reason"] == hd_events.HOLDOUT_REASON
    from app.scheduler.tick import tick

    clock.advance(days=25)  # well into the reminder schedule
    assert tick().sent == []
    hd_events._holdout_cache.clear()
    with db.transaction(conn):  # even a caller that skipped the gate is stopped at the send
        direct = reminders.deliver(conn, row, reminders.next_step(row), "system")
    assert direct.sent is False and direct.reason == hd_events.HOLDOUT_REASON

    after = dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone())
    assert after["state"] == "due" and after["reminders_sent"] == 0
    assert conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 0
    assert stored_names(conn) == ["renewal.assigned"]  # no renewal.contacted
    sender.send_all()
    assert events_on.names(policy_key=policy_key) == ["renewal.assigned"]


def test_the_assignment_rule_splits_a_book_by_the_policy_key(
    conn: Any, events_on: Collector, hash_secret: str, renewal_record: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RENEWALS_HOLDOUT_PERCENT", "50")
    numbers = [f"DEMO-HDFC_ERGO-2025-{200000 + n:06d}" for n in range(40)]
    records = [renewal_record(renewal_id=f"V2-RNW-{9000 + n:06d}", policy={"policy_number": number})
               for n, number in enumerate(numbers)]
    import_records(conn, records)
    events = stored_events(conn)
    assert len(events) == 40 and {e["data"]["assignment_rule_version"] for e in events} == {"key-mod100.v1:h50"}
    by_key = {e["data"]["policy_key"]: e["data"]["group"] for e in events}
    for number in numbers:
        key = keyed(hash_secret, number)
        assert by_key[key] == ("holdout" if int(key[:8], 16) % 100 < 50 else "ria")
    assert set(by_key.values()) == {"ria", "holdout"}
    held = {row["renewal_ref"] for row in conn.execute("SELECT renewal_ref FROM hd_renewal_facts WHERE assigned_group = 'holdout'")}
    for row in conn.execute("SELECT * FROM renewals"):
        expected = hd_events.HOLDOUT_REASON if row["v2_renewal_id"] in held else None
        assert hd_events.holdout_reason(dict(row), conn) == expected
        assert hd_events.holdout_reason(dict(row)) == expected

    # With no percent set, everyone is in the ria group: switching events on stops no reminder.
    monkeypatch.delenv("RENEWALS_HOLDOUT_PERCENT")
    import_records(conn, [renewal_record(renewal_id="V2-RNW-009999", policy={"policy_number": "DEMO-HDFC_ERGO-2025-299999"})])
    last = stored_events(conn)[-1]
    assert last["data"]["group"] == "ria" and last["data"]["assignment_rule_version"] == "key-mod100.v1:h0"


# ==========================================================================================================
# Opt-out, hand-off and the owner's own closures
# ==========================================================================================================


def test_an_opt_out_gives_renewal_closed_with_the_reason_opted_out(
    client: TestClient, conn: Any, events_on: Collector, hash_secret: str, renewal_record: Any, no_background_sender: None
) -> None:
    (renewal_id,) = import_records(conn, [renewal_record()])
    policy_key = keyed(hash_secret, ROHAN_POLICY)
    remind_as_scheduler(renewal_id)
    clock.advance(minutes=5)
    inbound(client, renewal_id, kind="text", text="STOP")
    row = conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone()
    assert row["opted_out_at"]

    assert stored_names(conn) == ["renewal.assigned", "renewal.contacted", "renewal.closed"]
    closed = stored_events(conn)[-1]
    assert closed["data"] == {"policy_key": policy_key, "reason": "opted_out"}
    assert closed["occurred_at"] == row["opted_out_at"]

    # The same fact, told again: the same id, and nothing new is stored.
    with db.transaction(conn):
        hd_events.on_opted_out(conn, renewal_id)
    assert stored_names(conn).count("renewal.closed") == 1

    # START, then STOP again, is a second opt-out: a second fact with its own id.
    clock.advance(minutes=5)
    inbound(client, renewal_id, kind="text", text="START")
    assert conn.execute("SELECT opted_out_at FROM renewals WHERE id = ?", (renewal_id,)).fetchone()[0] is None
    clock.advance(minutes=5)
    inbound(client, renewal_id, kind="text", text="STOP")
    closures = [e for e in stored_events(conn) if e["event_name"] == "renewal.closed"]
    assert len(closures) == 2 and closures[0]["event_id"] != closures[1]["event_id"]

    assert sender.send_all()["delivered"] == 4 and events_on.refusals == []
    assert events_on.names(policy_key=policy_key) == [
        "renewal.assigned", "renewal.contacted", "renewal.closed", "renewal.closed"]


def test_a_hand_off_gives_renewal_closed_and_the_persons_actions(
    client: TestClient, conn: Any, events_on: Collector, hash_secret: str, renewal_record: Any, no_background_sender: None
) -> None:
    (renewal_id,) = import_records(conn, [renewal_record()])
    policy_key = keyed(hash_secret, ROHAN_POLICY)
    case_key = keyed(hash_secret, f"renewals:{ROHAN_REF}")
    remind_as_scheduler(renewal_id)
    clock.advance(minutes=5)
    inbound(client, renewal_id, kind="text", text="Please call me, I want to talk to a person")
    row = conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone()
    assert row["handled_by"] == "operator" and row["handoff_at"]

    assert stored_names(conn) == ["renewal.assigned", "renewal.contacted", "renewal.closed"]
    closed = stored_events(conn)[-1]
    assert closed["data"] == {"policy_key": policy_key, "reason": "handed_to_person"}
    assert closed["occurred_at"] == row["handoff_at"]

    # A person picks it up on the console, then writes to the owner.
    clock.advance(minutes=3)
    assert client.post(f"/api/console/conversations/{renewal_id}/takeover").json()["ok"] is True
    clock.advance(minutes=2)
    reply = client.post(f"/api/console/conversations/{renewal_id}/reply", json={"text": "Calling you now."})
    assert reply.status_code == 200 and reply.json()["sent"] is True
    assert stored_names(conn)[3:] == ["case.person_action", "case.person_action"]
    takeover, message = stored_events(conn)[3:]
    assert takeover["data"] == {"case_key": case_key, "action": "takeover", "actor_role": "operations"}
    assert message["data"] == {"case_key": case_key, "action": "manual_message", "actor_role": "operations"}
    assert "Calling you now" not in json.dumps(stored_events(conn))  # never the message text

    # Handed back (a person's action too), the owner renews: the renewal is reported once, and it says a
    # person was involved.
    assert client.post(f"/api/console/conversations/{renewal_id}/release").json()["ok"] is True
    assert stored_events(conn)[-1]["data"] == {"case_key": case_key, "action": "approval", "actor_role": "operations"}
    clock.advance(minutes=1)
    renew_on_the_phone(client, renewal_id)
    completed = next(e for e in stored_events(conn) if e["event_name"] == "renewal.completed")
    finished = next(e for e in stored_events(conn) if e["event_name"] == "case.finished")
    assert completed["data"]["person_involved"] is True and finished["data"]["person_involved"] is True
    assert finished["data"]["outcome"] == "done"

    sent = sender.send_all()
    assert sent["delivered"] == len(outbox_rows(conn)) and events_on.refusals == []
    assert events_on.names(case_key=case_key) == ["case.person_action"] * 3 + ["case.finished"]


def _hand_back_then_renew(client: TestClient, conn: Any, renewal_id: int) -> None:
    """The assistant hands the conversation to a person; nobody takes it over or writes; a person clicks
    Release on the console; the owner renews."""
    with db.transaction(conn):
        assert conversation.raise_handoff(conn, renewal_id, "The owner asked for a person.", actor="assistant")
    clock.advance(minutes=2)
    assert client.post(f"/api/console/conversations/{renewal_id}/release").json()["ok"] is True
    clock.advance(minutes=1)
    renew_on_the_phone(client, renewal_id)
    assert conn.execute("SELECT state FROM renewals WHERE id = ?", (renewal_id,)).fetchone()[0] == "issued"


def test_a_person_who_only_hands_the_conversation_back_was_involved(
    client: TestClient, conn: Any, events_on: Collector, hash_secret: str, renewal_record: Any, no_background_sender: None
) -> None:
    (renewal_id,) = import_records(conn, [renewal_record()])
    case_key = keyed(hash_secret, f"renewals:{ROHAN_REF}")
    remind_as_scheduler(renewal_id)
    clock.advance(minutes=5)
    released_at = clock.now() + timedelta(minutes=2)
    _hand_back_then_renew(client, conn, renewal_id)
    actions = [row for row in conn.execute("SELECT actor, action FROM audit_log WHERE renewal_id = ?", (renewal_id,))
               if row["actor"] == "operator"]
    assert [row["action"] for row in actions] == ["operator_release"]  # no takeover, no reply: only the hand-back

    events = stored_events(conn)
    assert [e["event_name"] for e in events] == [
        "renewal.assigned", "renewal.contacted", "renewal.closed", "case.person_action", "renewal.completed",
        "case.finished"]
    action = events[3]
    assert action["data"] == {"case_key": case_key, "action": "approval", "actor_role": "operations"}
    assert action["occurred_at"] == clock.iso(released_at)
    completed, finished = events[4], events[5]
    assert completed["data"]["person_involved"] is True and finished["data"]["person_involved"] is True
    assert action["occurred_at"] <= finished["data"]["finished_at"]
    assert sender.send_all()["delivered"] == len(events) and events_on.refusals == []


def test_the_events_person_rule_is_their_own_and_the_write_back_rule_is_unchanged(
    conn: Any, events_on: Collector, renewal_record: Any
) -> None:
    from app.v2 import builders

    assert builders.PERSON_ACTIONS == ("operator_takeover", "operator_reply")  # the renewed-policy write-back
    first, second, third = import_records(conn, [
        renewal_record(), renewal_record(renewal_id="V2-RNW-000002", policy={"policy_number": "DEMO-HDFC_ERGO-2025-100102"}),
        renewal_record(renewal_id="V2-RNW-000003", policy={"policy_number": "DEMO-HDFC_ERGO-2025-100103"})])
    from app import audit

    with db.transaction(conn):
        audit.record(conn, first, "system", "reminder_sent", {"step": 1})
        audit.record(conn, first, "owner", "owner_replied", {"kind": "tap"})
        audit.record(conn, second, "operator", "grievance_updated", {"grievance_id": 1, "status": "resolved"})
        audit.record(conn, third, "assistant", "handoff_raised", {"reason": "asked for a person"})
    assert [hd_events._person_involved(conn, renewal_id) for renewal_id in (first, second, third)] == [False, True, True]


def test_a_reminder_a_person_sends_from_the_console_is_a_persons_action(
    client: TestClient, conn: Any, events_on: Collector, hash_secret: str, renewal_record: Any, no_background_sender: None
) -> None:
    first, second, third = import_records(conn, [
        renewal_record(), renewal_record(renewal_id="V2-RNW-000002", policy={"policy_number": "DEMO-HDFC_ERGO-2025-100102"}),
        renewal_record(renewal_id="V2-RNW-000003", policy={"policy_number": "DEMO-HDFC_ERGO-2025-100103"})])
    key_one = keyed(hash_secret, f"renewals:{ROHAN_REF}")

    # One from the button: the contact, and the person's action at the same moment.
    sent_at = clock.now()
    assert remind(client, first)["sent"] is True
    contacted, action = stored_events(conn)[-2:]
    assert contacted["event_name"] == "renewal.contacted" and contacted["occurred_at"] == clock.iso(sent_at)
    assert action["event_name"] == "case.person_action" and action["occurred_at"] == clock.iso(sent_at)
    assert action["data"] == {"case_key": key_one, "action": "manual_message", "actor_role": "operations"}

    # The bulk bar: one action for each renewal it reached.
    clock.advance(minutes=1)
    bulk = client.post("/api/console/reminders/bulk", json={"renewal_ids": [second]})
    assert bulk.status_code == 200 and bulk.json()["sent"] == 1
    assert stored_events(conn)[-1]["data"] == {
        "case_key": keyed(hash_secret, "renewals:V2-RNW-000002"), "action": "manual_message", "actor_role": "operations"}

    # A later reminder from the console is an action too (only the first is the contact); the scheduler's is neither.
    clock.advance(days=8)
    assert remind(client, first)["sent"] is True
    assert stored_names(conn)[-1] == "case.person_action"
    before = len(outbox_rows(conn))
    assert remind_as_scheduler(third)["sent"] is True
    assert stored_names(conn)[before:] == ["renewal.contacted"]

    # The owner renews: a person was involved.
    clock.advance(minutes=5)
    renew_on_the_phone(client, first)
    finished = next(e for e in stored_events(conn) if e["event_name"] == "case.finished")
    assert finished["data"]["case_key"] == key_one and finished["data"]["person_involved"] is True
    assert sender.send_all()["failed"] == 0 and events_on.refusals == []
    assert events_on.names(case_key=key_one) == ["case.person_action", "case.person_action", "case.finished"]


def test_a_takeover_from_the_console_is_a_hand_off_too_and_carries_the_signed_in_role(
    conn: Any, app: Any, events_on: Collector, hash_secret: str, renewal_record: Any, monkeypatch: pytest.MonkeyPatch,
    no_background_sender: None,
) -> None:
    from app.auth import service

    monkeypatch.setenv("RENEWALS_AUTH", "on")
    password = secrets.token_urlsafe(12)
    service.create_user(conn, "test-reviewer", password, "reviewer")
    service.create_user(conn, "test-admin", password, "admin")
    first, second = import_records(conn, [
        renewal_record(), renewal_record(renewal_id="V2-RNW-000002", policy={"policy_number": "DEMO-HDFC_ERGO-2025-100102"})])

    with TestClient(app, follow_redirects=False) as web:
        for username, renewal_id in (("test-reviewer", first), ("test-admin", second)):
            signed = web.post("/api/auth/login", json={"username": username, "password": password})
            assert signed.status_code == 200, signed.text
            taken = web.post(f"/api/console/conversations/{renewal_id}/takeover",
                             headers={service.CSRF_HEADER: signed.json()["csrf_token"]})
            assert taken.status_code == 200 and taken.json()["ok"] is True
            clock.advance(minutes=1)

    events = stored_events(conn)
    assert [e["event_name"] for e in events] == [
        "renewal.assigned", "renewal.assigned", "renewal.closed", "case.person_action", "renewal.closed", "case.person_action"]
    assert events[2]["data"] == {"policy_key": keyed(hash_secret, ROHAN_POLICY), "reason": "handed_to_person"}
    assert [e["data"]["actor_role"] for e in events if e["event_name"] == "case.person_action"] == ["compliance", "administrator"]
    assert "test-reviewer" not in json.dumps(events) and "test-admin" not in json.dumps(events)

    # The other two roles, and an unknown one, through the same door the console uses.
    for role, shared in (("viewer", "read-only"), ("operator", "operations"), ("nobody", "operations"), (None, "operations")):
        clock.advance(minutes=1)
        with hd_events.acting_as(role):
            conversation.takeover(first)
        assert stored_events(conn)[-1]["data"]["actor_role"] == shared
    assert sender.send_all()["failed"] == 0 and events_on.refusals == []


@pytest.mark.parametrize("tap, reason", [("not_my_car", "wrong_person"), ("sold", "sold"), ("renewed_elsewhere", "renewed_elsewhere")])
def test_the_owners_own_closures_give_renewal_closed_and_finish_the_case(
    conn: Any, events_on: Collector, hash_secret: str, renewal_record: Any, tap: str, reason: str
) -> None:
    (renewal_id,) = import_records(conn, [renewal_record()])
    with db.transaction(conn):
        assert conversation.close_renewal(conn, renewal_id, tap, "owner") is True
        assert conversation.close_renewal(conn, renewal_id, tap, "owner") is False  # closed already: nothing more
    assert stored_names(conn) == ["renewal.assigned", "renewal.closed", "case.finished"]
    closed, finished = stored_events(conn)[1:]
    assert closed["data"] == {"policy_key": keyed(hash_secret, ROHAN_POLICY), "reason": reason}
    assert finished["data"] == {
        "case_key": keyed(hash_secret, f"renewals:{ROHAN_REF}"), "case_type": "renewal_followup",
        "finished_at": clock.iso(), "outcome": "closed", "person_involved": False, "corrected": False,
    }  # never contacted, so no started_at
    # A flag set after the journey has ended is not a second ending.
    with db.transaction(conn):
        conversation.opt_out(conn, renewal_id, "STOP")
    assert stored_names(conn).count("renewal.closed") == 1
    assert sender.send_due()["delivered"] == 3 and events_on.refusals == []


def test_a_policy_issued_after_its_end_date_says_how_many_days_after(
    conn: Any, events_on: Collector, renewal_record: Any
) -> None:
    (renewal_id,) = import_records(conn, [renewal_record()])
    late = clock.now() + timedelta(days=37)  # the policy ends 30 days from today
    with db.transaction(conn):
        hd_events.on_policy_issued(conn, renewal_id, {"issued_at": clock.iso(late), "premium": {"net": 10000, "total": 11800}})
    completed = stored_events(conn)[1]
    assert completed["event_name"] == "renewal.completed" and completed["data"]["days_after_end_date"] == 7
    assert sender.send_due()["delivered"] == 3 and events_on.refusals == []


def test_days_after_end_date_stays_inside_the_contracts_range(conn: Any, events_on: Collector, renewal_record: Any) -> None:
    def completed(days: int) -> dict[str, Any]:
        return contract.build("renewal.completed", TENANT, ROHAN_REF, clock.now(), {
            "policy_key": "ab" * 32, "closed_by": "whatsapp", "completed_at": clock.iso(), "basis": "issued",
            "person_involved": False, "days_after_end_date": days})

    assert [contract.problems(completed(days)) for days in (-400, 0, 400)] == [[], [], []]
    assert contract.problems(completed(401)) == ["data.days_after_end_date"]
    assert contract.problems(completed(-401)) == ["data.days_after_end_date"]

    # A renewal issued more than 400 days after its end date is still reported, without the count of days:
    # the collector refuses the count, and works lateness out itself from completed_at and the end date.
    (renewal_id,) = import_records(conn, [renewal_record()])
    very_late = clock.now() + timedelta(days=30 + 401)  # the policy ends 30 days from today
    with db.transaction(conn):
        hd_events.on_policy_issued(conn, renewal_id, {"issued_at": clock.iso(very_late), "premium": {"net": 10000}})
    assert stored_names(conn) == ["renewal.assigned", "renewal.completed", "case.finished"]
    assert "days_after_end_date" not in stored_events(conn)[1]["data"]
    assert sender.send_due() == {"delivered": 3, "failed": 0, "retry": 0} and events_on.refusals == []


# ==========================================================================================================
# A complaint after the renewal ended
# ==========================================================================================================


COMPLAINT = "This is a fraud, you cheated me, I will go to consumer court"


def test_a_complaint_after_the_policy_is_issued_reopens_the_case_and_a_persons_work_on_it_is_reported(
    client: TestClient, conn: Any, events_on: Collector, hash_secret: str, renewal_record: Any, no_background_sender: None
) -> None:
    (renewal_id,) = import_records(conn, [renewal_record()])
    case_key = keyed(hash_secret, f"renewals:{ROHAN_REF}")
    remind_as_scheduler(renewal_id)
    clock.advance(minutes=5)
    renew_on_the_phone(client, renewal_id)
    finished = next(e for e in stored_events(conn) if e["event_name"] == "case.finished")
    assert finished["data"]["person_involved"] is False  # handled with no person: credited, until now

    # A complaint after the policy is issued: a ticket, the conversation with a person, the renewal still issued.
    clock.advance(days=2)
    before = len(outbox_rows(conn))
    inbound(client, renewal_id, kind="text", text=COMPLAINT)
    row = conn.execute("SELECT state, handled_by FROM renewals WHERE id = ?", (renewal_id,)).fetchone()
    assert row["state"] == "issued" and row["handled_by"] == "operator"
    (ticket,) = [dict(t) for t in conn.execute("SELECT * FROM grievances")]
    assert stored_names(conn)[before:] == ["case.reopened"]  # no renewal.closed: the journey had ended
    reopened = stored_events(conn)[-1]
    assert reopened["data"] == {"case_key": case_key, "reason": "complaint"}
    assert reopened["occurred_at"] == ticket["opened_at"] == clock.iso()
    assert reopened["event_id"] == contract.event_id(
        TENANT, "case.reopened", f"{ROHAN_REF}|complaint|grievance:{ticket['id']}|{ticket['opened_at']}")

    # The same fact told again, and a second complaint while the ticket is open: no second reopening.
    with db.transaction(conn):
        hd_events.on_grievance_opened(conn, renewal_id, ticket["id"], clock.parse(ticket["opened_at"]))
    clock.advance(minutes=1)
    inbound(client, renewal_id, kind="text", text=COMPLAINT)
    assert stored_names(conn).count("case.reopened") == 1

    # A person resolves the ticket on the console: that person's action, never the note.
    clock.advance(hours=2)
    resolved = client.post(f"/api/console/grievances/{ticket['id']}",
                           json={"status": "resolved", "note": "Called the owner back."})
    assert resolved.status_code == 200, resolved.text
    action = stored_events(conn)[-1]
    assert action["event_name"] == "case.person_action" and action["occurred_at"] == clock.iso()
    assert action["data"] == {"case_key": case_key, "action": "takeover", "actor_role": "operations"}
    stored_text = json.dumps(stored_events(conn))
    assert "Called the owner back" not in stored_text and "cheated" not in stored_text

    # A new complaint after the ticket was resolved is a new ticket, and a new reopening with its own id.
    clock.advance(days=1)
    inbound(client, renewal_id, kind="text", text=COMPLAINT)
    reopenings = [e for e in stored_events(conn) if e["event_name"] == "case.reopened"]
    assert len(reopenings) == 2 and reopenings[0]["event_id"] != reopenings[1]["event_id"]

    sent = sender.send_all()
    assert sent["failed"] == 0 and sent["retry"] == 0 and events_on.refusals == []
    assert events_on.names(case_key=case_key) == ["case.finished", "case.reopened", "case.person_action", "case.reopened"]


def test_a_complaint_before_the_renewal_ends_reopens_nothing(
    client: TestClient, conn: Any, events_on: Collector, hash_secret: str, renewal_record: Any, no_background_sender: None
) -> None:
    (renewal_id,) = import_records(conn, [renewal_record()])
    remind_as_scheduler(renewal_id)
    clock.advance(minutes=5)
    inbound(client, renewal_id, kind="text", text=COMPLAINT)
    assert conn.execute("SELECT COUNT(*) FROM grievances").fetchone()[0] == 1
    # Still under way: the hand-off is reported as before, and the case cannot finish until a person hands it back.
    assert stored_names(conn) == ["renewal.assigned", "renewal.contacted", "renewal.closed"]
    assert stored_events(conn)[-1]["data"]["reason"] == "handed_to_person"


# ==========================================================================================================
# One renewal counts once
# ==========================================================================================================


def test_a_renewal_closed_on_a_call_is_not_reported_a_second_time_from_here(
    client: TestClient, conn: Any, events_on: Collector, hash_secret: str, renewal_record: Any, no_background_sender: None
) -> None:
    (renewal_id,) = import_records(conn, [renewal_record()])
    remind_as_scheduler(renewal_id)
    clock.advance(minutes=5)
    with db.transaction(conn):  # Ria Voice closed it on a call, and reports it itself
        assert hd_events.record_outside_renewal(
            conn, renewal_id, closed_by="voice", completed_at=clock.now(), person_involved=True) is True
        assert hd_events.record_outside_renewal(
            conn, renewal_id, closed_by="customer_process", completed_at=clock.now(), person_involved=True) is False
    assert stored_names(conn) == ["renewal.assigned", "renewal.contacted"]  # nothing stored for the call

    clock.advance(minutes=5)
    renew_on_the_phone(client, renewal_id)  # the owner still pays on the link that was open
    assert conn.execute("SELECT COUNT(*) FROM policies WHERE renewal_id = ?", (renewal_id,)).fetchone()[0] == 1
    assert "renewal.completed" not in stored_names(conn)
    assert stored_names(conn)[-1] == "case.finished"

    # Closing a renewal that is known to be completed is not a journey that ended with no renewal.
    (other,) = [i for i in import_records(conn, [renewal_record(renewal_id="V2-RNW-000002",
                                                                 policy={"policy_number": "DEMO-HDFC_ERGO-2025-100102"})])
                if i != renewal_id]
    with db.transaction(conn):
        hd_events.record_outside_renewal(conn, other, closed_by="voice", completed_at=clock.now(), person_involved=True)
        conversation.close_renewal(conn, other, "renewed_elsewhere", "operator")
    assert "renewal.closed" not in stored_names(conn)

    sender.send_all()
    assert "renewal.completed" not in [e["event_name"] for e in events_on.accepted] and events_on.refusals == []


def test_a_renewal_made_by_the_customers_own_process_is_relayed_once(
    client: TestClient, conn: Any, events_on: Collector, hash_secret: str, renewal_record: Any, no_background_sender: None
) -> None:
    first, second = import_records(conn, [
        renewal_record(), renewal_record(renewal_id="V2-RNW-000002", policy={"policy_number": "DEMO-HDFC_ERGO-2025-100102"})])
    when = clock.now() - timedelta(days=1)
    with db.transaction(conn):
        assert hd_events.record_outside_renewal(
            conn, first, closed_by="customer_process", completed_at=when, person_involved=True,
            payment_confirmed_by="staff") is True
        assert hd_events.record_outside_renewal(
            conn, first, closed_by="customer_process", completed_at=clock.now(), person_involved=False) is False
    completed = [e for e in stored_events(conn) if e["event_name"] == "renewal.completed"]
    assert len(completed) == 1
    assert completed[0]["data"] == {
        "policy_key": keyed(hash_secret, ROHAN_POLICY), "closed_by": "customer_process",
        "completed_at": clock.iso(when), "basis": "issued", "person_involved": True, "payment_confirmed_by": "staff",
    }
    assert completed[0]["event_id"] == contract.event_id(TENANT, "renewal.completed", ROHAN_REF)

    # The other way round: issued here first, then the same news arrives from outside.
    remind(client, second)
    clock.advance(minutes=5)
    renew_on_the_phone(client, second)
    with db.transaction(conn):
        assert hd_events.record_outside_renewal(
            conn, second, closed_by="customer_process", completed_at=clock.now(), person_involved=True) is False
    key_two = keyed(hash_secret, "DEMO-HDFC_ERGO-2025-100102")
    assert [e["data"]["closed_by"] for e in stored_events(conn)
            if e["event_name"] == "renewal.completed" and e["data"]["policy_key"] == key_two] == ["whatsapp"]

    assert sender.send_all()["failed"] == 0 and events_on.refusals == []
    assert [e["data"]["closed_by"] for e in events_on.accepted if e["event_name"] == "renewal.completed"] == [
        "customer_process", "whatsapp"]
    with pytest.raises(ValueError):
        hd_events.record_outside_renewal(conn, first, closed_by="whatsapp", completed_at=when, person_involved=True)


def test_the_same_fact_written_twice_is_stored_once_and_a_repeat_delivery_counts_as_delivered(
    conn: Any, events_on: Collector, renewal_record: Any
) -> None:
    (renewal_id,) = import_records(conn, [renewal_record()])
    row = dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone())
    with db.transaction(conn):
        hd_events.on_reminder_sent(conn, row, clock.now())
        hd_events.on_reminder_sent(conn, row, clock.now())
        hd_events.on_reminder_sent(conn, {**row, "reminders_sent": 1}, clock.now())  # a later reminder is no contact event
    assert stored_names(conn) == ["renewal.assigned", "renewal.contacted"]
    assert sender.send_due() == {"delivered": 2, "failed": 0, "retry": 0}

    # The answer was lost on the way back, so the product sends the same event again: 200, delivered.
    conn.execute("UPDATE hd_events_outbox SET status = 'pending', finished_at = NULL, last_code = NULL")
    assert sender.send_due() == {"delivered": 2, "failed": 0, "retry": 0}
    assert events_on.answers == [201, 201, 200, 200] and len(events_on.accepted) == 2
    assert {r["status"] for r in outbox_rows(conn)} == {"delivered"} and {r["last_code"] for r in outbox_rows(conn)} == {200}

    # The same id with other content is a real 409 from the stand-in: failed, and not tried again.
    body = json.loads(outbox_rows(conn)[0]["body"])
    body["occurred_at"] = "2026-01-01T00:00:00+05:30"
    conn.execute("UPDATE hd_events_outbox SET status = 'pending', body = ? WHERE id = ?",
                 (json.dumps(body), outbox_rows(conn)[0]["id"]))
    assert sender.send_due() == {"delivered": 0, "failed": 1, "retry": 0}
    assert outbox_rows(conn)[0]["status"] == "failed" and outbox_rows(conn)[0]["last_code"] == 409
    hits = events_on.hits
    clock.advance(days=1)
    assert sender.send_due() == {"delivered": 0, "failed": 0, "retry": 0} and events_on.hits == hits


# ==========================================================================================================
# A collector that is down, slow or refusing
# ==========================================================================================================

WAITS = [30, 60, 120, 240, 480, 960, 1920, 3600, 3600]


@pytest.mark.parametrize("trouble", ["down", "slow", 401, 500, 503, 409, 422, 403, "redirect"])
def test_a_collector_in_trouble_never_fails_or_delays_a_conversation(
    client: TestClient, conn: Any, events_on: Collector, renewal_record: Any, monkeypatch: pytest.MonkeyPatch,
    no_background_sender: None, trouble: Any, caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    if trouble == "down":
        monkeypatch.setenv("HD_EVENTS_URL", f"http://127.0.0.1:{free_port()}")
    else:
        events_on.mode = trouble
    events_on.delay = 2.0

    # The conversation: import, reminder, a tap, an opt-out. None of it waits for the collector.
    started = time.monotonic()
    (renewal_id,) = import_records(conn, [renewal_record()])
    assert remind_as_scheduler(renewal_id)["sent"] is True
    clock.advance(seconds=40)
    prices = inbound(client, renewal_id, kind="button", id="see_options", text="View policy details")
    assert any(message["kind"] == "list" for message in prices)
    clock.advance(seconds=40)
    inbound(client, renewal_id, kind="text", text="STOP")
    took = time.monotonic() - started
    assert conn.execute("SELECT opted_out_at FROM renewals WHERE id = ?", (renewal_id,)).fetchone()[0]
    assert events_on.hits == 0 and took < events_on.delay  # nothing was sent on the way
    assert stored_names(conn) == ["renewal.assigned", "renewal.contacted", "renewal.closed"]

    # The background pass: it never raises, and each row ends in the right state.
    with sender.new_client(0.4) as http:
        result = sender.send_due(http)
    rows = outbox_rows(conn)
    if trouble in (409, 422, 403):  # trying again cannot help
        assert result == {"delivered": 0, "failed": 3, "retry": 0}
        assert [r["status"] for r in rows] == ["failed"] * 3 and {r["last_code"] for r in rows} == {trouble}
        assert all(r["attempts"] == 1 and r["finished_at"] for r in rows)
        if trouble == 422:  # the field names the answer gave are kept; the value it echoed is not
            assert rows[0]["last_result"] == "refused: malformed (fields: data.end_date)"
            assert "ECHOED-VALUE" not in json.dumps(rows) and "ECHOED-VALUE" not in caplog.text
        clock.advance(days=2)
        hits = events_on.hits
        assert sender.send_due() == {"delivered": 0, "failed": 0, "retry": 0} and events_on.hits == hits
        return

    if trouble in (401, "redirect"):  # the collector answered: every row was tried, every row waits
        assert result == {"delivered": 0, "failed": 0, "retry": 3}
        assert [r["attempts"] for r in rows] == [1, 1, 1]
        assert {r["last_code"] for r in rows} == ({401} if trouble == 401 else {307})
        assert events_on.followed_redirects == 0  # a redirect is never followed
    else:  # no usable answer: the pass stops after the first row
        assert result == {"delivered": 0, "failed": 0, "retry": 1}
        assert [r["attempts"] for r in rows] == [1, 0, 0]
        assert rows[0]["last_code"] == (trouble if isinstance(trouble, int) else None)
    assert {r["status"] for r in rows} == {"pending"}
    assert rows[0]["next_attempt_at"] == clock.iso(clock.now() + timedelta(seconds=30))
    assert rows[0]["finished_at"] is None

    # A row that was tried is not due yet, so the next pass leaves it alone. Where the first pass stopped
    # early, the next one tries one more row and stops again.
    hits = events_on.hits
    with sender.new_client(0.4) as http:
        result = sender.send_due(http)
    assert result["delivered"] == 0 and outbox_rows(conn)[0]["attempts"] == 1
    assert events_on.hits == hits + (1 if trouble in ("slow", 500, 503) else 0)
    events_on.mode = "ok"
    monkeypatch.setenv("HD_EVENTS_URL", events_on.url)  # type: ignore[attr-defined]
    clock.advance(seconds=61)
    assert sender.send_due() == {"delivered": 3, "failed": 0, "retry": 0}
    assert [r["status"] for r in outbox_rows(conn)] == ["delivered"] * 3
    assert [e["event_name"] for e in events_on.accepted] == ["renewal.assigned", "renewal.contacted", "renewal.closed"]
    assert events_on.refusals == []
    assert events_on.credential not in caplog.text and "policy_key" not in caplog.text


def test_the_wait_grows_to_an_hour_and_the_row_is_kept_as_failed_after_seven_days(
    conn: Any, events_on: Collector, renewal_record: Any
) -> None:
    events_on.mode = 500
    import_records(conn, [renewal_record()])
    first_try = clock.now()
    for attempt, wait in enumerate(WAITS, start=1):
        assert sender.send_due() == {"delivered": 0, "failed": 0, "retry": 1}
        (row,) = outbox_rows(conn)
        assert row["status"] == "pending" and row["attempts"] == attempt and row["last_code"] == 500
        assert row["next_attempt_at"] == clock.iso(clock.now() + timedelta(seconds=wait))
        clock.advance(seconds=wait - 1)
        hits = events_on.hits
        assert sender.send_due()["retry"] == 0 and events_on.hits == hits  # one second early: not yet
        clock.advance(seconds=1)
    assert [outbox.wait_seconds(n) for n in range(1, 10)] == WAITS and outbox.wait_seconds(500) == 3600

    clock.set_fixed(first_try + timedelta(days=6, hours=23))
    assert sender.send_due()["retry"] == 1 and outbox_rows(conn)[0]["status"] == "pending"
    clock.set_fixed(first_try + timedelta(days=7, minutes=1))
    assert sender.send_due() == {"delivered": 0, "failed": 1, "retry": 0}
    (row,) = outbox_rows(conn)
    assert row["status"] == "failed" and row["last_code"] == 500 and row["finished_at"]
    assert row["last_result"].startswith("gave up after 7 days")
    assert json.loads(row["body"])["event_name"] == "renewal.assigned"  # the row is kept, with its event

    events_on.mode = "ok"  # a failed row is not picked up again
    clock.advance(days=1)
    assert sender.send_due() == {"delivered": 0, "failed": 0, "retry": 0} and events_on.accepted == []


def _backlog(conn: Any, renewal_record: Any, count: int) -> None:
    """``count`` imported policies: ``count`` renewal.assigned events waiting in the outbox."""
    import_records(conn, [renewal_record(renewal_id=f"V2-RNW-{8000 + n:06d}",
                                         policy={"policy_number": f"DEMO-HDFC_ERGO-2025-{300000 + n:06d}"})
                          for n in range(count)])


def test_a_slow_collector_holds_up_neither_the_scheduler_nor_a_demo_reset(
    conn: Any, events_on: Collector, renewal_record: Any
) -> None:
    from app import seed
    from app.scheduler.tick import tick

    _backlog(conn, renewal_record, 6)
    events_on.mode, events_on.delay = "slow", 0.3
    seen: list[tuple[bool, bool]] = []

    def while_the_sender_waits() -> None:
        free = seed._lock.acquire(blocking=False)  # what a demo reset would find now
        if free:
            seed._lock.release()
        seen.append((free, tick().skipped))  # a scheduler tick that comes now

    events_on.during = while_the_sender_waits
    sent = sender.send_all()
    assert sent["failed"] == 0 and sent["retry"] == 0 and sent["delivered"] >= 6
    assert outbox.counts(conn)["pending"] == 0 and events_on.refusals == []
    assert len(seen) == events_on.hits == sent["delivered"]
    assert [free for free, _ in seen] == [True] * len(seen)  # a reset never waits for the collector
    assert [skipped for _, skipped in seen] == [False] * len(seen)  # and no tick is skipped


def test_an_answer_that_comes_during_a_demo_reset_is_recorded_after_it_at_the_real_time(
    conn: Any, events_on: Collector, renewal_record: Any
) -> None:
    from app import seed

    _backlog(conn, renewal_record, 2)
    real_now = clock.now()
    reset_over = threading.Event()

    def a_reset_starts() -> None:
        if events_on.hits != 1:
            return
        assert seed._lock.acquire(timeout=2)  # the sender holds nothing while it waits for this answer
        clock.set_fixed(real_now - timedelta(days=40))  # what the seeder does while it builds the book

        def end_of_the_reset() -> None:
            time.sleep(0.5)
            clock.set_fixed(real_now)
            seed._lock.release()
            reset_over.set()

        threading.Thread(target=end_of_the_reset, daemon=True).start()

    events_on.during = a_reset_starts
    assert sender.send_due() == {"delivered": 2, "failed": 0, "retry": 0}
    assert reset_over.is_set()
    first, second = outbox_rows(conn)
    # The answer was recorded once the reset was over, at the real time, not at the moment the seeder held.
    assert first["status"] == "delivered" and first["finished_at"] == clock.iso(real_now)
    assert first["first_attempt_at"] == clock.iso(real_now) and second["finished_at"] == clock.iso(real_now)


def test_a_pass_takes_no_row_while_a_demo_reset_holds_the_clock(
    conn: Any, events_on: Collector, renewal_record: Any
) -> None:
    from app import seed

    _backlog(conn, renewal_record, 2)
    with seed._lock:
        assert sender.send_all() == {"delivered": 0, "failed": 0, "retry": 0}
    assert events_on.hits == 0 and outbox.counts(conn)["pending"] == 2
    assert all(row["attempts"] == 0 for row in outbox_rows(conn))
    assert sender.send_all()["delivered"] == 2


def test_a_missing_credential_at_run_time_stops_the_sending_and_nothing_else(
    client: TestClient, conn: Any, events_on: Collector, renewal_record: Any, monkeypatch: pytest.MonkeyPatch,
    no_background_sender: None, caplog: pytest.LogCaptureFixture,
) -> None:
    (renewal_id,) = import_records(conn, [renewal_record()])
    monkeypatch.delenv("HD_EVENTS_KEY")
    assert remind_as_scheduler(renewal_id)["sent"] is True
    assert sender.send_all() == {"delivered": 0, "failed": 0, "retry": 0}
    assert sender.send_all() == {"delivered": 0, "failed": 0, "retry": 0}
    assert events_on.hits == 0 and outbox.counts(conn)["pending"] == 2
    assert caplog.text.count("Outcome events are not being sent") == 1  # said once


# ==========================================================================================================
# Tenants
# ==========================================================================================================


def test_a_tenant_with_no_hash_secret_sends_nothing_and_says_so_once(
    client: TestClient, conn: Any, events_on: Collector, renewal_record: Any, monkeypatch: pytest.MonkeyPatch,
    no_background_sender: None, caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.delenv("HD_EVENTS_HASH_SECRET_DEMO_MOTORS")
    monkeypatch.setenv("RENEWALS_HOLDOUT_PERCENT", "100")
    (renewal_id,) = import_records(conn, [renewal_record()])
    assert remind(client, renewal_id)["sent"] is True  # no group was recorded, so nobody is held out
    clock.advance(minutes=5)
    inbound(client, renewal_id, kind="text", text="STOP")
    assert outbox_rows(conn) == [] and sender.send_all() == {"delivered": 0, "failed": 0, "retry": 0}
    assert events_on.hits == 0
    assert caplog.text.count("HD_EVENTS_HASH_SECRET_DEMO_MOTORS is not set") == 1


def test_the_tenant_comes_from_the_database_the_record_is_in(
    client: TestClient, events_on: Collector, monkeypatch: pytest.MonkeyPatch, no_background_sender: None
) -> None:
    cedar_secret = secrets.token_hex(24)
    monkeypatch.setenv("HD_EVENTS_HASH_SECRET_CEDAR_AUTO", cedar_secret)
    # A request for the cedar tenant builds that tenant's own book, in that tenant's own database.
    built = client.post("/api/demo/reset", headers={"x-tenant-id": "cedar-auto"})
    assert built.status_code == 200 and built.json()["renewals"] > 0

    with tenancy.tenant_scope("cedar-auto"):
        cedar = db.connect()
    try:
        # Outside any request, with the demo tenant as the scope, the event still says cedar-auto:
        # it is read from the database file, not from who is asking.
        assert tenancy.current_tenant_id() == "demo"
        events = stored_events(cedar)
        assert events and {e["tenant_id"] for e in events} == {"cedar-auto"}
        renewal = cedar.execute("SELECT * FROM renewals ORDER BY id LIMIT 1").fetchone()
        number = json.loads(renewal["record"])["policy"]["policy_number"]
        with db.transaction(cedar):
            assert conversation.close_renewal(cedar, renewal["id"], "sold", "owner") is True
        closed = next(e for e in stored_events(cedar) if e["event_name"] == "renewal.closed")
        assert closed["tenant_id"] == "cedar-auto"
        assert closed["data"]["policy_key"] == keyed(cedar_secret, number)  # cedar's secret, not the demo tenant's
    finally:
        cedar.close()

    # The orchid tenant has no secret: its book is built just the same and nothing is stored for it.
    assert client.post("/api/demo/reset", headers={"x-tenant-id": "orchid-mobility"}).status_code == 200
    with tenancy.tenant_scope("orchid-mobility"):
        orchid = db.connect()
    try:
        assert outbox_rows(orchid) == [] and orchid.execute("SELECT COUNT(*) FROM renewals").fetchone()[0] > 0
    finally:
        orchid.close()

    # One pass covers every tenant's outbox.
    sent = sender.send_all()
    assert sent["failed"] == 0 and sent["retry"] == 0 and sent["delivered"] == len(events_on.accepted) > 0
    assert {e["tenant_id"] for e in events_on.accepted} == {"cedar-auto"} and events_on.refusals == []


# ==========================================================================================================
# The tables
# ==========================================================================================================


def _statements(sql: str) -> list[str]:
    plain = "\n".join(line for line in sql.splitlines() if not line.strip().startswith("--"))
    return [" ".join(statement.split()) for statement in dialect.split_statements(plain) if statement.strip()]


def test_the_migration_holds_the_same_sql_as_the_code() -> None:
    migration = (ROOT / "migrations" / "0155_hd_outcome_events.sql").read_text(encoding="utf-8")
    assert _statements(migration) == _statements(outbox.SCHEMA)


def test_the_migration_runner_and_the_first_event_make_the_same_tables(conn: Any, events_on: Collector, renewal_record: Any) -> None:
    from app.storage import migrate

    assert not outbox.has_tables(conn)
    assert "0155" in [m.version for m in migrate.discover()]
    migrate.migrate(conn)
    assert outbox.has_tables(conn) and outbox_rows(conn) == []
    import_records(conn, [renewal_record()])  # the tables are there already: the first event just uses them
    assert stored_names(conn) == ["renewal.assigned"]
    assert migrate.migrate(conn).applied == []


def test_an_event_that_cannot_be_written_never_fails_the_step(
    client: TestClient, conn: Any, events_on: Collector, renewal_record: Any, monkeypatch: pytest.MonkeyPatch,
    no_background_sender: None, caplog: pytest.LogCaptureFixture,
) -> None:
    def broken(*args: Any, **kwargs: Any) -> bool:
        raise RuntimeError("the outbox is broken")

    monkeypatch.setattr(outbox, "write", broken)
    (renewal_id,) = import_records(conn, [renewal_record()])
    assert remind(client, renewal_id)["sent"] is True
    clock.advance(minutes=5)
    inbound(client, renewal_id, kind="text", text="STOP")
    row = conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone()
    assert row["state"] == "engaged" and row["reminders_sent"] == 1 and row["opted_out_at"]
    assert outbox_rows(conn) == []
    assert "could not be written (RuntimeError)" in caplog.text and "the outbox is broken" not in caplog.text
