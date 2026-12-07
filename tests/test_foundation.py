"""Tests for the foundation: settings, schema, database rules, audit, signing, the access gate,
response headers, the shared types and the app skeleton. No key, no network."""

from __future__ import annotations

import ast
import base64
import hashlib
import importlib
import inspect
import os
import re
import socket
import sqlite3
import subprocess
import sys
import time
import types
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app import audit, clock, config, db, interfaces, models, runtime, security
from app.config import ConfigError, get_settings

ROOT = Path(__file__).resolve().parent.parent
BANNER = "Demo. Sample data. No real messages, payments or policies."
SIX_MODES = {"assistant", "channel", "prices", "payments", "issuance", "adapter"}


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _clean_env(**extra: str) -> dict[str, str]:
    """The current environment without any demo setting or key, plus ``extra``."""
    env = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith("RENEWALS_") and name not in ("ANTHROPIC_API_KEY", "PORT")
    }
    env["PYTHONPATH"] = str(ROOT)
    env.update(extra)
    return env


# --------------------------------------------------------------------------
# Settings (PRD 11.7)
# --------------------------------------------------------------------------


def test_settings_defaults(monkeypatch):
    monkeypatch.delenv("RENEWALS_DB_PATH")
    settings = get_settings()
    assert settings.has_api_key is False
    assert settings.llm == "auto"
    assert settings.llm_model == "claude-haiku-5-5"
    assert settings.llm_effort == "low"
    assert settings.partner_name == "Demo Motors Insurance Broking"
    assert (settings.bind_host, settings.port) == ("127.0.0.1", 4300)
    assert settings.public_base_url is None
    assert settings.db_path == ROOT / "var" / "renewals.db"
    assert settings.secret_path == ROOT / "var" / "secret"
    assert settings.secret is None and settings.access_code is None
    assert settings.quiet_hours == "off" and settings.quiet_hours_window is None
    assert settings.reminder_cap == 5
    assert settings.ncb_grace_days == 90
    assert settings.ncb_grace_days_car == 90
    assert settings.ncb_grace_days_two_wheeler == 120
    assert settings.quote_valid_hours == 168
    assert settings.show_service_facts is True
    assert settings.baseline_tat is None
    assert settings.assistant_mode == "simulated"


def test_settings_read_the_environment_each_time(monkeypatch):
    monkeypatch.setenv("RENEWALS_PARTNER_NAME", "Sample Partner")
    monkeypatch.setenv("RENEWALS_QUOTE_VALID_HOURS", "24")
    monkeypatch.setenv("RENEWALS_SHOW_SERVICE_FACTS", "false")
    monkeypatch.setenv("RENEWALS_BASELINE_TAT", "6 days")
    monkeypatch.setenv("RENEWALS_PUBLIC_BASE_URL", "https://demo.example.com/")
    settings = get_settings()
    assert settings.partner_name == "Sample Partner"
    assert settings.quote_valid_hours == 24
    assert settings.show_service_facts is False
    assert settings.baseline_tat == "6 days"
    assert settings.base_url == "https://demo.example.com"


def test_port_variable_is_honoured(monkeypatch):
    monkeypatch.setenv("RENEWALS_PORT", "4555")
    assert get_settings().port == 4555
    monkeypatch.setenv("PORT", "8080")
    assert get_settings().port == 8080


