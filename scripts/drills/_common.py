"""Shared pieces of the RR-27 drills: the sandbox, synthetic renewals, the engine journey and the report.

Every drill runs against a throwaway database in a temporary folder, with the rule-based assistant
(``RENEWALS_LLM=simulated``), no API key, a throwaway signing secret and the product clock held at a
fixed moment. Nothing here talks to a network except a drill's own server on 127.0.0.1, on a port in
4650-4699 (never 4300). All people, vehicles and numbers are synthetic.

A drill is a list of ``Check`` rows: setup, action, expected, observed, PASS / FAIL / SKIPPED and the
evidence. A check that shows a product defect names a ``Finding`` (severity, suggested ticket title,
repro). The drills never change product code: they call it, and where a failure must be injected they
replace one object for the length of the check (a channel, an adapter, an assistant client) and put it
back afterwards.
"""

from __future__ import annotations

import asyncio
import contextlib
import copy
import json
import logging
import os
import secrets
import shutil
import socket
import statistics
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Iterator

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import clock  # noqa: E402  (after the path line above, so the scripts run on their own)

PORT_RANGE = (4650, 4699)
FORBIDDEN_PORT = 4300
START = datetime(2026, 11, 25, 10, 0, 0, tzinfo=clock.IST)
"""The moment the drills hold the product clock at (the same as the test suite's FIXED_NOW)."""

PASS, FAIL, SKIPPED = "PASS", "FAIL", "SKIPPED"
SEVERITIES = ("high", "medium", "low", "observation")


# --------------------------------------------------------------------------
# Results
# --------------------------------------------------------------------------


@dataclass
class Check:
    """One drill step: what was set up and done, what should happen, what did, and the evidence."""

    check_id: str
    title: str
    setup: str
    action: str
    expected: str
    observed: str = ""
    status: str = FAIL
    evidence: list[str] = field(default_factory=list)
    finding: str | None = None

    def judge(self, ok: bool, observed: str, *evidence: str, finding: str | None = None) -> "Check":
        self.status = PASS if ok else FAIL
        self.observed = observed
        self.evidence.extend(str(item) for item in evidence)
        if not ok and finding:
            self.finding = finding
        return self

    def skip(self, reason: str) -> "Check":
        self.status = SKIPPED
        self.observed = reason
        return self


@dataclass
class Finding:
    """A real defect a drill found: kept in the report with a repro, never fixed by the drill."""

    finding_id: str
    severity: str
    title: str
    ticket: str
    repro: str
    where: str

    def __post_init__(self) -> None:
        if self.severity not in SEVERITIES:
            raise ValueError(f"severity must be one of {SEVERITIES}")


@dataclass
class DrillResult:
    name: str
    title: str
    mode: str
    checks: list[Check] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)
    tables: list[tuple[str, list[str], list[list[Any]]]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    seconds: float = 0.0

    def add(self, check: Check) -> Check:
        self.checks.append(check)
        return check

    def by_id(self, check_id: str) -> Check:
        return next(check for check in self.checks if check.check_id == check_id)

    def counts(self) -> dict[str, int]:
        found = {PASS: 0, FAIL: 0, SKIPPED: 0}
        for check in self.checks:
            found[check.status] += 1
        return found

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name, "title": self.title, "mode": self.mode, "seconds": round(self.seconds, 2),
            "counts": self.counts(), "metrics": self.metrics,
            "checks": [asdict(check) for check in self.checks],
            "findings": [asdict(item) for item in self.findings],
            "tables": [{"title": t, "columns": c, "rows": r} for t, c, r in self.tables],
            "notes": self.notes,
        }


def guarded(result: DrillResult, check: Check, body: Callable[[Check], Any]) -> Check:
    """Run one check; an unexpected error is a FAIL with the error as evidence (the drill goes on)."""
    result.add(check)
    try:
        body(check)
    except Exception as error:  # a drill reports, it does not stop
        check.status = FAIL
        check.observed = f"The check itself raised {type(error).__name__}: {str(error)[:300]}"
    return check


# --------------------------------------------------------------------------
# Timing
# --------------------------------------------------------------------------


