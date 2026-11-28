"""RR-19: the three transports behind one interface, against the contract stub on 127.0.0.1 (ports 4650-4699).

HTTP (an API we call), webhook (v2.0 calls us; we call their address) and scheduled file. Secrets come from
environment variable NAMES; the values are throwaway ones made up by each test. No external network.
"""

from __future__ import annotations

import json
import secrets
from datetime import date, timedelta
from pathlib import Path

import pytest

from app import audit, clock, db
from app.models import StatusUpdate
from app.v2 import client as v2client
from app.v2.client import (
    API_TOKEN_ENV,
    WEBHOOK_SECRET_ENV,
    FileTransport,
    HttpTransport,
    PermanentError,
    RetryPolicy,
    V2Client,
    WebhookInbox,
    WebhookTransport,
    transport_from_env,
)
from app.v2.transport_stub import (
    PORT_RANGE,
    ContractStub,
    FakeClock,
    FileDropStub,
    StubServer,
    WebhookReceiverServer,
    load_fixture_items,
    send_webhook,
)

WIDE = (date(2020, 1, 1), date(2040, 1, 1))
V2_ID = "V2-RNW-900001"
EXTRAS = ["branch_code", "customer.alternate_contact_ref", "policy.previous_insurer_ref", "vehicle.chassis_last4"]


@pytest.fixture
def token(monkeypatch) -> str:
    value = secrets.token_hex(12)  # throwaway, made up for this test only
    monkeypatch.setenv(API_TOKEN_ENV, value)
    return value


@pytest.fixture
def webhook_secret(monkeypatch) -> str:
    value = secrets.token_hex(16)
    monkeypatch.setenv(WEBHOOK_SECRET_ENV, value)
    return value


@pytest.fixture
def stub() -> ContractStub:
    return ContractStub(load_fixture_items())


@pytest.fixture
def server(stub, token):
    with StubServer(stub, token_env=API_TOKEN_ENV) as running:
        yield running


def _status(event: str = "insurer_chosen", n: int = 1) -> StatusUpdate:
    return StatusUpdate(
        renewal_id=V2_ID, event=event, occurred_at=clock.now().replace(microsecond=0), channel="whatsapp",
        detail={"insurer_code": "INSURER_B"}, idempotency_key=f"{V2_ID}-{event}-{n}",
    )


def _client(transport, fake_clock=None) -> V2Client:
    return V2Client(transport, clock=fake_clock or FakeClock(), policy=RetryPolicy(max_attempts=4, base_delay=0.5))


# ------------------------------------------------------------------ HTTP: an API we call


def test_the_stub_binds_loopback_in_the_agreed_port_range(server):
    assert server.host == "127.0.0.1"
    assert PORT_RANGE[0] <= server.port <= PORT_RANGE[1]
    assert PORT_RANGE == (4650, 4699)
    assert server.base_url == f"http://127.0.0.1:{server.port}"


def test_two_stub_servers_never_share_a_port(stub, webhook_secret):
    """On Windows, SO_REUSEADDR lets a second server bind a port that is already listening; the stub must not."""
    import socket

    with StubServer(stub) as first, WebhookReceiverServer(WebhookInbox()) as second:
        assert first.port != second.port
        intruder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            intruder.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            with pytest.raises(OSError):
                intruder.bind(("127.0.0.1", first.port))
        finally:
            intruder.close()


def test_http_fetch_and_push(conn, make_renewal, server, stub):
    make_renewal(renewal_id=V2_ID)
    v2 = _client(HttpTransport(server.base_url, timeout=2.0))
    page = v2.fetch_renewals_due(*WIDE, limit=5)
    assert len(page["items"]) == 5 and page["next_cursor"] is not None
    rest = v2.fetch_renewals_due(*WIDE, cursor=page["next_cursor"], limit=5)
    assert len(rest["items"]) == 2 and rest["next_cursor"] is None
    assert page["extra_fields"] == EXTRAS
    ack = v2.push_status(conn, _status())
    assert ack.accepted
    assert stub.stored_count(f"{V2_ID}-insurer_chosen-1") == 1


