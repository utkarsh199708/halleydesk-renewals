"""Drill 5 (RR-27): endpoint security review. Every route, its access rule, and attacks on each rule.

Two ways in, the same checks:

* fast (the test suite): requests are handed straight to the ASGI app, with the path given byte for
  byte (``..``, ``%2e``, ``%2f`` are not tidied away), so no socket is opened;
* full: the same requests on raw sockets to a real server (uvicorn) on 127.0.0.1:4650-4699, with a
  temp database and the same throwaway secret and access code.

The access code is a throwaway value made for the run; nothing reaches any other host.

    python scripts/drills/security.py
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import secrets
import sys
import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import unquote, urlencode, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))

import _common as c  # noqa: E402
from _common import Check, DrillResult, Finding  # noqa: E402

LEAK_MARKERS = (b"def get_settings", b"RENEWALS_SECRET", b"root:x:0:0", b"import ", b"Traceback (most recent",
                b"/home/", b"site-packages")
SAMPLE_PARAMS = {"renewal_id": "1", "message_id": "1", "policy_id": "1", "token": "not-a-token"}
EXPECTED_OPEN = frozenset({
    "/login", "/healthz", "/api/healthz", "/pay/{token}", "/pay/{token}/submit", "/api/policies/{policy_id}/pdf",
    "/webhooks/whatsapp",
})
"""The routes that may answer with no access cookie, pinned here (PRD FR-52), not read from the product's own
``is_open_path``: every other route must be refused, and a route the gate opens or closes against this list is a
problem S1 reports."""
OWN_CHECKS = {
    "/pay/{token}": "signed token (payment_id, exp); 400 tampered, 410 expired or not payable",
    "/pay/{token}/submit": "signed token as above; the event is signed in-process",
    "/api/policies/{policy_id}/pdf": "signed token ?t= (scope policy_pdf, this policy_id, exp); 403 / 410",
    "/api/payments/callback": "HMAC-SHA256 of '<timestamp>.<body>' and a timestamp within 5 minutes",
    "/webhooks/whatsapp": "GET: the verify token; POST: HMAC-SHA256 of the raw body (X-Hub-Signature-256)",
    "/login": "10 wrong codes a minute, counted across all visitors, then 429",
    "/healthz": "none (no data)", "/api/healthz": "none (no data)",
}


# --------------------------------------------------------------------------
# Two transports with one interface
# --------------------------------------------------------------------------


Response = tuple[int, dict[str, str], bytes]


class AsgiTransport:
    """Hand a request straight to the app, the path exactly as written."""

    label = "in-process ASGI (no socket)"

    def __init__(self, app: Any) -> None:
        self.app = app

    def reset_logins(self) -> None:
        """Forget the failed logins (they are counted in this process)."""
        from app import security

        security._failed_logins.clear()

    def send(self, method: str, target: str, headers: dict[str, str] | None = None, body: bytes | None = None,
             chunks: list[bytes] | None = None) -> Response:
        return asyncio.run(self._send(method, target, headers or {}, body, chunks))

    async def _send(self, method: str, target: str, headers: dict[str, str], body: bytes | None,
                    chunks: list[bytes] | None) -> Response:
        path, _, query = target.partition("?")
        raw_headers = [(b"host", b"127.0.0.1:4650")]
        names = {name.lower() for name in headers}
        if body is not None and chunks is None and "content-length" not in names:
            raw_headers.append((b"content-length", str(len(body)).encode()))
        if "host" in names:
            raw_headers = []
        raw_headers += [(name.lower().encode("latin-1"), value.encode("latin-1")) for name, value in headers.items()]
        scope = {
            "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "scheme": "http",
            "path": unquote(path), "raw_path": path.encode("latin-1"), "query_string": query.encode("latin-1"),
            "root_path": "", "headers": raw_headers, "client": ("127.0.0.1", 50000), "server": ("127.0.0.1", 4650),
        }
        parts = list(chunks) if chunks is not None else [body or b""]
        sent: dict[str, Any] = {"status": 0, "headers": {}, "body": b""}

        async def receive() -> dict[str, Any]:
            if parts:
                part = parts.pop(0)
                return {"type": "http.request", "body": part, "more_body": bool(parts)}
            await asyncio.sleep(0)
            return {"type": "http.disconnect"}

        async def send(message: dict[str, Any]) -> None:
            if message["type"] == "http.response.start":
                sent["status"] = message["status"]
                sent["headers"] = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in message.get("headers", [])}
            elif message["type"] == "http.response.body":
                sent["body"] += message.get("body", b"")

        try:
            await self.app(scope, receive, send)
        except Exception as error:  # an unhandled error is a 500 the drill counts
            if not sent["status"]:
                sent["status"] = 500
            sent["body"] += f"unhandled {type(error).__name__}".encode()
        return sent["status"], sent["headers"], sent["body"]


class SocketTransport:
    """Raw HTTP/1.1 to a real server, the request line exactly as written."""

    def __init__(self, server: Any) -> None:
        self.server = server
        self.port = server.port
        self.label = f"raw sockets to uvicorn on 127.0.0.1:{server.port}"

    def reset_logins(self) -> None:
        """The failed logins are counted inside the server process: restart it (same port, same database)."""
        self.server.stop()
        self.server.start()

    def send(self, method: str, target: str, headers: dict[str, str] | None = None, body: bytes | None = None,
             chunks: list[bytes] | None = None) -> Response:
        return c.raw_http(self.port, method, target, headers=headers, body=body, chunks=chunks)


# --------------------------------------------------------------------------
# The route table
# --------------------------------------------------------------------------


def route_table(app: Any) -> list[dict[str, Any]]:
    """Every route the app serves: path, methods, module, the expected rule (``open``: in ``EXPECTED_OPEN``) and the
    rule the product's gate applies (``gate_open``: ``app.security.is_open_path``)."""
    from starlette.routing import Mount

    from app.security import is_open_path

    rows = []
    for route, prefix in _flat_routes(app.routes):
        if isinstance(route, Mount):
            rows.append({"path": f"{route.path or '/'}* (static files in web/)", "sample": "/css/base.css",
                         "methods": ["GET", "HEAD"], "module": "starlette StaticFiles", "open": False,
                         "gate_open": is_open_path("/css/base.css"), "body": False})
            continue
        path = getattr(route, "path", None)
        if not path:
            continue
        path = prefix + path
        sample = path
        for name, value in SAMPLE_PARAMS.items():
            sample = sample.replace("{" + name + "}", value)
        endpoint = getattr(route, "endpoint", None)
        module = getattr(endpoint, "__module__", "?")
        methods = sorted(getattr(route, "methods", None) or [])
        rows.append({"path": path, "sample": sample, "methods": methods, "module": module,
                     "open": path in EXPECTED_OPEN, "gate_open": is_open_path(sample),
                     "body": getattr(route, "body_field", None) is not None})
    return rows


