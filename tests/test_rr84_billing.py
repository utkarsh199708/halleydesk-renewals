"""RR-84: usage counts, Meta pass-through, flat fee per renewed case, deterministic invoices."""
from __future__ import annotations

import csv
import inspect
import io
import json
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import pytest

from app import db
from app.billing import invoice as invoice_mod
from app.billing import usage as usage_mod
from app.billing.config import DEFAULT_FLAT_FEE_PAISE, flat_fee_paise, load_rates
from app.billing.invoice import build_invoice, render_csv, render_text

ROOT = Path(__file__).resolve().parent.parent
MONTH = "2026-11"


def _issue(conn, renewal, at):
    """Make a renewal count as renewed: state issued plus a policy row issued at ``at``."""
    conn.execute("UPDATE renewals SET state = 'issued' WHERE id = ?", (renewal["id"],))
    conn.execute(
        "INSERT INTO quote_sets (renewal_id, inputs, quotes, valid_until, created_at) VALUES (?, '{}', '[]', ?, ?)",
        (renewal["id"], at, at),
    )
    qs = conn.execute("SELECT max(id) FROM quote_sets").fetchone()[0]
    conn.execute(
        "INSERT INTO payments (renewal_id, quote_set_id, quote_id, insurer_code, amount, status, created_at, paid_at)"
        " VALUES (?, ?, 'q', 'x', 100, 'paid', ?, ?)", (renewal["id"], qs, at, at))
    pay = conn.execute("SELECT max(id) FROM payments").fetchone()[0]
    conn.execute(
        "INSERT INTO policies (renewal_id, payment_id, policy_number, policy, issued_at) VALUES (?, ?, ?, '{}', ?)",
        (renewal["id"], pay, f"DEMO-POL-{renewal['id']}", at),
    )


def _msg(conn, renewal, at, category="template", template="renewal_first", direction="out", status="sent"):
    conn.execute(
        "INSERT INTO messages (renewal_id, direction, kind, category, body, template_name, status, at)"
        " VALUES (?, ?, 'text', ?, 'x', ?, ?, ?)",
        (renewal["id"], direction, category, template if category == "template" else None, status, at),
    )


@pytest.fixture
def seeded(conn, make_renewal):
    a, b, c = make_renewal(), make_renewal(), make_renewal()
    _issue(conn, a, "2026-11-10T10:00:00+05:30")
    _issue(conn, b, "2026-10-31T23:00:00+05:30")  # other month
    conn.execute("UPDATE renewals SET state='closed', closed_reason='sold' WHERE id=?", (c["id"],))  # not renewed
    conn.execute("INSERT INTO audit_log (at, renewal_id, actor, action) VALUES ('2026-11-12T10:00:00+05:30', ?, 'owner', 'closed')", (c["id"],))
    _msg(conn, a, "2026-11-01T09:00:00+05:30")                              # utility, billable
    _msg(conn, a, "2026-11-02T09:00:00+05:30", template="payment_received")
    _msg(conn, a, "2026-11-03T09:00:00+05:30", category="session")          # free session reply
    _msg(conn, a, "2026-11-03T09:00:00+05:30", direction="in", category=None)
    _msg(conn, a, "2026-10-30T09:00:00+05:30")                              # other month
    _msg(conn, a, "2026-11-04T09:00:00+05:30", status="failed")             # never delivered
    return a, b, c


def test_counts(conn, seeded):
    u = usage_mod.collect_usage(conn, "demo", MONTH)
    assert u["tenant"] == "demo" and u["month"] == MONTH
    assert u["closed_cases"] == 1
    assert u["not_renewed_closures"] == 1
    assert u["billable_messages"] == {"utility": 2, "marketing": 0}


def test_empty_month(conn, seeded):
    u = usage_mod.collect_usage(conn, "demo", "2025-01")
    assert u["closed_cases"] == 0 and u["billable_messages"] == {"utility": 0, "marketing": 0}
    inv = build_invoice(u, flat_fee_paise=100)
    assert inv["total_paise"] == 0


def test_tenant_is_a_parameter(conn, seeded):
    other = usage_mod.collect_usage(conn, "acme", MONTH)
    assert other["tenant"] == "acme" and other["closed_cases"] == 0
    assert build_invoice(other, flat_fee_paise=100)["invoice_number"] != build_invoice(
        usage_mod.collect_usage(conn, "demo", MONTH), flat_fee_paise=100)["invoice_number"]