def percentile(values: list[float], share: float) -> float:
    """Nearest-rank percentile (``share`` 0.5 for p50, 0.9 for p90). 0.0 for no values."""
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(1, int(-(-share * len(ordered) // 1)))  # ceil
    return ordered[min(rank, len(ordered)) - 1]


def timing_summary(values_ms: list[float]) -> dict[str, float]:
    return {
        "count": len(values_ms),
        "p50_ms": round(percentile(values_ms, 0.5), 2),
        "p90_ms": round(percentile(values_ms, 0.9), 2),
        "max_ms": round(max(values_ms), 2) if values_ms else 0.0,
        "mean_ms": round(statistics.fmean(values_ms), 2) if values_ms else 0.0,
    }


# --------------------------------------------------------------------------
# The sandbox
# --------------------------------------------------------------------------

_CLEARED = ("ANTHROPIC_API_KEY", "PORT", "HALLEY_ANTHROPIC_API_KEY")


@contextlib.contextmanager
def sandbox(extra_env: dict[str, str] | None = None, *, keep: bool = False) -> Iterator[Path]:
    """A temporary folder with its own database, secret and settings; the clock held at ``START``.

    Every ``RENEWALS_*`` variable and the API key are removed for the length of the block and put back
    afterwards, as is the clock. Yields the folder (the database is ``<folder>/renewals.db``).
    """
    from app import ai, db

    saved_env = dict(os.environ)
    saved_disable = logging.root.manager.disable
    logging.disable(logging.CRITICAL)  # the injected failures log tracebacks by design; the checks read the rows
    saved_clock = clock.now() if clock.is_fixed() else None
    folder = Path(tempfile.mkdtemp(prefix="rr27-drill-"))
    try:
        for name in list(os.environ):
            if name.startswith("RENEWALS_") or name in _CLEARED:
                del os.environ[name]
        os.environ.update({
            "RENEWALS_DB_PATH": str(folder / "renewals.db"),
            "RENEWALS_LLM": "simulated",
            "RENEWALS_SECRET": "drill-" + secrets.token_urlsafe(24),  # throwaway, never written anywhere
        })
        os.environ.update(extra_env or {})
        clock.set_fixed(START)
        ai.reset_status()
        ai.forget_conversations()
        conn = db.connect()
        try:
            db.init_schema(conn)
        finally:
            conn.close()
        yield folder
    finally:
        os.environ.clear()
        os.environ.update(saved_env)
        if saved_clock is not None:
            clock.set_fixed(saved_clock)
        else:
            clock.reset()
        ai.reset_status()
        ai.forget_conversations()
        logging.disable(saved_disable)
        if not keep:
            shutil.rmtree(folder, ignore_errors=True)


def connect() -> Any:
    from app import db

    return db.connect()


def scalar(sql: str, *args: Any) -> Any:
    """The first column of the first row of one query, on a connection that is closed again."""
    conn = connect()
    try:
        row = conn.execute(sql, args).fetchone()
        return row[0] if row is not None else None
    finally:
        conn.close()


def run(coro: Any) -> Any:
    """Run one coroutine to the end (each call gets a fresh event loop, as the seeder does)."""
    return asyncio.run(coro)


# --------------------------------------------------------------------------
# Synthetic renewals
# --------------------------------------------------------------------------


QUALIFIED_PERSON = {"person_id": "POSP-DEMO-0001", "name": "Priya Sample (sample POSP)", "role": "POSP"}
"""The sample qualified person of dealer DLR-014 (as in app/v2/mock.py), carried on the drill records."""


def synthetic_record(number: int, *, expires_in_days: int = 30, opt_in: bool = True,
                     qualified: bool = True) -> dict[str, Any]:
    """A complete RenewalDue for a made-up owner. Phones are +9100000001NN, emails on example.com.

    ``qualified`` puts the sample qualified person (POSP) on the record, so issuing does not depend on
    asking the platform for the dealer's person (RR-68).
    """
    expiry = clock.today() + timedelta(days=expires_in_days)
    record = {
        "renewal_id": f"V2-RNW-9{number:05d}",
        "policy": {
            "policy_number": f"DEMO-HDFC_ERGO-2025-9{number:05d}",
            "insurer_code": "HDFC_ERGO",
            "cover_type": "comprehensive",
            "start_date": (expiry - timedelta(days=364)).isoformat(),
            "expiry_date": expiry.isoformat(),
            "idv": 875000,
            "ncb_percent": 25,
            "addons": ["zero_dep"],
            "claims_in_term": 0,
            "last_claim_month": None,
            "financier": None,
        },
        "vehicle": {
            "registration_number": f"DL3CDR{number % 10000:04d}",
            "make": "Tata",
            "model": "Nexon",
            "variant": "XZ+",
            "fuel": "Petrol",
            "cubic_capacity": 1199,
            "manufacture_year": 2022,
            "registration_date": "2023-01-10",
            "rto_code": "DL03",
            "ex_showroom_price": 1250000,
        },
        "customer": {
            "customer_id": f"V2-CUS-9{number:05d}",
            "full_name": f"Drill Owner{number:05d}",
            "mobile_e164": f"+9100000001{number % 100:02d}",
            "email": f"drill.owner{number:05d}@example.com",
            "preferred_language": "en",
            "whatsapp_opt_in": opt_in,
            "opt_in_at": "2023-01-10T11:00:00+05:30" if opt_in else None,
            "opt_in_source": "dealer sale form (sample)" if opt_in else None,
        },
        "dealer": {
            "dealer_code": "DLR-014",
            "dealer_name": "Demo Motors Dwarka (sample dealer)",
            "city": "Delhi",
            "brand_tier": "passenger",
            "workshop_cashless_insurers": ["HDFC_ERGO", "BAJAJ_ALLIANZ", "ICICI_LOMBARD", "TATA_AIG"],
        },
        "kyc": {"status": "on_record"},
        "_demo": {"expires_in_days": expires_in_days, "scenario": "drill"},
    }
    if qualified:
        record["qualified_person"] = dict(QUALIFIED_PERSON)
    return record


def insert_renewal(conn: Any, number: int, *, expires_in_days: int = 30, opt_in: bool = True,
                   qualified: bool = True, **columns: Any) -> int:
    """Insert one synthetic renewal in state ``due`` (as the test fixture ``make_renewal`` does). Returns its id."""
    from app import db
    from app.models import RenewalDue

    validated = RenewalDue.model_validate(
        synthetic_record(number, expires_in_days=expires_in_days, opt_in=opt_in, qualified=qualified))
    row: dict[str, Any] = {
        "v2_renewal_id": validated.renewal_id,
        "record": db.to_json(validated.to_record()),
        "state": "due",
        "expiry_date": validated.policy.expiry_date.isoformat(),
        "owner_name": validated.customer.full_name,
        "owner_first_name": validated.customer.first_name,
        "mobile": validated.customer.mobile_e164,
        "dealer_code": validated.dealer.dealer_code,
        "language": "en",
        "consent_opted_in": int(validated.customer.whatsapp_opt_in),
        "consent_at": clock.iso(validated.customer.opt_in_at) if validated.customer.whatsapp_opt_in else None,
        "consent_source": validated.customer.opt_in_source if validated.customer.whatsapp_opt_in else None,
        "scenario": "drill",
    }
    row.update(columns)
    names = ", ".join(row)
    marks = ", ".join("?" for _ in row)
    cursor = conn.execute(f"INSERT INTO renewals ({names}) VALUES ({marks})", list(row.values()))
    return int(cursor.lastrowid)


def insert_many(count: int, *, start: int = 1, **keywords: Any) -> list[int]:
    """Insert ``count`` renewals in one transaction. Returns their ids."""
    from app import db

    conn = connect()
    try:
        with db.transaction(conn):
            return [insert_renewal(conn, start + index, **keywords) for index in range(count)]
    finally:
        conn.close()


# --------------------------------------------------------------------------
# The engine journey: reminder, prices, choice, payment link
# --------------------------------------------------------------------------


def tap(renewal_id: int, tap_id: str, title: str = "", kind: str = "button") -> list[dict[str, Any]]:
    from app.engine.conversation import handle_inbound
    from app.models import InboundMessage

    return run(handle_inbound(renewal_id, InboundMessage(kind=kind, id=tap_id, text=title)))


def say(renewal_id: int, text: str, assistant: Any = None) -> list[dict[str, Any]]:
    from app.engine.conversation import handle_inbound
    from app.models import InboundMessage

    return run(handle_inbound(renewal_id, InboundMessage(kind="text", text=text), assistant=assistant))


def choose_ids(messages: list[dict[str, Any]]) -> list[str]:
    """The ``choose:...`` row ids of the latest price list among ``messages``."""
    lists = [item for item in messages if item["kind"] == "list" and item["body"].get("rows")]
    if not lists:
        return []
    return [row["id"] for row in lists[-1]["body"]["rows"] if str(row["id"]).startswith("choose:")]


def _step(seconds: float) -> None:
    """Move a held clock on (an owner takes a few seconds per tap); on real time, do nothing."""
    if clock.is_fixed():
        clock.advance(seconds=seconds)


def to_payment_pending(renewal_id: int, *, choice: int = 0) -> dict[str, Any]:
    """Drive one renewal through the real engine to ``payment_pending``. Returns the payment row and link."""
    from app.engine import reminders

    sent = reminders.send_reminder(renewal_id, "operator")
    if not sent.sent:
        raise RuntimeError(f"the reminder was refused: {sent.reason}")
    _step(30)
    rows = choose_ids(tap(renewal_id, "see_options", "View policy details"))
    if not rows:
        raise RuntimeError("no price list came back")
    _step(30)
    tap(renewal_id, rows[choice], "Choose", kind="list")
    _step(30)
    answer = tap(renewal_id, "confirm_pay", "Confirm and pay")
    links = [item for item in answer if item["kind"] == "link_button"]
    if not links:
        raise RuntimeError("no payment link came back")
    conn = connect()
    try:
        payment = dict(conn.execute(
            "SELECT * FROM payments WHERE renewal_id = ? ORDER BY id DESC LIMIT 1", (renewal_id,)
        ).fetchone())
    finally:
        conn.close()
    return {"payment": payment, "link": links[-1]["body"]["link_url"], "choose_rows": rows}


def signed_event(payment: dict[str, Any], outcome: str = "paid", provider_ref: str | None = None) -> tuple[dict[str, str], bytes]:
    from app.payments import get_provider

    return get_provider().build_event(payment, outcome, provider_ref=provider_ref)


def deliver_event(headers: dict[str, str], raw: bytes) -> dict[str, Any]:
    """Hand a signed event to the product's one callback path, in this process."""
    from app.api.pay import process_callback

    return run(process_callback(headers, raw))


def facts(renewal_id: int) -> dict[str, Any]:
    """The rows that must exist exactly once around a payment, and the renewal's state."""
    conn = connect()
    try:
        one = lambda sql: conn.execute(sql, (renewal_id,)).fetchone()[0]  # noqa: E731
        return {
            "state": one("SELECT state FROM renewals WHERE id = ?"),
            "payments": one("SELECT COUNT(*) FROM payments WHERE renewal_id = ?"),
            "paid_payments": one("SELECT COUNT(*) FROM payments WHERE renewal_id = ? AND status = 'paid'"),
            "policies": one("SELECT COUNT(*) FROM policies WHERE renewal_id = ?"),
            "payment_confirmed": one("SELECT COUNT(*) FROM audit_log WHERE renewal_id = ? AND action = 'payment_confirmed'"),
            "policy_issued": one("SELECT COUNT(*) FROM audit_log WHERE renewal_id = ? AND action = 'policy_issued'"),
            # RR-96: a policy issued in the same minute as the payment goes with its receipt in one combined message,
            # which counts as the receipt and as the policy message.
            "receipts": one("SELECT COUNT(*) FROM messages WHERE renewal_id = ? AND template_name IN ('payment_received', 'payment_received_policy_issued')"),
            "policy_messages": one("SELECT COUNT(*) FROM messages WHERE renewal_id = ? AND template_name IN ('policy_issued', 'payment_received_policy_issued')"),
            "failure_messages": one("SELECT COUNT(*) FROM messages WHERE renewal_id = ? AND template_name = 'payment_failed'"),
            "renewed_policy_pushes": one("SELECT COUNT(*) FROM v2_outbox WHERE renewal_id = ? AND kind = 'renewed_policy'"),
            "messages_out": one("SELECT COUNT(*) FROM messages WHERE renewal_id = ? AND direction = 'out'"),
        }
    finally:
        conn.close()


def audit_actions(renewal_id: int | None, *actions: str) -> list[dict[str, Any]]:
    from app import audit

    conn = connect()
    try:
        rows = audit.list(conn, renewal_id)
    finally:
        conn.close()
    return [row for row in rows if not actions or row["action"] in actions]


def compact(value: Any, limit: int = 400) -> str:
    text = json.dumps(value, ensure_ascii=False, default=str, sort_keys=True)
    return text if len(text) <= limit else text[: limit - 3] + "..."


@contextlib.contextmanager
def replaced(owner: Any, name: str, value: Any) -> Iterator[None]:
    """Replace ``owner.name`` for the block, and put the original back afterwards."""
    original = getattr(owner, name)
    setattr(owner, name, value)
    try:
        yield
    finally:
        setattr(owner, name, original)


# --------------------------------------------------------------------------
# A throwaway server for the live drills
# --------------------------------------------------------------------------


def free_drill_port(start: int = PORT_RANGE[0]) -> int:
    """A free port in 4650-4699 on 127.0.0.1 (never 4300)."""
    for port in range(max(start, PORT_RANGE[0]), PORT_RANGE[1] + 1):
        if port == FORBIDDEN_PORT:
            continue
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            try:
                probe.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    raise RuntimeError("No free port in 4650-4699.")


class LiveServer:
    """``python run.py`` style uvicorn on 127.0.0.1:<4650-4699> with a temp database. Start, stop, kill -9."""

    def __init__(self, folder: Path, *, port: int | None = None, env: dict[str, str] | None = None) -> None:
        self.folder = folder
        self.port = port or free_drill_port()
        if self.port == FORBIDDEN_PORT or not PORT_RANGE[0] <= self.port <= PORT_RANGE[1]:
            raise ValueError("Drill servers use ports 4650-4699 only.")
        self.env = env or {}
        self.process: Any = None
        self._log: Any = None

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self, timeout: float = 40.0) -> None:
        import subprocess
        import urllib.request

        env = {key: value for key, value in os.environ.items()
               if not key.startswith("RENEWALS_") and key not in _CLEARED}
        env.update({
            "RENEWALS_DB_PATH": str(self.folder / "renewals.db"),
            "RENEWALS_LLM": "simulated",
            "RENEWALS_PORT": str(self.port),
            "RENEWALS_BIND_HOST": "127.0.0.1",
            "NO_PROXY": "127.0.0.1,localhost",
            "no_proxy": "127.0.0.1,localhost",
        })
        env.update(self.env)
        self._close_log()
        self._log = log = open(self.folder / f"server-{self.port}.log", "ab")
        self.process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(self.port),
             "--log-level", "warning"],
            cwd=str(ROOT), env=env, stdout=log, stderr=subprocess.STDOUT,
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                code, self.process = self.process.returncode, None
                self._close_log()
                raise RuntimeError(f"the drill server exited with {code}")
            try:
                with opener.open(self.base + "/healthz", timeout=1) as response:
                    if response.status == 200:
                        return
            except Exception:
                time.sleep(0.25)
        self.stop()
        raise RuntimeError("the drill server did not answer /healthz in time")

    def stop(self) -> None:
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=10)
            except Exception:
                self.process.kill()
        self.process = None
        self._close_log()

    def kill(self) -> None:
        """SIGKILL: no shutdown, no cleanup, as a crash or a pulled plug."""
        if self.process is not None and self.process.poll() is None:
            self.process.kill()
            self.process.wait(timeout=10)
        self.process = None
        self._close_log()

    def _close_log(self) -> None:
        if self._log is not None:
            self._log.close()
            self._log = None