def _flat_routes(routes: list[Any], prefix: str = "") -> list[tuple[Any, str]]:
    """The routes of the app, with included routers opened up (FastAPI wraps each in an included-router object)."""
    out: list[tuple[Any, str]] = []
    for route in routes:
        inner = getattr(route, "original_router", None)
        if inner is not None:
            context = getattr(route, "include_context", None)
            out += _flat_routes(list(inner.routes), prefix + (getattr(context, "prefix", "") or ""))
        else:
            out.append((route, prefix))
    return out


def access_rule(row: dict[str, Any]) -> str:
    if row["open"]:
        return "open without the code"
    return "access cookie (401 for /api/ and non-GET, 303 to /login for pages)"


# --------------------------------------------------------------------------
# Tokens and cookies the attacks use
# --------------------------------------------------------------------------


def _flip(text: str, index: int) -> str:
    char = text[index]
    return text[:index] + ("A" if char != "A" else "B") + text[index + 1:]


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _swap_payload(token: str, payload: dict[str, Any]) -> str:
    """The same signature on a different payload."""
    return _b64(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()) + "." + token.split(".")[1]


def _wrong_key_token(payload: dict[str, Any]) -> str:
    import hashlib
    import hmac

    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()
    return _b64(raw) + "." + _b64(hmac.new(b"not-the-secret", raw, hashlib.sha256).digest())


# --------------------------------------------------------------------------
# The drill
# --------------------------------------------------------------------------


def run(fast: bool = False) -> DrillResult:
    from app import security
    from app.main import create_app

    result = DrillResult("security", "Drill 5: endpoint security review", "fast" if fast else "full")
    started = time.perf_counter()
    code = "drill-" + secrets.token_urlsafe(12)  # throwaway access code, never written anywhere
    saved_failures = list(security._failed_logins)
    security._failed_logins.clear()
    server = None
    try:
        with c.sandbox({"RENEWALS_PORT": "4650", "RENEWALS_ACCESS_CODE": code}) as folder:
            if not fast:
                c.clock.reset()  # the server runs on real time; tokens made here must agree with it
            app = create_app(seed_on_start=False)
            # A paid renewal with a policy, and an unpaid one with an open link, for the token attacks.
            conn = c.connect()
            paid_id = c.insert_renewal(conn, 1)
            open_id = c.insert_renewal(conn, 2)
            spare_id = c.insert_renewal(conn, 4)  # S6 posts bad bodies to its pay button: the simulator pays it
            conn.close()
            paid = c.to_payment_pending(paid_id)
            c.deliver_event(*c.signed_event(paid["payment"]))
            pending = c.to_payment_pending(open_id)
            spare = c.to_payment_pending(spare_id)
            conn = c.connect()
            policy_id = conn.execute("SELECT id FROM policies WHERE renewal_id = ?", (paid_id,)).fetchone()[0]
            conn.close()
            from app.api.policy import pdf_link

            ctx = {
                "code": code, "paid_id": paid_id, "open_id": open_id, "policy_id": policy_id,
                "paid_link": urlparse(paid["link"]).path, "open_link": urlparse(pending["link"]).path,
                "pdf": urlparse(pdf_link(policy_id)), "cookie": security.make_access_cookie(),
                "open_payment": pending["payment"],
                "spare_id": spare_id, "spare_link": urlparse(spare["link"]).path,
            }
            if fast:
                transport: Any = AsgiTransport(app)
            else:
                server = c.LiveServer(folder, env={"RENEWALS_ACCESS_CODE": code,
                                                   "RENEWALS_SECRET": os.environ["RENEWALS_SECRET"]})
                server.start()
                transport = SocketTransport(server)
            result.notes.append(f"Requests went through {transport.label}.")
            rows = route_table(app)
            _checks(result, transport, rows, ctx, fast)
            security._failed_logins.clear()
            _local_mode(result, app, ctx)
    finally:
        if server is not None:
            server.stop()
        security._failed_logins.clear()
        security._failed_logins.extend(saved_failures)
    result.seconds = time.perf_counter() - started
    return result


