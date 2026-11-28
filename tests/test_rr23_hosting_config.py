"""RR-23 (T-45) hosting config and docs: monitoring files, the model endpoint option, secrets by name only, and an
IRDAI checklist that claims nothing.

Every check here reads files; the one health probe runs against a stub server on 127.0.0.1 (port 4650-4699).
"""

from __future__ import annotations

import json
import re
import socket
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
MON = ROOT / "deploy" / "monitoring"
LOGGING = ROOT / "deploy" / "logging"
DOCS = ROOT / "docs" / "hosting"
OWNED = [MON, LOGGING, ROOT / "deploy" / "retention", DOCS]
TEMPLATE = DOCS / "hosting.env.template"


def _owned_files() -> list[Path]:
    return sorted(p for d in OWNED for p in d.rglob("*") if p.is_file() and "__pycache__" not in p.parts)


def _json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


# ----------------------------------------------------------------------------------------------------------- monitoring

def test_every_json_file_parses():
    files = [p for p in _owned_files() if p.suffix == ".json"]
    assert len(files) >= 5
    for p in files:
        _json(p)


def test_alert_rules_name_severity_runbook_and_expression():
    rules = _json(MON / "alert-rules.json")["rules"]
    names = {r["name"] for r in rules}
    assert {"AppDown", "HealthProblems", "AssistantFallbackHigh", "ErrorRateHigh", "LogShippingStopped",
            "BackupMissed", "DiskNearlyFull"} <= names
    for r in rules:
        assert r["severity"] in {"S1", "S2", "S3"}
        assert r["expr"] and r["for"]
        runbook = ROOT / r["runbook"].split("#")[0]
        assert runbook.is_file(), r["runbook"]


def test_health_checks_probe_routes_the_app_really_serves(client):
    checks = _json(MON / "health-checks.json")["checks"]
    assert checks
    for c in checks:
        assert c["target"] == "${RENEWALS_PUBLIC_BASE_URL}" + c["path"], "targets are placeholders, never real hosts"
        response = client.request(c["method"], c["path"])
        assert response.status_code == c["expect_status"], c
        if c.get("expect_json"):
            body = response.json()
            assert {k: body.get(k) for k in c["expect_json"]} == c["expect_json"]


def test_the_dashboard_panels_use_metrics_the_alert_rules_know():
    dash = _json(MON / "dashboards" / "overview.json")
    assert dash["title"] and dash["panels"]
    known = set(_json(MON / "metrics.json")["metrics"])
    for panel in dash["panels"]:
        for metric in re.findall(r"renewals_[a-z_]+", panel["expr"]):
            assert metric in known, metric
    for rule in _json(MON / "alert-rules.json")["rules"]:
        for metric in re.findall(r"renewals_[a-z_]+", rule["expr"]):
            assert metric in known, metric


def _free_port() -> int:
    for port in range(4650, 4700):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    pytest.skip("no free port in 4650-4699")


