"""A local mock of the WhatsApp Business Cloud API, for tests and a manual dry run (RR-18).

Nothing here talks to Meta. The server binds 127.0.0.1 only, on a port in 4650-4699, and answers the
few calls the adapter in ``app.channel.whatsapp_cloud`` makes:

* ``POST /<version>/<phone-number-id>/messages``            send one message; answers a synthetic message id
* ``POST /<version>/<business-account-id>/message_templates`` submit a template; answers PENDING
* ``GET  /<version>/<business-account-id>/message_templates`` the submitted templates and their status

Every request is recorded in ``requests`` as (method, path, JSON body, whether an Authorization header
was present and matched). The token itself is never recorded or printed.

A test scripts the next answers with ``script(...)``: ``"ok"``, ``"http_500"``, ``"hang"`` (answer
later than the client waits), ``"drop"`` (close the connection with no answer) or
``("error", http_status, code, message)`` for one of the service's error bodies.

The shapes follow the service's documentation as remembered when this was written; every field is
listed as an open item in docs/whatsapp-go-live.md. Run ``python -m app.channel.mock_cloud_server``
for a dry run (see that note, section 11).
"""

from __future__ import annotations

import argparse
import hmac
import itertools
import json
import socket
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

HOST = "127.0.0.1"
PORT_RANGE = range(4650, 4700)
HANG_SECONDS = 2.0
SESSION_TYPES = ("text", "interactive", "document", "template")


@dataclass
class Recorded:
    """One request the mock received. ``auth_ok`` says the bearer token matched; the token is not kept."""

    method: str
    path: str
    body: Any
    auth_present: bool
    auth_ok: bool


@dataclass
class _State:
    expected_token: str | None
    requests: list[Recorded] = field(default_factory=list)
    script: deque = field(default_factory=deque)
    templates: list[dict[str, Any]] = field(default_factory=list)
    ids: Any = field(default_factory=lambda: itertools.count(1))
    lock: threading.Lock = field(default_factory=threading.Lock)


def _error_body(code: int, message: str) -> dict[str, Any]:
    return {"error": {"message": message, "type": "OAuthException", "code": code, "fbtrace_id": "SYNTHETIC-TRACE"}}