def test_every_outbound_http_call_carries_the_key_and_the_token(conn, make_renewal, server, token):
    make_renewal(renewal_id=V2_ID)
    v2 = _client(HttpTransport(server.base_url, timeout=2.0))
    v2.push_status(conn, _status())
    request = server.requests[-1]
    assert request["method"] == "POST" and request["path"] == "/v2/status"
    assert request["headers"]["idempotency-key"] == f"{V2_ID}-insurer_chosen-1"
    assert request["headers"]["authorization"] == f"Bearer {token}"
    assert json.loads(request["body"])["idempotency_key"] == f"{V2_ID}-insurer_chosen-1"


def test_http_retries_503_then_succeeds_without_a_second_copy(conn, make_renewal, server, stub):
    make_renewal(renewal_id=V2_ID)
    fake = FakeClock()
    v2 = _client(HttpTransport(server.base_url, timeout=2.0), fake)
    stub.fail_next(2, "unavailable")
    assert v2.push_status(conn, _status()).accepted
    assert fake.sleeps == [0.5, 1.0]
    assert [r["status"] for r in server.requests if r["method"] == "POST"] == [503, 503, 200]
    assert stub.stored_count(f"{V2_ID}-insurer_chosen-1") == 1


def test_http_honours_retry_after(conn, make_renewal, server, stub):
    make_renewal(renewal_id=V2_ID)
    fake = FakeClock()
    v2 = _client(HttpTransport(server.base_url, timeout=2.0), fake)
    stub.fail_next(1, "rate_limited", retry_after=2)
    assert v2.push_status(conn, _status()).accepted
    assert fake.sleeps == [2.0]


def test_http_lost_answer_and_timeout_are_retried_and_stored_once(conn, make_renewal, server, stub):
    make_renewal(renewal_id=V2_ID)
    v2 = _client(HttpTransport(server.base_url, timeout=0.3))
    stub.fail_next(1, "lose_ack")
    ack = v2.push_status(conn, _status())
    assert ack.accepted and ack.code == "DUPLICATE"
    stub.fail_next(1, "timeout")
    assert v2.push_status(conn, _status("replied")).accepted
    assert stub.stored_count(f"{V2_ID}-insurer_chosen-1") == 1
    assert stub.stored_count(f"{V2_ID}-replied-1") == 1


def test_http_without_the_token_is_refused_and_not_retried(conn, make_renewal, server, monkeypatch):
    make_renewal(renewal_id=V2_ID)
    monkeypatch.delenv(API_TOKEN_ENV)
    fake = FakeClock()
    v2 = _client(HttpTransport(server.base_url, timeout=2.0), fake)
    with pytest.raises(PermanentError):
        v2.fetch_renewals_due(*WIDE)
    assert fake.sleeps == []


def test_http_errors_never_show_the_token(server, token, monkeypatch):
    monkeypatch.setenv(API_TOKEN_ENV, token + "-wrong")
    transport = HttpTransport(server.base_url, timeout=2.0)
    with pytest.raises(PermanentError) as caught:
        transport.fetch_page(*WIDE, None, 10)
    assert token not in str(caught.value) and token not in repr(transport)


@pytest.mark.parametrize("url", ["https://v2.example.com", "http://10.0.0.5:4650", "http://0.0.0.0:4650",
                                 "ftp://127.0.0.1:4650", "http://127.0.0.1:4300"])
def test_http_refuses_anything_but_the_local_stub(url):
    with pytest.raises(ValueError):
        HttpTransport(url)


# ------------------------------------------------------------------ webhook: v2.0 calls us, we call their address


@pytest.fixture
def inbox(webhook_secret) -> WebhookInbox:
    return WebhookInbox()


@pytest.fixture
def receiver(inbox):
    with WebhookReceiverServer(inbox) as running:
        yield running


def test_a_signed_delivery_is_taken_and_listed(receiver, inbox, webhook_secret):
    status, body = send_webhook(receiver.url, load_fixture_items(), webhook_secret, delivery_id="DLV-0001")
    assert status == 202
    assert body["accepted"] == 7 and body["rejected"] == [] and body["extra_fields"] == EXTRAS
    page = WebhookTransport(inbox).fetch_page(*WIDE, None, 200)
    assert len(page["items"]) == 7


def test_a_delivery_with_a_bad_signature_or_old_timestamp_is_refused(receiver, inbox, webhook_secret):
    status, _ = send_webhook(receiver.url, load_fixture_items(), "not-the-secret", delivery_id="DLV-0002")
    assert status == 401
    stale = clock.now() - timedelta(minutes=30)
    status, _ = send_webhook(receiver.url, load_fixture_items(), webhook_secret, delivery_id="DLV-0003", at=stale)
    assert status == 401
    assert WebhookTransport(inbox).fetch_page(*WIDE, None, 200)["items"] == []


