"""RR-17: bulk reminders, sorting, CSV export and the money-and-timing tiles (FR-39, FR-45, FR-48).

No key, no network. Synthetic data only.
"""

from __future__ import annotations

import csv
import io

import pytest
from fastapi.testclient import TestClient

from app import audit, metrics
from app.api import console
from app.v2.importer import import_due


@pytest.fixture
def book(conn, client) -> dict[str, int]:
    import_due(conn)
    return {row["owner_name"]: row["id"] for row in conn.execute("SELECT id, owner_name FROM renewals")}


def rows_of(response) -> list[list[str]]:
    return list(csv.reader(io.StringIO(response.text)))


# ------------------------------------------------------------ bulk reminders


def test_bulk_sends_each_row_through_the_gate_and_reports_each(client, conn, book) -> None:
    ids = sorted(book.values())[:3]
    conn.execute("UPDATE renewals SET opted_out_at = '2026-11-20T10:00:00+05:30' WHERE id = ?", (ids[1],))
    conn.commit()
    body = client.post("/api/console/reminders/bulk", json={"renewal_ids": ids}).json()
    by_id = {row["renewal_id"]: row for row in body["results"]}
    assert [row["renewal_id"] for row in body["results"]] == ids
    assert by_id[ids[0]]["sent"] is True
    assert by_id[ids[1]]["sent"] is False and by_id[ids[1]]["reason"]  # the gate refused inside the bulk
    assert body["sent"] == sum(1 for row in body["results"] if row["sent"])
    assert body["refused"] == len(ids) - body["sent"]
    refused_row = conn.execute("SELECT reminders_sent FROM renewals WHERE id = ?", (ids[1],)).fetchone()
    assert refused_row["reminders_sent"] == 0
    assert audit.list(conn, ids[1], action="reminder_refused")
    assert audit.list(conn, ids[0], action="reminder_sent")
    assert audit.list(conn, action="bulk_reminder_requested")[-1]["detail"]["renewal_ids"] == ids


def test_bulk_never_bypasses_the_cap_or_the_one_minute_gap(client, conn, book) -> None:
    one = sorted(book.values())[0]
    first = client.post("/api/console/reminders/bulk", json={"renewal_ids": [one]}).json()
    assert first["results"][0]["sent"] is True
    again = client.post("/api/console/reminders/bulk", json={"renewal_ids": [one]}).json()
    assert again["results"][0]["sent"] is False and again["results"][0]["reason"]


def test_bulk_unknown_and_repeated_ids(client, book) -> None:
    one = sorted(book.values())[0]
    body = client.post("/api/console/reminders/bulk", json={"renewal_ids": [one, one, 99999]}).json()
    assert [row["renewal_id"] for row in body["results"]] == [one, 99999]
    assert body["results"][1]["sent"] is False


def test_bulk_batch_is_capped_and_validated(client, book) -> None:
    cap = console.BULK_MAX
    assert client.post("/api/console/reminders/bulk", json={"renewal_ids": []}).status_code == 422
    assert client.post("/api/console/reminders/bulk", json={"renewal_ids": list(range(1, cap + 2))}).status_code == 422
    assert client.post("/api/console/reminders/bulk", json={"renewal_ids": ["x"]}).status_code == 422
    assert client.post("/api/console/reminders/bulk", json={"renewal_ids": [1], "force": True}).status_code == 422


# ------------------------------------------------------------ sorting


def test_book_sort_is_allow_listed(client, book) -> None:
    asc = client.get("/api/console/renewals?sort=owner_name&order=asc").json()["rows"]
    names = [row["owner_name"] for row in asc]
    assert names == sorted(names)
    desc = client.get("/api/console/renewals?sort=owner_name&order=desc").json()["rows"]
    assert [row["owner_name"] for row in desc] == sorted(names, reverse=True)
    days = [row["days_left"] for row in client.get("/api/console/renewals?sort=days_left").json()["rows"]]
    assert days == sorted(days)
    for bad in ("sort=mobile", "sort=record;DROP TABLE renewals", "sort=owner_name&order=sideways"):
        assert client.get(f"/api/console/renewals?{bad}").status_code == 422
    assert client.get("/api/console/renewals").status_code == 200  # the default order is unchanged


