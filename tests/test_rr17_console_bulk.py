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
    text = response.text
    if text.startswith("\ufeff"):  # the CSV exports carry a UTF-8 BOM for Excel
        text = text[1:]
    return list(csv.reader(io.StringIO(text)))


def js_function(source: str, signature: str) -> str:
    """The text of one JavaScript function, so a small test can run it under node on its own."""
    start = source.index(signature)
    depth = 0
    for pos in range(source.index("{", start), len(source)):
        depth += {"{": 1, "}": -1}.get(source[pos], 0)
        if depth == 0:
            return source[start:pos + 1].replace("export ", "", 1)
    raise AssertionError(f"unbalanced braces in {signature}")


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


def test_sorted_handles_mixed_types_without_a_500() -> None:
    rows = [
        {"x": "banana"}, {"x": 2}, {"x": "apple"}, {"x": None},
        {"x": 10}, {"x": 1.5}, {"x": "Apple"}, {"x": True},
    ]
    asc = console._sorted(rows, "x", "asc")
    desc = console._sorted(rows, "x", "desc")
    # Type tag first (bool, number, string), then value; equal keys keep their input order and empty
    # values stay last in either direction.
    assert [row["x"] for row in asc] == [True, 1.5, 2, 10, "apple", "Apple", "banana", None]
    assert [row["x"] for row in desc] == ["banana", "apple", "Apple", 10, 2, 1.5, True, None]
    assert console._sorted(rows, "x", "asc") == asc  # deterministic
    assert console._sorted(rows, "x", "desc") == desc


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


def test_csv_exports_start_with_a_utf8_bom(client, book) -> None:
    for path in ("/api/console/renewals.csv", "/api/console/audit.csv"):
        assert client.get(path).content.startswith(b"\xef\xbb\xbf"), path


def test_book_csv_respects_dealer_and_sort(client, book) -> None:
    everyone = client.get("/api/console/renewals").json()["rows"]
    code = next(row["dealer_code"] for row in everyone if row["owner_name"] == "Ananya Deshpande")
    table = rows_of(client.get("/api/console/renewals.csv", params={"dealer": code, "sort": "owner_name", "order": "asc"}))
    header = table[0]
    assert header[0] == "id"
    names = [row[header.index("owner_name")] for row in table[1:]]
    assert 0 < len(names) and names == sorted(names)
    assert {row[header.index("dealer_code")] for row in table[1:]} == {code}


def test_audit_csv_respects_the_dealer_filter(client, conn, make_renewal) -> None:
    first = make_renewal()  # DLR-014
    second = make_renewal(dealer={"dealer_code": "DLR-027", "dealer_name": "Demo Motors Pune (sample dealer)"})
    for rid in (first["id"], second["id"]):
        audit.record(conn, rid, "operator", "operator_reply", {})
    audit.record(conn, None, "operator", "demo_reset", {})  # not any one dealer's row
    conn.commit()
    table = rows_of(client.get("/api/console/audit.csv", params={"dealer": "DLR-014"}))
    renewal_column = table[0].index("renewal_id")
    assert {row[renewal_column] for row in table[1:]} == {str(first["id"])}
    empty = client.get("/api/console/audit.csv", params={"dealer": "DLR-NONE"})
    assert empty.status_code == 200 and len(rows_of(empty)) == 1  # header only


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


def test_summary_money_respects_the_dealer_filter(client, conn, make_renewal) -> None:
    first = make_renewal()  # DLR-014
    second = make_renewal(dealer={"dealer_code": "DLR-027", "dealer_name": "Demo Motors Pune (sample dealer)"})
    conn.execute(
        "INSERT INTO quote_sets (renewal_id, inputs, quotes, valid_until, created_at) VALUES (?, '{}', '[]', 'x', 'x')",
        (first["id"],),
    )
    for rid, amount in ((first["id"], 1000), (second["id"], 5000)):
        conn.execute(
            "INSERT INTO payments (renewal_id, quote_set_id, quote_id, insurer_code, amount, status) VALUES (?, 1, 'q', 'X', ?, 'pending')",
            (rid, amount),
        )
    conn.commit()
    assert client.get("/api/console/summary").json()["money"]["pending_amount"] == 6000
    assert client.get("/api/console/summary", params={"dealer": "DLR-014"}).json()["money"]["pending_amount"] == 1000
    assert client.get("/api/console/summary", params={"dealer": "DLR-027"}).json()["money"]["pending_amount"] == 5000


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