def test_a_receiver_with_no_secret_set_refuses_everything(receiver, inbox, monkeypatch, webhook_secret):
    monkeypatch.delenv(WEBHOOK_SECRET_ENV)
    status, _ = send_webhook(receiver.url, load_fixture_items(), webhook_secret, delivery_id="DLV-0004")
    assert status == 401


def test_a_replayed_delivery_is_taken_once(receiver, inbox, webhook_secret):
    first, _ = send_webhook(receiver.url, load_fixture_items(), webhook_secret, delivery_id="DLV-0005")
    again, body = send_webhook(receiver.url, load_fixture_items(), webhook_secret, delivery_id="DLV-0005")
    assert (first, again) == (202, 200) and body["duplicate"] is True
    assert inbox.deliveries == ["DLV-0005"]


def test_a_delivery_with_one_bad_record_keeps_the_good_ones(receiver, inbox, webhook_secret):
    items = load_fixture_items()
    items[0]["policy"]["expiry_date"] = "2026-02-30"
    status, body = send_webhook(receiver.url, items, webhook_secret, delivery_id="DLV-0006")
    assert status == 202
    assert body["accepted"] == 6
    assert body["rejected"] == [{"renewal_id": V2_ID, "problems": [{"path": "policy.expiry_date", "code": "bad_date"}]}]


def test_webhook_outbound_goes_to_their_address(conn, make_renewal, inbox, server, stub, webhook_secret):
    make_renewal(renewal_id=V2_ID)
    v2 = _client(WebhookTransport(inbox, outbound=HttpTransport(server.base_url, timeout=2.0)))
    assert v2.push_status(conn, _status()).accepted
    assert stub.stored_count(f"{V2_ID}-insurer_chosen-1") == 1


def test_a_webhook_transport_with_no_outbound_address_cannot_send(inbox):
    with pytest.raises(PermanentError):
        WebhookTransport(inbox).send("status", {}, "key-1")


# ------------------------------------------------------------------ scheduled file


@pytest.fixture
def drop(tmp_path) -> FileDropStub:
    return FileDropStub(tmp_path / "in", tmp_path / "out")


def test_the_nightly_file_is_read(drop):
    drop.write_nightly(load_fixture_items(), date(2026, 11, 25))
    v2 = _client(FileTransport(drop.inbound_dir, drop.outbound_dir))
    page = v2.fetch_renewals_due(*WIDE)
    assert len(page["items"]) == 7 and page["extra_fields"] == EXTRAS


def test_a_half_written_file_is_not_read(drop):
    drop.write_nightly(load_fixture_items(), date(2026, 11, 25))
    (drop.inbound_dir / "renewals_due_20261126.json.part").write_text('{"items": [', encoding="utf-8")
    page = FileTransport(drop.inbound_dir, drop.outbound_dir).fetch_page(*WIDE, None, 200)
    assert len(page["items"]) == 7


def test_a_broken_file_names_the_file_and_stops(drop):
    (drop.inbound_dir).mkdir(parents=True, exist_ok=True)
    (drop.inbound_dir / "renewals_due_20261126.json").write_text('{"items": [', encoding="utf-8")
    with pytest.raises(PermanentError) as caught:
        FileTransport(drop.inbound_dir, drop.outbound_dir).fetch_page(*WIDE, None, 200)
    assert "renewals_due_20261126.json" in str(caught.value)


def test_the_newest_file_wins_for_a_renewal_sent_twice(drop):
    items = load_fixture_items()
    drop.write_nightly(items, date(2026, 11, 24))
    changed = json.loads(json.dumps(items[0]))
    changed["policy"]["idv"] = 999000
    drop.write_nightly([changed], date(2026, 11, 25))
    page = FileTransport(drop.inbound_dir, drop.outbound_dir).fetch_page(*WIDE, None, 200)
    assert len(page["items"]) == 7
    assert next(i for i in page["items"] if i["renewal_id"] == V2_ID)["policy"]["idv"] == 999000