def test_dealer_table_sort_is_allow_listed(client, book) -> None:
    rows = client.get("/api/console/dealers?sort=due&order=desc").json()["rows"]
    dues = [row["due"] for row in rows]
    assert dues == sorted(dues, reverse=True)
    assert client.get("/api/console/dealers?sort=bogus").status_code == 422
    assert client.get("/api/console/dealers?order=up").status_code == 422


# ------------------------------------------------------------ CSV export


def test_book_csv_has_masked_mobiles_and_the_book_columns(client, book) -> None:
    response = client.get("/api/console/renewals.csv")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert "attachment" in response.headers["content-disposition"]
    table = rows_of(response)
    assert table[0][:3] == ["id", "v2_renewal_id", "owner_name"]
    assert len(table) == 1 + len(book)
    col = table[0].index("mobile")
    for row in table[1:]:
        assert "•" in row[col] and len(row[col].replace("•", "").replace(" ", "").lstrip("'")) <= 6  # +91 and last three


def test_csv_cells_that_start_like_formulas_are_neutralised(client, conn, book) -> None:
    for payload in ("=1+1", "+SUM(A1)", "-2+3", "@cmd", "\t=1", "\r=1"):
        assert console.csv_cell(payload).startswith("'"), payload
    assert console.csv_cell("Rohan Mehta") == "Rohan Mehta"
    assert console.csv_cell(-3) == -3 and console.csv_cell(None) == ""
    rid = sorted(book.values())[0]
    conn.execute("UPDATE renewals SET owner_name = ? WHERE id = ?", ('=HYPERLINK("http://x.example.com")', rid))
    conn.commit()
    text = client.get("/api/console/renewals.csv").text
    assert "'=HYPERLINK" in text
    cells = [cell for row in rows_of(client.get("/api/console/renewals.csv")) for cell in row]
    assert not any(cell[:1] in ("=", "+", "@") for cell in cells)


def test_audit_csv_is_neutralised_masked_and_audited(client, conn, book) -> None:
    rid = sorted(book.values())[0]
    audit.record(conn, rid, "operator", "operator_reply", {"text": "=cmd|' /C calc'!A0 call +910000000101"})
    conn.commit()
    response = client.get("/api/console/audit.csv")
    assert response.status_code == 200 and response.headers["content-type"].startswith("text/csv")
    assert "+910000000101" not in response.text
    table = rows_of(response)
    assert table[0] == ["id", "at", "renewal_id", "actor", "action", "detail", "answered_by"]
    assert not any(cell[:1] in ("=", "+", "@") for row in table for cell in row)
    assert audit.list(conn, action="export_downloaded")[-1]["detail"]["what"] == "audit"
    assert client.get("/api/console/audit.csv?limit=0").status_code == 422


def test_exports_and_bulk_need_the_access_code(monkeypatch, app) -> None:
    monkeypatch.setenv("RENEWALS_BIND_HOST", "0.0.0.0")
    monkeypatch.setenv("RENEWALS_ACCESS_CODE", "test-access-code")
    with TestClient(app, follow_redirects=False) as gated:
        for path in ("/api/console/renewals.csv", "/api/console/audit.csv", "/api/console/dealers"):
            assert gated.get(path).status_code in (303, 401), path
        assert gated.post("/api/console/reminders/bulk", json={"renewal_ids": [1]}).status_code in (303, 401)


# ------------------------------------------------------------ money and timing tiles


def test_money_tiles_are_empty_without_data(conn) -> None:
    tiles = metrics.money_timing(conn)
    assert tiles["renewed_amount"] == 0 and tiles["pending_amount"] == 0
    assert tiles["median_days_to_renew"] is None and tiles["renewed_before_expiry"] is None
    assert "demo" in tiles["label"].lower()


def test_money_tiles_come_from_payments_and_marks(conn, make_renewal) -> None:
    first, second = make_renewal(state="issued"), make_renewal(state="payment_pending")
    conn.execute("INSERT INTO quote_sets (renewal_id, inputs, quotes, valid_until, created_at) VALUES (?, '{}', '[]', 'x', 'x')", (first["id"],))
    for rid, status, amount in ((first["id"], "paid", 12000), (second["id"], "pending", 8000), (second["id"], "failed", 500)):
        conn.execute(
            "INSERT INTO payments (renewal_id, quote_set_id, quote_id, insurer_code, amount, status) VALUES (?, 1, 'q', 'X', ?, ?)",
            (rid, amount, status),
        )
    audit.record(conn, first["id"], "system", "reminder_sent", {}, at="2026-11-20T10:00:00+05:30")
    audit.record(conn, first["id"], "system", "policy_issued", {}, at="2026-11-22T10:00:00+05:30")
    conn.commit()
    tiles = metrics.money_timing(conn)
    assert tiles["renewed_amount"] == 12000 and tiles["pending_amount"] == 8000
    assert tiles["median_days_to_renew"] == 2.0
    assert tiles["renewed_before_expiry"] == 1.0