def test_assistant_mode_follows_the_key_and_the_switch(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-real-key-for-tests")
    settings = get_settings()
    assert settings.has_api_key is True and settings.assistant_mode == "claude"
    assert "not-a-real-key-for-tests" not in repr(settings)
    monkeypatch.setenv("RENEWALS_LLM", "simulated")
    assert get_settings().assistant_mode == "simulated"


def test_secret_and_access_code_are_not_in_the_settings_repr(monkeypatch):
    monkeypatch.setenv("RENEWALS_SECRET", "test-signing-secret")
    monkeypatch.setenv("RENEWALS_ACCESS_CODE", "test-access-code")
    text = repr(get_settings())
    assert "test-signing-secret" not in text and "test-access-code" not in text


def test_quiet_hours_setting(monkeypatch):
    late = datetime(2026, 11, 25, 22, 0, tzinfo=clock.IST)
    noon = datetime(2026, 11, 25, 12, 0, tzinfo=clock.IST)
    assert get_settings().in_quiet_hours(late) is False  # off by default
    monkeypatch.setenv("RENEWALS_QUIET_HOURS", "21:00-09:00")
    settings = get_settings()
    assert settings.in_quiet_hours(late) is True
    assert settings.in_quiet_hours(late + timedelta(hours=9)) is True  # 07:00 the next day
    assert settings.in_quiet_hours(noon) is False


@pytest.mark.parametrize(
    "name, value",
    [
        ("RENEWALS_LLM", "gpt"),
        ("RENEWALS_QUIET_HOURS", "nine to five"),
        ("RENEWALS_REMINDER_CAP", "many"),
        ("RENEWALS_SHOW_SERVICE_FACTS", "perhaps"),
        ("RENEWALS_DB_PATH", ":memory:"),
    ],
)
def test_bad_setting_is_refused(monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(ConfigError):
        get_settings()


def test_loopback_hosts():
    assert config.is_loopback("127.0.0.1") and config.is_loopback("localhost") and config.is_loopback("::1")
    assert not config.is_loopback("0.0.0.0") and not config.is_loopback("192.168.1.20")


# --------------------------------------------------------------------------
# Clock
# --------------------------------------------------------------------------


def test_clock_is_india_time_and_can_be_fixed(fixed_now):
    assert clock.now() == fixed_now
    assert clock.now().utcoffset() == timedelta(hours=5, minutes=30)
    assert clock.today() == date(2026, 11, 25)
    assert clock.iso() == "2026-11-25T10:00:00+05:30"
    clock.advance(minutes=5)
    assert clock.now() == fixed_now + timedelta(minutes=5)
    with clock.fixed("2026-01-01T00:30:00"):
        assert clock.today() == date(2026, 1, 1)
    assert clock.now() == fixed_now + timedelta(minutes=5)
    clock.reset()
    assert not clock.is_fixed()
    assert abs((clock.now() - datetime.now(clock.IST)).total_seconds()) < 5
    assert clock.now().utcoffset() == timedelta(hours=5, minutes=30)


def test_clock_keeps_the_india_date_near_midnight():
    clock.set_fixed("2026-11-25T20:00:00+00:00")  # 01:30 on the 26th in India
    assert clock.today() == date(2026, 11, 26)
    assert clock.parse(clock.iso()) == clock.now()


# --------------------------------------------------------------------------
# Schema (PRD 12) and database rules (PRD 11.4)
# --------------------------------------------------------------------------

# Eight tables in the first build; RR-16 added the ninth, the queue for reminders held by quiet hours; RR-75 the tenth, grievances.
# RR-168 added addon_campaign_offers and solutionai_cases for the Section II WhatsApp campaign.
NINE_TABLES = {"renewals", "messages", "quote_sets", "payments", "policies", "audit_log", "v2_outbox", "settings",
               "reminder_queue", "grievances", "addon_campaign_offers", "solutionai_cases"}


def _unique_columns(conn, table: str) -> set[str]:
    """Columns of ``table`` that carry a single-column unique key (the primary key included)."""
    unique = set()
    for index in conn.execute(f"PRAGMA index_list({table})"):
        if index["unique"]:
            cols = [row["name"] for row in conn.execute(f"PRAGMA index_info({index['name']})")]
            if len(cols) == 1:
                unique.add(cols[0])
    return unique


def test_schema_has_exactly_the_nine_tables(conn):
    tables = {row["name"] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert tables == NINE_TABLES
    assert set(db.TABLES) == NINE_TABLES


def test_schema_unique_keys(conn):
    assert "v2_renewal_id" in _unique_columns(conn, "renewals")
    assert "provider_ref" in _unique_columns(conn, "payments")
    assert {"renewal_id", "payment_id", "policy_number"} <= _unique_columns(conn, "policies")
    assert "idempotency_key" in _unique_columns(conn, "v2_outbox")
    assert "key" in _unique_columns(conn, "settings")


def test_schema_has_the_columns_the_prd_names(conn):
    expected = {
        "renewals": "id v2_renewal_id record state closed_reason expiry_date owner_name owner_first_name mobile "
        "dealer_code language consent_opted_in consent_at consent_source opted_out_at opt_out_text handled_by "
        "handoff_reason handoff_at handoff_summary window_expires_at reminders_sent last_reminder_at snooze_until "
        "chosen_quote_id llm_history llm_history_key scenario is_sample_history",
        "messages": "id renewal_id direction kind category body answered_by template_name tool_calls sources status at",
        "quote_sets": "id renewal_id inputs quotes valid_until created_at",
        "payments": "id renewal_id quote_set_id quote_id insurer_code amount status provider_ref attempts "
        "link_expires_at paid_at",
        "policies": "id renewal_id payment_id policy_number policy issued_at",
        "audit_log": "id at renewal_id actor action detail",
        "v2_outbox": "id kind renewal_id payload idempotency_key ack at",
        "settings": "key value updated_at",
    }
    for table, names in expected.items():
        columns = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
        assert set(names.split()) <= columns, table


def test_connection_settings(conn):
    assert conn.isolation_level is None  # autocommit
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    row = conn.execute("SELECT 7 AS answer").fetchone()
    assert row["answer"] == 7  # rows are read by column name
    assert conn.in_transaction is False


def test_connect_returns_a_new_connection_each_time(conn):
    other = db.connect()
    try:
        assert other is not conn
    finally:
        other.close()


def test_memory_database_is_not_supported():
    with pytest.raises(ValueError):
        db.connect(":memory:")


def test_init_schema_can_run_twice_and_inside_a_transaction(conn):
    db.init_schema(conn)
    with db.transaction(conn):
        db.init_schema(conn)
    assert conn.execute("SELECT COUNT(*) FROM renewals").fetchone()[0] == 0


def test_a_fresh_file_gets_its_tables_on_first_connect(tmp_path):
    fresh = db.connect(tmp_path / "elsewhere" / "fresh.db")
    try:
        tables = {row["name"] for row in fresh.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert tables == NINE_TABLES
    finally:
        fresh.close()


def test_transaction_commits(conn):
    with db.transaction(conn):
        assert conn.in_transaction
        runtime.set(conn, "note", "kept")
    assert conn.in_transaction is False
    assert runtime.get(conn, "note") == "kept"


def test_a_write_that_raises_is_rolled_back(conn):
    with pytest.raises(RuntimeError):
        with db.transaction(conn):
            runtime.set(conn, "note", "lost")
            raise RuntimeError("boom")
    assert conn.in_transaction is False
    assert runtime.get(conn, "note") is None


def test_nested_transaction_joins_the_outer_one(conn):
    with db.transaction(conn):
        runtime.set(conn, "outer", "1")
        with db.transaction(conn):
            runtime.set(conn, "inner", "2")
        assert conn.in_transaction, "leaving the inner block must not commit"
        other = db.connect()
        try:
            assert runtime.get(other, "inner") is None, "nothing is visible elsewhere until the outer block ends"
        finally:
            other.close()
    assert runtime.get(conn, "outer") == "1" and runtime.get(conn, "inner") == "2"


def test_an_error_in_a_nested_transaction_rolls_back_everything(conn):
    with pytest.raises(RuntimeError):
        with db.transaction(conn):
            runtime.set(conn, "outer", "1")
            with db.transaction(conn):
                runtime.set(conn, "inner", "2")
                raise RuntimeError("boom")
    assert runtime.get(conn, "outer") is None and runtime.get(conn, "inner") is None


def test_a_committed_row_is_visible_on_a_second_connection(conn):
    with db.transaction(conn):
        audit.record(conn, None, "system", "demo_reset", {"by": "test"})
    second = db.connect()
    try:
        rows = audit.list(second)
        assert [row["action"] for row in rows] == ["demo_reset"]
    finally:
        second.close()


def test_a_reader_is_not_blocked_by_an_open_write(conn):
    """Pages keep polling while another call is in the middle of a write."""
    with db.transaction(conn):
        runtime.set(conn, "note", "not committed yet")
        started = time.monotonic()
        reader = db.connect()
        try:
            assert runtime.get(reader, "note") is None
            assert reader.execute("SELECT COUNT(*) FROM renewals").fetchone()[0] == 0
        finally:
            reader.close()
        assert time.monotonic() - started < 2


def test_foreign_keys_are_enforced(conn):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO messages (renewal_id, direction, kind, body, at) VALUES (999, 'in', 'text', '{}', ?)",
            (clock.iso(),),
        )


def test_state_must_be_a_journey_state(conn, make_renewal):
    row = make_renewal()
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE renewals SET state = 'purchased' WHERE id = ?", (row["id"],))
    assert set(db.STATES) == {
        "due", "reminded", "engaged", "quotes_shown", "insurer_chosen", "payment_pending", "paid", "issued", "closed",
    }


def test_json_helpers():
    text = db.to_json({"amount": 14210, "name": "Rohan", "on": date(2026, 12, 25)})
    assert db.from_json(text) == {"amount": 14210, "name": "Rohan", "on": "2026-12-25"}
    assert db.from_json(None, []) == [] and db.from_json("", {}) == {}


# --------------------------------------------------------------------------
# Audit trail (FR-44) and run-time values
# --------------------------------------------------------------------------


def test_audit_exposes_only_record_and_list():
    public = {
        name
        for name, value in vars(audit).items()
        if inspect.isfunction(value) and value.__module__ == audit.__name__ and not name.startswith("_")
    }
    assert public == {"record", "list"}


def test_audit_module_has_no_update_or_delete_statement():
    source = inspect.getsource(audit)
    statements = re.findall(r"\b(UPDATE|DELETE|DROP|REPLACE|TRUNCATE)\b", source)
    assert statements == []
    for name in vars(audit):
        assert not re.search(r"update|delete|remove|clear|purge|edit", name, re.IGNORECASE), name


def test_audit_record_and_list(conn, make_renewal):
    renewal = make_renewal()
    first = audit.record(conn, renewal["id"], "operator", "reminder_sent", {"step": 1, "template": "renewal_first"})
    clock.advance(minutes=3)
    second = audit.record(conn, renewal["id"], "owner", "owner_replied", {"kind": "button"})
    audit.record(conn, None, "system", "demo_reset")
    assert second > first

    rows = audit.list(conn, renewal["id"])
    assert [row["action"] for row in rows] == ["reminder_sent", "owner_replied"]
    assert rows[0]["detail"] == {"step": 1, "template": "renewal_first"}
    assert rows[0]["at"] == "2026-11-25T10:00:00+05:30" and rows[1]["at"] == "2026-11-25T10:03:00+05:30"
    assert rows[0]["actor"] == "operator" and rows[0]["renewal_id"] == renewal["id"]

    assert [row["action"] for row in audit.list(conn, newest_first=True, limit=2)] == ["demo_reset", "owner_replied"]
    assert [row["id"] for row in audit.list(conn, action="owner_replied")] == [second]
    assert audit.list(conn, actor="system")[0]["detail"] == {}


def test_audit_record_takes_a_past_time_for_the_seeder(conn):
    audit.record(conn, None, "system", "record_imported", at="2026-11-01T09:15:00+05:30")
    assert audit.list(conn)[0]["at"] == "2026-11-01T09:15:00+05:30"


def test_audit_refuses_an_unknown_actor(conn):
    with pytest.raises(ValueError):
        audit.record(conn, None, "somebody", "demo_reset")
    assert set(audit.ACTORS) == {
        "owner", "assistant", "simulated_assistant", "operator", "payment_provider", "v2_adapter", "system",
    }
    assert audit.FUNNEL_ACTIONS == (
        "reminder_sent", "owner_replied", "quotes_shown", "insurer_chosen", "payment_confirmed", "policy_issued",
    )


def test_audit_record_does_not_commit(conn):
    with pytest.raises(RuntimeError):
        with db.transaction(conn):
            audit.record(conn, None, "system", "demo_reset")
            raise RuntimeError("boom")
    assert audit.list(conn) == []


def test_runtime_set_then_get_on_a_new_connection(conn):
    assert runtime.get(conn, "baseline_tat") is None
    assert runtime.get(conn, "baseline_tat", "unset") == "unset"
    runtime.set(conn, "baseline_tat", "6 days")
    fresh = db.connect()
    try:
        assert runtime.get(fresh, "baseline_tat") == "6 days"
        runtime.set(fresh, "baseline_tat", "4 days")
    finally:
        fresh.close()
    assert runtime.get(conn, "baseline_tat") == "4 days"
    runtime.set(conn, "baseline_tat", None)
    assert runtime.get(conn, "baseline_tat", "gone") == "gone"


# --------------------------------------------------------------------------
# Signing (PRD 11.8, FR-64)
# --------------------------------------------------------------------------


def test_token_round_trip():
    token = security.sign_token({"payment_id": 7}, ttl_seconds=600)
    payload = security.verify_token(token)
    assert payload["payment_id"] == 7
    assert payload["exp"] == int(clock.now().timestamp()) + 600
    raw, signature = token.split(".")
    assert "=" not in token and len(base64.urlsafe_b64decode(signature + "=")) == 32  # HMAC-SHA256


def test_tampered_token_is_refused():
    token = security.sign_token({"payment_id": 7}, ttl_seconds=600)
    raw, signature = token.split(".")
    forged_raw = base64.urlsafe_b64encode(b'{"exp":9999999999,"payment_id":8}').rstrip(b"=").decode()
    flipped = ("A" if signature[0] != "A" else "B") + signature[1:]
    for bad in (f"{forged_raw}.{signature}", f"{raw}.{flipped}", raw, f"{raw}.", "not a token", "", f"{token}.x"):
        with pytest.raises(security.TokenInvalid):
            security.verify_token(bad)


def test_expired_token_is_refused():
    token = security.sign_token({"payment_id": 7}, ttl_seconds=60)
    clock.advance(seconds=59)
    assert security.verify_token(token)["payment_id"] == 7
    clock.advance(seconds=2)
    with pytest.raises(security.TokenExpired):
        security.verify_token(token)
    assert issubclass(security.TokenExpired, security.TokenError)
    assert issubclass(security.TokenInvalid, security.TokenError)


def test_secret_is_saved_once_and_survives_a_reload():
    """FR-64: with RENEWALS_SECRET unset, a link signed before a restart still verifies after it."""
    settings = get_settings()
    assert settings.secret is None
    assert settings.secret_path.parent.name == "var" and settings.secret_path.name == "secret"
    assert not settings.secret_path.exists()

    token = security.sign_token({"payment_id": 42}, ttl_seconds=3600)
    assert settings.secret_path.is_file()
    saved = settings.secret_path.read_text(encoding="ascii")
    assert len(saved) >= 43  # at least 256 bits

    reloaded = importlib.reload(security)  # what a restart does: the module forgets everything
    assert reloaded.verify_token(token)["payment_id"] == 42
    assert settings.secret_path.read_text(encoding="ascii") == saved


def test_secret_from_the_environment_wins_and_writes_no_file(monkeypatch):
    monkeypatch.setenv("RENEWALS_SECRET", "test-signing-secret")
    token = security.sign_token({"payment_id": 1}, ttl_seconds=60)
    assert not get_settings().secret_path.exists()
    assert security.verify_token(token)["payment_id"] == 1
    monkeypatch.setenv("RENEWALS_SECRET", "another-test-secret")
    with pytest.raises(security.TokenInvalid):
        security.verify_token(token)


@pytest.mark.skipif(os.name == "nt", reason="owner-only file permissions are a POSIX feature")
def test_secret_file_is_owner_only():
    security.sign_token({"payment_id": 1}, ttl_seconds=60)
    assert get_settings().secret_path.stat().st_mode & 0o077 == 0


def test_hmac_sign_and_verify_raw_bodies():
    body = b'{"payment_id":7,"status":"paid","amount":14210}'
    signature = security.hmac_sign(body)
    assert re.fullmatch(r"[0-9a-f]{64}", signature)
    assert security.hmac_verify(body, signature) is True
    assert security.hmac_verify(body.replace(b"14210", b"1"), signature) is False
    assert security.hmac_verify(body, signature[:-1] + ("0" if signature[-1] != "0" else "1")) is False
    assert security.hmac_verify(body, None) is False and security.hmac_verify(body, "") is False
    assert security.hmac_verify(body, security.hmac_sign(body, purpose="other")) is False
    assert security.derive_key("link") != security.derive_key("event")


def test_security_uses_a_constant_time_compare():
    source = inspect.getsource(security)
    assert "compare_digest" in source
    assert inspect.getsource(security.verify_token).count("compare_digest") == 1


# --------------------------------------------------------------------------
# /healthz (FR-51, FR-23, FR-59, FR-60)
# --------------------------------------------------------------------------


def test_healthz_reports_status_and_six_modes(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert set(body["modes"]) == SIX_MODES
    assert body["modes"]["channel"] == "simulated"
    assert body["modes"]["prices"] == "sample rate card (stand-in for v2.0)"
    assert body["modes"]["payments"] == "simulated"
    assert body["modes"]["issuance"] == "simulated (stand-in for v2.0)"
    assert body["modes"]["adapter"] == "mock (file)"
    assert body["modes"]["assistant"] == "Simulated (no key)"
    assert body["assistant"]["mode"] == "simulated"
    assert "problems" not in body


def test_healthz_never_returns_a_key_or_a_secret(monkeypatch, client):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-real-key-for-tests")
    monkeypatch.setenv("RENEWALS_SECRET", "test-signing-secret")
    monkeypatch.setenv("RENEWALS_ACCESS_CODE", "test-access-code")
    response = client.get("/healthz")
    assert response.status_code == 200  # open even with an access code set
    for hidden in ("not-a-real-key-for-tests", "test-signing-secret", "test-access-code"):
        assert hidden not in response.text
    assert not re.search(r"key|secret|token|password", response.text.replace("no key", ""), re.IGNORECASE)


def test_assistant_mode_text_is_truthful(monkeypatch):
    from app.api import health

    text = health.assistant_mode_text
    assert text({"mode": "simulated", "reason": "no key"}) == "Simulated (no key)"
    assert text({"mode": "claude", "last": None}) == "Claude, no replies yet"
    assert text({"mode": "claude", "last": "ok", "replies": 4, "fallbacks": 0}) == "Claude, last reply OK"
    fallback = {"mode": "claude", "last": "fallback", "reason": "timeout", "replies": 12, "fallbacks": 3}
    assert text(fallback) == "Claude, falling back: timeout (3 of 12 replies)"

    fake_ai = types.ModuleType("app.ai")
    fake_ai.assistant_status = lambda: dict(fallback)
    monkeypatch.setitem(sys.modules, "app.ai", fake_ai)
    assert health.assistant_status()["last"] == "fallback"
    assert health.modes()["assistant"] == "Claude, falling back: timeout (3 of 12 replies)"

    key_like = "s" + "k-" + "abc123DEF456"  # built here so no key-shaped text sits in the repository
    fake_ai.assistant_status = lambda: {"mode": "claude", "last": "fallback", "reason": f"bad {key_like} seen"}
    assert key_like not in health.assistant_status()["reason"]
    assert "abc123" not in health.assistant_status()["reason"]


def test_healthz_falls_back_to_the_key_when_the_assistant_package_has_no_status(monkeypatch, client):
    monkeypatch.setitem(sys.modules, "app.ai", types.ModuleType("app.ai"))  # no assistant_status in it
    assert client.get("/healthz").json()["modes"]["assistant"] == "Simulated (no key)"
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-real-key-for-tests")
    assert client.get("/healthz").json()["modes"]["assistant"] == "Claude, no replies yet"
    monkeypatch.setenv("RENEWALS_LLM", "simulated")
    assert client.get("/healthz").json()["modes"]["assistant"] == "Simulated (RENEWALS_LLM=simulated)"


# --------------------------------------------------------------------------
# Start-up refusal and the access-code gate (FR-52, D-19)
# --------------------------------------------------------------------------


def test_app_refuses_to_start_when_open_to_other_machines_without_a_code(monkeypatch):
    from app.main import create_app

    monkeypatch.setenv("RENEWALS_BIND_HOST", "0.0.0.0")
    with pytest.raises(ConfigError) as refused:
        create_app(seed_on_start=False)
    assert "RENEWALS_ACCESS_CODE" in str(refused.value)

    monkeypatch.setenv("RENEWALS_ACCESS_CODE", "test-access-code")
    assert create_app(seed_on_start=False) is not None


def test_python_m_app_refuses_to_start_without_a_code(tmp_path):
    env = _clean_env(RENEWALS_BIND_HOST="0.0.0.0", RENEWALS_DB_PATH=str(tmp_path / "var" / "renewals.db"))
    result = subprocess.run(
        [sys.executable, "-m", "app"], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60
    )
    assert result.returncode != 0
    assert "RENEWALS_ACCESS_CODE" in result.stderr and "Refusing to start" in result.stderr
    assert "Traceback" not in result.stderr


def test_no_gate_on_this_machine(client):
    assert client.get("/").status_code == 200
    assert client.get("/login").status_code == 303  # nothing to log in to


@pytest.fixture
def gated_client(monkeypatch, app):
    monkeypatch.setenv("RENEWALS_BIND_HOST", "0.0.0.0")
    monkeypatch.setenv("RENEWALS_ACCESS_CODE", "test-access-code")
    with TestClient(app, follow_redirects=False) as test_client:
        yield test_client


def test_gate_sends_pages_to_login_and_keeps_healthz_open(gated_client):
    for path in ("/", "/phone", "/console", "/js/api.js", "/css/base.css", "/index.html", "/login.html"):
        response = gated_client.get(path)
        assert response.status_code == 303, path
        assert response.headers["location"] == "/login"
    assert gated_client.get("/healthz").status_code == 200
    assert gated_client.head("/healthz").status_code == 200


def test_login_page_needs_nothing_from_behind_the_gate(gated_client):
    login = gated_client.get("/login")
    assert login.status_code == 200 and "Access code" in login.text and BANNER in login.text
    assert 'type="password"' in login.text and 'action="/login"' in login.text
    assert "<style>" in login.text and ".demo-banner" in login.text  # its styles travel with it
    assert not re.search(r"""<(link|script|img)\b[^>]*(href|src)=""", login.text)
    assert "<!--login-message-->" not in login.text


def test_gate_answers_api_calls_with_401(gated_client):
    response = gated_client.get("/api/console/summary")
    assert response.status_code == 401
    assert "access code" in response.json()["detail"].lower()
    assert gated_client.post("/api/demo/reset", json={}).status_code == 401


def _stopped_by_gate(response) -> bool:
    """True when the access gate answered: a redirect to /login, or its own 401."""
    if response.status_code == 303 and response.headers.get("location") == "/login":
        return True
    return response.status_code == 401 and "access code is needed" in response.text.lower()


def test_gate_leaves_the_pay_page_and_signed_document_links_open(gated_client):
    # Those routes belong to another task. Here they only have to get past the gate.
    assert not _stopped_by_gate(gated_client.get("/pay/some-token"))
    assert not _stopped_by_gate(gated_client.post("/pay/some-token/submit"))
    assert not _stopped_by_gate(gated_client.get("/api/policies/12/pdf?t=some-token"))
    # Nothing else under /api/policies is open, and a path that climbs out of /pay/ is not open.
    assert _stopped_by_gate(gated_client.get("/api/policies/12"))
    assert _stopped_by_gate(gated_client.get("/api/policies/12/pdf/extra"))
    assert security.is_open_path("/pay/../api/console/summary") is False
    assert security.is_open_path("/pay//x") is False
    assert security.is_open_path("/healthz") and not security.is_open_path("/healthz/extra")


def test_login_with_the_wrong_code_is_refused(gated_client):
    response = gated_client.post("/login", data={"code": "wrong-code"})
    assert response.status_code == 401
    assert "That code is not right" in response.text
    assert "set-cookie" not in response.headers
    assert gated_client.get("/").status_code == 303


def test_login_with_the_right_code_sets_an_httponly_cookie(gated_client):
    response = gated_client.post("/login", data={"code": "test-access-code"})
    assert response.status_code == 303 and response.headers["location"] == "/"
    cookie = response.headers["set-cookie"]
    assert cookie.startswith(security.ACCESS_COOKIE + "=")
    assert "httponly" in cookie.lower() and "samesite=lax" in cookie.lower()
    assert "test-access-code" not in cookie

    assert gated_client.get("/").status_code == 200
    assert gated_client.get("/js/api.js").status_code == 200
    assert gated_client.get("/api/unknown").status_code == 404  # past the gate
    assert gated_client.get("/login").status_code == 303  # already in


def test_login_accepts_a_json_body(gated_client):
    assert gated_client.post("/login", json={"code": "nope"}).status_code == 401
    assert gated_client.post("/login", json={"code": "test-access-code"}).status_code == 303


def test_access_cookie_ends_when_it_expires_or_the_code_changes(monkeypatch, gated_client):
    gated_client.post("/login", data={"code": "test-access-code"})
    assert gated_client.get("/").status_code == 200
    monkeypatch.setenv("RENEWALS_ACCESS_CODE", "a-new-access-code")
    assert gated_client.get("/").status_code == 303
    monkeypatch.setenv("RENEWALS_ACCESS_CODE", "test-access-code")
    assert gated_client.get("/").status_code == 200
    clock.advance(seconds=security.ACCESS_COOKIE_TTL + 1)
    assert gated_client.get("/").status_code == 303


def test_a_forged_cookie_does_not_open_the_gate(gated_client):
    payload = base64.urlsafe_b64encode(b'{"exp":9999999999,"scope":"access"}').rstrip(b"=").decode()
    gated_client.cookies.set(security.ACCESS_COOKIE, payload + ".AAAA")
    assert gated_client.get("/").status_code == 303


def test_too_many_wrong_codes_are_slowed_down(monkeypatch, gated_client):
    monkeypatch.setattr(security, "_failed_logins", type(security._failed_logins)(maxlen=64))
    for _ in range(10):
        assert gated_client.post("/login", data={"code": "wrong-code"}).status_code == 401
    assert gated_client.post("/login", data={"code": "test-access-code"}).status_code == 429


# --------------------------------------------------------------------------
# Response headers and the body cap (FR-56)
# --------------------------------------------------------------------------


def test_every_response_carries_the_safety_headers(client):
    for path in ("/", "/healthz", "/phone", "/console", "/js/api.js", "/css/base.css", "/no-such-page", "/api/nope"):
        response = client.get(path)
        assert response.headers["x-content-type-options"] == "nosniff", path
        assert response.headers["referrer-policy"] == "no-referrer", path
    refused = client.post("/login", content=b"x" * 10)
    assert refused.headers["x-content-type-options"] == "nosniff"


def test_redirects_and_refusals_carry_the_safety_headers(gated_client):
    for response in (gated_client.get("/"), gated_client.get("/api/console/summary")):
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["referrer-policy"] == "no-referrer"


def test_pages_carry_a_strict_content_security_policy(client):
    response = client.get("/")
    policy = response.headers["content-security-policy"]
    assert "default-src 'self'" in policy and "frame-ancestors 'self'" in policy and "base-uri 'none'" in policy
    script_src = next(part for part in policy.split("; ") if part.startswith("script-src"))
    assert "'unsafe-inline'" not in script_src and "'unsafe-eval'" not in script_src and "*" not in script_src

    # The page's own inline script is allowed by its hash, and only that.
    inline = re.findall(r"<script\b[^>]*>(.*?)</script>", response.text, re.DOTALL)
    assert len(inline) == 1
    digest = base64.b64encode(hashlib.sha256(inline[0].replace("\r\n", "\n").encode("utf-8")).digest()).decode()
    assert f"'sha256-{digest}'" in script_src
    assert script_src.count("sha256-") == 1

    assert "content-security-policy" not in client.get("/healthz").headers  # a policy is for pages


def test_a_route_can_set_its_own_headers(tmp_path, monkeypatch):
    client = _client_with_extra_routes(
        tmp_path,
        monkeypatch,
        """
        from fastapi import APIRouter
        from fastapi.responses import HTMLResponse, Response
        from app.config import get_settings

        router = APIRouter()

        @router.get("/api/extra/own-headers")
        def own_headers():
            return HTMLResponse("<p>hello</p>", headers={
                "Cache-Control": "private, max-age=5", "Content-Security-Policy": "default-src 'none'"})

        @router.get("/api/extra/base")
        def base():
            return {"base_url": get_settings().base_url}

        @router.post("/api/extra/echo")
        async def echo(payload: dict):
            return {"size": len(str(payload))}

        @router.get("/api/extra/boom")
        def boom():
            raise RuntimeError("boom")
        """,
    )
    with client:
        own = client.get("/api/extra/own-headers")
        assert own.headers["cache-control"] == "private, max-age=5"
        assert own.headers["content-security-policy"] == "default-src 'none'"
        assert own.headers["x-content-type-options"] == "nosniff"
        assert client.get("/healthz").headers["cache-control"] == "no-store"
        assert client.get("/api/extra/base").json() == {"base_url": "http://testserver"}


def test_a_70_kb_json_body_is_refused(tmp_path, monkeypatch):
    client = _client_with_extra_routes(
        tmp_path,
        monkeypatch,
        """
        from fastapi import APIRouter
        router = APIRouter()

        @router.post("/api/extra/echo")
        async def echo(payload: dict):
            return {"size": len(payload["text"])}
        """,
    )
    with client:
        assert client.post("/api/extra/echo", json={"text": "x" * 1000}).json() == {"size": 1000}
        assert client.post("/api/extra/echo", json={"text": "x" * 60_000}).status_code == 200

        too_big = client.post("/api/extra/echo", json={"text": "x" * 70_000})
        assert too_big.status_code == 413
        assert "64 KB" in too_big.json()["detail"]
        assert too_big.headers["x-content-type-options"] == "nosniff"

        def chunks():  # no Content-Length header: the body is counted as it arrives
            yield b'{"text": "'
            for _ in range(70):
                yield b"x" * 1000
            yield b'"}'

        streamed = client.post("/api/extra/echo", content=chunks(), headers={"content-type": "application/json"})
        assert streamed.status_code == 413


def test_an_unhandled_error_still_gets_the_safety_headers(tmp_path, monkeypatch):
    client = _client_with_extra_routes(
        tmp_path,
        monkeypatch,
        """
        from fastapi import APIRouter
        router = APIRouter()

        @router.get("/api/extra/boom")
        def boom():
            raise RuntimeError("boom")
        """,
        raise_server_exceptions=False,
    )
    with client:
        response = client.get("/api/extra/boom")
        assert response.status_code == 500
        assert response.headers["x-content-type-options"] == "nosniff"
        assert "boom" not in response.text


# --------------------------------------------------------------------------
# The app skeleton
# --------------------------------------------------------------------------


def _client_with_extra_routes(tmp_path, monkeypatch, source: str, **client_options) -> TestClient:
    """A client for an app that also finds a route module dropped into a second ``app/api`` folder."""
    import textwrap

    import app.api as api_package
    from app.main import create_app

    folder = tmp_path / "extra_api"
    folder.mkdir(exist_ok=True)
    (folder / "zz_extra_routes.py").write_text(textwrap.dedent(source), encoding="utf-8")
    monkeypatch.setattr(api_package, "__path__", [*api_package.__path__, str(folder)])
    monkeypatch.delitem(sys.modules, "app.api.zz_extra_routes", raising=False)
    return TestClient(create_app(seed_on_start=False), follow_redirects=False, **client_options)


def test_main_names_no_individual_router_module():
    source = (ROOT / "app" / "main.py").read_text(encoding="utf-8")
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert not alias.name.startswith("app.api"), alias.name
        elif isinstance(node, ast.ImportFrom):
            assert not (node.module or "").startswith("app.api"), node.module
    for name in ("health", "auth", "sim", "console", "integration", "policy", "demo"):
        assert f"app.api.{name}" not in source and f"api import {name}" not in source


def test_routers_are_found_automatically(app, client, tmp_path, monkeypatch):
    assert {"health", "auth"} <= set(app.state.routers)
    assert client.get("/healthz").status_code == 200  # the health router is served without being named

    extra = _client_with_extra_routes(
        tmp_path,
        monkeypatch,
        """
        from fastapi import APIRouter
        router = APIRouter()

        @router.get("/api/extra/ping")
        def ping():
            return {"pong": True}
        """,
    )
    with extra:
        assert extra.get("/api/extra/ping").json() == {"pong": True}
        assert "zz_extra_routes" in extra.app.state.routers


def test_a_broken_route_file_does_not_stop_the_app(tmp_path, monkeypatch):
    broken = _client_with_extra_routes(tmp_path, monkeypatch, "raise RuntimeError('private detail')\n")
    with broken:
        body = broken.get("/healthz").json()
        assert body["status"] == "ok"
        assert body["problems"] == ["routes in app/api/zz_extra_routes.py could not be loaded"]
        assert "private detail" not in str(body)


def test_split_page_has_the_banner_and_both_frames(client):
    response = client.get("/")
    assert response.status_code == 200 and response.headers["content-type"].startswith("text/html")
    html = response.text
    assert re.search(r'<[a-z]+[^>]*\bid="banner"[^>]*>' + re.escape(BANNER) + "<", html)
    frames = re.findall(r'<iframe[^>]*\bsrc="([^"]+)"', html)
    assert frames == ["/phone", "/console"]  # phone on the left, console on the right
    assert "markReady()" in html and 'from "/js/api.js"' in html


def test_phone_and_console_are_served(client):
    for path in ("/phone", "/console"):
        response = client.get(path)
        assert response.status_code == 200 and response.headers["content-type"].startswith("text/html")
        assert BANNER in response.text
        assert client.head(path).status_code == 200
    assert client.head("/").status_code == 200


def test_placeholder_page_for_a_screen_that_is_not_built_yet():
    from app.main import _page

    response = _page("no-such-screen.html", "Owner's <phone>")
    html = response.body.decode("utf-8")
    assert BANNER in html  # the placeholder still carries the demo banner
    # RR-191: a buyer never reads "not built yet"; the page says it is unavailable for now.
    assert "temporarily unavailable" in html and "not built yet" not in html
    assert "Owner&#x27;s &lt;phone&gt;" in html  # the title is escaped
    assert "Owner's <phone>" not in html
    assert "markReady()" in html


def test_static_files_are_served_and_nothing_outside_web(client):
    assert client.get("/js/api.js").headers["content-type"].split(";")[0] == "text/javascript"
    assert client.get("/css/base.css").headers["content-type"].startswith("text/css")
    assert client.get("/../app/config.py").status_code in (400, 404)
    assert client.get("/%2e%2e/app/config.py").status_code in (400, 404)
    assert client.get("/docs").status_code == 404 and client.get("/openapi.json").status_code == 404


def test_api_js_exports_the_shared_helpers():
    source = (ROOT / "web" / "js" / "api.js").read_text(encoding="utf-8")
    for name in ("getJSON", "postJSON", "poll", "markReady"):
        assert re.search(rf"export (async )?function {name}\b", source), name
    assert 'setAttribute("data-ready", "1")' in source
    assert 'addEventListener("error"' in source and 'addEventListener("unhandledrejection"' in source
    assert "data-js-error" in source
    assert ".innerHTML" not in source


def test_base_css_has_tokens_and_no_chat_app_look():
    css = (ROOT / "web" / "css" / "base.css").read_text(encoding="utf-8").lower()
    assert ":root" in css and "--ink:" in css and "--bubble-in:" in css and ".demo-banner" in css
    for chat_app_colour in ("#25d366", "#128c7e", "#075e54", "#dcf8c6", "#e5ddd5", "#34b7f1"):
        assert chat_app_colour not in css
    assert "url(" not in css and "@import" not in css  # no artwork, nothing fetched from elsewhere


def test_web_pages_load_nothing_from_other_sites():
    for name in ("index.html", "login.html"):
        html = (ROOT / "web" / name).read_text(encoding="utf-8")
        assert not re.search(r"""(src|href)=["'](https?:)?//""", html), name
        assert BANNER in html


def test_startup_creates_the_schema_and_leaves_the_database_empty(client, db_path):
    assert db_path.is_file()
    check = db.connect()
    try:
        assert check.execute("SELECT COUNT(*) FROM renewals").fetchone()[0] == 0
    finally:
        check.close()


def _start(monkeypatch, modules: dict):
    """Start the app (seeding on) with ``app.main`` seeing only the given optional modules."""
    import app.main as main

    monkeypatch.setattr(main, "_optional_module", lambda name: modules.get(name))
    with TestClient(main.create_app()) as test_client:
        return test_client.get("/healthz").json()


def test_startup_calls_the_seeder_when_it_exists(monkeypatch):
    calls = []
    seed = types.SimpleNamespace(seed_if_empty=lambda: calls.append("seed"))
    importer = types.SimpleNamespace(import_due=lambda conn: calls.append("import"))
    body = _start(monkeypatch, {"app.seed": seed, "app.v2.importer": importer})
    assert calls == ["seed", "import", "import"] and "problems" not in body


def test_the_seeder_may_run_its_own_event_loop_at_startup(monkeypatch):
    """The seeder drives the async engine; start-up must not trap it inside the server's loop."""
    import asyncio

    calls = []

    async def drive_engine():
        calls.append("engine")

    seed = types.SimpleNamespace(seed_if_empty=lambda: asyncio.run(drive_engine()))
    body = _start(monkeypatch, {"app.seed": seed})
    assert calls == ["engine"] and "problems" not in body


def test_startup_imports_the_feed_when_there_is_no_seeder_and_the_book_is_empty(monkeypatch, make_renewal):
    calls = []

    def import_due(conn):
        assert conn.in_transaction  # a building block: the caller owns the transaction
        calls.append("import")
        return 0

    importer = types.SimpleNamespace(import_due=import_due)
    _start(monkeypatch, {"app.v2.importer": importer})
    assert calls == ["import", "import", "import"]

    calls.clear()
    make_renewal()  # the book is no longer empty
    _start(monkeypatch, {"app.v2.importer": importer})
    assert calls == ["import", "import"]  # only the two still-empty synthetic books are imported


def test_startup_tolerates_missing_and_failing_data_modules(monkeypatch):
    assert "problems" not in _start(monkeypatch, {})

    def explode():
        raise RuntimeError("private detail")

    body = _start(monkeypatch, {"app.seed": types.SimpleNamespace(seed_if_empty=explode)})
    assert body["status"] == "ok" and body["problems"] == ["demo data could not be loaded"]


def test_optional_module_lookup():
    from app.main import _optional_module

    assert _optional_module("app.no_such_module") is None
    assert _optional_module("app.no_such_package.importer") is None
    assert _optional_module("app.clock") is clock


def test_python_m_app_serves_healthz(tmp_path):
    """Start the real server on a free port, read /healthz, stop it."""
    port = _free_port()
    env = _clean_env(
        RENEWALS_PORT=str(port),
        RENEWALS_DB_PATH=str(tmp_path / "var" / "renewals.db"),
        ANTHROPIC_API_KEY="not-a-real-key-for-tests",
        RENEWALS_LLM="simulated",
    )
    server = subprocess.Popen(
        [sys.executable, "-m", "app"], cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
    )
    try:
        body = None
        deadline = time.monotonic() + 40
        while time.monotonic() < deadline and server.poll() is None:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=2) as response:
                    assert response.status == 200
                    body = response.read().decode("utf-8")
                    break
            except OSError:
                time.sleep(0.25)
        assert body is not None, "the server did not answer /healthz"
        assert '"status":"ok"' in body.replace(" ", "")
        for mode in SIX_MODES:
            assert f'"{mode}"' in body
        assert "not-a-real-key-for-tests" not in body
    finally:
        server.terminate()
        try:
            output = server.communicate(timeout=15)[0]
        except subprocess.TimeoutExpired:
            server.kill()
            output = server.communicate()[0]
    assert "not-a-real-key-for-tests" not in output
    assert f"http://127.0.0.1:{port}" in output


# --------------------------------------------------------------------------
# Project files
# --------------------------------------------------------------------------


def test_requirements_are_pinned():
    lines = [
        line.strip()
        for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    ]
    # X-04: the one line that is not a plain lower-case name. Nothing else may carry extras or capitals.
    pyjwt = [line for line in lines if re.fullmatch(r"PyJWT\[crypto\]==[0-9][0-9a-z.]*", line)]
    assert len(pyjwt) == 1
    lines = [line for line in lines if line not in pyjwt]
    names = {line.split("==")[0] for line in lines}
    assert names == {"fastapi", "uvicorn", "pydantic", "anthropic", "httpx"}
    assert all(re.fullmatch(r"[a-z\-]+==[0-9][0-9a-z.]*", line) for line in lines)
    assert "anthropic==2.9.0" in lines
    dev = (ROOT / "requirements-dev.txt").read_text(encoding="utf-8")
    assert "pytest==" in dev and "pytest-asyncio==" in dev


def test_pyproject_sets_asyncio_mode_auto():
    import tomllib

    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert data["tool"]["pytest"]["ini_options"]["asyncio_mode"] == "auto"


async def test_async_tests_run_without_a_marker():
    assert True


def test_gitignore_covers_state_and_secrets():
    lines = set((ROOT / ".gitignore").read_text(encoding="utf-8").split())
    assert {".env", "var/", "*.db", ".venv/"} <= lines


def test_env_example_has_names_and_no_values():
    names = []
    for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        name, _, value = line.partition("=")
        assert value.strip() == "", f"{name} has a value"
        names.append(name)
    assert set(names) == {
        "ANTHROPIC_API_KEY", "RENEWALS_LLM", "RENEWALS_LLM_MODEL", "RENEWALS_LLM_EFFORT", "RENEWALS_PARTNER_NAME",
        "RENEWALS_BIND_HOST", "RENEWALS_PORT", "RENEWALS_PUBLIC_BASE_URL", "RENEWALS_DB_PATH", "RENEWALS_SECRET",
        "RENEWALS_ACCESS_CODE", "RENEWALS_QUIET_HOURS", "RENEWALS_REMINDER_CAP", "RENEWALS_NCB_GRACE_DAYS",
        "RENEWALS_NCB_GRACE_DAYS_CAR", "RENEWALS_NCB_GRACE_DAYS_TWO_WHEELER",
        "RENEWALS_QUOTE_VALID_HOURS", "RENEWALS_SHOW_SERVICE_FACTS", "RENEWALS_BASELINE_TAT", "RENEWALS_TENANT_ID",
        "RENEWALS_CONNECTED_CAR_SCORE", "RENEWALS_OEM_DATA_AGREEMENT",
        "RENEWALS_SOLUTIONAI_BASE_URL", "RENEWALS_SOLUTIONAI_TOKEN", "RENEWALS_SOLUTIONAI_TIMEOUT_SECONDS",
        "RENEWALS_CHANNEL",
    }


# --------------------------------------------------------------------------
# Fixtures other tasks build on
# --------------------------------------------------------------------------


def test_make_renewal_inserts_a_valid_renewal_due(conn, make_renewal):
    row = make_renewal()
    assert row["id"] == 1 and row["state"] == "due" and row["v2_renewal_id"] == "V2-RNW-000001"
    assert row["owner_name"] == "Rohan Mehta" and row["owner_first_name"] == "Rohan"
    assert row["mobile"] == "+910000000101" and row["dealer_code"] == "DLR-014"
    assert row["expiry_date"] == "2026-12-25"  # 30 days after the fixed clock's today
    assert row["consent_opted_in"] == 1 and row["consent_source"] and row["consent_at"].endswith("+05:30")
    assert row["handled_by"] == "assistant" and row["reminders_sent"] == 0 and row["window_expires_at"] is None

    record = models.RenewalDue.model_validate(db.from_json(row["record"]))
    assert record.customer.full_name == "Rohan Mehta" and record.customer.email.endswith("@example.com")
    assert record.vehicle.registration_number == "DL3CAB1234"
    assert (record.vehicle.make, record.vehicle.model) == ("Tata", "Nexon")
    assert record.policy.insurer_code == "HDFC_ERGO" and record.policy.policy_number.startswith("DEMO")
    assert record.policy.claims_in_term == 0 and record.policy.ncb_percent == 25
    assert record.dealer.workshop_cashless_insurers and "HDFC_ERGO" in record.dealer.workshop_cashless_insurers
    assert record.demo is not None and record.demo.expires_in_days == 30
    assert conn.execute("SELECT COUNT(*) FROM renewals").fetchone()[0] == 1


def test_make_renewal_overrides(make_renewal):
    first = make_renewal()
    second = make_renewal(
        state="reminded",
        reminders_sent=1,
        policy={"claims_in_term": 1, "ncb_percent": 20},
        customer={"full_name": "Ananya Deshpande", "whatsapp_opt_in": False},
        vehicle={"registration_number": "MH12AB1234"},
    )
    assert second["id"] != first["id"] and second["v2_renewal_id"] == "V2-RNW-000002"
    assert second["state"] == "reminded" and second["reminders_sent"] == 1
    assert second["owner_first_name"] == "Ananya" and second["consent_opted_in"] == 0 and second["consent_at"] is None
    record = db.from_json(second["record"])
    assert record["policy"]["claims_in_term"] == 1 and record["policy"]["insurer_code"] == "HDFC_ERGO"
    assert record["vehicle"]["registration_number"] == "MH12AB1234"

    third = make_renewal(record={"dealer": {"workshop_cashless_insurers": None}}, renewal_id="V2-RNW-000777")
    assert third["v2_renewal_id"] == "V2-RNW-000777"
    assert "workshop_cashless_insurers" not in db.from_json(third["record"])["dealer"]

    with pytest.raises(TypeError):
        make_renewal(no_such_column=1)
    with pytest.raises(ValidationError):
        make_renewal(policy={"cover_type": "everything"})


def test_renewal_record_fixture_is_complete(renewal_record):
    record = models.RenewalDue.model_validate(renewal_record())
    assert record.policy.expiry_date == clock.today() + timedelta(days=30)
    changed = renewal_record(policy={"financier": "Sample Bank"})
    assert changed["policy"]["financier"] == "Sample Bank" and changed["policy"]["insurer_code"] == "HDFC_ERGO"


# --------------------------------------------------------------------------
# Shared types (PRD 7 and 11.4)
# --------------------------------------------------------------------------


def test_renewal_due_needs_the_consent_record_when_opted_in(renewal_record):
    with pytest.raises(ValidationError):
        models.RenewalDue.model_validate(renewal_record(customer={"opt_in_at": None}))
    with pytest.raises(ValidationError):
        models.RenewalDue.model_validate(renewal_record(customer={"opt_in_source": None}))
    not_opted_in = renewal_record(customer={"whatsapp_opt_in": False, "opt_in_at": None, "opt_in_source": None})
    assert models.RenewalDue.model_validate(not_opted_in).customer.whatsapp_opt_in is False


def test_renewal_due_required_and_optional_fields(renewal_record):
    for section, field in (
        ("policy", "policy_number"), ("policy", "ncb_percent"), ("policy", "addons"), ("policy", "claims_in_term"),
        ("vehicle", "registration_number"), ("vehicle", "cubic_capacity"), ("customer", "mobile_e164"),
        ("customer", "whatsapp_opt_in"), ("dealer", "dealer_code"),
    ):
        data = renewal_record()
        del data[section][field]
        with pytest.raises(ValidationError):
            models.RenewalDue.model_validate(data)

    data = renewal_record()
    for section, field in (
        ("policy", "last_claim_month"), ("policy", "financier"), ("vehicle", "ex_showroom_price"),
        ("customer", "email"), ("customer", "preferred_language"), ("dealer", "brand_tier"),
        ("dealer", "workshop_cashless_insurers"),
    ):
        data[section].pop(field, None)
    del data["kyc"], data["_demo"]
    record = models.RenewalDue.model_validate(data)
    assert record.dealer.workshop_cashless_insurers is None and record.demo is None and record.kyc is None

    with pytest.raises(ValidationError):
        models.RenewalDue.model_validate(renewal_record(customer={"mobile_e164": "00000 00101"}))
    with pytest.raises(ValidationError):
        models.RenewalDue.model_validate(renewal_record(policy={"last_claim_month": "March 2026"}))


def test_renewal_due_keeps_the_demo_block_and_unknown_fields(renewal_record):
    data = renewal_record(
        policy={"premium_breakdown": {"own_damage": 10400, "ncb_discount": 2600, "addons": 3050,
                                      "third_party": 3416, "gst": 2568}},
        dealer={"rto_codes": ["DL03"]},
        _demo={"history": {"replied_after_hours": 3}, "window_at_reset": "never"},
    )
    record = models.RenewalDue.model_validate(data)
    assert record.policy.premium_breakdown.net == 14266 and record.policy.premium_breakdown.total == 16834
    stored = record.to_record()
    assert stored["_demo"]["history"] == {"replied_after_hours": 3} and stored["_demo"]["window_at_reset"] == "never"
    assert stored["dealer"]["rto_codes"] == ["DL03"]
    assert stored["policy"]["expiry_date"] == "2026-12-25"
    assert models.RenewalDue.model_validate(stored).to_record() == stored


def test_premium_breakdown_adds_up():
    breakdown = models.PremiumBreakdown(
        own_damage=11000, ncb_discount=3850, addons=4380, third_party=3416, gst=2690, addon_lines={"zero_dep": 4380}
    )
    assert breakdown.net == 11000 - 3850 + 4380 + 3416
    assert breakdown.total == breakdown.net + 2690
    assert breakdown.generated is False
    with pytest.raises(ValidationError):
        models.PremiumBreakdown(own_damage=1, thirdparty=2)


def test_quote_and_quote_set():
    premium = models.PremiumBreakdown(own_damage=9000, ncb_discount=3150, addons=3000, third_party=3416, gst=2208)
    quote = models.Quote(
        quote_id=models.make_quote_id(12, "SBI_GENERAL"), insurer_code="SBI_GENERAL", insurer_name="SBI General",
        cover_type="comprehensive", idv=750000, addons=["zero_dep"], ncb_percent=35, premium=premium,
    )
    assert quote.quote_id == "q-12-SBI_GENERAL"
    assert models.parse_quote_id(quote.quote_id) == (12, "SBI_GENERAL")
    assert models.parse_quote_id("SBI General") is None and models.parse_quote_id("q-x-SBI") is None
    quote_set = models.QuoteSet(cover_type="comprehensive", idv=750000, quotes=[quote], unanswered=["NEW_INDIA"])
    assert quote_set.id is None and quote_set.quotes[0].premium.total == premium.total
    assert "commission" not in models.Quote.model_fields and "payout" not in models.Quote.model_fields


def test_outbound_message_accepts_a_meta_block():
    message = models.OutboundMessage(
        kind="text",
        category="session",
        text="SBI General costs Rs 1,050 less than HDFC ERGO.",
        meta={
            "answered_by": "model",
            "template_name": None,
            "tool_calls": [{"name": "compare_quotes", "input": {}, "result": {"difference": 1050}}],
            "sources": [{"figure": "1,050", "tool": "compare_quotes", "field": "difference"}],
        },
    )
    assert message.meta.answered_by == "model"
    assert message.meta.tool_calls[0]["result"] == {"difference": 1050}
    assert message.meta.sources[0]["figure"] == "1,050"
    assert message.body() == {"text": "SBI General costs Rs 1,050 less than HDFC ERGO."}
    assert models.OutboundMessage(text="hello").meta.answered_by == "system"

    with pytest.raises(ValidationError):
        models.OutboundMessage(text="x", meta={"tool_calls": [{"name": "get_quotes"}]})
    with pytest.raises(ValidationError):
        models.OutboundMessage(text="x", meta={"sources": [{"figure": "1"}]})
    with pytest.raises(ValidationError):
        models.OutboundMessage(text="x", meta={"answered_by": "owner"})


def test_outbound_message_kinds_and_categories():
    kinds = set(models.OutboundMessage.model_fields["kind"].annotation.__args__)
    assert kinds == {"text", "buttons", "list", "link_button", "document", "template"} == set(models.OUTBOUND_KINDS)
    assert set(models.OutboundMessage.model_fields["category"].annotation.__args__) == {"template", "session"}

    template = models.OutboundMessage(
        kind="template",
        category="template",
        text="Your policy is issued.",
        buttons=[models.Button(id="report_claim", title="Report a claim")],
        document_name="policy.pdf",
        document_url="/api/policies/1/pdf?t=abc",
        meta={"template_name": "policy_issued"},
    )
    assert template.body()["buttons"] == [{"id": "report_claim", "title": "Report a claim"}]
    assert template.body()["document_name"] == "policy.pdf" and "meta" not in template.body()

    listing = models.OutboundMessage(
        kind="list", text="Prices", list_button="Choose or compare",
        rows=[models.ListRow(id="choose:q-1-HDFC_ERGO", title="Choose HDFC ERGO")],
    )
    assert listing.body()["rows"] == [{"id": "choose:q-1-HDFC_ERGO", "title": "Choose HDFC ERGO"}]

    with pytest.raises(ValidationError):
        models.OutboundMessage(kind="template", category="session", text="x")
    with pytest.raises(ValidationError):
        models.OutboundMessage(kind="carousel", text="x")
    with pytest.raises(ValidationError):
        models.OutboundMessage(text="x", button=[{"id": "a", "title": "A"}])  # a misspelt field is an error


def test_inbound_message_shapes():
    assert set(models.InboundMessage.model_fields["kind"].annotation.__args__) == {"text", "button", "list"}
    tap = models.InboundMessage(kind="button", id="see_options", text="View policy details")
    assert tap.is_tap and tap.id == "see_options"
    typed = models.InboundMessage(kind="text", text="I choose SBI General")
    assert not typed.is_tap and typed.id is None
    with pytest.raises(ValidationError):
        models.InboundMessage(kind="button")  # a tap needs the id that was tapped
    with pytest.raises(ValidationError):
        models.InboundMessage(kind="text", text="confirm", id="confirm_pay")  # typed text is never a tap
    with pytest.raises(ValidationError):
        models.InboundMessage(kind="text", text="x" * 2001)
    assert len(models.InboundMessage(kind="text", text="x" * 2000).text) == 2000


def test_assistant_reply_show_options_is_a_boolean():
    reply = models.AssistantReply(text="Here are the prices.", answered_by="simulated", show_options=True)
    assert reply.show_options is True and reply.handoff_reason is None and reply.language == "en"
    assert models.AssistantReply(text="ok", answered_by="model").show_options is False
    for not_a_boolean in (["q-1-SBI_GENERAL"], "yes", 1, {"quote_ids": []}):
        with pytest.raises(ValidationError):
            models.AssistantReply(text="x", answered_by="model", show_options=not_a_boolean)
    with pytest.raises(ValidationError):
        models.AssistantReply(text="x", answered_by="operator")
    with pytest.raises(ValidationError):
        models.AssistantReply(text="x", answered_by="model", tool_calls=[{"name": "get_quotes", "input": {}}])
    fields = set(models.AssistantReply.model_fields)
    assert fields == {"text", "language", "answered_by", "tool_calls", "sources", "show_options", "handoff_reason"}


def test_turn_context_fields(conn):
    ctx = models.TurnContext(
        renewal_id=1, text="premium itna zyada kyun hai?", language="hinglish", state="quotes_shown",
        now=clock.now(), conn=conn,
    )
    assert ctx.conn is conn and ctx.operator_note is None
    assert set(models.TurnContext.model_fields) == {
        "renewal_id", "text", "language", "state", "now", "operator_note", "conn",
    }
    assert "conn" not in ctx.model_dump() and "conn" not in repr(ctx)
    with pytest.raises(ValidationError):
        models.TurnContext(renewal_id=1, text="x", language="hi", state="due", now=clock.now())


def test_status_update_and_ack():
    update = models.StatusUpdate(
        renewal_id="V2-RNW-000001", event="insurer_chosen", occurred_at=clock.now(),
        detail={"insurer_code": "SBI_GENERAL"}, idempotency_key="V2-RNW-000001-insurer_chosen-1",
    )
    assert update.channel == "whatsapp"
    assert update.model_dump(mode="json")["occurred_at"] == "2026-11-25T10:00:00+05:30"
    assert set(models.STATUS_EVENTS) == set(models.StatusUpdate.model_fields["event"].annotation.__args__)
    assert len(models.STATUS_EVENTS) == 11  # opted_in joined with START (RR-23)
    with pytest.raises(ValidationError):
        models.StatusUpdate(renewal_id="V2-RNW-000001", event="purchased", occurred_at=clock.now(), idempotency_key="k")
    with pytest.raises(ValidationError):  # the time must carry its offset
        models.StatusUpdate(renewal_id="V2-RNW-000001", event="paid", occurred_at=datetime(2026, 11, 25, 10, 0),
                            idempotency_key="k")

    accepted = models.Ack(accepted=True, v2_reference="V2-ACK-000001", received_at=clock.now())
    assert accepted.code is None
    duplicate = models.Ack(accepted=False, code="DUPLICATE", message="Already received.")
    assert duplicate.accepted is False
    with pytest.raises(ValidationError):
        models.Ack(accepted=False, code="BUSY")


def test_renewed_policy_carries_the_dealer_and_the_journey_times():
    issued = clock.now()
    payload = {
        "renewal_id": "V2-RNW-000001",
        "idempotency_key": "V2-RNW-000001-renewed_policy",
        "previous_policy_number": "DEMO-HDFC_ERGO-2025-100101",
        "dealer_code": "DLR-014",
        "new_policy": {
            "policy_number": "DEMO-SBI_GENERAL-2026-000123", "insurer_code": "SBI_GENERAL",
            "cover_type": "comprehensive", "start_date": "2026-12-26", "end_date": "2027-12-25",
            "idv": 750000, "ncb_percent": 35, "addons": ["zero_dep", "roadside_assistance"],
            "premium": {"own_damage": 9000, "ncb_discount": 3150, "addons": 3000, "third_party": 3416,
                        "net": 12266, "gst": 2208, "total": 14474, "addon_lines": {"zero_dep": 3000},
                        "generated": False},
        },
        "payment": {"provider_ref": "DEMO-PAY-7F3A21", "amount": 14474, "paid_at": issued.isoformat(),
                    "method": "simulated"},
        "documents": {"policy_pdf_url": "", "url_expires_at": None},
        "journey": {
            "first_reminder_at": (issued - timedelta(seconds=252)).isoformat(),
            "first_reply_at": (issued - timedelta(seconds=220)).isoformat(),
            "issued_at": issued.isoformat(), "tat_seconds": 252, "engaged_tat_seconds": 220,
            "assisted_by_person": False,
        },
    }
    policy = models.RenewedPolicy.model_validate(payload)
    assert policy.dealer_code == "DLR-014" and policy.journey.engaged_tat_seconds == 220
    sent = policy.model_dump(mode="json")
    assert set(sent["new_policy"]["premium"]) == {
        "own_damage", "ncb_discount", "addons", "third_party", "net", "gst", "total",
    }
    assert set(sent["journey"]) == {
        "first_reminder_at", "first_reply_at", "issued_at", "tat_seconds", "engaged_tat_seconds", "assisted_by_person",
    }
    del payload["dealer_code"]
    with pytest.raises(ValidationError):
        models.RenewedPolicy.model_validate(payload)


def test_payment_event_and_send_results():
    event = models.PaymentEvent(
        payment_id=3, provider_ref="DEMO-PAY-7F3A21", status="paid", amount=14210, occurred_at=clock.now()
    )
    assert event.status == "paid"
    with pytest.raises(ValidationError):
        models.PaymentEvent(payment_id=3, provider_ref="DEMO-PAY-7F3A21", status="refunded", amount=1,
                            occurred_at=clock.now())
    assert set(models.SendOutcome.model_fields) == {"ok", "message_id", "reason"}
    refused = models.SendOutcome(ok=False, reason="The 24-hour window is closed.")
    assert refused.message_id is None
    result = models.SendResult(sent=False, reason="Opted out")
    assert result.sent is False and result.message_id is None


# --------------------------------------------------------------------------
# Seams (PRD 11.4)
# --------------------------------------------------------------------------


def test_protocol_signatures():
    def params(function) -> list[str]:
        return list(inspect.signature(function).parameters)

    assert params(interfaces.Channel.send) == ["self", "conn", "renewal_id", "message"]
    assert params(interfaces.Assistant.reply) == ["self", "ctx"]
    assert inspect.iscoroutinefunction(interfaces.Assistant.reply)
    assert params(interfaces.PaymentProvider.create_link) == ["self", "payment_id"]
    assert params(interfaces.PaymentProvider.verify_callback) == ["self", "headers", "raw_body"]
    assert params(interfaces.PaymentProvider.build_event) == ["self", "payment_row", "outcome"]
    assert params(interfaces.PlatformAdapter.fetch_renewals_due) == ["self", "due_from", "due_to", "cursor", "limit"]
    assert inspect.signature(interfaces.PlatformAdapter.fetch_renewals_due).parameters["limit"].default == 200
    assert params(interfaces.PlatformAdapter.push_status) == ["self", "conn", "update"]
    assert params(interfaces.PlatformAdapter.push_renewed_policy) == ["self", "conn", "policy"]


def test_protocols_accept_a_plain_implementation(conn):
    class StubChannel:
        def send(self, conn, renewal_id, message):
            return 1

    class StubAssistant:
        async def reply(self, ctx):
            return models.AssistantReply(text="ok", answered_by="simulated")

    assert isinstance(StubChannel(), interfaces.Channel)
    assert isinstance(StubAssistant(), interfaces.Assistant)
    assert not isinstance(object(), interfaces.Channel)


def test_channel_errors():
    assert issubclass(interfaces.ChannelLimitError, Exception)
    assert issubclass(interfaces.ChannelRefused, Exception)
    assert not issubclass(interfaces.ChannelRefused, interfaces.ChannelLimitError)
    refused = interfaces.ChannelRefused()
    assert "24-hour window" in refused.reason and str(refused) == refused.reason
    assert interfaces.ChannelRefused("Opted out").reason == "Opted out"
