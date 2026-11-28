"""Check the drills against their own pinned defects (RR-27): each pinned check must PASS once its defect is gone.

A pinned check is one that fails today with a known finding (and is marked strict xfail in tests/drills).
For each finding this module has a *model fix*: a small stand-in for the product change the finding asks
for, put in place in this process only (one function replaced, put back afterwards). With it in place the
drill runs again (its fast, in-process version: a model fix cannot reach a separate server process), and the
pinned check must PASS. A check that still fails shows that the drill itself
asks for something else, or fails for a second reason: that is a drill bug, not a product defect.

The model fixes are not proposals for the product code and are never written to it. They are the
shortest change that removes the defect condition, so that the drill can be shown to see the difference.

It also runs one *mutation*: the access gate wrongly opens /api/console/; the security drill must notice.

    python scripts/drills/pins.py
"""

from __future__ import annotations

import argparse
import contextlib
import importlib
import json
import sys
from pathlib import Path
from typing import Any, Callable, Iterator

sys.path.insert(0, str(Path(__file__).resolve().parent))

import _common as c  # noqa: E402

# --------------------------------------------------------------------------
# Model fixes, one per finding
# --------------------------------------------------------------------------


@contextlib.contextmanager
def fix_sec5() -> Iterator[None]:
    """F-SEC-5: a deeply nested body is a bad body (400), not a 500, where a body is parsed by hand."""
    from app.api import auth, pay

    real_code, real_audit = auth._submitted_code, pay._audit_rejection

    async def submitted_code(request: Any) -> Any:
        try:
            return await real_code(request)
        except RecursionError:
            return None

    def audit_rejection(conn: Any, raw_body: bytes, error: Any) -> None:
        try:
            real_audit(conn, raw_body, error)
        except RecursionError:
            real_audit(conn, b"{}", error)  # the row is still written, without a payment id

    with c.replaced(auth, "_submitted_code", submitted_code), c.replaced(pay, "_audit_rejection", audit_rejection):
        yield


@contextlib.contextmanager
def _gate_fix(*, origin: bool, host: bool) -> Iterator[None]:
    """With no access code, refuse (403) a foreign Host (``host``), and a state-changing request from another
    Origin (``origin``)."""
    from starlette.datastructures import Headers
    from starlette.responses import JSONResponse

    from app import security
    from app.config import get_settings

    real_call = security.AccessGateMiddleware.__call__
    allowed = ("127.0.0.1", "localhost")

    async def gate(self: Any, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] == "http" and not get_settings().access_code:
            headers = Headers(scope=scope)
            name = (headers.get("host") or "").rsplit(":", 1)[0]
            sender = headers.get("origin")
            foreign_origin = sender is not None and sender.split("//", 1)[-1].rsplit(":", 1)[0] not in allowed
            if (host and name not in allowed) or (
                    origin and scope.get("method") not in ("GET", "HEAD") and foreign_origin):
                await JSONResponse({"detail": "Refused."}, status_code=403)(scope, receive, send)
                return
        await real_call(self, scope, receive, send)

    with c.replaced(security.AccessGateMiddleware, "__call__", gate):
        yield


@contextlib.contextmanager
def fix_sec1() -> Iterator[None]:
    """F-SEC-1, both halves: a foreign Host and a cross-site state-changing request are refused."""
    with _gate_fix(origin=True, host=True):
        yield


@contextlib.contextmanager
def fix_sec1_origin() -> Iterator[None]:
    """Only the Origin half of F-SEC-1 (S11a). S11b must still fail: the drill must not see the finding as closed."""
    with _gate_fix(origin=True, host=False):
        yield


@contextlib.contextmanager
def fix_sec1_host() -> Iterator[None]:
    """Only the Host half of F-SEC-1 (S11b). S11a must still fail."""
    with _gate_fix(origin=False, host=True):
        yield


@contextlib.contextmanager
def fix_fail1() -> Iterator[None]:
    """F-FAIL-1: a channel exception is not written down as the day's answer, so a later tick tries again."""
    from app.scheduler import queue

    real = queue.record_dropped

    def record_dropped(conn: Any, renewal_id: int, step: int, reason: str, now: Any) -> Any:
        if str(reason).startswith("The channel failed"):
            return None
        return real(conn, renewal_id, step, reason, now)

    with c.replaced(queue, "record_dropped", record_dropped):
        yield


def _messages_with(conn: Any, renewal_id: int, template: str) -> int:
    """Messages of this template; the combined receipt-and-policy message (RR-96) counts as both of its parts."""
    names = (template, "payment_received_policy_issued") if template in ("payment_received", "policy_issued") else (template,)
    marks = ", ".join("?" for _ in names)
    return conn.execute(f"SELECT COUNT(*) FROM messages WHERE renewal_id = ? AND template_name IN ({marks})",
                        (renewal_id, *names)).fetchone()[0]