@pytest.mark.parametrize("status_body, code, expected_rc", [
    ({"status": "ok", "modes": {}}, 200, 0),
    ({"status": "ok", "modes": {}, "problems": ["synthetic problem"]}, 200, 1),
    ({"status": "down"}, 503, 1),
])
def test_the_probe_script_against_a_local_stub(status_body, code, expected_rc):
    class Stub(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            body = json.dumps(status_body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    port = _free_port()
    server = HTTPServer(("127.0.0.1", port), Stub)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        result = subprocess.run([sys.executable, str(MON / "probe.py"), f"http://127.0.0.1:{port}"],
                                capture_output=True, text=True, timeout=60)
    finally:
        server.shutdown()
    assert result.returncode == expected_rc, result.stdout + result.stderr


def test_the_probe_refuses_anything_but_loopback_without_a_flag():
    result = subprocess.run([sys.executable, str(MON / "probe.py"), "http://renewals.example.com"],
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 2
    assert "loopback" in result.stderr


# -------------------------------------------------------------------------------------------------------------- logging

def test_the_log_field_list_matches_the_code():
    from app import logsetup

    spec = _json(LOGGING / "log-fields.json")
    assert set(spec["dropped_fields"]) == set(logsetup.CONTENT_FIELDS)
    assert spec["switch"] == logsetup.SWITCH
    assert spec["default"] == "off"
    assert spec["retention_days"] >= 180


# ------------------------------------------------------------------------------------------------- env names, no values

ENV_LINE = re.compile(r"^([A-Z][A-Z0-9_]*)=(.*)$")


def test_the_env_template_holds_names_only():
    names = []
    for line in TEMPLATE.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        m = ENV_LINE.match(line)
        assert m, line
        assert m.group(2) == "", f"{m.group(1)} has a value in the template"
        names.append(m.group(1))
    assert {"RENEWALS_MODEL_BASE_URL", "RENEWALS_MODEL_REGION", "RENEWALS_JSON_LOGS", "RENEWALS_LOG_DIR",
            "RENEWALS_BACKUP_DIR", "RENEWALS_SECRET", "RENEWALS_ACCESS_CODE", "ANTHROPIC_API_KEY"} <= set(names)


def test_the_model_endpoint_doc_names_the_hook_for_the_owner_of_app_ai():
    text = (DOCS / "model-endpoint.md").read_text(encoding="utf-8")
    assert "RENEWALS_MODEL_BASE_URL" in text
    assert "app/ai/agent.py" in text and "AsyncAnthropic(" in text
    assert "to confirm" in text.lower()


def test_no_secret_value_in_any_owned_file():
    assignment = re.compile(r"\b([A-Z0-9_]*(?:KEY|SECRET|TOKEN|PASSWORD|ACCESS_CODE))[ \t]*[:=][ \t]*[\"']?([^\s\"'`<>${}]{6,})")
    for p in _owned_files():
        text = p.read_text(encoding="utf-8")
        for m in assignment.finditer(text):
            pytest.fail(f"{p.relative_to(ROOT)}: {m.group(1)} looks assigned a value")


def test_no_real_hosts_in_owned_files():
    host = re.compile(r"https?://([A-Za-z0-9.-]+)")
    for p in _owned_files():
        for h in host.findall(p.read_text(encoding="utf-8")):
            assert h in {"127.0.0.1", "localhost"} or h.endswith(".example.com") or h == "example.com", \
                f"{p.relative_to(ROOT)}: {h}"


# -------------------------------------------------------------------------------------------------------- docs and claims

PRICE = re.compile(r"(?:₹|\bRs\.?\s?\d|\bINR\s?\d|\$\s?\d|\bper (?:month|year|seat|policy)\b)", re.IGNORECASE)


def test_no_price_or_fee_in_owned_files():
    for p in _owned_files():
        assert not PRICE.search(p.read_text(encoding="utf-8")), p


def test_no_owned_file_claims_compliance():
    claim = re.compile(r"(?i)\b(?:is|are|we are|fully|now)\s+(?:irdai[- ]|cert-in[- ])?compliant\b|\bcertified\b(?! by an)")
    for p in _owned_files():
        for line in p.read_text(encoding="utf-8").splitlines():
            if claim.search(line):
                assert re.search(r"(?i)\bnot\b|\bno claim\b|never", line), f"{p.relative_to(ROOT)}: {line}"


def test_every_checklist_item_carries_the_confirm_note():
    text = (DOCS / "irdai-cyber-checklist.md").read_text(encoding="utf-8")
    items = [line for line in text.splitlines() if line.startswith("- [ ]")]
    assert len(items) >= 10
    for item in items:
        assert "to confirm with an insurance professional / the customer's compliance team" in item.lower(), item
    for topic in ("empanelled", "6 hours", "180 days", "India"):
        assert topic in text


def test_the_incident_runbook_has_the_6_hour_clock_and_placeholders():
    text = (DOCS / "incident-reporting-runbook.md").read_text(encoding="utf-8")
    assert "6 hours" in text
    assert "docs/security/incident-response.md" in text
    assert len(re.findall(r"\[[A-Z][A-Z _/-]+\]", text)) >= 5, "the contacts and times are placeholders"
    assert "to confirm" in text.lower()


def test_secrets_and_rotation_docs_cover_every_secret_in_the_template():
    secrets_doc = (DOCS / "secrets.md").read_text(encoding="utf-8")
    rotation = (DOCS / "key-rotation.md").read_text(encoding="utf-8")
    for name in ("RENEWALS_SECRET", "RENEWALS_ACCESS_CODE", "ANTHROPIC_API_KEY"):
        assert name in secrets_doc and name in rotation


def test_the_hosting_readme_links_every_doc():
    readme = (DOCS / "README.md").read_text(encoding="utf-8")
    for p in DOCS.glob("*.md"):
        if p.name != "README.md":
            assert p.name in readme, p.name


def test_the_probe_does_not_follow_a_redirect():
    """A loopback server answering 30x must not send the probe anywhere else."""
    hits = []

    class Target(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            hits.append(self.path)
            body = json.dumps({"status": "ok"}).encode()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    target_port = _free_port()
    target = HTTPServer(("127.0.0.1", target_port), Target)

    class Redirect(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{target_port}/healthz")
            self.end_headers()

        def log_message(self, *a):
            pass

    redirect_port = _free_port()
    redirect = HTTPServer(("127.0.0.1", redirect_port), Redirect)
    for server in (target, redirect):
        threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        result = subprocess.run([sys.executable, str(MON / "probe.py"), f"http://127.0.0.1:{redirect_port}"],
                                capture_output=True, text=True, timeout=60)
    finally:
        target.shutdown()
        redirect.shutdown()
    assert result.returncode == 1, result.stdout + result.stderr
    assert hits == [], "the probe followed the redirect"
