"""RR-143 (R2-9): the mock Cloud API owns its port alone, so one test's request never lands on another's mock.

The cause of R2-9: ``test_seeding_with_the_cloud_channel_on_sends_nothing_to_the_cloud_api`` (in
tests/test_rr18_gate_fixes.py) failed when six pytest processes ran side by side on Windows. Its mock had
received a ``payment_received`` template carrying ``DEMO-PAY-00A0B0``: not a seeded reference, but the
constant of the receipt tests in other files, sent to the same ``/vTEST/000000000000001/messages`` with the
same placeholder token. The mock took the first free port in 4650-4699 with a plain ``ThreadingHTTPServer``,
which sets SO_REUSEADDR. On Windows that lets a second process bind a port that is already listening, so two
processes' mocks could share 4650 and one got the other's requests. (Where SO_REUSEPORT is set, Linux and
macOS share a listening port the same way.) The v2 contract stub had been fixed for this in RR-19; the Cloud
mock had not. Seeding itself sends nothing: the last test below shows the seeding test still catches it if it did.
"""

from __future__ import annotations

import contextlib
import http.client
import json
import socket
import socketserver
import time
from pathlib import Path
from typing import Any, Iterator

import httpx
import pytest

from app import seed
from app.channel import whatsapp_cloud as wc
from app.channel.mock_cloud_server import HOST, PORT_RANGE, MockCloudServer

TOKEN = "placeholder-token-for-tests-only"


def _post(server: MockCloudServer, marker: str) -> None:
    body = {"messaging_product": "whatsapp", "to": "910000000101", "type": "text", "text": {"body": marker}}
    response = httpx.post(f"{server.base_url}/vTEST/000000000000001/messages", json=body,
                          headers={"Authorization": f"Bearer {TOKEN}"}, timeout=5)
    assert response.status_code == 200


def _markers(server: MockCloudServer) -> list[str]:
    return [r.body["text"]["body"] for r in server.requests if r.method == "POST"]


def test_a_second_listener_cannot_take_the_port_of_a_running_mock() -> None:
    """The way R2-9 happened: another process binds the mock's port with the most sharing the platform allows."""
    with MockCloudServer(expected_token=TOKEN) as server:
        probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if hasattr(socket, "SO_REUSEPORT"):
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
            with pytest.raises(OSError):
                probe.bind((HOST, server.port))
                probe.listen()
        finally:
            probe.close()


def test_two_mocks_never_share_a_port_even_when_the_server_class_allows_port_reuse(monkeypatch) -> None:
    """Even if the standard server class asks for SO_REUSEPORT, the mock does not: each request reaches its own mock."""
    monkeypatch.setattr(socketserver.TCPServer, "allow_reuse_port", True, raising=False)
    with MockCloudServer(expected_token=TOKEN) as first, MockCloudServer(expected_token=TOKEN) as second:
        assert first.port != second.port
        assert PORT_RANGE.start <= first.port < PORT_RANGE.stop and PORT_RANGE.start <= second.port < PORT_RANGE.stop
        for _ in range(10):
            _post(first, "to-first")
            _post(second, "to-second")
        assert _markers(first) == ["to-first"] * 10
        assert _markers(second) == ["to-second"] * 10


def test_a_port_a_mock_has_released_is_free_again_at_once() -> None:
    """Exclusive does not mean slow to reuse: a run of tests must not use up 4650-4699."""
    with MockCloudServer(expected_token=TOKEN) as server:
        port = server.port
        _post(server, "one")
    with MockCloudServer(port=port, expected_token=TOKEN) as again:
        _post(again, "two")
        assert _markers(again) == ["two"]


# ---------------------------------------------------------------- the seeding test still has teeth


