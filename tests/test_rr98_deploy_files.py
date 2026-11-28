"""RR-98: the hosting spec files are present, valid, secret-free; the restore drill and uptime check work on synthetic data."""
from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DEPLOY = ROOT / "deploy"
ADR = ROOT / "docs" / "adr" / "hosting.md"
PLACEHOLDER = "SMALL_VM_MUMBAI (to be confirmed with the customer)"


def load_yaml(name: str):
    """Deep parse needs PyYAML (not a project dependency); the plain-text checks below always run."""
    yaml = pytest.importorskip("yaml")
    return yaml.safe_load(text(name))


def text(name: str) -> str:
    return (DEPLOY / name).read_text(encoding="utf-8")


def test_all_deploy_files_exist():
    for name in ["docker-compose.yml", "Caddyfile", "renewals.service", "litestream.yml", "env.template", "restore_drill.py"]:
        assert (DEPLOY / name).is_file(), name
    assert (ROOT / "scripts" / "healthz_check.py").is_file()


def test_compose_parses_and_has_three_services_with_one_volume():
    data = load_yaml("docker-compose.yml")
    assert set(data["services"]) == {"app", "litestream", "caddy"}
    assert data["services"]["app"]["build"]["dockerfile"] == "Dockerfile"
    # Only Caddy publishes ports; the app is reachable on the compose network only.
    assert "ports" not in data["services"]["app"]
    assert data["services"]["caddy"]["ports"]
    assert "renewals-var" in data["volumes"]


def test_compose_text_basics():
    raw = text("docker-compose.yml")
    assert "\t" not in raw
    for needle in ["services:", "  app:", "  litestream:", "  caddy:", "dockerfile: Dockerfile", "renewals-var"]:
        assert needle in raw
    assert "ports:" in raw.split("  caddy:")[1] and "ports:" not in raw.split("  caddy:")[0]


def test_litestream_text_basics():
    raw = text("litestream.yml")
    assert "region: ap-south-1" in raw and "retention: 4320h" in raw and "type: s3" in raw


def test_compose_takes_secrets_by_name_only():
    raw = text("docker-compose.yml")
    for name in ["ANTHROPIC_API_KEY", "RENEWALS_ACCESS_CODE"]:
        assert name in raw
    assert not re.search(r"ANTHROPIC_API_KEY\s*[:=]\s*[\"']?[A-Za-z0-9]", raw)
    assert "env_file:" in raw


def test_caddyfile_proxies_to_the_app_and_sets_headers():
    raw = text("Caddyfile")
    assert "reverse_proxy app:8080" in raw
    assert "{$RENEWALS_DOMAIN}" in raw
    assert raw.count("{") == raw.count("}")
    assert "Strict-Transport-Security" in raw


def test_litestream_config_is_ap_south_1_with_180_day_retention_and_env_names():
    data = load_yaml("litestream.yml")
    db = data["dbs"][0]
    replica = db["replicas"][0]
    assert replica["type"] == "s3"
    assert replica["region"] == "ap-south-1"
    assert replica["retention"] == "4320h"  # 180 days
    assert "${" in replica["bucket"]
    assert replica["access-key-id"].startswith("${") and replica["secret-access-key"].startswith("${")


def test_systemd_unit_has_the_basics():
    raw = text("renewals.service")
    for needle in ["[Unit]", "[Service]", "[Install]", "docker compose", "EnvironmentFile=", "Restart="]:
        assert needle in raw


def test_env_template_lists_names_with_no_values():
    values = {}
    for line in text("env.template").splitlines():
        if line.strip() and not line.startswith("#"):
            k, _, v = line.partition("=")
            values[k] = v
    for name in ["ANTHROPIC_API_KEY", "RENEWALS_ACCESS_CODE", "RENEWALS_SECRET", "RENEWALS_DOMAIN"]:
        assert name in values
    for name in ["ANTHROPIC_API_KEY", "RENEWALS_ACCESS_CODE", "RENEWALS_SECRET"]:
        assert values[name] == ""