def raw_http(port: int, method: str, target: str, *, headers: dict[str, str] | None = None,
             body: bytes | None = None, chunks: list[bytes] | None = None, timeout: float = 10.0) -> tuple[int, dict[str, str], bytes]:
    """One HTTP/1.1 request on a raw socket, with the target sent exactly as given (no normalising of ``..``)."""
    if port == FORBIDDEN_PORT or not PORT_RANGE[0] <= port <= PORT_RANGE[1]:
        raise ValueError("Drill requests go to 127.0.0.1 ports 4650-4699 only (never 4300).")
    lines = [f"{method} {target} HTTP/1.1", f"Host: 127.0.0.1:{port}", "Connection: close"]
    for name, value in (headers or {}).items():
        lines.append(f"{name}: {value}")
    payload = b""
    if chunks is not None:
        lines.append("Transfer-Encoding: chunked")
        payload = b"".join(f"{len(part):x}\r\n".encode() + part + b"\r\n" for part in chunks) + b"0\r\n\r\n"
    elif body is not None:
        if not any(name.lower() == "content-length" for name in (headers or {})):
            lines.append(f"Content-Length: {len(body)}")
        payload = body
    request = ("\r\n".join(lines) + "\r\n\r\n").encode("latin-1") + payload
    with socket.create_connection(("127.0.0.1", port), timeout=timeout) as sock:
        sock.sendall(request)
        data = b""
        while True:
            try:
                part = sock.recv(65536)
            except (ConnectionResetError, socket.timeout):
                break
            if not part:
                break
            data += part
    head, _, rest = data.partition(b"\r\n\r\n")
    status_line, *header_lines = head.decode("latin-1").split("\r\n")
    status = int(status_line.split()[1]) if len(status_line.split()) > 1 else 0
    parsed = {}
    for line in header_lines:
        name, _, value = line.partition(":")
        parsed[name.strip().lower()] = value.strip()
    if parsed.get("transfer-encoding", "").lower() == "chunked":
        body_out = b""
        while rest:
            size_text, _, rest = rest.partition(b"\r\n")
            size = int(size_text or b"0", 16)
            if size == 0:
                break
            body_out += rest[:size]
            rest = rest[size + 2:]
        rest = body_out
    return status, parsed, rest