def _checks(result: DrillResult, t: Any, rows: list[dict[str, Any]], ctx: dict[str, Any], fast: bool) -> None:
    cookie = {"Cookie": f"renewals_access={ctx['cookie']}"}
    observed_unauth: dict[str, str] = {}

    # S1: every route without the access cookie.
    def unauthenticated(check: Check) -> None:
        problems = []
        for row in rows:
            for method in [m for m in row["methods"] if m != "HEAD"] or ["GET"]:
                status, headers, body = t.send(method, row["sample"], body=b"" if method == "POST" else None)
                observed_unauth.setdefault(row["path"], "")
                observed_unauth[row["path"]] += f"{method} {status}{' -> ' + headers.get('location', '') if status in (302, 303, 307) else ''}; "
                if not row["open"] and 200 <= status < 300:
                    problems.append(f"{method} {row['sample']} answered {status} with no access cookie")
                if not row["open"] and status not in (401, 303):
                    problems.append(f"{method} {row['sample']} answered {status} (expected 401 or 303)")
                refused_by_gate = (status == 401 and b"An access code is needed" in body) or (
                    status == 303 and headers.get("location", "").endswith("/login") and row["path"] != "/login")
                if row["open"] and refused_by_gate:
                    problems.append(f"{method} {row['sample']} answered {status}: the gate refuses a route that is open")
            if row["gate_open"] != row["open"]:
                problems.append(f"{row['path']}: the gate treats it as {'open' if row['gate_open'] else 'closed'}, the "
                                f"pinned rule says {'open' if row['open'] else 'closed'}")
        table = [[row["path"], " ".join(m for m in row["methods"] if m != "HEAD") or "GET", row["module"],
                  access_rule(row), OWN_CHECKS.get(row["path"], "none" if not row["open"] else "-"),
                  "yes" if row["gate_open"] == row["open"] else "NO",
                  observed_unauth.get(row["path"], "").strip("; ")] for row in rows]
        result.tables.append(("Every route and its access rule (RENEWALS_ACCESS_CODE set). Without an access code "
                              "(the default on 127.0.0.1) no code is asked, but only this machine's Host is answered "
                              "and a change from another site is refused (RR-336): see S11a and S11b.",
                              ["Route", "Methods", "Module", "Access rule", "Own check", "Gate agrees",
                               "Observed with no cookie"],
                              table))
        check.judge(not problems, f"{len(rows)} routes, {sum(len(r['methods']) for r in rows)} method entries; "
                                  f"{len(problems)} problems", *problems[:10])

    c.guarded(result, Check("S1", "Unauthenticated access to every console, API and page route",
                            "A server with RENEWALS_ACCESS_CODE set; a paid renewal with a policy; an unpaid one.",
                            "each route (sample path parameters) with each method, with no cookie",
                            "every route outside the pinned open list (health, login, pay page and submit, signed "
                            "document) answers 401 (API, non-GET) or 303 to /login (pages); the open ones are not "
                            "refused by the gate; the gate's own rule (is_open_path) agrees with the pinned list"),
              unauthenticated)

    # S2: forged, tampered and stale cookies.
    def cookies(check: Check) -> None:
        from app import security

        mark = security._code_mark(ctx["code"])
        old_mark = security._code_mark("an-older-code")
        forged = {
            "random text": "x" * 40,
            "tampered signature": _flip(ctx["cookie"], len(ctx["cookie"]) - 3),
            "payload swapped under the real signature": _swap_payload(ctx["cookie"], {"scope": "access", "mark": mark,
                                                                                       "exp": 4102444800}),
            "signed with another key": _wrong_key_token({"scope": "access", "mark": mark, "exp": 4102444800}),
            "expired": security.sign_token({"scope": "access", "mark": mark}, -60),
            "made for an older access code": security.sign_token({"scope": "access", "mark": old_mark}, 3600),
            "a pay-link token used as the cookie": ctx["open_link"].rsplit("/", 1)[1],
            "a document token used as the cookie": ctx["pdf"].query.split("t=", 1)[1],
        }
        answers = {name: t.send("GET", "/api/console/summary", {"Cookie": f"renewals_access={value}"})[0]
                   for name, value in forged.items()}
        control = t.send("GET", "/api/console/summary", cookie)[0]
        bad = {name: status for name, status in answers.items() if status != 401}
        check.judge(not bad and control == 200, f"forged cookies: {answers}; the real cookie: {control}")

    c.guarded(result, Check("S2", "Token tampering: forged, tampered, expired and borrowed access cookies", "As S1.",
                            "GET /api/console/summary with each forged cookie, then with the real one",
                            "401 for every forged cookie; 200 for the real one"), cookies)

    # S3: the pay link and the document link.
    def links(check: Check) -> None:
        from app import security

        open_token = ctx["open_link"].rsplit("/", 1)[1]
        pdf_path, pdf_token = ctx["pdf"].path, ctx["pdf"].query.split("t=", 1)[1]
        other = ctx["open_payment"]["id"]
        cases = {
            "pay: payload byte changed": (f"/pay/{_flip(open_token, 3)}", 400),
            "pay: signature byte changed": (f"/pay/{_flip(open_token, len(open_token) - 2)}", 400),
            "pay: other payment id under the same signature": (
                f"/pay/{_swap_payload(open_token, {'payment_id': other + 1, 'exp': 4102444800})}", 400),
            "pay: signed with another key": (f"/pay/{_wrong_key_token({'payment_id': other, 'exp': 4102444800})}", 400),
            "pay: expired token": (f"/pay/{security.sign_token({'payment_id': other}, -60)}", 410),
            "pay: a document token": (f"/pay/{pdf_token}", 400),
            "pay: empty token": ("/pay/", 404),
            "pdf: no token": (pdf_path, 403),
            "pdf: tampered token": (f"{pdf_path}?t={_flip(pdf_token, 4)}", 403),
            "pdf: the token of this policy on another policy id": (
                f"/api/policies/{ctx['policy_id'] + 1}/pdf?t={pdf_token}", 403),
            "pdf: a pay token": (f"{pdf_path}?t={open_token}", 403),
            "pdf: expired token": (
                f"{pdf_path}?t={security.sign_token({'policy_id': ctx['policy_id'], 'scope': 'policy_pdf'}, -60)}", 410),
            "pdf: the real token (control)": (f"{pdf_path}?t={pdf_token}", 200),
            "pay: the real open link (control)": (ctx["open_link"], 200),
        }
        answers = {}
        for name, (target, want) in cases.items():
            status, headers, body = t.send("GET", target)
            answers[name] = (status, want)
        wrong = {name: got for name, got in answers.items() if got[0] != got[1]}
        check.judge(not wrong, f"{len(cases)} cases; mismatches (got, expected): {wrong or 'none'}",
                    *(f"{name}: {got[0]}" for name, got in answers.items()))

    c.guarded(result, Check("S3", "Token tampering on the pay link and the document link (no cookie: they are open)",
                            "As S1.", "GET the pay page and the PDF with tampered, swapped, expired and borrowed tokens",
                            "400 (pay) or 403 (pdf) for a bad token, 410 for an expired one, 200 only for the real ones"),
              links)

    # S4: replay.
    def replay(check: Check) -> None:
        from app.payments import get_provider

        before = c.facts(ctx["paid_id"])
        page = t.send("GET", ctx["paid_link"])
        submit = t.send("POST", ctx["paid_link"] + "/submit", {"Content-Type": "application/x-www-form-urlencoded"},
                        urlencode({"outcome": "paid"}).encode())
        conn = c.connect()
        try:
            payment = dict(conn.execute("SELECT * FROM payments WHERE renewal_id = ?", (ctx["paid_id"],)).fetchone())
        finally:
            conn.close()
        headers, raw = get_provider().build_event(payment, "paid", provider_ref=payment["provider_ref"])
        no_cookie = t.send("POST", "/api/payments/callback", headers, raw)
        with_cookie = t.send("POST", "/api/payments/callback", {**headers, **cookie}, raw)
        after = c.facts(ctx["paid_id"])
        ok = (page[0] == 200 and b"Already paid" in page[2] and b"Already paid" in submit[2] and no_cookie[0] == 401
              and with_cookie[0] == 200 and b'"duplicate"' in with_cookie[2] and before == after)
        check.judge(ok, f"pay page {page[0]} ({'Already paid' if b'Already paid' in page[2] else 'other'}); submit again "
                        f"{submit[0]} ({'Already paid' if b'Already paid' in submit[2] else 'other'}); the paid event "
                        f"replayed: without cookie {no_cookie[0]}, with cookie {with_cookie[0]} {with_cookie[2][:80]!r}; "
                        f"rows unchanged: {before == after}")
        result.notes.append(
            "S4: POST /api/payments/callback is behind the access gate (it is not in the open list), so with an access "
            "code set a payment provider outside the browser could not reach it. The demo never uses it over HTTP (the "
            "pay page hands the signed event to the same code in-process), and in the pilot payments are v2.0's. "
            "Listed as an observation for whoever wires a real provider (F-SEC-4).")
        result.findings.append(Finding(
            "F-SEC-4", "observation",
            "POST /api/payments/callback is behind the access-code gate, so a real provider could not call it on a "
            "hosted demo with an access code",
            "Payments follow-up (only if a real provider is ever wired here): put the callback on the open list; it "
            "carries its own HMAC signature and timestamp",
            "With RENEWALS_ACCESS_CODE set, POST a correctly signed event to /api/payments/callback with no cookie: "
            "401 from the access gate. `app.security.is_open_path` lists health, login, /pay/ and the document links "
            "only. In this build the pay page hands the event to process_callback in-process, so the demo is not "
            "affected. `python scripts/drills/security.py` check S4.",
            "app/security.py (is_open_path)",
        ))

    c.guarded(result, Check("S4", "Replay: a paid link, a second press of Pay, and the paid event sent again",
                            "As S1: one renewal already paid and issued.",
                            "GET the old pay link; POST submit again; POST the same signed paid event to the callback",
                            "'Already paid' twice; the replayed event answered 'duplicate'; no row changes"), replay)

    # S5: oversize bodies.
    def oversize(check: Check) -> None:
        big = b'{"text": "' + b"a" * (70 * 1024) + b'"}'
        cases = {
            "declared 70 KB, console (with cookie)": t.send("POST", "/api/console/baseline",
                                                             {**cookie, "Content-Type": "application/json"}, big)[0],
            "chunked 70 KB, no length (with cookie)": t.send("POST", "/api/console/baseline",
                                                              {**cookie, "Content-Type": "application/json"},
                                                              chunks=[big[i:i + 8192] for i in range(0, len(big), 8192)])[0],
            "declared 70 KB, open login route (no cookie)": t.send("POST", "/login", {"Content-Type": "application/json"}, big)[0],
            "declared 70 KB, open pay submit (no cookie)": t.send("POST", ctx["open_link"] + "/submit",
                                                                   {"Content-Type": "application/x-www-form-urlencoded"}, big)[0],
            "Content-Length not a number": t.send("POST", "/api/console/baseline",
                                                  {**cookie, "Content-Type": "application/json", "Content-Length": "abc"},
                                                  b"{}")[0],
            "64 KB exactly is allowed through to the route": t.send(
                "POST", "/api/console/baseline", {**cookie, "Content-Type": "application/json"},
                b'{"text": "' + b"a" * (64 * 1024 - 12) + b'"}')[0],
        }
        want = {"declared 70 KB, console (with cookie)": 413, "chunked 70 KB, no length (with cookie)": 413,
                "declared 70 KB, open login route (no cookie)": 413, "declared 70 KB, open pay submit (no cookie)": 413,
                "Content-Length not a number": 400, "64 KB exactly is allowed through to the route": 422}
        wrong = {name: (cases[name], want[name]) for name in want if cases[name] != want[name]}
        check.judge(not wrong, f"{cases}; mismatches (got, expected): {wrong or 'none'}")

    c.guarded(result, Check("S5", "Oversize bodies", "As S1.",
                            "POST bodies over 64 KB, declared and chunked, to the console and to two open routes; a bad "
                            "Content-Length; a body of exactly 64 KB",
                            "413 for anything over 64 KB before any route runs, also on the open routes; 400 for a bad "
                            "length; a 64 KB body reaches the route (which refuses the long text, 422)"), oversize)

    # S6: malformed JSON on every route that reads a body.
    def malformed(check: Check) -> None:
        bodies = {
            "not JSON": b"{not json",
            "a JSON list": b"[]",
            "null": b"null",
            "wrong types": b'{"renewal_ids": "x", "text": 5, "kind": 7}',
            "unknown fields": b'{"surprise": true}',
            "deeply nested (20,000 levels, under 64 KB)": b"[" * 20000 + b"]" * 20000,
            "invalid UTF-8": b'{"text": "\xff\xfe"}',
        }
        targets = [row["sample"] for row in rows if row["body"] and "POST" in row["methods"]]
        targets += ["/api/payments/callback", "/login", ctx["spare_link"] + "/submit"]
        before = c.facts(ctx["open_id"])
        statuses: dict[str, list[int]] = {}
        server_errors = []
        leaks = []
        for target in targets:
            for name, body in bodies.items():
                status, _, answer = t.send("POST", target, {**cookie, "Content-Type": "application/json"}, body)
                statuses.setdefault(target, []).append(status)
                if status >= 500:
                    server_errors.append(f"{target} with {name}: {status}")
                if any(marker in answer for marker in LEAK_MARKERS[3:]):
                    leaks.append(f"{target} with {name}")
        after = c.facts(ctx["open_id"])
        spare = c.facts(ctx["spare_id"])
        # The simulated pay button reads a form; a body that is not one counts as "Pay" (the button's default), so
        # the spare renewal may be paid, but once: one payment, at most one policy and one receipt.
        spare_once = spare["payments"] == 1 and spare["paid_payments"] <= 1 and spare["policies"] <= 1 \
            and spare["receipts"] <= 1
        if server_errors:
            check.finding = "F-SEC-5"
            result.findings.append(Finding(
                "F-SEC-5", "low",
                "A deeply nested JSON body (well under the 64 KB cap) makes POST /login and POST /api/payments/callback "
                "answer 500",
                "Security follow-up: catch RecursionError where a body is parsed by hand (login code, callback "
                "rejection audit) and answer 400",
                "POST /login with Content-Type application/json and the body '[' * 20000 + ']' * 20000 (40 KB): 500. "
                "The same body to POST /api/payments/callback: 500. `app.api.auth._submitted_code` and "
                "`app.api.pay._audit_rejection` call json.loads and catch ValueError (and KeyError, TypeError), not "
                "RecursionError. /login is open without the access code. No traceback reaches the client (the "
                "middleware answers 'Something went wrong'); the routes FastAPI parses answer 422. "
                "`python scripts/drills/security.py --fast` check S6.",
                "app/api/auth.py (_submitted_code), app/api/pay.py (_audit_rejection)",
            ))
        check.judge(not server_errors and not leaks and before == after and spare_once,
                    f"{len(targets)} routes x {len(bodies)} bodies; 5xx: {server_errors or 'none'}; bodies with a "
                    f"traceback or path: {leaks or 'none'}; the open renewal unchanged: {before == after} (state "
                    f"{after['state']}); the pay-button renewal: payments {spare['payments']}, paid "
                    f"{spare['paid_payments']}, policies {spare['policies']} (state {spare['state']})",
                    *(f"{target}: {sorted(set(codes))}" for target, codes in statuses.items()))

    c.guarded(result, Check("S6", "Malformed JSON on every route that reads a body", "As S1, with the access cookie.",
                            "POST seven kinds of bad body to each JSON route, the callback, /login, and the pay button "
                            "of a renewal kept for this check",
                            "never a 5xx; no traceback or file path in any answer; the other renewals unchanged (read "
                            "before and after); the pay-button renewal paid at most once (the simulated button "
                            "defaults to Pay when the body is not a form)"),
              malformed)

    # S7: path traversal.
    def traversal(check: Check) -> None:
        pdf_token = ctx["pdf"].query.split("t=", 1)[1]
        targets = [
            "/api/policies/..%2F..%2Fapp%2Fconfig.py/pdf",
            f"/api/policies/1/pdf/../../../app/config.py?t={pdf_token}",
            f"/api/policies/%2e%2e/pdf?t={pdf_token}",
            f"/api/policies/1%2F..%2F..%2Fapp%2Fconfig.py/pdf?t={pdf_token}",
            "/api/policies/../../../../etc/passwd",
            "/css/../../app/config.py",
            "/css/%2e%2e/%2e%2e/app/config.py",
            "/css/..%2f..%2fapp%2fconfig.py",
            "/css/..%5c..%5capp%5cconfig.py",
            "/..%2fapp/config.py",
            "/%2e%2e/%2e%2e/%2e%2e/etc/passwd",
            "//etc/passwd",
            "/js/..%00/../../app/config.py",
            "/pay/..%2f..%2fapp%2fconfig.py",
            "/pay/../api/console/summary",
        ]
        leaks, answers = [], {}
        for target in targets:
            for label, headers in (("no cookie", {}), ("with cookie", cookie)):
                status, _, body = t.send("GET", target, headers)
                answers[f"{target} ({label})"] = status
                if status == 200 and any(marker in body for marker in LEAK_MARKERS[:4]):
                    leaks.append(f"{target} ({label})")
                if label == "no cookie" and status == 200:
                    leaks.append(f"{target} answered 200 with no cookie")
        check.judge(not leaks, f"{len(answers)} requests; leaks: {leaks or 'none'}",
                    *(f"{target}: {status}" for target, status in answers.items()))

    c.guarded(result, Check("S7", "Path traversal on the document route, the pay route and the static files",
                            "As S1.", "GET each traversal path (raw, %2e, %2f, %5c, NUL) with and without the cookie",
                            "never a file from outside web/; nothing behind the gate reached through an open prefix"),
              traversal)

    # S8: a burst of bad requests.
    def burst(check: Check) -> None:
        from app import security

        count = 60 if fast else 600
        open_token = ctx["open_link"].rsplit("/", 1)[1]
        kinds: list[tuple[str, Callable[[int], Response]]] = [
            ("bad pay token", lambda i: t.send("GET", f"/pay/{_flip(open_token, 5 + i % 20)}")),
            ("bad pdf token", lambda i: t.send("GET", f"{ctx['pdf'].path}?t=x{i}")),
            ("unsigned callback (with cookie)", lambda i: t.send(
                "POST", "/api/payments/callback", {**cookie, "Content-Type": "application/json"},
                json.dumps({"payment_id": ctx["open_payment"]["id"], "i": i}).encode())),
            ("no cookie, console API", lambda i: t.send("GET", "/api/console/renewals")),
            ("malformed JSON (with cookie)", lambda i: t.send("POST", "/api/console/reminders/bulk",
                                                              {**cookie, "Content-Type": "application/json"}, b"{")),
        ]
        audit_before = len(c.audit_actions(None, "payment_event_rejected"))
        times: list[float] = []
        statuses: dict[str, set[int]] = {}
        for i in range(count):
            name, call = kinds[i % len(kinds)]
            begun = time.perf_counter()
            status, _, _ = call(i)
            times.append((time.perf_counter() - begun) * 1000)
            statuses.setdefault(name, set()).add(status)
        audit_added = len(c.audit_actions(None, "payment_event_rejected")) - audit_before
        health = t.send("GET", "/healthz")[0]  # the same server that took the burst
        # Wrong access codes: the lockout, and what it does to the right code.
        t.reset_logins()
        wrong = [t.send("POST", "/login", {"Content-Type": "application/x-www-form-urlencoded"},
                        urlencode({"code": f"wrong-{i}"}).encode())[0] for i in range(12)]
        right = t.send("POST", "/login", {"Content-Type": "application/x-www-form-urlencoded"},
                       urlencode({"code": ctx["code"]}).encode())[0]
        t.reset_logins()
        timing = c.timing_summary(times)
        result.metrics.update({
            "bad requests in the burst": count, "burst p50 ms": timing["p50_ms"], "burst p90 ms": timing["p90_ms"],
            "audit rows written by unsigned callbacks": audit_added,
            "wrong login codes before 429": wrong.index(429) if 429 in wrong else "never",
        })
        any_5xx = [name for name, codes in statuses.items() if any(code >= 500 for code in codes)]
        ok = not any_5xx and health == 200 and 429 in wrong and wrong[:10] == [401] * 10
        check.judge(ok, f"{count} bad requests: statuses {dict((k, sorted(v)) for k, v in statuses.items())}; 5xx in "
                        f"{any_5xx or 'none'}; p50 {timing['p50_ms']} ms, p90 {timing['p90_ms']} ms; health after {health}; "
                        f"12 wrong codes: {wrong}; then the right code: {right}; unsigned callbacks wrote {audit_added} "
                        "audit rows (one each)")
        if right == 429:
            check.finding = "F-SEC-2"
            result.findings.append(Finding(
                "F-SEC-2", "low",
                "Ten wrong access codes from anyone lock every visitor out of /login for a minute, the presenter too",
                "Security follow-up: count failed logins per client address (behind the proxy's forwarded address) as "
                "well as in total, and keep a valid session cookie working during a lockout",
                "With RENEWALS_ACCESS_CODE set, POST /login with ten wrong codes, then the right one: 429 'Too many "
                "tries'. `security.login_allowed` counts failures 'across all visitors' by design (a global cap keeps "
                "guessing slow); the cost is that anyone who knows the address can keep the presenter out during a "
                "call. A logged-in browser keeps working (the cookie is not checked against the lockout). "
                "`python scripts/drills/security.py` check S8.",
                "app/security.py (login_allowed, note_failed_login), app/api/auth.py",
            ))
        if audit_added:
            result.findings.append(Finding(
                "F-SEC-3", "observation",
                "Every unsigned or badly signed payment callback writes an audit row; there is no rate limit on the "
                "callback",
                "Payments follow-up: rate-limit rejected callbacks per source and fold repeats into one audit row a minute",
                f"In S8, {audit_added} unsigned callbacks wrote {audit_added} payment_event_rejected rows "
                "(`app.api.pay._audit_rejection`). Behind the access gate when a code is set; open to any local "
                "process (and see F-SEC-1) when none is. The audit trail is append-only, so a flood cannot be cleaned. "
                "`python scripts/drills/security.py` check S8.",
                "app/api/pay.py (_audit_rejection)",
            ))

    c.guarded(result, Check("S8", "A burst of bad requests, and the login lockout",
                            "As S1.", "bad pay tokens, bad document tokens, unsigned callbacks, unauthenticated API "
                            "calls and malformed JSON, in turn; then 12 wrong access codes and the right one",
                            "no 5xx, the server stays healthy; every bad request refused; after 10 wrong codes in a "
                            "minute, 429"), burst)

    # S9: headers.
    def headers_check(check: Check) -> None:
        page = t.send("GET", "/console", cookie)
        api = t.send("GET", "/api/console/summary", cookie)
        pay = t.send("GET", ctx["open_link"])
        missing = []
        for name, (status, headers, _) in {"console page": page, "console API": api, "pay page": pay}.items():
            for header in ("x-content-type-options", "referrer-policy", "x-frame-options", "cache-control"):
                if header not in headers:
                    missing.append(f"{name}: {header}")
            if name != "console API" and "content-security-policy" not in headers:
                missing.append(f"{name}: content-security-policy")
        csp = page[1].get("content-security-policy", "")
        check.judge(not missing and "frame-ancestors 'self'" in csp and "script-src 'self'" in csp,
                    f"missing: {missing or 'none'}; console CSP: {csp[:120]}")

    c.guarded(result, Check("S9", "Safety headers on pages and API answers", "As S1.",
                            "GET a page, an API route and the pay page", "nosniff, no-referrer, SAMEORIGIN, no-store on "
                            "all; a content security policy on every page"), headers_check)

    # S10: the cookie's own flags.
    def cookie_flags(check: Check) -> None:
        status, headers, _ = t.send("POST", "/login", {"Content-Type": "application/x-www-form-urlencoded"},
                                    urlencode({"code": ctx["code"]}).encode())
        flags = headers.get("set-cookie", "")
        lowered = flags.lower()
        ok = status == 303 and "httponly" in lowered and "samesite=lax" in lowered and "renewals_access=" in flags
        forwarded = t.send("POST", "/login", {"Content-Type": "application/x-www-form-urlencoded",
                                               "X-Forwarded-Proto": "https"}, urlencode({"code": ctx["code"]}).encode())
        secure = "secure" in forwarded[1].get("set-cookie", "").lower()
        check.judge(ok and secure, f"login {status}; Set-Cookie flags: "
                                   f"{[part.strip() for part in flags.split(';')[1:]]}; Secure behind https proxy: {secure}")

    c.guarded(result, Check("S10", "The access cookie's flags", "As S1.", "POST /login with the right code, over http "
                            "and with X-Forwarded-Proto: https", "HttpOnly, SameSite=Lax, and Secure when served over "
                            "https"), cookie_flags)