def test_tools_share_the_console_poll_and_fold_into_the_dealers_panel() -> None:
    from pathlib import Path

    web = Path(__file__).resolve().parents[1] / "web"
    html = (web / "console.html").read_text(encoding="utf-8")
    tools = (web / "js" / "console-tools.js").read_text(encoding="utf-8")
    console_js = (web / "js" / "console.js").read_text(encoding="utf-8")
    # Nit 2: console-tools no longer runs its own 5 s poll of /summary, /renewals, /dealers.
    # RR-168 Section II panel uses getJSON for targets/inbox only (CSV links still mention renewals.csv).
    assert "setInterval" not in tools
    assert "/api/console/summary" not in tools
    assert "/api/console/dealers" not in tools
    assert 'getJSON("/api/console/renewals' not in tools
    assert "/api/console/section-ii/targets" in tools and "/api/console/section-ii/inbox" in tools
    assert "console:data" in tools and "console:refresh" in tools
    # Nit 1: the poller fetches the summary and the book with the picked dealer, so the money tiles
    # and the bulk table follow the filter, and a dealer change asks for a fresh draw.
    assert console_js.count("query({ dealer: state.dealer })") >= 2
    assert 'el.dealer.addEventListener("change"' in console_js and "refreshSoon();" in console_js
    assert 'id="csv-book"' in html and 'id="csv-audit"' in html
    # Nit 3: the sortable dealer table is folded into the existing #dealers panel.
    assert "sortable-dealer" not in html
    assert 'id="dealer-head"' in html
    assert "DEALER_SORTS" in console_js and 'getElementById("dealer-head")' in console_js


def test_sendbulk_reload_failure_does_not_mask_success() -> None:
    import json
    import shutil
    import subprocess
    from pathlib import Path

    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    source = (Path(__file__).resolve().parents[1] / "web" / "js" / "console-tools.js").read_text(encoding="utf-8")
    body = js_function(source, "export async function sendBulk(")
    script = (
        "function el(tag, text, className) {"
        "  const node = { children: [], append(...c) { this.children.push(...c); },"
        " replaceChildren(...c) { this.children = c; } };"
        "  if (text !== undefined && text !== null) node.textContent = String(text);"
        "  if (className) node.className = className;"
        "  return node;"
        "}\n"
        "const out = { children: [], replaceChildren(...c) { this.children = c; }, append(...c) { this.children.push(...c); } };\n"
        "const document = { getElementById: (id) => (id === 'bulk-result' ? out : { disabled: false }) };\n"
        "const window = { confirm: () => true };\n"
        "const picked = new Set([1]);\n"
        "function updateCount() {}\n"
        "const postJSON = async () => ({ sent: 1, refused: 0, results: [{ renewal_id: 1, owner_name: 'Rohan Mehta', sent: true, reason: null }] });\n"
        + body
        + "\n// A failed book reload after a successful send must not replace the Sent line.\n"
        + "async function refreshBook() { throw new Error('reload failed'); }\n"
        + "\nsendBulk().then(() => process.stdout.write(JSON.stringify(out.children.map((c) => c.textContent))));"
    )
    result = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=60, check=True)
    texts = json.loads(result.stdout)
    assert any(text and text.startswith("Sent 1, refused 0.") for text in texts)
    assert not any("Could not send" in (text or "") for text in texts)


def test_csv_links_follow_dealer_and_sort() -> None:
    import json
    import shutil
    import subprocess
    from pathlib import Path

    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    source = (Path(__file__).resolve().parents[1] / "web" / "js" / "console-tools.js").read_text(encoding="utf-8")
    body = js_function(source, "function updateCsvLinks(")
    script = (
        "const sortState = { book: { sort: 'owner_name', order: 'desc' } };\n"
        "const links = { 'csv-book': { href: '' }, 'csv-audit': { href: '' } };\n"
        "const document = { getElementById: (id) => (id === 'dealer-filter' ? { value: 'DLR-014' } : (links[id] || null)) };\n"
        + body
        + "\nupdateCsvLinks();\nconst withDealer = JSON.parse(JSON.stringify(links));\n"
        "document.getElementById = (id) => (id === 'dealer-filter' ? { value: '' } : (links[id] || null));\n"
        "updateCsvLinks();\nprocess.stdout.write(JSON.stringify([withDealer, links]));"
    )
    result = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=60, check=True)
    with_dealer, without = json.loads(result.stdout)
    assert with_dealer["csv-book"]["href"] == "/api/console/renewals.csv?dealer=DLR-014&sort=owner_name&order=desc"
    assert with_dealer["csv-audit"]["href"] == "/api/console/audit.csv?dealer=DLR-014"
    assert without["csv-book"]["href"] == "/api/console/renewals.csv?sort=owner_name&order=desc"
    assert without["csv-audit"]["href"] == "/api/console/audit.csv"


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


def test_gated_exports_and_bulk_need_the_code_then_work_once_logged_in(monkeypatch, app) -> None:
    monkeypatch.setenv("RENEWALS_BIND_HOST", "0.0.0.0")
    monkeypatch.setenv("RENEWALS_ACCESS_CODE", "test-access-code")
    with TestClient(app, follow_redirects=False) as gated:
        # Gating first: without the code every export, the dealer table and the bulk send are refused.
        for path in ("/api/console/renewals.csv", "/api/console/audit.csv", "/api/console/dealers"):
            assert gated.get(path).status_code in (303, 401), path
        assert gated.post("/api/console/reminders/bulk", json={"renewal_ids": [1]}).status_code in (303, 401)
        # And once logged in they answer as usual (an empty bulk body is a 422, not a gate).
        gated.post("/login", data={"code": "test-access-code"})
        for path in ("/api/console/renewals.csv", "/api/console/audit.csv", "/api/console/dealers"):
            assert gated.get(path).status_code == 200, path
        assert gated.post("/api/console/reminders/bulk", json={"renewal_ids": []}).status_code == 422
