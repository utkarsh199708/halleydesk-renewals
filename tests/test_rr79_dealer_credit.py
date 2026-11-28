"""RR-79: dealer credit, the weekly dealer summary, the report script and the API."""

from __future__ import annotations

import csv
import io
import json
import subprocess
import sys
from datetime import date, timedelta

import pytest

from app import audit, clock, db
from app.dealer import credit, report

WEEK = date(2026, 11, 23)  # a Monday; the fixed clock is Wed 25 Nov 2026


def _expiry(offset):
    return (clock.today() + timedelta(days=offset)).isoformat()


def _issue(conn, rid, at=None):
    """Mark a renewal issued the way the engine does: state + a policy_issued audit row."""
    conn.execute("UPDATE renewals SET state='issued' WHERE id=?", (rid,))
    audit.record(conn, rid, "system", "policy_issued", {"policy_number": "DEMO-X-2026-000001"})
    if at:
        conn.execute("UPDATE audit_log SET at=? WHERE renewal_id=? AND action='policy_issued'", (at, rid))


@pytest.fixture
def book(conn, make_renewal):
    a = make_renewal(dealer_code="DLR-014", expiry_date=_expiry(1), state="issued", reminders_sent=2)
    b = make_renewal(dealer_code="DLR-014", expiry_date=_expiry(2), state="reminded", reminders_sent=1)
    c = make_renewal(dealer_code="DLR-027", expiry_date=_expiry(-1), state="engaged", reminders_sent=1)
    d = make_renewal(dealer_code="DLR-027", expiry_date=_expiry(40), state="closed", closed_reason="sold")
    for r in (a, b, c):
        audit.record(conn, r["id"], "system", "reminder_sent", {"step": 1})
    audit.record(conn, c["id"], "owner", "owner_replied", {"kind": "text"})
    _issue(conn, a["id"])
    return {"a": a["id"], "b": b["id"], "c": c["id"], "d": d["id"]}


def test_credit_goes_to_the_selling_dealer(conn, book):
    got = {row["dealer_code"]: row for row in credit.credit_per_dealer(conn)}
    assert got["DLR-014"]["renewed"] == 1 and got["DLR-014"]["closed"] == 0
    assert got["DLR-027"]["renewed"] == 0 and got["DLR-027"]["closed"] == 1


def test_credit_is_never_reassigned_and_is_read_only(conn, book):
    before = [tuple(r) for r in conn.execute("SELECT * FROM renewals ORDER BY id")]
    audits = conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
    credit.credit_per_dealer(conn)
    credit.weekly_summary(conn, WEEK)
    assert [tuple(r) for r in conn.execute("SELECT * FROM renewals ORDER BY id")] == before
    assert conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0] == audits
    # a person or another dealer working the case changes nothing about who is credited
    conn.execute("UPDATE renewals SET handled_by='operator' WHERE id=?", (book["a"],))
    got = {row["dealer_code"]: row for row in credit.credit_per_dealer(conn)}
    assert got["DLR-014"]["renewed"] == 1


def test_credit_lists_every_known_dealer_with_a_name(conn, book):
    got = {row["dealer_code"]: row for row in credit.credit_per_dealer(conn)}
    assert set(got) >= {"DLR-014", "DLR-027", "DLR-L03", "DLR-G41"}
    assert got["DLR-L03"]["renewed"] == 0
    assert "sample dealer" in got["DLR-014"]["dealer_name"]


def test_weekly_summary_counts(conn, book):
    rows = {r["dealer_code"]: r for r in credit.weekly_summary(conn, WEEK)["dealers"]}
    assert rows["DLR-014"] == {**rows["DLR-014"], "due": 2, "reminded": 2, "engaged": 0, "renewed": 1, "lapsed": 0}
    assert rows["DLR-027"] == {**rows["DLR-027"], "due": 1, "reminded": 1, "engaged": 1, "renewed": 0, "lapsed": 1}


def test_weekly_summary_week_is_monday_to_sunday_and_uses_injected_clock(conn, book):
    s = credit.weekly_summary(conn, date(2026, 11, 26))  # a Thursday -> its Monday
    assert s["week_start"] == "2026-11-23" and s["week_end"] == "2026-11-29"
    empty = credit.weekly_summary(conn, date(2026, 11, 2))
    assert all(r["due"] == r["reminded"] == r["renewed"] == 0 for r in empty["dealers"])
    default = credit.weekly_summary(conn)  # no argument: the clock's week
    assert default["week_start"] == "2026-11-23"
    clock.set_fixed("2026-12-02T10:00:00+05:30")
    assert credit.weekly_summary(conn)["week_start"] == "2026-11-30"


def test_future_expiry_is_not_lapsed_yet(conn, make_renewal):
    make_renewal(dealer_code="DLR-014", expiry_date=_expiry(3), state="due")
    row = {r["dealer_code"]: r for r in credit.weekly_summary(conn, WEEK)["dealers"]}["DLR-014"]
    assert row["due"] == 1 and row["lapsed"] == 0


def test_unknown_dealer_code_still_gets_a_row(conn, make_renewal):
    make_renewal(dealer_code="DLR-ZZZ", expiry_date=_expiry(1))
    codes = [r["dealer_code"] for r in credit.weekly_summary(conn, WEEK)["dealers"]]
    assert "DLR-ZZZ" in codes


# ---- report ----------------------------------------------------------------