def test_adr_has_the_required_sections_and_no_cost_figures():
    raw = ADR.read_text(encoding="utf-8")
    for heading in ["Context", "Decision", "Consequences", "Residency", "Restore drill", "Uptime", "Risks", "PostgreSQL"]:
        assert re.search(rf"^#+ .*{heading}", raw, re.M | re.I), heading
    assert PLACEHOLDER in raw
    assert "180" in raw
    assert "TBD" in raw
    assert not re.search(r"[$₹]\s?\d|\bUSD\s?\d|\bINR\s?\d|\bRs\.?\s?\d", raw)
    assert not re.search(r"t4g|lightsail|oracle", raw, re.I)


# ------------------------------------------------------------------------------------------------ restore drill

def make_source(path: Path) -> None:
    con = sqlite3.connect(path)
    con.execute("create table renewals (id integer primary key, customer text)")
    con.executemany("insert into renewals (customer) values (?)", [("Rohan Mehta",), ("Ananya Deshpande",)])
    con.commit()
    con.close()


def fake_litestream(bin_dir: Path, replica: Path) -> list[str]:
    """A stand-in for the litestream binary, run through this Python (portable): 'restore ... -o OUT ...' copies the fake replica."""
    script = bin_dir / "fake_litestream.py"
    script.write_text(
        "import shutil, sys\n"
        "args = sys.argv[1:]\n"
        "if not args or args[0] != 'restore':\n"
        "    sys.exit(2)\n"
        "out = args[args.index('-o') + 1]\n"
        f"shutil.copyfile({str(replica / 'db.sqlite')!r}, out)\n",
        encoding="utf-8",
    )
    return [sys.executable, str(script)]


def run_drill(tmp_path: Path, *extra: str, replica_has_db: bool = True):
    replica = tmp_path / "replica"
    replica.mkdir()
    if replica_has_db:
        make_source(replica / "db.sqlite")
    binary = fake_litestream(tmp_path, replica)
    out = tmp_path / "restored.db"
    cmd = [sys.executable, str(DEPLOY / "restore_drill.py"), "--litestream-bin", *binary, "--output", str(out),
           "--table", "renewals", *extra]
    return subprocess.run(cmd, capture_output=True, text=True, cwd=tmp_path), out


def test_restore_drill_passes_on_a_synthetic_replica(tmp_path):
    proc, out = run_drill(tmp_path, "--expect-rows", "2")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "integrity_check: ok" in proc.stdout
    assert "renewals: 2 rows" in proc.stdout
    assert out.exists()


def test_restore_drill_fails_on_wrong_row_count(tmp_path):
    proc, _ = run_drill(tmp_path, "--expect-rows", "5")
    assert proc.returncode == 1
    assert "FAIL" in proc.stdout


def test_restore_drill_fails_when_nothing_is_restored(tmp_path):
    proc, _ = run_drill(tmp_path, replica_has_db=False)
    assert proc.returncode == 1


def test_restore_drill_refuses_to_overwrite(tmp_path):
    (tmp_path / "restored.db").write_text("x")
    proc, _ = run_drill(tmp_path)
    assert proc.returncode == 2


# ------------------------------------------------------------------------------------------------ healthz check

def serve(body: dict, code: int = 200, port: int = 4651):
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            payload = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *a):
            pass

    server = HTTPServer(("127.0.0.1", port), H)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def check(url: str):
    return subprocess.run([sys.executable, str(ROOT / "scripts" / "healthz_check.py"), url, "--timeout", "2"],
                          capture_output=True, text=True)


def test_healthz_check_ok():
    s = serve({"status": "ok", "modes": {}}, port=4651)
    try:
        proc = check("http://127.0.0.1:4651/healthz")
    finally:
        s.shutdown()
        s.server_close()
    assert proc.returncode == 0, proc.stdout
    assert "OK" in proc.stdout


def test_healthz_check_fails_on_bad_status_and_on_problems():
    for body, code, port in [({"status": "down"}, 200, 4652), ({"status": "ok", "problems": ["x"]}, 200, 4653),
                             ({"status": "ok"}, 503, 4654)]:
        s = serve(body, code, port)
        try:
            proc = check(f"http://127.0.0.1:{port}/healthz")
        finally:
            s.shutdown()
            s.server_close()
        assert proc.returncode == 1, body


def test_healthz_check_fails_when_nothing_listens():
    assert check("http://127.0.0.1:4659/healthz").returncode == 1


def test_healthz_check_only_accepts_http_urls():
    assert check("file:///etc/passwd").returncode == 2