# --------------------------------------------------------------------------
# The report
# --------------------------------------------------------------------------


def _cell(value: Any) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")


def markdown_table(columns: list[str], rows: list[list[Any]]) -> str:
    out = ["| " + " | ".join(columns) + " |", "|" + "---|" * len(columns)]
    out += ["| " + " | ".join(_cell(item) for item in row) + " |" for row in rows]
    return "\n".join(out)


def render_drill(result: DrillResult) -> str:
    counts = result.counts()
    parts = [
        f"## {result.title}",
        "",
        f"Mode: `{result.mode}`. Took {result.seconds:.1f} s. "
        f"Checks: {counts[PASS]} PASS, {counts[FAIL]} FAIL, {counts[SKIPPED]} SKIPPED.",
        "",
    ]
    if result.metrics:
        parts += ["**Metrics**", "", markdown_table(["Metric", "Value"], [[k, v] for k, v in result.metrics.items()]), ""]
    for title, columns, rows in result.tables:
        parts += [f"**{title}**", "", markdown_table(columns, rows), ""]
    for check in result.checks:
        parts += [
            f"### {check.check_id} {check.title}: {check.status}",
            "",
            f"* Setup: {check.setup}",
            f"* Action: {check.action}",
            f"* Expected: {check.expected}",
            f"* Observed: {check.observed}",
        ]
        if check.finding:
            parts.append(f"* Finding: {check.finding}")
        if check.evidence:
            parts.append("* Evidence:")
            parts += [f"  * `{_cell(item)}`" for item in check.evidence]
        parts.append("")
    for note in result.notes:
        parts += [f"> {note}", ""]
    return "\n".join(parts)


