"""Drill 4 (RR-27): restart mid-payment.

A crash is a real one: a child Python process runs the product's payment path on the drill's database
and ends itself with ``os._exit`` at a chosen point (no ``finally``, no shutdown, no commit of an open
transaction), exactly as a killed process would. The crash points:

* ``after_commit``  the payment is committed and the process dies before the engine is told
                    (``app.api.pay._notify_engine``);
* ``mid_issue``     the process dies inside the one transaction that moves the renewal to paid, issues
                    the policy and moves it to issued (after ``issue_policy`` has written its rows);
* ``after_issue``   that transaction is committed and the process dies before the receipt and the
                    policy message go out (``app.engine.conversation._announce_issue``).

The parent then "restarts": it builds the app and runs its start-up on the same database, runs one
scheduler tick, lets the provider retry the same event, opens the pay link and has the owner write
"I have paid". The full run also kills a real server (uvicorn on 127.0.0.1:4650-4699) with SIGKILL
between the payment link and the payment, and pays on the same link after a restart.

    python scripts/drills/restart.py
"""

from __future__ import annotations

import argparse
import asyncio
import importlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))

import _common as c  # noqa: E402
from _common import Check, DrillResult, Finding  # noqa: E402

ENV = {"RENEWALS_PORT": "4650"}
CRASH_EXIT = 77
CRASH_POINTS = ("after_commit", "mid_issue", "after_issue")


# --------------------------------------------------------------------------
# The child process: run the payment path and die at the crash point
# --------------------------------------------------------------------------


def _child(point: str, event_file: str) -> int:
    import logging

    logging.disable(logging.CRITICAL)
    from app import clock

    data = json.loads(Path(event_file).read_text(encoding="utf-8"))
    clock.set_fixed(data["now"])  # the same product moment as the parent
    from app.api import pay

    def die(*_: Any, **__: Any) -> Any:
        os._exit(CRASH_EXIT)

    if point == "after_commit":
        async def notify(_: Any) -> None:
            os._exit(CRASH_EXIT)

        pay._notify_engine = notify
    elif point == "mid_issue":
        from app.policy import issue

        real = issue.issue_policy

        def issue_then_die(conn: Any, payment_id: int) -> Any:
            real(conn, payment_id)  # its rows are written inside the open transaction
            os._exit(CRASH_EXIT)

        issue.issue_policy = issue_then_die
    elif point == "after_issue":
        conversation = importlib.import_module("app.engine.conversation")
        conversation._announce_issue = die
    else:
        raise SystemExit(f"unknown crash point {point}")
    asyncio.run(pay.process_callback(data["headers"], data["raw"].encode("utf-8")))
    return 0  # the crash point was not reached


def crash_child(point: str, folder: Path, headers: dict[str, str], raw: bytes) -> int:
    """Run the payment path in a child process that dies at ``point``. Returns its exit code."""
    event_file = folder / f"event-{point}.json"
    event_file.write_text(json.dumps({"headers": headers, "raw": raw.decode("utf-8"), "now": c.clock.iso()}),
                          encoding="utf-8")
    done = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--child", point, str(event_file)],
                          cwd=str(c.ROOT), env=dict(os.environ), capture_output=True, timeout=120)
    return done.returncode


# --------------------------------------------------------------------------
# After the crash: everything a restart and the world would do
# --------------------------------------------------------------------------


def restart_and_retry(renewal_id: int, link: str, headers: dict[str, str], raw: bytes) -> dict[str, Any]:
    from fastapi.testclient import TestClient

    from app.main import create_app

    tick_module = importlib.import_module("app.scheduler.tick")
    out: dict[str, Any] = {}
    with TestClient(create_app(seed_on_start=True), base_url="http://127.0.0.1", follow_redirects=False) as client:  # the start-up of a restart
        out["tick"] = tick_module.tick().as_dict()
        out["retry"] = c.deliver_event(headers, raw)["outcome"]  # the provider retries the same event
        page = client.get(urlparse(link).path)
        out["pay_page"] = (page.status_code, _heading(page.text), _sentence(page.text))
    c.clock.advance(minutes=2)
    answer = c.say(renewal_id, "I have paid")
    out["owner_told"] = [str(item["body"].get("text", ""))[:140] for item in answer]
    out["facts"] = c.facts(renewal_id)
    out["handoffs"] = [row["detail"].get("reason") for row in c.audit_actions(renewal_id, "handoff_raised")]
    return out


def _heading(html: str) -> str:
    start = html.find("<h1>")
    return html[start + 4: html.find("</h1>", start)] if start >= 0 else ""


def _sentence(html: str) -> str:
    for marker in ("Nothing more to do here.", "No policy has been issued", "Your policy will be sent"):
        index = html.find(marker)
        if index >= 0:
            return html[index: html.find("</p>", index)][:160]
    return ""