class _Handler(BaseHTTPRequestHandler):
    server_version = "MockCloudAPI/1"
    # Keep-alive, so on a normal answer the client closes first and the TIME_WAIT stays on its side: on Windows the
    # port is held exclusively (RR-143) and a TIME_WAIT on it would keep it taken for minutes ("drop" and malformed
    # requests still close from here; the port scan skips a port held that way). Every answer has a Content-Length.
    protocol_version = "HTTP/1.1"
    state: _State  # set on the subclass made per server

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - the base class names it
        """Silent: the request line could carry ids, and tests read the recorded list instead."""

    # ------------------------------------------------------------------ helpers

    def _auth(self) -> tuple[bool, bool]:
        header = self.headers.get("Authorization") or ""
        present = header.startswith("Bearer ") and len(header) > len("Bearer ")
        expected = self.state.expected_token
        ok = present and (expected is None or hmac.compare_digest(header[len("Bearer "):], expected))
        return present, ok

    def _send_json(self, status: int, payload: Any) -> None:
        raw = json.dumps(payload).encode("utf-8")
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True  # the client gave up first ("hang"): that is the point, not an error

    def _read_body(self) -> Any:
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        try:
            return json.loads(raw) if raw else None
        except ValueError:
            return {"_unparsed": True}

    def _next_behaviour(self) -> Any:
        with self.state.lock:
            return self.state.script.popleft() if self.state.script else "ok"

    # ------------------------------------------------------------------ routes

    def do_GET(self) -> None:  # noqa: N802 - the base class names it
        present, ok = self._auth()
        path = self.path.split("?", 1)[0]
        with self.state.lock:
            self.state.requests.append(Recorded("GET", path, None, present, ok))
        if not ok:
            self._send_json(401, _error_body(190, "Invalid OAuth access token (mock)."))
            return
        if path.endswith("/message_templates"):
            with self.state.lock:
                data = [dict(item) for item in self.state.templates]
            self._send_json(200, {"data": data})
            return
        self._send_json(404, _error_body(100, "Unknown path (mock)."))

    def do_POST(self) -> None:  # noqa: N802 - the base class names it
        present, ok = self._auth()
        path = self.path.split("?", 1)[0]
        body = self._read_body()
        with self.state.lock:
            self.state.requests.append(Recorded("POST", path, body, present, ok))
        behaviour = self._next_behaviour()

        if behaviour == "drop":
            self.close_connection = True
            try:
                self.connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            return
        if behaviour == "hang":
            time.sleep(HANG_SECONDS)
            behaviour = "ok"
        if behaviour == "http_500":
            self._send_json(500, _error_body(2, "Service temporarily unavailable (mock)."))
            return
        if isinstance(behaviour, tuple) and behaviour[0] == "error":
            _, status, code, message = behaviour
            self._send_json(int(status), _error_body(int(code), str(message)))
            return
        if not ok:
            self._send_json(401, _error_body(190, "Invalid OAuth access token (mock)."))
            return

        if path.endswith("/messages"):
            self._messages(body)
        elif path.endswith("/message_templates"):
            self._templates(body)
        else:
            self._send_json(404, _error_body(100, "Unknown path (mock)."))

    def _messages(self, body: Any) -> None:
        problem = _check_message(body)
        if problem:
            self._send_json(400, _error_body(100, f"Invalid parameter (mock): {problem}"))
            return
        number = next(self.state.ids)
        self._send_json(
            200,
            {
                "messaging_product": "whatsapp",
                "contacts": [{"input": body["to"], "wa_id": body["to"]}],
                "messages": [{"id": f"wamid.MOCK-{number:06d}", "message_status": "accepted"}],
            },
        )

    def _templates(self, body: Any) -> None:
        if not isinstance(body, dict) or not body.get("name") or not body.get("language") or not body.get("components"):
            self._send_json(400, _error_body(100, "Invalid parameter (mock): name, language and components are needed."))
            return
        number = next(self.state.ids)
        record = {
            "id": f"MOCK-TEMPLATE-{number:06d}",
            "name": body["name"],
            "language": body["language"],
            "status": "PENDING",
            "category": body.get("category"),
        }
        with self.state.lock:
            self.state.templates.append(record)
        self._send_json(200, {"id": record["id"], "status": "PENDING", "category": body.get("category")})


def _check_message(body: Any) -> str | None:
    """The few checks the mock makes, so a malformed payload fails the test that built it."""
    if not isinstance(body, dict):
        return "the body is not a JSON object"
    if body.get("messaging_product") != "whatsapp":
        return "messaging_product must be whatsapp"
    if not str(body.get("to") or "").isdigit():
        return "to must be digits only"
    kind = body.get("type")
    if kind not in SESSION_TYPES:
        return f"type {kind!r} is not one the adapter sends"
    if kind not in body:
        return f"the {kind} object is missing"
    if kind == "template":
        template = body["template"]
        if not template.get("name") or not (template.get("language") or {}).get("code"):
            return "a template needs a name and a language code"
    return None


