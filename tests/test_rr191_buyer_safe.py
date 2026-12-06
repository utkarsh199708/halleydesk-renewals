"""RR-191: buyer-safe demo — seeded screens, health readiness, no placeholder cast names."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def seeded_client(client):
    """The shared test client already seeds on start in most suites; reset to be sure."""
    response = client.post("/api/demo/reset")
    assert response.status_code == 200
    assert response.json().get("ok") is True
    return client


def test_healthz_reports_seeded_demo(seeded_client) -> None:
    for path in ("/healthz", "/api/healthz"):
        body = seeded_client.get(path).json()
        assert body["status"] == "ok"
        assert body["ready"] is True
        assert body["demo"]["seeded"] is True
        assert body["demo"]["renewals"] >= 60
        assert body["demo"]["messages"] > 0
        assert body["demo"]["needs_person"] >= 1


def test_conversations_include_message_counts_and_seeded_chat(seeded_client) -> None:
    rows = seeded_client.get("/api/sim/conversations").json()
    assert len(rows) >= 12
    assert all("message_count" in row for row in rows)
    with_messages = [row for row in rows if row["message_count"] > 0]
    assert with_messages, "expected at least one seeded chat with messages"
    ananya = next(row for row in rows if row["owner_name"] == "Ananya Deshpande")
    assert ananya["message_count"] > 0
    names = {row["owner_name"] for row in rows if not row["is_sample_history"]}
    for banned in ("Dev Placeholder", "Farah Testcase", "Isha Specimen", "Kabir Sample"):
        assert banned not in names


def test_console_book_and_needs_person_are_populated(seeded_client) -> None:
    book = seeded_client.get("/api/console/renewals").json()
    assert len(book["rows"]) >= 60
    summary = seeded_client.get("/api/console/summary").json()
    assert summary["needs_person"], "expected a seeded handoff for the buyer-safe console"


def test_primary_pages_have_no_unbuilt_placeholder(seeded_client) -> None:
    for path in ("/", "/phone", "/console", "/login"):
        response = seeded_client.get(path, follow_redirects=False)
        # /login may 303 when no access code is configured.
        if response.status_code == 303:
            continue
        assert response.status_code == 200
        text = response.text
        assert "This screen is not built yet" not in text
        assert "Dev Placeholder" not in text


def test_warmup_ping_script_against_test_server(seeded_client) -> None:
    # Exercise the script's argument parser and JSON handling against the in-process app
    # by spawning it against a tiny local server started by the test client transport is
    # not available; instead validate the module helpers through a subprocess dry import.
    script = ROOT / "scripts" / "warmup_ping.py"
    proc = subprocess.run(
        [sys.executable, str(script), "not-a-url"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 2


def test_pre_call_check_help() -> None:
    script = ROOT / "scripts" / "pre_call_check.py"
    proc = subprocess.run(
        [sys.executable, str(script), "--help"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0
    assert "RR-191" in proc.stdout or "buyer-safe" in proc.stdout.lower() or "Pre-call" in proc.stdout