def test_summary_carries_the_money_tiles(client, book) -> None:
    money = client.get("/api/console/summary").json()["money"]
    assert {"renewed_amount", "pending_amount", "median_days_to_renew", "renewed_before_expiry", "label"} <= set(money)


# ------------------------------------------------------------ the page (no browser)


def test_tools_page_wiring_and_rules() -> None:
    import re
    from pathlib import Path

    web = Path(__file__).resolve().parents[1] / "web"
    html = (web / "console.html").read_text(encoding="utf-8")
    js = (web / "js" / "console-tools.js").read_text(encoding="utf-8")
    css = (web / "css" / "console-tools.css").read_text(encoding="utf-8")
    for name in ("money-tiles", "bulk-tools", "bulk-send"):
        assert f'id="{name}"' in html
    assert 'src="/js/console-tools.js"' in html and "/css/console-tools.css" in html
    assert "Demo data: sample renewals and simulated payments" in html
    assert "/api/console/renewals.csv" in html and "/api/console/audit.csv" in html
    assert "/api/console/reminders/bulk" in js and "window.confirm(" in js
    for text in (js, css, html):
        assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write", text)
    for text in (js, css):
        assert not re.search(r"https?://|<img|url\(", text)
        assert not re.search(r"\b(best|recommended)\b", text.lower())


def test_tools_files_are_served(client) -> None:
    assert client.get("/js/console-tools.js").status_code == 200
    assert client.get("/css/console-tools.css").status_code == 200
    assert 'id="bulk-tools"' in client.get("/console").text


# ------------------------------------------------------------ gate round 1

HUGE = 2**63  # one past SQLite's largest integer


def test_ids_beyond_sqlite_range_are_422_not_500(client, book) -> None:
    for huge in (HUGE, 10**30):
        assert client.post("/api/console/reminders/bulk", json={"renewal_ids": [huge]}).status_code == 422
        assert client.get(f"/api/console/audit.csv?renewal_id={huge}").status_code == 422
        assert client.get(f"/api/console/audit?renewal_id={huge}").status_code == 422
        assert client.get(f"/api/console/renewals/{huge}").status_code == 422
        assert client.post(f"/api/console/renewals/{huge}/remind").status_code == 422
        assert client.post(f"/api/console/conversations/{huge}/takeover").status_code == 422
        assert client.get(f"/api/console/messages/{huge}").status_code == 422
    assert client.post("/api/console/reminders/bulk", json={"renewal_ids": [0]}).status_code == 422
    assert client.get("/api/console/renewals/999999").status_code == 404  # an in-range unknown id is still a 404


def test_bulk_ids_must_be_strict_integers(client, book) -> None:
    for bad in (True, "1", 1.0, 1.5, None):
        assert client.post("/api/console/reminders/bulk", json={"renewal_ids": [bad]}).status_code == 422, bad


def test_audit_export_says_it_is_capped(client, book) -> None:
    response = client.get("/api/console/audit.csv")
    assert str(console.AUDIT_MAX_LIMIT) in response.headers["x-export-note"]
    assert "newest" in response.headers["x-export-note"].lower()


def test_gated_exports_and_bulk_work_once_logged_in(monkeypatch, app) -> None:
    monkeypatch.setenv("RENEWALS_BIND_HOST", "0.0.0.0")
    monkeypatch.setenv("RENEWALS_ACCESS_CODE", "test-access-code")
    with TestClient(app, follow_redirects=False) as gated:
        assert gated.get("/api/console/renewals.csv").status_code in (303, 401)
        gated.post("/login", data={"code": "test-access-code"})
        for path in ("/api/console/renewals.csv", "/api/console/audit.csv", "/api/console/dealers"):
            assert gated.get(path).status_code == 200, path
        assert gated.post("/api/console/reminders/bulk", json={"renewal_ids": []}).status_code == 422