@contextlib.contextmanager
def fix_recovery() -> Iterator[None]:
    """F-RESTART-1 and F-FAIL-2: a duplicate paid event finishes what is owed: the issue, the receipt, the policy."""
    from app import db
    from app.api import pay
    from app.payments import get_provider
    from app.policy.issue import get_policy

    conversation = importlib.import_module("app.engine.conversation")
    real_callback, real_on_paid = pay.process_callback, conversation._on_paid

    async def process_callback(headers: Any, raw_body: bytes) -> dict[str, Any]:
        result = await real_callback(headers, raw_body)
        if result["outcome"] == "duplicate":
            await pay._notify_engine(get_provider().verify_callback(headers, raw_body))
        return result

    def on_paid(conn: Any, renewal_id: int, payment: dict[str, Any]) -> str:
        outcome = real_on_paid(conn, renewal_id, payment)
        if outcome == "already issued":
            row = conn.execute("SELECT id FROM policies WHERE renewal_id = ?", (renewal_id,)).fetchone()
            if row is not None:
                if not _messages_with(conn, renewal_id, "payment_received"):
                    conversation._send_receipt(conn, renewal_id, payment)
                if not _messages_with(conn, renewal_id, "policy_issued"):
                    conversation._announce_issue(conn, renewal_id, payment, get_policy(conn, row["id"]), held=True)
                outcome = "owed messages sent"
        return outcome

    assert db  # imported for the transaction helpers the engine uses
    with c.replaced(pay, "process_callback", process_callback), c.replaced(conversation, "_on_paid", on_paid):
        yield


@contextlib.contextmanager
def fix_fail3() -> Iterator[None]:
    """F-FAIL-3: the receipt goes out on the 'paid but not issued' path too."""
    conversation = importlib.import_module("app.engine.conversation")
    real = conversation._needs_person_after_payment

    def needs_person(conn: Any, renewal_id: int, reason: str, *, message: Any = None) -> None:
        real(conn, renewal_id, reason, message=message)
        if reason == conversation.REASON_PAID_NOT_ISSUED and not _messages_with(conn, renewal_id, "payment_received"):
            paid = conn.execute("SELECT * FROM payments WHERE renewal_id = ? AND status = 'paid' ORDER BY id DESC LIMIT 1",
                                (renewal_id,)).fetchone()
            if paid is not None:
                conversation._send_receipt(conn, renewal_id, dict(paid))

    with c.replaced(conversation, "_needs_person_after_payment", needs_person):
        yield


@contextlib.contextmanager
def fix_idem1() -> Iterator[None]:
    """F-IDEM-1: a payment made after the price hold ended is recorded, and the issue waits for a person."""
    from app import clock

    conversation = importlib.import_module("app.engine.conversation")
    real = conversation._on_paid

    def on_paid(conn: Any, renewal_id: int, payment: dict[str, Any]) -> str:
        paid_at, ends = clock.parse(payment.get("paid_at")), clock.parse(payment.get("link_expires_at"))
        if paid_at is not None and ends is not None and paid_at > ends:
            from app import db

            with db.transaction(conn):
                conversation._needs_person_after_payment(conn, renewal_id, "payment made after the price hold ended")
            return "needs a person"
        return real(conn, renewal_id, payment)

    with c.replaced(conversation, "_on_paid", on_paid):
        yield


PINS: list[tuple[str, str, str, list[Callable[[], Any]]]] = [
    # (drill, check, finding, model fixes)
    ("failures", "C2", "F-FAIL-1", [fix_fail1]),
    ("failures", "C3", "F-FAIL-2", [fix_recovery]),
    ("failures", "V1b", "F-FAIL-3", [fix_fail3]),
    ("idempotency", "I8", "F-IDEM-1", [fix_idem1]),
    ("restart", "R1b", "F-RESTART-1", [fix_recovery]),
    ("restart", "R2b", "F-RESTART-1", [fix_recovery]),
    ("restart", "R3b", "F-RESTART-1", [fix_recovery]),
    ("security", "S6", "F-SEC-5", [fix_sec5]),
    ("security", "S11a", "F-SEC-1", [fix_sec1]),
    ("security", "S11b", "F-SEC-1", [fix_sec1]),
]


def run_with(drill: str, fixes: list[Callable[[], Any]], *, fast: bool = True) -> c.DrillResult:
    with contextlib.ExitStack() as stack:
        for fix in fixes:
            stack.enter_context(fix())
        return c.load_drill(drill).run(fast=fast)


def verify(fast: bool = True) -> list[dict[str, Any]]:
    """Run each pinned check with only its own model fix. Returns one row per pin."""
    rows = []
    cache: dict[tuple[str, tuple[str, ...]], c.DrillResult] = {}
    for drill, check_id, finding, fixes in PINS:
        key = (drill, tuple(fix.__name__ for fix in fixes))
        if key not in cache:
            cache[key] = run_with(drill, fixes, fast=fast)
        check = cache[key].by_id(check_id)
        rows.append({"drill": drill, "check": check_id, "finding": finding,
                     "model_fix": ", ".join(fix.__name__ for fix in fixes), "status": check.status,
                     "check_finding": check.finding, "observed": check.observed[:300]})
    return rows


@contextlib.contextmanager
def mutation_open_console() -> Iterator[None]:
    """A product bug on purpose: the access gate lets /api/console/ through with no cookie."""
    from app import security

    real = security.is_open_path

    def wrongly_open(path: str) -> bool:
        return path.startswith("/api/console/") or real(path)

    with c.replaced(security, "is_open_path", wrongly_open):
        yield


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.parse_args(argv)
    rows = verify(fast=True)  # in process only: a model fix cannot reach a separate server process
    print(c.markdown_table(["Drill", "Check", "Finding", "Model fix", "Status with the fix", "Observed"],
                           [[r["drill"], r["check"], r["finding"], r["model_fix"], r["status"], r["observed"]] for r in rows]))
    with mutation_open_console():
        s1 = c.load_drill("security").run(fast=True).by_id("S1")
    print(f"\nMutation (the gate opens /api/console/): S1 {s1.status}: {s1.observed[:200]}")
    bad = [r for r in rows if r["status"] != c.PASS] + ([{"check": "S1 mutation"}] if s1.status != c.FAIL else [])
    print(json.dumps({"pins": len(rows), "not_passing_with_fix": [r["check"] for r in bad]}))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