def test_file_pushes_are_written_once_per_key_and_acks_come_back(conn, make_renewal, drop):
    make_renewal(renewal_id=V2_ID)
    v2 = _client(FileTransport(drop.inbound_dir, drop.outbound_dir))
    first = v2.push_status(conn, _status())
    assert first.accepted and first.v2_reference.startswith("FILE-")
    # The same key again, even from a fresh client with an empty outbox, is not written twice.
    conn.execute("DELETE FROM v2_outbox")
    again = _client(FileTransport(drop.inbound_dir, drop.outbound_dir)).push_status(conn, _status())
    assert again.accepted and again.code == "DUPLICATE"
    lines = drop.read_outbound()
    assert [line["idempotency_key"] for line in lines] == [f"{V2_ID}-insurer_chosen-1"]
    assert lines[0]["kind"] == "status"

    drop.write_acks()  # v2.0's nightly pick-up answers with an ack file
    acks = FileTransport(drop.inbound_dir, drop.outbound_dir).read_acks()
    assert acks[f"{V2_ID}-insurer_chosen-1"].accepted is True


# ------------------------------------------------------------------ one interface, three transports


@pytest.fixture(params=["http", "webhook", "file"])
def any_transport(request, stub, token, webhook_secret, tmp_path):
    if request.param == "file":
        drop = FileDropStub(tmp_path / "in", tmp_path / "out")
        drop.write_nightly(stub.items, date(2026, 11, 25))
        yield FileTransport(drop.inbound_dir, drop.outbound_dir), (lambda key: drop.count_key(key))
        return
    with StubServer(stub, token_env=API_TOKEN_ENV) as running:
        http = HttpTransport(running.base_url, timeout=2.0)
        if request.param == "http":
            yield http, stub.stored_count
            return
        inbox = WebhookInbox()
        with WebhookReceiverServer(inbox) as receiving:
            status, _ = send_webhook(receiving.url, stub.items, webhook_secret, delivery_id="DLV-ALL")
            assert status == 202  # the delivery reached our receiver, not the stub's port
            yield WebhookTransport(inbox, outbound=http), stub.stored_count


def test_every_transport_does_the_same_three_calls(conn, make_renewal, any_transport):
    transport, stored = any_transport
    make_renewal(renewal_id=V2_ID)
    v2 = _client(transport)
    page = v2.fetch_renewals_due(*WIDE)
    assert len(page["items"]) == 7 and page["extra_fields"] == EXTRAS
    assert v2.push_status(conn, _status()).accepted
    assert v2.push_status(conn, _status()).code == "DUPLICATE"
    assert stored(f"{V2_ID}-insurer_chosen-1") == 1
    from app.v2.transport_stub import load_fixture

    assert v2.push_renewed_policy(conn, load_fixture("renewed_policy.json")).accepted
    assert stored(f"{V2_ID}-renewed_policy-1") == 1


# ------------------------------------------------------------------ choosing a transport, and the importer


def test_the_demo_default_is_still_the_mock():
    from app.v2 import get_adapter
    from app.v2.mock import MockAdapter

    assert transport_from_env({}) is None
    assert isinstance(get_adapter(), MockAdapter)


def test_transport_from_env_builds_each_kind(tmp_path, monkeypatch):
    built = transport_from_env({"RENEWALS_V2_TRANSPORT": "file", "RENEWALS_V2_FILE_IN": str(tmp_path / "in"),
                                "RENEWALS_V2_FILE_OUT": str(tmp_path / "out")})
    assert isinstance(built, FileTransport)
    built = transport_from_env({"RENEWALS_V2_TRANSPORT": "http", "RENEWALS_V2_BASE_URL": "http://127.0.0.1:4650"})
    assert isinstance(built, HttpTransport)
    built = transport_from_env({"RENEWALS_V2_TRANSPORT": "webhook", "RENEWALS_V2_OUTBOUND_URL": "http://127.0.0.1:4651"})
    assert isinstance(built, WebhookTransport)
    with pytest.raises(ValueError):
        transport_from_env({"RENEWALS_V2_TRANSPORT": "carrier-pigeon"})
    with pytest.raises(ValueError):
        transport_from_env({"RENEWALS_V2_TRANSPORT": "http"})  # no address named


def test_the_importer_takes_the_client_and_keeps_extra_fields(conn, server):
    from app.v2.importer import import_due, import_due_report

    v2 = _client(HttpTransport(server.base_url, timeout=2.0))
    report = import_due_report(conn, adapter=v2)
    assert report["added"] == 7 and report["rejected"] == [] and report["extra_fields"] == EXTRAS
    row = conn.execute("SELECT * FROM renewals WHERE v2_renewal_id = 'V2-RNW-900003'").fetchone()
    assert db.from_json(row["record"], {})["branch_code"] == "BR-SYN-01"
    imported = audit.list(conn, row["id"], action="record_imported")
    assert imported[0]["detail"]["extra_fields"] == EXTRAS
    not_opted = conn.execute("SELECT consent_opted_in FROM renewals WHERE v2_renewal_id = 'V2-RNW-900007'").fetchone()
    assert not_opted[0] == 0
    assert import_due(conn, adapter=v2) == 0  # a second run changes nothing