class MockCloudServer:
    """The mock on 127.0.0.1. Use as a context manager, or call ``start()`` and ``stop()``.

    ``expected_token`` is compared with the bearer token of each request (a 401 when it differs);
    None accepts any token. ``port`` 0 takes the first free port in 4650-4699.
    """

    def __init__(self, port: int = 0, expected_token: str | None = None) -> None:
        self._state = _State(expected_token=expected_token)
        handler = type("_BoundHandler", (_Handler,), {"state": self._state})
        self._httpd = _bind(port, handler)
        self._httpd.daemon_threads = True
        self._thread: threading.Thread | None = None

    @property
    def port(self) -> int:
        return int(self._httpd.server_address[1])

    @property
    def base_url(self) -> str:
        return f"http://{HOST}:{self.port}"

    @property
    def requests(self) -> list[Recorded]:
        with self._state.lock:
            return list(self._state.requests)

    @property
    def templates(self) -> list[dict[str, Any]]:
        with self._state.lock:
            return [dict(item) for item in self._state.templates]

    def script(self, *behaviours: Any) -> None:
        """Queue the answers to the next POSTs, in order. Afterwards every POST is answered ``ok``."""
        with self._state.lock:
            self._state.script.extend(behaviours)

    def set_template_status(self, name: str, language: str, status: str) -> None:
        """Change the stored status of a submitted template (as Meta's review would)."""
        with self._state.lock:
            for item in self._state.templates:
                if item["name"] == name and item["language"] == language:
                    item["status"] = status

    def start(self) -> "MockCloudServer":
        self._thread = threading.Thread(target=self._httpd.serve_forever, name="mock-cloud-api", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
        if self._thread is not None:
            self._thread.join(timeout=5)

    def __enter__(self) -> "MockCloudServer":
        return self.start()

    def __exit__(self, *exc: Any) -> None:
        self.stop()


class _ExclusiveServer(ThreadingHTTPServer):
    """A loopback server that owns its port alone (RR-143; the same rule as the v2 contract stub's, RR-19).

    ``HTTPServer`` sets SO_REUSEADDR. On Windows that lets a second process bind a port that is already
    listening, so two pytest processes' mocks shared 4650 and one received the other's requests (finding
    R2-9). There reuse is off and the port is claimed with SO_EXCLUSIVEADDRUSE. On POSIX SO_REUSEADDR only
    lets a port in TIME_WAIT be bound again, so it stays on; SO_REUSEPORT, which would share a listening
    port, is always off.
    """

    allow_reuse_address = not hasattr(socket, "SO_EXCLUSIVEADDRUSE")
    allow_reuse_port = False

    def server_bind(self) -> None:
        exclusive = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)  # Windows only
        if exclusive is not None:
            self.socket.setsockopt(socket.SOL_SOCKET, exclusive, 1)
        self._open: set[socket.socket] = set()
        self._open_lock = threading.Lock()
        super().server_bind()

    def process_request(self, request: Any, client_address: Any) -> None:
        with self._open_lock:
            self._open.add(request)
        super().process_request(request, client_address)

    def shutdown_request(self, request: Any) -> None:
        with self._open_lock:
            self._open.discard(request)
        super().shutdown_request(request)

    def server_close(self) -> None:
        """Also end kept-alive connections, so no late request reaches a mock that has stopped."""
        super().server_close()
        with self._open_lock:
            still_open, self._open = list(self._open), set()
        for request in still_open:
            try:
                request.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def _bind(port: int, handler: type) -> ThreadingHTTPServer:
    if port:
        if port not in PORT_RANGE:
            raise ValueError(f"The mock binds only ports {PORT_RANGE.start}-{PORT_RANGE.stop - 1}, not {port}.")
        return _ExclusiveServer((HOST, port), handler)
    for candidate in PORT_RANGE:
        try:
            return _ExclusiveServer((HOST, candidate), handler)
        except OSError:
            continue
    raise OSError(f"No free port in {PORT_RANGE.start}-{PORT_RANGE.stop - 1} for the mock.")


def main(argv: list[str] | None = None) -> int:
    """Serve the mock until Ctrl-C, printing each request's method, path and message type (never a token)."""
    parser = argparse.ArgumentParser(description="Local mock of the Cloud API (127.0.0.1, ports 4650-4699).")
    parser.add_argument("--port", type=int, default=PORT_RANGE.start)
    args = parser.parse_args(argv)
    server = MockCloudServer(port=args.port).start()
    print(f"Mock Cloud API on {server.base_url}  (set RENEWALS_WA_API_BASE to this; any token is accepted)")
    seen = 0
    try:
        while True:
            time.sleep(0.5)
            current = server.requests
            for item in current[seen:]:
                kind = item.body.get("type") if isinstance(item.body, dict) else "-"
                print(f"{item.method} {item.path} type={kind} auth_present={item.auth_present}")
            seen = len(current)
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