def test_bad_month_rejected(conn):
    with pytest.raises(ValueError):
        usage_mod.collect_usage(conn, "demo", "2026-13")


def _usage(utility=0, marketing=0, cases=0, tenant="demo", numbers=1, order=None):
    """Usage dict; ``order`` is the chronological list of categories (default: utility first, then marketing)."""
    sequence = order if order is not None else ["utility"] * utility + ["marketing"] * marketing
    utility, marketing = sequence.count("utility"), sequence.count("marketing")
    free = usage_mod.allocate_free(sequence, 1000 * numbers, load_rates())
    return {"free_messages": free, "tenant": tenant, "month": MONTH, "closed_cases": cases, "not_renewed_closures": 0,
            "billable_messages": {"utility": utility, "marketing": marketing}, "sender_numbers": numbers}


def test_free_tier_per_number():
    inv = build_invoice(_usage(utility=1000), flat_fee_paise=0)
    assert inv["total_paise"] == 0
    inv = build_invoice(_usage(utility=1001), flat_fee_paise=0)
    assert inv["meta"]["free_messages"] == 1000 and inv["meta"]["charged_messages"] == 1
    inv2 = build_invoice(_usage(utility=2000, numbers=2), flat_fee_paise=0)
    assert inv2["total_paise"] == 0


def test_free_tier_is_chronological():
    # the earliest 1000 messages are free, whatever their category
    inv = build_invoice(_usage(order=["marketing"] * 10 + ["utility"] * 1000), flat_fee_paise=0)
    assert inv["meta"]["charged_by_category"] == {"utility": 10, "marketing": 0}
    assert inv["total_paise"] == 115
    inv = build_invoice(_usage(order=["utility"] * 1000 + ["marketing"] * 10), flat_fee_paise=0)
    assert inv["meta"]["charged_by_category"] == {"utility": 0, "marketing": 10}
    assert inv["total_paise"] == 863  # 8.631 rupees -> 863 paise


def test_collect_usage_free_tier_uses_message_time(conn, seeded, make_renewal):
    r = make_renewal()
    for i in range(1000):
        _msg(conn, r, f"2026-11-05T10:{i // 60:02d}:{i % 60:02d}+05:30", template="renewal_first")
    _msg(conn, r, "2026-11-30T10:00:00+05:30", template="renewal_first")  # latest: the only one charged
    u = usage_mod.collect_usage(conn, "demo", MONTH)
    assert u["billable_messages"]["utility"] == 1003
    assert u["free_messages"] == {"utility": 1000, "marketing": 0}
    assert build_invoice(u, flat_fee_paise=0)["total_paise"] == 35  # 3 charged * 11.5 paise -> 34.5 -> 35


def test_inconsistent_free_allocation_refused():
    bad = {**_usage(utility=1500), "free_messages": {"utility": 0, "marketing": 0}}
    with pytest.raises(ValueError):
        build_invoice(bad, flat_fee_paise=0)


def test_rounding_half_up_on_line_total():
    # 1 utility message beyond free tier = 11.5 paise -> rounds half up to 12
    inv = build_invoice(_usage(utility=1001), flat_fee_paise=0)
    assert inv["total_paise"] == 12
    # 3 over: 34.5 -> 35
    assert build_invoice(_usage(utility=1003), flat_fee_paise=0)["total_paise"] == 35


def test_flat_fee_and_total_are_integers():
    inv = build_invoice(_usage(cases=3), flat_fee_paise=250)
    assert inv["total_paise"] == 750
    assert isinstance(inv["total_paise"], int)
    assert "float" not in json.dumps(inv)
    assert all(not isinstance(v, float) for line in inv["lines"] for v in line.values())


def test_no_premium_or_brokerage_input():
    params = set(inspect.signature(build_invoice).parameters)
    assert not {p for p in params if "premium" in p or "brokerage" in p or "commission" in p}
    with pytest.raises(TypeError):
        build_invoice(_usage(), flat_fee_paise=1, premium=1000)  # type: ignore[call-arg]
    with pytest.raises(ValueError):
        build_invoice({**_usage(), "premium": 5}, flat_fee_paise=1)