def test_the_importer_skips_rejected_records_and_reports_them(conn, stub, server):
    from app.v2.importer import import_due_report

    stub.items[0]["customer"].pop("opt_in_source")
    report = import_due_report(conn, adapter=_client(HttpTransport(server.base_url, timeout=2.0)))
    assert report["added"] == 6
    assert report["rejected"] == [{"renewal_id": V2_ID, "problems": [{"path": "customer.opt_in_source", "code": "consent"}]}]
    assert conn.execute("SELECT 1 FROM renewals WHERE v2_renewal_id = ?", (V2_ID,)).fetchone() is None


def test_the_default_importer_still_reads_the_mock(conn):
    from app.v2.importer import import_due

    assert import_due(conn) == 60


# ------------------------------------------------------------------ gate findings: redirects, bad Retry-After


class _RedirectingServer:
    """A loopback server that answers every request with a redirect off the machine (never followed here)."""

    def __init__(self, location: str) -> None:
        import threading
        from http.server import BaseHTTPRequestHandler

        from app.v2.transport_stub import _bind

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                return

            def _redirect(self):
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                self.send_response(302)
                self.send_header("Location", location)
                self.send_header("Content-Length", "0")
                self.end_headers()

            do_GET = do_POST = _redirect

        self.server = _bind(Handler, None)
        self._thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)

    def __enter__(self):
        self._thread.start()
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def redirects_built(monkeypatch):
    """Record any redirected request urllib would build, and build none (so no packet can leave)."""
    import urllib.request

    built = []

    def record(self, req, fp, code, msg, headers, newurl):
        built.append({"url": newurl, "authorization": req.get_header("Authorization")})
        return None

    monkeypatch.setattr(urllib.request.HTTPRedirectHandler, "redirect_request", record)
    return built


def test_a_redirect_off_the_machine_is_refused_and_the_token_never_follows(conn, make_renewal, token, redirects_built):
    make_renewal(renewal_id=V2_ID)
    with _RedirectingServer("http://192.0.2.1:9/steal") as base_url:  # a documentation address, never reached
        fake = FakeClock()
        v2 = _client(HttpTransport(base_url, timeout=2.0), fake)
        with pytest.raises(PermanentError) as caught:
            v2.fetch_renewals_due(*WIDE)
        assert "redirect" in str(caught.value).lower()
        ack = v2.push_status(conn, _status())
    assert ack.accepted is False and "redirect" in ack.message.lower()
    assert redirects_built == []  # no redirected request was even built, so the token went nowhere
    assert fake.sleeps == []  # and a redirect is not retried
    assert token not in str(caught.value) and token not in ack.message


def test_a_redirect_even_to_loopback_is_not_followed(redirects_built, token):
    with _RedirectingServer("http://127.0.0.1:4651/v2/renewals-due") as base_url:
        with pytest.raises(PermanentError):
            HttpTransport(base_url, timeout=2.0).fetch_page(*WIDE, None, 10)
    assert redirects_built == []


@pytest.mark.parametrize("value", ["nan", "NaN", "inf", "-inf", "-5", "Wed, 21 Oct 2026 07:28:00 GMT", "soon"])
def test_an_unreadable_retry_after_falls_back_to_the_computed_backoff(conn, make_renewal, server, stub, value):
    make_renewal(renewal_id=V2_ID)
    fake = FakeClock()
    v2 = _client(HttpTransport(server.base_url, timeout=2.0), fake)
    stub.fail_next(1, "rate_limited", retry_after=value)
    assert v2.push_status(conn, _status()).accepted
    assert fake.sleeps == [0.5]  # base delay for attempt 1: the header was ignored
    assert stub.stored_count(f"{V2_ID}-insurer_chosen-1") == 1


# ------------------------------------------------------------------ review finding: a torn last line from a crash