def _state_after_crash(renewal_id: int) -> dict[str, Any]:
    got = c.facts(renewal_id)
    conn = c.connect()
    try:
        status = conn.execute("SELECT status FROM payments WHERE renewal_id = ?", (renewal_id,)).fetchone()[0]
        half_rows = conn.execute("SELECT COUNT(*) FROM audit_log WHERE renewal_id = ? AND action IN "
                                 "('policy_issued')", (renewal_id,)).fetchone()[0]
    finally:
        conn.close()
    return {"payment": status, "state": got["state"], "policies": got["policies"], "receipts": got["receipts"],
            "policy_messages": got["policy_messages"], "policy_issued_rows": half_rows}


def run(fast: bool = False) -> DrillResult:
    result = DrillResult("restart", "Drill 4: restart mid-payment", "fast" if fast else "full")
    started = time.perf_counter()
    expected_after = {
        "after_commit": {"payment": "paid", "state": "payment_pending", "policies": 0},
        "mid_issue": {"payment": "paid", "state": "payment_pending", "policies": 0},
        "after_issue": {"payment": "paid", "state": "issued", "policies": 1},
    }
    what = {
        "after_commit": "after the payment commit, before the engine is told",
        "mid_issue": "inside the paid-issue-issued transaction",
        "after_issue": "after the policy is committed, before the receipt and policy message",
    }
    for index, point in enumerate(CRASH_POINTS, start=1):
        state_check = result.add(Check(
            f"R{index}a", f"Crash {what[point]}: the database right after the crash",
            "One synthetic renewal at payment_pending; a signed paid event.",
            f"a child process runs process_callback on the same database and dies ({point})",
            f"the child dies at the point ({CRASH_EXIT}); the rows are those of the last commit "
            f"({expected_after[point]}); a half-done transaction leaves nothing behind",
        ))
        recover_check = result.add(Check(
            f"R{index}b", f"Crash {what[point]}: after the restart",
            "As the check before.",
            "restart (app start-up on the same database), one scheduler tick, the provider retries the event, the "
            "owner opens the pay link and writes 'I have paid'",
            "the renewal ends issued with one policy, one receipt and one policy message, or a person is brought in; "
            "never paid with no policy and nobody told; what the owner is told is true",
        ))
        try:
            with c.sandbox(ENV) as folder:
                conn = c.connect()
                renewal_id = c.insert_renewal(conn, 1)
                conn.close()
                journey = c.to_payment_pending(renewal_id)
                headers, raw = c.signed_event(journey["payment"])
                code = crash_child(point, folder, headers, raw)
                after_crash = _state_after_crash(renewal_id)
                consistent = code == CRASH_EXIT and all(after_crash[key] == value
                                                        for key, value in expected_after[point].items())
                if point == "mid_issue":
                    consistent = consistent and after_crash["policy_issued_rows"] == 0
                state_check.judge(consistent, f"child exit {code}; rows right after the crash: {after_crash}")
                out = restart_and_retry(renewal_id, journey["link"], headers, raw)
            got = out["facts"]
            recovered = (got["policies"] == 1 and got["state"] == "issued" and got["receipts"] == 1
                         and got["policy_messages"] == 1 and got["paid_payments"] == 1)
            person = bool(out["handoffs"])
            recover_check.judge(
                recovered or person,
                f"the provider's retry: {out['retry']}; then state {got['state']}, policies {got['policies']}, "
                f"receipts {got['receipts']}, policy messages {got['policy_messages']}, a person brought in: {person}",
                f"pay page: {out['pay_page']}", f"owner told: {out['owner_told']}", f"tick: {out['tick']}",
                finding="F-RESTART-1",
            )
        except Exception as error:  # a drill reports, it does not stop
            for check in (state_check, recover_check):
                if check.status != c.PASS and not check.observed:
                    check.observed = f"The check itself raised {type(error).__name__}: {str(error)[:300]}"

    if any(check.finding == "F-RESTART-1" for check in result.checks):
        result.findings.append(Finding(
            "F-RESTART-1", "high",
            "A payment committed just before a crash is never finished: after the restart the provider's retry is "
            "answered 'duplicate', nothing resumes the issue (or the receipt and policy message), and no person is "
            "brought in",
            "Payments/engine follow-up: on a duplicate paid event, and once at start-up, finish any renewal whose "
            "payment is paid but which has no policy (or whose receipt/policy message was never sent)",
            "`python scripts/drills/restart.py` (checks R1b to R3b; R1b is the clearest). By hand: drive a renewal to "
            "payment_pending, then in a separate Python process replace app.api.pay._notify_engine with a function "
            "that calls os._exit and call process_callback with a signed paid event. Restart the app and deliver the "
            "same event again: process_callback returns 'duplicate' and only an 'applied' outcome calls "
            "_notify_engine, so handle_payment_event never runs. The renewal stays at payment_pending with a paid "
            "payment and no policy; the pay page says 'Already paid' and, for R1 and R2, 'No policy has been issued on "
            "this payment, because the renewal was closed first', which is not what happened; and 'I have paid' is "
            "answered 'I do not see a payment on this link yet', although the payment row is paid. After R3 (policy "
            "committed, messages lost) the chat says 'The document is in this chat', and it is not. None of the stop "
            "conditions covers 'paid, no policy'.",
            "app/api/pay.py (process_callback), app/engine/conversation.py (handle_payment_event), start-up in app/main.py",
        ))

    if fast:
        result.add(Check("R4", "SIGKILL of a real server between the payment link and the payment", "-", "-",
                         "the same link pays once after the restart").skip(
            "SKIPPED in the fast version (it starts two real servers); run python scripts/drills/restart.py"))
    else:
        c.guarded(result, Check(
            "R4", "SIGKILL of a real server between the payment link and the payment",
            "A real server (uvicorn) on 127.0.0.1:4650-4699 with a temp database and no RENEWALS_SECRET, so the "
            "signing secret is generated and saved beside the database (FR-64); one renewal driven over HTTP to "
            "payment_pending.",
            "kill -9 the server; start a new one on the same database; open the link and pay; pay again",
            "the link from before the crash still opens (same secret); the payment goes through once; one policy; the "
            "second press says 'Already paid'",
        ), _live_kill)
    result.seconds = time.perf_counter() - started
    return result