def _local_mode(result: DrillResult, app: Any, ctx: dict[str, Any]) -> None:
    """S11a and S11b: no access code (the default on 127.0.0.1). A page on another site posts to the demo (S11a);
    a request arrives with a foreign Host header, as after DNS rebinding (S11b). Two checks, so each half of
    F-SEC-1 closes on its own and neither can be reported closed while the other is open."""
    seen: dict[str, Any] = {}

    def without_code(body: Any) -> Any:
        def run(check: Check) -> None:
            del os.environ["RENEWALS_ACCESS_CODE"]
            try:
                body(check, AsgiTransport(app))
            finally:
                os.environ["RENEWALS_ACCESS_CODE"] = ctx["code"]
        return run

    def cross_origin(check: Check, local: Any) -> None:
        conn = c.connect()
        target = c.insert_renewal(conn, 3)
        conn.close()
        hostile = {"Origin": "http://attacker.invalid", "Content-Type": "application/x-www-form-urlencoded",
                   "Referer": "http://attacker.invalid/page"}
        remind = local.send("POST", f"/api/console/renewals/{target}/remind", hostile, b"")
        takeover = local.send("POST", f"/api/console/conversations/{target}/takeover", hostile, b"")
        release = local.send("POST", f"/api/console/conversations/{target}/release", hostile, b"")
        plain = local.send("POST", "/api/console/reminders/bulk",
                           {**hostile, "Content-Type": "text/plain"}, json.dumps({"renewal_ids": [target]}).encode())
        sent = c.audit_actions(target, "reminder_sent")
        took = c.audit_actions(target, "operator_takeover", "operator_release")
        answers = {"remind": remind[0], "takeover": takeover[0], "release": release[0], "bulk as text/plain": plain[0]}
        went_through = [name for name, status in answers.items() if 200 <= status < 300]
        seen["origin"] = bool(went_through or sent or took)
        check.judge(not seen["origin"],
                    f"from Origin http://attacker.invalid: {answers}; went through: {went_through or 'none'}; reminder "
                    f"sent: {bool(sent)}; takeover or release audited: {bool(took)} (bulk as text/plain is refused "
                    "with 422 because FastAPI reads JSON only with a JSON content type)",
                    finding="F-SEC-1")

    def foreign_host(check: Check, local: Any) -> None:
        reads = {target: local.send("GET", target, {"Host": "attacker.invalid:4300"})[0]
                 for target in ("/api/console/renewals", "/api/console/summary", "/api/console/audit")}
        answered = [target for target, status in reads.items() if 200 <= status < 300]
        seen["host"] = bool(answered)
        check.judge(not answered, f"GET with Host: attacker.invalid:4300: {reads}; answered: {answered or 'none'}",
                    finding="F-SEC-1")

    c.guarded(result, Check(
        "S11a", "Cross-site requests when no access code is set",
        "The same app with RENEWALS_ACCESS_CODE unset (the default for a run on this machine).",
        "POST remind, takeover and release with Origin http://attacker.invalid and a form content type, no body; POST "
        "bulk reminders as text/plain",
        "every state-changing request from another origin is refused (no 2xx), and no reminder, takeover or release "
        "is recorded",
    ), without_code(cross_origin))
    c.guarded(result, Check(
        "S11b", "A foreign Host header when no access code is set (DNS rebinding)",
        "As S11a.", "GET the console renewals, summary and audit with Host: attacker.invalid:4300",
        "a request for a Host that is not this machine (127.0.0.1, localhost, [::1]) or the public base URL's host is "
        "refused (no 2xx)",
    ), without_code(foreign_host))
    if seen.get("origin") or seen.get("host"):
        halves = [name for name, key in (("cross-site posts (S11a)", "origin"), ("a foreign Host (S11b)", "host"))
                  if seen.get(key)]
        result.findings.append(Finding(
            "F-SEC-1", "medium",
            "With no access code (the default on 127.0.0.1), any web page open in the presenter's browser can post "
            "to the demo's no-body routes: send a reminder, take over or release a conversation (and, by the same "
            "route shape, reset the demo); a foreign Host header is answered too (DNS rebinding). Open today: "
            + ", ".join(halves),
            "Security follow-up: refuse state-changing requests whose Origin (or Referer) is not this server, and "
            "answer only Host headers for 127.0.0.1/localhost and the configured public address",
            "Start the demo with no access code and, from a page on another origin, submit a form "
            "(application/x-www-form-urlencoded, no body) to POST /api/console/renewals/<id>/remind: 200 and a "
            "reminder_sent row. The same for /takeover and /release (both exercised). POST /api/demo/reset has the same "
            "shape (no body, no check) and would go through the same way; the drill does not run it, because a "
            "reset rebuilds the book. A form post with no body needs no CORS preflight. Routes that read a JSON "
            "body (bulk reminders, reply) refuse a text/plain body (422). GET /api/console/renewals (or summary, audit) "
            "with Host: attacker.invalid answers 200. The access gate is off when no code is set "
            "(`AccessGateMiddleware`), by design for a machine-only demo; there is no Origin or Host check behind it. "
            "The data is synthetic, but a reset or a reminder in the middle of a call is visible. The two halves are "
            "checked apart: `python scripts/drills/security.py` checks S11a (Origin) and S11b (Host).",
            "app/security.py (AccessGateMiddleware), app/main.py",
        ))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--fast", action="store_true", help="in-process ASGI, no server")
    args = parser.parse_args(argv)
    result = run(fast=args.fast)
    print(c.render_drill(result))
    print(c.outcome_line(result))
    return c.exit_code(result)  # 0 when every FAIL is a listed defect; 1 for a drill error


if __name__ == "__main__":
    raise SystemExit(main())