def _status_with(note: str, event: str = "replied", n: int = 1) -> StatusUpdate:
    return StatusUpdate(
        renewal_id=V2_ID, event=event, occurred_at=clock.now().replace(microsecond=0), channel="whatsapp",
        detail={"note": note}, idempotency_key=f"{V2_ID}-{event}-{n}",
    )


def _tear(drop: FileDropStub, fragment: bytes) -> Path:
    """Append a line cut off mid-write, with no newline, as a crash would leave it."""
    path = sorted(drop.outbound_dir.glob("v2_out_*.jsonl"))[-1]
    with path.open("ab") as handle:
        handle.write(fragment)
    return path


@pytest.mark.parametrize("fragment", [
    '{"kind":"status","idempotency_key":"torn-1","payload":{"n":"र'.encode("utf-8")[:-1],  # cuts a character
    b'{"kind":"status","idempotency_key":"torn-1","payl',  # plain ASCII cut
], ids=["multi-byte", "ascii"])
def test_a_torn_last_line_never_blocks_later_pushes(conn, make_renewal, drop, fragment):
    make_renewal(renewal_id=V2_ID)
    v2 = _client(FileTransport(drop.inbound_dir, drop.outbound_dir))
    assert v2.push_status(conn, _status_with("नमस्ते", n=1)).accepted
    path = _tear(drop, fragment)

    second = v2.push_status(conn, _status_with("नमस्ते", n=2))
    assert second.accepted and second.code is None  # written, not mistaken for a duplicate
    # The new line is a line of its own, not glued onto the torn one, so the ledger can read its key back.
    again = _client(FileTransport(drop.inbound_dir, drop.outbound_dir))
    conn.execute("DELETE FROM v2_outbox")
    assert again.push_status(conn, _status_with("नमस्ते", n=2)).code == "DUPLICATE"
    assert again.push_status(conn, _status_with("नमस्ते", n=1)).code == "DUPLICATE"
    assert again.retry_pending(conn) == []

    keys = [line["idempotency_key"] for line in drop.read_outbound()]
    assert keys == [f"{V2_ID}-replied-1", f"{V2_ID}-replied-2"]  # the torn line is not counted as written
    assert path.read_bytes().count(b"\n") == 3  # line 1, the torn fragment closed off, line 2


def test_a_torn_line_with_a_pending_outbox_row_is_sent_again_by_retry_pending(conn, make_renewal, drop):
    """What a crash mid-write leaves: the outbox row pending and half the line in the file. The key was never
    confirmed, so retry_pending writes it again, once, as a whole line."""
    make_renewal(renewal_id=V2_ID)
    v2 = _client(FileTransport(drop.inbound_dir, drop.outbound_dir))
    assert v2.push_status(conn, _status_with("ok", n=1)).accepted
    pending = _status_with("नमस्ते", n=2).model_dump(mode="json")
    line = json.dumps({"kind": "status", "idempotency_key": pending["idempotency_key"], "payload": pending},
                      ensure_ascii=False).encode("utf-8")
    _tear(drop, line[: line.index("नमस्ते".encode("utf-8")) + 4])  # cut inside the Devanagari text
    conn.execute("INSERT INTO v2_outbox (kind, renewal_id, payload, idempotency_key, ack, at) "
                 "SELECT 'status', id, ?, ?, NULL, '2026-11-25T10:00:00+05:30' FROM renewals WHERE v2_renewal_id = ?",
                 (db.to_json(pending), pending["idempotency_key"], V2_ID))
    results = v2.retry_pending(conn)
    assert [(key, ack.accepted, ack.code) for key, ack in results] == [(f"{V2_ID}-replied-2", True, None)]
    assert [line["idempotency_key"] for line in drop.read_outbound()] == [f"{V2_ID}-replied-1", f"{V2_ID}-replied-2"]
    assert v2.retry_pending(conn) == []


def test_an_unreadable_outbound_folder_is_a_transient_error_not_a_crash(conn, make_renewal, drop, monkeypatch):
    make_renewal(renewal_id=V2_ID)
    transport = FileTransport(drop.inbound_dir, drop.outbound_dir)
    v2 = _client(transport)
    assert v2.push_status(conn, _status_with("ok", n=1)).accepted

    def unreadable(self, *args, **kwargs):
        raise PermissionError("simulated")

    monkeypatch.setattr(Path, "read_bytes", unreadable)
    ack = v2.push_status(conn, _status_with("ok", n=2))
    assert ack.accepted is False and "outbox" in ack.message  # kept pending, not raised