def test_csv_is_formula_injection_safe():
    for bad in ("=1+1", "+1", "-1", "@SUM(A1)", "\tx", "\rx"):
        assert report.csv_safe(bad).startswith("'")
    assert report.csv_safe("Demo Motors") == "Demo Motors"
    assert report.csv_safe(5) == 5


def test_csv_report_escapes_hostile_dealer_names(conn, make_renewal):
    make_renewal(dealer_code="=cmd|' /C calc'!A0", expiry_date=_expiry(1))
    out = report.to_csv(credit.weekly_summary(conn, WEEK))
    rows = list(csv.reader(io.StringIO(out)))
    assert rows[0][:3] == ["dealer_code", "dealer_name", "due"]
    assert out.splitlines()[0].startswith('"dealer_code"')
    assert not any(cell.startswith(("=", "+", "-", "@")) for row in rows for cell in row)
    assert any(cell.lower().startswith("'=cmd") for row in rows for cell in row)


def test_text_report(conn, book):
    text = report.to_text(credit.weekly_summary(conn, WEEK))
    assert "2026-11-23" in text and "DLR-014" in text
    assert "+91" not in text


def test_script_runs_against_a_database(conn, book, db_path, tmp_path):
    import os

    env = {**os.environ, "RENEWALS_DB_PATH": str(db_path)}
    env.pop("ANTHROPIC_API_KEY", None)
    run = subprocess.run(
        [sys.executable, "scripts/dealer_report.py", "--week", "2026-11-23", "--format", "csv"],
        capture_output=True, text=True, env=env, timeout=60,
    )
    assert run.returncode == 0, run.stderr
    assert run.stdout.splitlines()[0].startswith('"dealer_code","dealer_name","due"')
    assert "DLR-014" in run.stdout
    bad = subprocess.run([sys.executable, "scripts/dealer_report.py", "--week", "nope"], capture_output=True, text=True, env=env)
    assert bad.returncode != 0


# ---- API -------------------------------------------------------------------


def test_api_credit_and_weekly_counts_only(client, conn, book):
    body = client.get("/api/dealer/credit").json()
    assert {r["dealer_code"] for r in body["dealers"]} >= {"DLR-014", "DLR-027"}
    weekly = client.get("/api/dealer/weekly", params={"week": "2026-11-23"}).json()
    assert weekly["week_start"] == "2026-11-23"
    text = json.dumps([body, weekly])
    assert "+91" not in text and "mobile" not in text and "owner_name" not in text and "Rohan" not in text


def test_api_bad_week_is_422(client):
    assert client.get("/api/dealer/weekly", params={"week": "garbage"}).status_code == 422


def test_api_is_behind_the_access_gate(monkeypatch):
    monkeypatch.setenv("RENEWALS_ACCESS_CODE", "test-access-code")
    from fastapi.testclient import TestClient
    from app.main import create_app

    with TestClient(create_app(seed_on_start=False), follow_redirects=False) as c:
        assert c.get("/api/dealer/credit").status_code == 401
        assert c.get("/api/dealer/weekly").status_code == 401
        assert c.post("/login", data={"code": "test-access-code"}).status_code == 303
        assert c.get("/api/dealer/credit").status_code == 200  # a 200 only the real router gives
        assert c.get("/api/dealer/weekly").status_code == 200


@pytest.mark.parametrize("week,status", [("9999-12-31", 422), ("9999-12-27", 422), ("0001-01-01", 200),
                                         ("not-a-date", 422), ("2026-11-23", 200)])
def test_api_week_status(client, week, status):
    assert client.get("/api/dealer/weekly", params={"week": week}).status_code == status


def test_script_out_of_range_week_is_a_clean_error(db_path):
    import os

    env = {**os.environ, "RENEWALS_DB_PATH": str(db_path)}
    run = subprocess.run([sys.executable, "scripts/dealer_report.py", "--week", "9999-12-31", "--format", "csv"],
                         capture_output=True, text=True, env=env, timeout=60)
    assert run.returncode == 2 and "Traceback" not in run.stderr and "--week" in run.stderr


def test_weekly_summary_raises_value_error_out_of_range(conn):
    with pytest.raises(ValueError):
        credit.weekly_summary(conn, date(9999, 12, 31))


def test_dealer_codes_are_normalised_in_credit_and_weekly(conn, make_renewal):
    make_renewal(dealer_code="dlr-014 ", expiry_date=_expiry(1), state="issued")
    make_renewal(dealer_code="DLR-014", expiry_date=_expiry(1), state="closed", closed_reason="sold")
    got = [r for r in credit.credit_per_dealer(conn) if r["dealer_code"].strip().upper() == "DLR-014"]
    assert len(got) == 1 and got[0]["renewals"] == 2 and got[0]["renewed"] == 1 and got[0]["dealer_name"]
    wk = [r for r in credit.weekly_summary(conn, WEEK)["dealers"] if r["dealer_code"].upper().strip() == "DLR-014"]
    assert len(wk) == 1 and wk[0]["due"] == 2 and wk[0]["dealer_name"]


def test_csv_quotes_text_so_a_separator_cannot_split_a_formula(conn, make_renewal):
    make_renewal(dealer_code="DLR;=1+1", expiry_date=_expiry(1))
    out = report.to_csv(credit.weekly_summary(conn, WEEK))
    assert '"DLR;=1+1"' in out
    assert list(csv.reader(io.StringIO(out)))[1:]  # still parses