def render_findings(findings: list[Finding]) -> str:
    if not findings:
        return "No defects found.\n"
    rows = [[f.finding_id, f.severity, f.title, f.ticket, f.where] for f in findings]
    parts = [markdown_table(["Id", "Severity", "Finding", "Suggested ticket title", "Where"], rows), ""]
    for item in findings:
        parts += [f"### {item.finding_id} ({item.severity}): {item.title}", "", "Repro:", "", item.repro, ""]
    return "\n".join(parts)


def deep(value: Any) -> Any:
    return copy.deepcopy(value)


def timedelta_minutes(minutes: float) -> timedelta:
    return timedelta(minutes=minutes)


def load_drill(name: str) -> Any:
    """Import ``scripts/drills/<name>.py`` under the private name ``rr27_drills_<name>`` (no clash with other modules)."""
    import importlib.util

    module_name = f"rr27_drills_{name}"
    if module_name in sys.modules:
        return sys.modules[module_name]
    spec = importlib.util.spec_from_file_location(module_name, Path(__file__).resolve().parent / f"{name}.py")
    if spec is None or spec.loader is None:
        raise ImportError(f"no drill named {name}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def exit_code(results: "list[DrillResult] | DrillResult") -> int:
    """0: the drills ran, and every FAIL is a known product defect with a finding (defects are reported, not an
    error). 1: a check failed with no finding (the drill broke, or a new problem nobody has explained yet)."""
    items = results if isinstance(results, list) else [results]
    return 1 if any(check.status == FAIL and not check.finding for r in items for check in r.checks) else 0


def outcome_line(result: DrillResult) -> str:
    counts = result.counts()
    defects = sorted({check.finding for check in result.checks if check.status == FAIL and check.finding})
    errors = [check.check_id for check in result.checks if check.status == FAIL and not check.finding]
    return (f"{result.name}: {counts[PASS]} PASS, {counts[FAIL]} FAIL, {counts[SKIPPED]} SKIPPED; "
            f"defects found: {', '.join(defects) or 'none'}; drill errors: {', '.join(errors) or 'none'}")