def test_usage_query_never_touches_premium(conn, seeded):
    u = usage_mod.collect_usage(conn, "demo", MONTH)
    assert not any("premium" in k or "brokerage" in k for k in u)
    for stmt in usage_mod.SQL_STATEMENTS:
        assert "amount" not in stmt and "premium" not in stmt.lower() and "brokerage" not in stmt.lower()


def test_idempotent_invoice(conn, seeded):
    u = usage_mod.collect_usage(conn, "demo", MONTH)
    one, two = build_invoice(u, flat_fee_paise=100), build_invoice(u, flat_fee_paise=100)
    assert one == two
    assert one["invoice_number"] == "HD-DEMO-202611"
    assert json.dumps(one, sort_keys=True) == json.dumps(two, sort_keys=True)
    # a later month gives a different number
    assert build_invoice({**u, "month": "2026-12"}, flat_fee_paise=100)["invoice_number"] == "HD-DEMO-202612"


def test_fee_defaults_to_fake_demo_placeholder(monkeypatch):
    monkeypatch.delenv("RENEWALS_BILLING_FLAT_FEE_INR", raising=False)
    assert DEFAULT_FLAT_FEE_PAISE == 100
    assert flat_fee_paise() == (100, True)
    monkeypatch.setenv("RENEWALS_BILLING_FLAT_FEE_INR", "2.50")
    assert flat_fee_paise() == (250, False)
    assert flat_fee_paise("3") == (300, False)
    with pytest.raises(ValueError):
        flat_fee_paise("abc")
    with pytest.raises(ValueError):
        flat_fee_paise("-1")
    inv = build_invoice(_usage(cases=1), flat_fee_paise=100, demo_fee=True)
    assert inv["demo_fee"] is True and "DEMO" in render_text(inv)


def test_rate_table_is_data_with_source_note():
    rates = load_rates()
    assert Decimal(rates["rates_inr"]["utility"]) == Decimal("0.115")
    assert Decimal(rates["rates_inr"]["marketing"]) == Decimal("0.8631")
    assert rates["free_messages_per_number_per_month"] == 1000
    assert rates["source_note"] == "list price, 1 Oct 2026, to be re-verified"


def test_renderers():
    inv = build_invoice(_usage(utility=1002, cases=2), flat_fee_paise=100, demo_fee=True)
    text = render_text(inv)
    assert inv["invoice_number"] in text and "Rs 2.23" in text
    rows = list(csv.reader(io.StringIO(render_csv(inv))))
    assert rows[0][0] == "invoice_number" and rows[-1][-1] == str(inv["total_paise"])


def test_cli_writes_files(db_path, conn, seeded, tmp_path):
    out = tmp_path / "out"
    env = {"PATH": "/usr/bin:/bin", "RENEWALS_DB_PATH": str(db_path)}
    cmd = [sys.executable, str(ROOT / "scripts" / "usage_report.py"), "--month", MONTH, "--tenant", "demo", "--out", str(out)]
    r1 = subprocess.run(cmd, capture_output=True, text=True, env=env, cwd=ROOT)
    assert r1.returncode == 0, r1.stderr
    first = {p.name: p.read_text() for p in out.iterdir()}
    assert {"usage-demo-2026-11.json", "invoice-HD-DEMO-202611.json", "invoice-HD-DEMO-202611.txt", "invoice-HD-DEMO-202611.csv"} <= set(first)
    r2 = subprocess.run(cmd, capture_output=True, text=True, env=env, cwd=ROOT)
    assert r2.returncode == 0 and {p.name: p.read_text() for p in out.iterdir()} == first
    assert json.loads(first["invoice-HD-DEMO-202611.json"])["demo_fee"] is True


# ---- gate round 1 -------------------------------------------------------------------------------

@pytest.mark.parametrize("bad", ["DEMO", "demo ", "../escaped", "a/b", "", "de mo", "demo\n"])
def test_tenant_id_is_validated(conn, bad):
    with pytest.raises(ValueError):
        usage_mod.collect_usage(conn, bad, MONTH)
    with pytest.raises(ValueError):
        build_invoice(_usage(tenant=bad), flat_fee_paise=1)


def test_unknown_tenant_has_its_own_invoice_number(conn, seeded):
    a = build_invoice(usage_mod.collect_usage(conn, "acme", MONTH), flat_fee_paise=100)
    assert a["invoice_number"] == "HD-ACME-202611" and a["total_paise"] == 0