@pytest.fixture
def mock(monkeypatch: pytest.MonkeyPatch) -> Iterator[MockCloudServer]:
    """The Cloud channel switched on and pointed at the mock, as in tests/test_rr18_gate_fixes.py."""
    with MockCloudServer(expected_token=TOKEN) as server:
        for name, value in ((wc.CHANNEL_ENV, "whatsapp_cloud"), (wc.TOKEN_ENV, TOKEN),
                            (wc.APP_SECRET_ENV, "placeholder-app-secret-for-tests-only"),
                            (wc.PHONE_NUMBER_ID_ENV, "000000000000001"), (wc.API_BASE_ENV, server.base_url),
                            (wc.API_VERSION_ENV, "vTEST"), (wc.TIMEOUT_ENV, "0.5")):
            monkeypatch.setenv(name, value)
        yield server


def test_without_the_simulator_pin_seeding_would_reach_the_mock(mock, monkeypatch) -> None:
    """The seeding test's assertion is live: drop the pin and the cast's messages go to the Cloud API mock."""
    monkeypatch.setattr(seed, "simulator_only", contextlib.nullcontext)
    with contextlib.suppress(Exception):  # the cast may stop at the first Cloud refusal; the POST is what counts
        seed.seed_if_empty()
    posts: list[Any] = [r for r in mock.requests if r.method == "POST"]
    assert posts, "seeding with no pin sent nothing to the mock: the seeding test could not catch a real send"
    assert all(r.path == "/vTEST/000000000000001/messages" for r in posts)


def _server_side_time_waits(port: int, client_ports: list[int]) -> list[int]:
    """Of these connections to ``port``, the ones whose server end (local ``port``) is in TIME_WAIT (state 06)."""
    local = f"0100007F:{port:04X}"
    remotes = {f"0100007F:{client:04X}": client for client in client_ports}
    with open("/proc/net/tcp", encoding="ascii") as table:
        rows = [line.split() for line in table.readlines()[1:]]
    return [remotes[row[2]] for row in rows if row[1] == local and row[2] in remotes and row[3] == "06"]


def test_a_kept_alive_connection_ends_when_its_mock_stops() -> None:
    """Keep-alive must not let a request reach a mock that has stopped while a new one holds its port."""
    body = json.dumps({"messaging_product": "whatsapp", "to": "910000000101", "type": "text", "text": {"body": "late"}})
    headers = {"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"}
    old = MockCloudServer(expected_token=TOKEN).start()
    connection = http.client.HTTPConnection(HOST, old.port, timeout=5)
    try:
        connection.request("POST", "/vTEST/000000000000001/messages", body=body, headers=headers)
        assert connection.getresponse().read()
        old.stop()
        with MockCloudServer(port=old.port, expected_token=TOKEN) as new:
            with pytest.raises((OSError, http.client.HTTPException)):
                connection.request("POST", "/vTEST/000000000000001/messages", body=body, headers=headers)
                connection.getresponse().read()
            assert len(old.requests) == 1 and new.requests == []
    finally:
        connection.close()


@pytest.mark.skipif(not Path("/proc/net/tcp").exists(), reason="reads the kernel's TCP table, which only Linux has")
def test_the_client_closes_first_so_no_time_wait_holds_the_mocks_port() -> None:
    """With the port held exclusively (Windows), a TIME_WAIT on the mock's side would keep the port taken for minutes
    and a run would use up 4650-4699. The mock speaks HTTP/1.1, so the client ends each connection and keeps the TIME_WAIT."""
    body = json.dumps({"messaging_product": "whatsapp", "to": "910000000101", "type": "text", "text": {"body": "hi"}})
    client_ports: list[int] = []
    with MockCloudServer(expected_token=TOKEN) as server:
        for _ in range(3):
            connection = http.client.HTTPConnection(HOST, server.port, timeout=5)
            connection.request("POST", "/vTEST/000000000000001/messages", body=body,
                               headers={"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"})
            client_ports.append(connection.sock.getsockname()[1])
            response = connection.getresponse()
            assert response.status == 200
            response.read()
            time.sleep(0.2)  # time for a server that closes first to do so
            connection.close()
        time.sleep(0.2)
        assert _server_side_time_waits(server.port, client_ports) == []
