"""RR-25: the pause on the console: its API, the red banner, the access code and a restart.

* ``GET  /api/console/pause``: whether sending is paused, why, the evidence ids, and the history.
* ``POST /api/console/pause/incident``: a person reports a data incident (name and note required).
* ``POST /api/console/pause/resume``: a reviewed resume (reviewer and note required).
* ``POST /api/console/pause/check``: run the checks over the whole book now.

No key, no network.
"""

from __future__ import annotations

import re
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import audit, clock, db
from app.engine import pause

ROOT = Path(__file__).resolve().parents[1]
HTML = ROOT / "web" / "console.html"
JS = ROOT / "web" / "js" / "pause.js"
ROUTE = "/api/console/pause"


def report(client, **body):
    return client.post(f"{ROUTE}/incident", json={"reported_by": "Test Operator", "note": "Drill", **body})


def test_nothing_is_paused_at_the_start(client) -> None:
    body = client.get(ROUTE).json()
    assert body["paused"] is False and body["pause"] is None and body["history"] == []
    assert set(body["conditions"]) == set(pause.CONDITIONS)
    assert client.get(ROUTE).headers["cache-control"] == "no-store"


def test_a_reported_incident_pauses_and_shows_who_why_and_evidence(client, conn, make_renewal) -> None:
    renewal = make_renewal()
    response = report(client, note="A sample export went to the wrong folder", renewal_ids=[renewal["id"]])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["paused"] is True
    state = body["pause"]
    assert state["paused_by"] == "Test Operator" and state["paused_at"] == clock.iso()
    (held,) = state["conditions"]
    assert held["condition"] == "data_incident" and held["detail"] == "A sample export went to the wrong folder"
    assert held["evidence"] == [{"table": "renewals", "id": renewal["id"], "renewal_id": renewal["id"]}]
    assert "data incident" in body["banner"] and f"renewals:{renewal['id']}" in body["banner"]

    # The console's send is refused with the reason.
    conn.execute("UPDATE renewals SET window_expires_at = ? WHERE id = ?",
                 (clock.iso(clock.now() + timedelta(hours=20)), renewal["id"]))
    sent = client.post(f"/api/console/renewals/{renewal['id']}/remind").json()
    assert sent["sent"] is False and "data incident" in sent["reason"]


@pytest.mark.parametrize("body", [
    {"reported_by": "", "note": "Drill"}, {"reported_by": "  ", "note": "Drill"},
    {"reported_by": "Test Operator", "note": ""}, {"reported_by": "Test Operator"}, {"note": "Drill"},
])
def test_an_incident_needs_a_name_and_a_note(client, body) -> None:
    assert client.post(f"{ROUTE}/incident", json=body).status_code == 422
    assert client.get(ROUTE).json()["paused"] is False


@pytest.mark.parametrize("body", [
    {"reviewer": "", "note": "Checked"}, {"reviewer": "   ", "note": "Checked"},
    {"reviewer": "Test Reviewer", "note": " "}, {"reviewer": "Test Reviewer"}, {"note": "Checked"}, {},
])
def test_a_resume_needs_a_reviewer_and_a_note(client, conn, body) -> None:
    report(client)
    assert client.post(f"{ROUTE}/resume", json=body).status_code == 422
    assert client.get(ROUTE).json()["paused"] is True
    assert audit.list(conn, action="sends_resumed") == []


def test_a_reviewed_resume_lifts_the_pause_and_keeps_the_record(client, conn) -> None:
    report(client)
    response = client.post(f"{ROUTE}/resume", json={"reviewer": "Test Reviewer", "note": "Checked the logs"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["paused"] is False and body["pause"] is None
    (record,) = body["history"]
    assert (record["reviewer"], record["note"], record["paused_by"]) == ("Test Reviewer", "Checked the logs", "Test Operator")
    assert record["resumed_at"] == clock.iso()
    (row,) = audit.list(conn, action="sends_resumed")
    assert row["detail"]["reviewer"] == "Test Reviewer"


def test_a_resume_with_nothing_paused_is_a_conflict(client) -> None:
    response = client.post(f"{ROUTE}/resume", json={"reviewer": "Test Reviewer", "note": "Checked"})
    assert response.status_code == 409
    assert "not paused" in response.json()["detail"]


def test_check_runs_the_detectors_now(client, conn, make_renewal) -> None:
    renewal = make_renewal(state="issued")
    quote_set = conn.execute(
        "INSERT INTO quote_sets (renewal_id, inputs, quotes, valid_until, created_at) VALUES (?, '{}', '[]', ?, ?)",
        (renewal["id"], clock.iso(), clock.iso()),
    ).lastrowid
    payment = conn.execute(  # a placeholder amount
        "INSERT INTO payments (renewal_id, quote_set_id, quote_id, insurer_code, amount, status) VALUES (?, ?, 'q', 'X', 1, 'failed')",
        (renewal["id"], quote_set),
    ).lastrowid
    conn.execute(
        "INSERT INTO policies (renewal_id, payment_id, policy_number, policy, issued_at) VALUES (?, ?, 'DEMO-X-2026-000001', '{}', ?)",
        (renewal["id"], payment, clock.iso()),
    )
    assert client.get(ROUTE).json()["paused"] is False  # reading the state runs nothing
    body = client.post(f"{ROUTE}/check").json()
    assert body["paused"] is True
    assert body["pause"]["conditions"][0]["condition"] == "policy_without_payment"


def test_the_pause_survives_a_restart_of_the_app(client, db_path) -> None:
    report(client)
    from app.main import create_app

    with TestClient(create_app(seed_on_start=False)) as again:
        body = again.get(ROUTE).json()
    assert body["paused"] is True and body["pause"]["paused_by"] == "Test Operator"


def test_the_pause_routes_are_behind_the_access_code(monkeypatch) -> None:
    monkeypatch.setenv("RENEWALS_ACCESS_CODE", "test-only-code-4610")
    from app.main import create_app

    with TestClient(create_app(seed_on_start=False), follow_redirects=False) as outside:
        assert outside.get(ROUTE).status_code == 401
        assert outside.post(f"{ROUTE}/incident", json={"reported_by": "X", "note": "Y"}).status_code == 401
        assert outside.post(f"{ROUTE}/resume", json={"reviewer": "X", "note": "Y"}).status_code == 401
        assert outside.post(f"{ROUTE}/check").status_code == 401
        login = outside.post("/login", data={"code": "test-only-code-4610"})
        assert login.status_code in (200, 303)
        assert outside.get(ROUTE).status_code == 200
    conn = db.connect()
    try:
        assert pause.current(conn) is None
    finally:
        conn.close()


# ------------------------------------------------------------------ the red banner on the console


def test_the_console_has_one_pause_banner_and_loads_its_script() -> None:
    html = HTML.read_text(encoding="utf-8")
    assert html.count('id="send-pause"') == 1
    (banner,) = re.findall(r'<div id="send-pause"[^>]*>', html)
    assert "is-danger" in banner and "hidden" in banner and 'role="alert"' in banner
    assert '<script type="module" src="/js/pause.js"></script>' in html


def test_the_banner_script_reads_the_pause_and_builds_no_html() -> None:
    script = JS.read_text(encoding="utf-8")
    assert "/api/console/pause" in script and "getJSON" in script
    assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write", script)
    assert not re.search(r"https?://", script)
    assert "textContent" in script


def test_the_banner_script_is_served(client) -> None:
    answer = client.get("/js/pause.js")
    assert answer.status_code == 200
    assert answer.headers["content-type"].split(";")[0] == "text/javascript"