def _live_kill(check: Check) -> None:
    import urllib.error
    import urllib.request

    with c.sandbox(ENV) as folder:
        del os.environ["RENEWALS_SECRET"]  # the server's secret is the saved file beside the database
        c.clock.reset()  # the server runs on real time; so does this side for the live check
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

        def call(server: c.LiveServer, method: str, path: str, body: Any = None, form: dict[str, str] | None = None) -> Any:
            data, headers = None, {}
            if body is not None:
                data, headers = json.dumps(body).encode(), {"Content-Type": "application/json"}
            if form is not None:
                from urllib.parse import urlencode

                data, headers = urlencode(form).encode(), {"Content-Type": "application/x-www-form-urlencoded"}
            request = urllib.request.Request(server.base + path, data=data, method=method, headers=headers)
            try:
                with opener.open(request, timeout=30) as response:
                    return response.status, response.read().decode("utf-8", "replace")
            except urllib.error.HTTPError as error:
                return error.code, error.read().decode("utf-8", "replace")

        conn = c.connect()
        renewal_id = c.insert_renewal(conn, 1)
        conn.close()
        first = c.LiveServer(folder)
        first.start()
        try:
            call(first, "POST", f"/api/console/renewals/{renewal_id}/remind")
            _, text = call(first, "POST", f"/api/sim/conversations/{renewal_id}/inbound",
                           {"kind": "button", "id": "see_options", "text": "View policy details"})
            rows = c.choose_ids(json.loads(text))
            call(first, "POST", f"/api/sim/conversations/{renewal_id}/inbound", {"kind": "list", "id": rows[0], "text": "Choose"})
            _, text = call(first, "POST", f"/api/sim/conversations/{renewal_id}/inbound",
                           {"kind": "button", "id": "confirm_pay", "text": "Confirm and pay"})
            link = next(item["body"]["link_url"] for item in json.loads(text) if item["kind"] == "link_button")
            before = call(first, "GET", urlparse(link).path)[0]
        finally:
            first.kill()
        secret_saved = (folder / "secret").is_file() or any(folder.glob("**/secret"))
        second = c.LiveServer(folder, port=first.port)
        second.start()
        try:
            opened = call(second, "GET", urlparse(link).path)
            paid = call(second, "POST", urlparse(link).path + "/submit", form={"outcome": "paid"})
            again = call(second, "POST", urlparse(link).path + "/submit", form={"outcome": "paid"})
        finally:
            second.stop()
        got = c.facts(renewal_id)
        ok = (before == 200 and opened[0] == 200 and paid[0] == 200 and "<h1>Payment received</h1>" in paid[1]
              and "<h1>Already paid</h1>" in again[1] and got["paid_payments"] == 1 and got["policies"] == 1
              and got["state"] == "issued")
        check.judge(ok, f"port {first.port}; link before the kill {before}; secret file saved {secret_saved}; after the "
                        f"restart: open {opened[0]}, pay {paid[0]} ({_heading(paid[1])}), pay again {again[0]} "
                        f"({_heading(again[1])}); state {got['state']}, policies {got['policies']}, paid {got['paid_payments']}",
                    f"facts: {c.compact(got)}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--fast", action="store_true")
    parser.add_argument("--child", nargs=2, metavar=("POINT", "EVENT_FILE"), help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.child:
        return _child(*args.child)
    result = run(fast=args.fast)
    print(c.render_drill(result))
    print(c.outcome_line(result))
    return c.exit_code(result)  # 0 when every FAIL is a listed defect; 1 for a drill error


if __name__ == "__main__":
    raise SystemExit(main())