@pytest.mark.parametrize("bad", ["2026-11\n", "2026-11 ", " 2026-11", "2026-1", "2026-00", "２０２６-11", "٢٠٢٦-11", "२०२६-11", "2026-１１"])
def test_month_must_match_exactly(conn, bad):
    with pytest.raises(ValueError):
        usage_mod.collect_usage(conn, "demo", bad)
    with pytest.raises(ValueError):
        build_invoice(_usage() | {"month": bad}, flat_fee_paise=1)


def test_cli_refuses_bad_tenant_and_month(db_path, conn, tmp_path):
    out = tmp_path / "out"
    env = {"PATH": "/usr/bin:/bin", "RENEWALS_DB_PATH": str(db_path)}
    for extra in (["--tenant", "DEMO", "--month", MONTH], ["--tenant", "../x", "--month", MONTH], ["--month", "2026-11\n"]):
        r = subprocess.run([sys.executable, str(ROOT / "scripts" / "usage_report.py"), "--out", str(out), *extra],
                           capture_output=True, text=True, env=env, cwd=ROOT)
        assert r.returncode != 0 and "Traceback" not in r.stderr, extra
    assert not out.exists() or not list(out.iterdir())


def test_free_tier_through_collect_usage_mixed_and_out_of_id_order(conn, make_renewal):
    r = make_renewal()
    # inserted LATEST first (lowest ids): 5 late marketing, then 1000 earlier utility, then 3 earliest marketing
    for i in range(5):
        _msg(conn, r, f"2026-11-29T10:00:0{i}+05:30", template="renewal_first")
    conn.execute("UPDATE messages SET template_name = 'renewal_first'")
    for i in range(1000):
        _msg(conn, r, f"2026-11-10T10:{i // 60:02d}:{i % 60:02d}+05:30", template="payment_received")
    for i in range(3):
        _msg(conn, r, f"2026-11-01T09:00:0{i}+05:30", template="renewal_first")
    import os
    os.environ["RENEWALS_REMINDER_STYLE"] = "marketing"
    try:
        u = usage_mod.collect_usage(conn, "demo", MONTH)
    finally:
        del os.environ["RENEWALS_REMINDER_STYLE"]
    # marketing: the 3 earliest + 5 late = 8; utility 1000. Free = earliest 1000 = 3 marketing + 997 utility.
    assert u["billable_messages"] == {"utility": 1000, "marketing": 8}
    assert u["free_messages"] == {"utility": 997, "marketing": 3}
    inv = build_invoice(u, flat_fee_paise=0)
    assert inv["meta"]["charged_by_category"] == {"utility": 3, "marketing": 5}
    assert inv["total_paise"] == 35 + 432  # 3*11.5=34.5->35 ; 5*86.31=431.55->432


def test_sub_paisa_fee_refused(monkeypatch):
    for bad in ("0.004", "1.005", "0.001"):
        with pytest.raises(ValueError):
            flat_fee_paise(bad)
    monkeypatch.setenv("RENEWALS_BILLING_FLAT_FEE_INR", "0.004")
    with pytest.raises(ValueError):
        flat_fee_paise()
    assert flat_fee_paise("1.50") == (150, False)
    assert flat_fee_paise("1.500") == (150, False)
    assert flat_fee_paise("0.01") == (1, False)


def test_category_follows_style_at_report_time(conn, make_renewal, monkeypatch):
    """Known limit (docs/billing.md): the category is not stored per message, so the style at report time decides."""
    r = make_renewal()
    _msg(conn, r, "2026-11-02T09:00:00+05:30", template="renewal_first")
    monkeypatch.delenv("RENEWALS_REMINDER_STYLE", raising=False)
    assert usage_mod.collect_usage(conn, "demo", MONTH)["billable_messages"] == {"utility": 1, "marketing": 0}
    monkeypatch.setenv("RENEWALS_REMINDER_STYLE", "marketing")
    assert usage_mod.collect_usage(conn, "demo", MONTH)["billable_messages"] == {"utility": 0, "marketing": 1}


def test_policy_row_without_issued_state_is_not_billed(conn, make_renewal):
    r = make_renewal()
    _issue(conn, r, "2026-11-10T10:00:00+05:30")
    conn.execute("UPDATE renewals SET state = 'paid' WHERE id = ?", (r["id"],))
    assert usage_mod.collect_usage(conn, "demo", MONTH)["closed_cases"] == 0
