"""RR-72 [P-03] on the RR-71 branch: neutrality controls (no key, no network).

* a reason log of which insurers were shown and why (audit ``quotes_shown`` joined to the decision log);
* the running share of group-insurer placements against the cap in the rule file (25%: Insurance Brokers
  Regulations 2018, Reg 37, to confirm with compliance). Orchestrator's rules: monitoring and alerting only
  (never re-ranking), policies counted (not premium), a rolling 12 months with a financial-year view in the
  report, sample-history policies left out;
* the next-best option from outside the broker's group, shown when a group insurer leads;
* a monthly export for audit (``scripts/neutrality_export.py`` and ``GET /api/ranking/export``).
"""

from __future__ import annotations

import copy
import csv
import hashlib
import importlib.util
import json
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from app import audit, clock, db
from app.quotes import compare, neutrality, pricing, ranking_rules

TODAY = date(2026, 11, 25)
ROOT = Path(__file__).resolve().parent.parent
DEMO_SHORTLIST = ["HDFC_ERGO", "SBI_GENERAL", "BAJAJ_ALLIANZ", "NEW_INDIA"]


def digest(rules: dict) -> str:
    text = json.dumps(rules, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def shipped() -> dict:
    return json.loads(ranking_rules.RULES_FILE.read_text(encoding="utf-8"))


@pytest.fixture
def group_rules(tmp_path, monkeypatch):
    """group_rules(codes, **more) writes an approved rule file naming those group insurers."""
    path = tmp_path / "ranking_rules.json"
    monkeypatch.setenv("RENEWALS_RANKING_RULES_FILE", str(path))

    def write(codes: list[str], **more) -> None:
        body = copy.deepcopy(shipped()["versions"][-1]["rules"])
        body.update({"group_insurer_codes": codes, **more})
        entry = {
            "version": 1, "effective_from": "2026-04-01T00:00:00+05:30", "change_note": "test", "rules": body,
            "drafted_by": {"name": "Operations lead (sample)", "role": "Operations"},
            "approval": {"approved_by": "Compliance officer (sample)", "role": "Principal Officer (sample)",
                         "approved_at": "2026-03-30T16:00:00+05:30", "rules_sha256": digest(body)},
        }
        path.write_text(json.dumps({"broker": "Demo Motors Insurance Broking", "versions": [entry]}), encoding="utf-8")

    return write


@pytest.fixture
def rohan_set(renewal_record):
    quote_set = pricing.price_renewal(renewal_record(), today=TODAY)
    return quote_set.model_copy(update={"id": 41, "renewal_id": 7, "created_at": clock.now()})


def codes(quotes):
    return [quote.insurer_code for quote in quotes]


def last_line() -> dict:
    return ranking_rules.read_log()[-1]


def reasons(line: dict, code: str) -> list[str]:
    row = next(row for row in line["shown"] if row["insurer_code"] == code)
    return [reason["code"] for reason in row["reasons"]]


# ---------------------------------------------------------------- the demo does not change


def test_the_shipped_file_names_no_group_insurer_and_the_cap_is_25():
    active = ranking_rules.active()
    assert active.approved and active.rules.group_insurer_codes == ()
    assert active.rules.group_share_cap_percent == 25 and active.rules.next_best_non_group is True


def test_with_no_group_insurer_the_shortlist_and_its_log_say_so(rohan_set):
    assert codes(compare.shortlist(rohan_set, "HDFC_ERGO")) == DEMO_SHORTLIST
    line = last_line()
    assert line["group_insurer_leads"] is False and line["next_best_non_group"] is None
    assert all(row["group_insurer"] is False for row in line["shown"])


# ---------------------------------------------------------------- next-best disclosure


def test_when_a_group_insurer_has_the_lowest_premium_the_next_best_is_marked(group_rules, rohan_set):
    group_rules(["SBI_GENERAL"])
    assert codes(compare.shortlist(rohan_set, "HDFC_ERGO")) == DEMO_SHORTLIST  # already on the card
    line = last_line()
    assert line["group_insurer_leads"] is True
    assert line["next_best_non_group"] == "BAJAJ_ALLIANZ" and line["next_best_added"] is False
    assert reasons(line, "BAJAJ_ALLIANZ") == ["lowest_premium", "next_best_non_group"]
    assert next(row for row in line["shown"] if row["insurer_code"] == "SBI_GENERAL")["group_insurer"] is True


def test_when_the_group_fills_the_card_the_next_best_is_added(group_rules, rohan_set):
    group_rules(["SBI_GENERAL", "BAJAJ_ALLIANZ", "NEW_INDIA", "CHOLA_MS"])
    shown = compare.shortlist(rohan_set, "SBI_GENERAL")
    assert codes(shown) == ["SBI_GENERAL", "BAJAJ_ALLIANZ", "NEW_INDIA", "CHOLA_MS", "HDFC_ERGO"]
    line = last_line()
    assert line["next_best_non_group"] == "HDFC_ERGO" and line["next_best_added"] is True
    assert reasons(line, "HDFC_ERGO") == ["next_best_non_group"]
    assert "outside the broker's group" in line["shown"][-1]["reasons"][0]["text"]


def test_a_group_current_insurer_shown_first_leads(group_rules, rohan_set):
    group_rules(["TATA_AIG"])
    shown = compare.shortlist(rohan_set, "TATA_AIG")
    assert codes(shown) == ["TATA_AIG", "SBI_GENERAL", "BAJAJ_ALLIANZ", "NEW_INDIA"]
    line = last_line()
    assert line["group_insurer_leads"] is True and line["next_best_non_group"] == "SBI_GENERAL"


def test_a_group_insurer_that_does_not_lead_changes_nothing(group_rules, rohan_set):
    group_rules(["DIGIT_GENERAL"])
    assert codes(compare.shortlist(rohan_set, "HDFC_ERGO")) == DEMO_SHORTLIST
    line = last_line()
    assert line["group_insurer_leads"] is False and line["next_best_non_group"] is None


def test_the_rule_can_turn_the_disclosure_off(group_rules, rohan_set):
    group_rules(["SBI_GENERAL", "BAJAJ_ALLIANZ", "NEW_INDIA", "CHOLA_MS"], next_best_non_group=False)
    assert codes(compare.shortlist(rohan_set, "SBI_GENERAL")) == ["SBI_GENERAL", "BAJAJ_ALLIANZ", "NEW_INDIA", "CHOLA_MS"]
    assert last_line()["next_best_added"] is False


def test_the_full_list_marks_the_next_best_too(group_rules, rohan_set):
    group_rules(["SBI_GENERAL"])
    ordered = compare.order(rohan_set, "HDFC_ERGO")
    assert len(ordered) == 10
    line = last_line()
    assert line["purpose"] == "order" and "next_best_non_group" in reasons(line, "BAJAJ_ALLIANZ")


# ---------------------------------------------------------------- placements and the share


def place(conn, make_renewal, insurer_code: str, total: int, issued_at: str, sample: bool = False) -> None:
    """A renewal with an issued policy from ``insurer_code`` at ``issued_at`` (direct rows; the engine is tested elsewhere)."""
    renewal = make_renewal(state="issued", is_sample_history=1 if sample else 0)
    set_id = conn.execute(
        "INSERT INTO quote_sets (renewal_id, inputs, quotes, valid_until, created_at) VALUES (?, '{}', '[]', ?, ?)",
        (renewal["id"], issued_at, issued_at),
    ).lastrowid
    payment_id = conn.execute(
        "INSERT INTO payments (renewal_id, quote_set_id, quote_id, insurer_code, amount, status) VALUES (?, ?, ?, ?, ?, 'paid')",
        (renewal["id"], set_id, f"q-{set_id}-{insurer_code}", insurer_code, total),
    ).lastrowid
    body = {"policy_number": f"DEMO-{insurer_code}-2026-{renewal['id']:06d}", "insurer_code": insurer_code,
            "premium": {"total": total}}
    conn.execute(
        "INSERT INTO policies (renewal_id, payment_id, policy_number, policy, issued_at) VALUES (?, ?, ?, ?, ?)",
        (renewal["id"], payment_id, body["policy_number"], db.to_json(body), issued_at),
    )


def test_the_running_share_is_a_rolling_twelve_months_of_policies(group_rules, conn, make_renewal):
    group_rules(["SBI_GENERAL"])
    place(conn, make_renewal, "SBI_GENERAL", 30000, "2025-11-25T12:00:00+05:30")  # 12 months and a day ago: out
    place(conn, make_renewal, "SBI_GENERAL", 10000, "2025-11-26T12:00:00+05:30")  # last financial year, in the window
    place(conn, make_renewal, "HDFC_ERGO", 20000, "2026-07-10T12:00:00+05:30")
    place(conn, make_renewal, "BAJAJ_ALLIANZ", 30000, "2026-11-02T12:00:00+05:30")
    place(conn, make_renewal, "TATA_AIG", 40000, "2026-11-20T12:00:00+05:30")
    share = neutrality.running_share(conn)
    assert share["period"] == "rolling 12 months"
    assert share["from"] == "2025-11-26" and share["to"] == "2026-11-25"
    assert share["placements"] == 4 and share["group_placements"] == 1
    assert share["count_share_percent"] == 25.0
    assert share["cap_percent"] == 25.0 and share["status"] == "near the cap"
    assert share["measured_on"] == "policies issued (count), not premium"
    assert "Reg 37" in share["regulation"] and "to confirm with compliance" in share["regulation"]


def test_the_financial_year_view_starts_on_1_april(group_rules, conn, make_renewal):
    group_rules(["SBI_GENERAL"])
    place(conn, make_renewal, "SBI_GENERAL", 10000, "2026-03-31T12:00:00+05:30")  # last financial year
    place(conn, make_renewal, "HDFC_ERGO", 10000, "2026-04-01T00:00:00+05:30")
    share = neutrality.financial_year_share(conn)
    assert share["period"] == "financial year to date"
    assert (share["from"], share["to"], share["placements"], share["group_placements"]) == ("2026-04-01", "2026-11-25", 1, 0)
    assert neutrality.running_share(conn)["group_placements"] == 1


def test_the_cap_counts_policies_not_premium(group_rules, conn, make_renewal):
    group_rules(["SBI_GENERAL"])
    place(conn, make_renewal, "SBI_GENERAL", 90000, "2026-11-02T12:00:00+05:30")  # 90% of premium, 1 policy in 10
    for _ in range(9):
        place(conn, make_renewal, "HDFC_ERGO", 1000, "2026-11-03T12:00:00+05:30")
    share = neutrality.running_share(conn)
    assert share["count_share_percent"] == 10.0 and share["status"] == "within the cap" and share["alert"] is None
    assert "premium_share_percent" not in share


def test_over_the_cap_raises_an_alert_and_changes_nothing_shown(group_rules, conn, make_renewal, rohan_set):
    group_rules(["SBI_GENERAL"])
    place(conn, make_renewal, "SBI_GENERAL", 10000, "2026-11-02T12:00:00+05:30")
    place(conn, make_renewal, "HDFC_ERGO", 10000, "2026-11-03T12:00:00+05:30")
    share = neutrality.running_share(conn)
    assert share["status"] == "over the cap"
    assert share["alert"]["level"] == "over" and "50.0%" in share["alert"]["message"]
    assert "25" in share["alert"]["message"] and "nothing shown to owners changes" in share["alert"]["message"]
    assert codes(compare.shortlist(rohan_set, "HDFC_ERGO")) == DEMO_SHORTLIST  # monitoring only: no re-ranking


def test_near_the_cap_alerts_and_within_it_does_not(group_rules, conn, make_renewal):
    group_rules(["SBI_GENERAL"])
    place(conn, make_renewal, "SBI_GENERAL", 10000, "2026-11-02T12:00:00+05:30")
    for _ in range(3):
        place(conn, make_renewal, "HDFC_ERGO", 10000, "2026-11-04T12:00:00+05:30")
    assert neutrality.running_share(conn)["alert"]["level"] == "near"
    for _ in range(6):
        place(conn, make_renewal, "TATA_AIG", 10000, "2026-11-05T12:00:00+05:30")
    share = neutrality.running_share(conn)
    assert share["count_share_percent"] == 10.0 and share["status"] == "within the cap" and share["alert"] is None


def test_sample_history_policies_are_left_out(group_rules, conn, make_renewal):
    group_rules(["SBI_GENERAL"])
    for _ in range(3):
        place(conn, make_renewal, "SBI_GENERAL", 10000, "2026-11-02T12:00:00+05:30", sample=True)
    place(conn, make_renewal, "HDFC_ERGO", 10000, "2026-11-03T12:00:00+05:30")
    share = neutrality.running_share(conn)
    assert share["placements"] == 1 and share["group_placements"] == 0
    assert share["sample_history_left_out"] == 3 and share["status"] == "within the cap"
    assert [row["insurer_code"] for row in neutrality.placements(conn, date(2026, 11, 1), date(2026, 12, 1))] == ["HDFC_ERGO"]


def test_the_cap_and_warning_come_from_the_rule_file(group_rules, conn, make_renewal):
    group_rules(["SBI_GENERAL"], group_share_cap_percent=60, group_share_warn_percent=55)
    place(conn, make_renewal, "SBI_GENERAL", 10000, "2026-11-02T12:00:00+05:30")
    place(conn, make_renewal, "HDFC_ERGO", 10000, "2026-11-03T12:00:00+05:30")
    share = neutrality.running_share(conn)
    assert share["cap_percent"] == 60 and share["status"] == "within the cap"


def test_no_group_insurer_and_no_placements(conn, make_renewal):
    share = neutrality.running_share(conn)
    assert share["status"] == "no group insurer named in the rule file"
    assert share["count_share_percent"] is None and share["alert"] is None


def test_a_month_share(group_rules, conn, make_renewal):
    group_rules(["SBI_GENERAL"])
    place(conn, make_renewal, "SBI_GENERAL", 10000, "2026-10-31T23:59:00+05:30")
    place(conn, make_renewal, "HDFC_ERGO", 10000, "2026-11-01T00:00:00+05:30")
    share = neutrality.month_share(conn, "2026-11")
    assert (share["from"], share["to"], share["placements"], share["group_placements"]) == ("2026-11-01", "2026-11-30", 1, 0)
    assert neutrality.month_share(conn, "2026-12")["status"] == "no placements in this period"


# ---------------------------------------------------------------- the reason log


async def show_prices(conn, make_renewal, **overrides) -> dict:
    from app.engine.conversation import handle_inbound
    from app.engine.reminders import send_reminder
    from app.models import InboundMessage

    renewal = make_renewal(**overrides)
    send_reminder(renewal["id"], "operator")
    await handle_inbound(renewal["id"], InboundMessage(kind="button", id="see_options", text=""))
    return renewal


async def test_the_reason_log_says_which_insurers_were_shown_and_why(conn, make_renewal):
    renewal = await show_prices(conn, make_renewal)
    [event] = neutrality.reason_log(conn, "2026-11")
    assert event["renewal_id"] == renewal["id"] and event["via"] == "tap"
    assert event["rule_version"] == 1 and event["rules_approved"] is True
    assert event["approved_by"] == "Compliance officer (sample)"
    assert [row["insurer_code"] for row in event["shown"]] == DEMO_SHORTLIST
    assert [r["code"] for r in event["shown"][0]["reasons"]] == ["current_insurer"]
    assert event["decision_logged"] is True
    assert neutrality.reason_log(conn, "2026-10") == []
    assert neutrality.reason_log(conn, "2026-11", renewal_id=renewal["id"] + 1) == []


async def test_a_showing_with_no_logged_decision_says_so(conn, make_renewal):
    await show_prices(conn, make_renewal)
    ranking_rules.log_path().unlink()
    [event] = neutrality.reason_log(conn, "2026-11")
    assert event["decision_logged"] is False and event["shown"] == [] and event["rule_version"] is None


async def test_a_logged_decision_for_a_reused_quote_set_id_is_not_matched(conn, make_renewal):
    await show_prices(conn, make_renewal)
    path = ranking_rules.log_path()
    lines = [json.loads(text) for text in path.read_text(encoding="utf-8").splitlines()]
    for line in lines:
        line["quote_set_created_at"] = "2026-01-01T00:00:00+05:30"  # an older database's quote set with the same id
    path.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    [event] = neutrality.reason_log(conn, "2026-11")
    assert event["decision_logged"] is False


# ---------------------------------------------------------------- the monthly export


def load_script():
    spec = importlib.util.spec_from_file_location("neutrality_export", ROOT / "scripts" / "neutrality_export.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def test_the_monthly_export_writes_json_and_csv_and_is_audited(conn, make_renewal, group_rules, tmp_path):
    group_rules(["SBI_GENERAL"])
    renewal = await show_prices(conn, make_renewal)
    place(conn, make_renewal, "SBI_GENERAL", 10000, "2026-11-02T12:00:00+05:30")
    place(conn, make_renewal, "SBI_GENERAL", 10000, "2026-11-03T12:00:00+05:30", sample=True)
    out = tmp_path / "exports"
    assert load_script().main(["--month", "2026-11", "--out", str(out)]) == 0
    doc = json.loads((out / "neutrality-2026-11.json").read_text(encoding="utf-8"))
    assert doc["month"] == "2026-11" and doc["broker"] == "Demo Motors Insurance Broking"
    assert doc["month_share"]["group_placements"] == 1 and doc["month_share"]["sample_history_left_out"] == 1
    assert doc["rolling_12_months_share"]["placements"] == 1 and doc["rolling_12_months_share"]["from"] == "2025-11-26"
    assert doc["financial_year_share"]["from"] == "2026-04-01" and doc["financial_year_share"]["to"] == "2026-11-25"
    assert doc["rolling_12_months_share"]["alert"]["level"] == "over"
    assert len(doc["placements"]) == 1
    assert [event["renewal_id"] for event in doc["shown"]] == [renewal["id"]]
    assert doc["rules"]["versions"][0]["approval"]["approved_by"] == "Compliance officer (sample)"
    assert doc["placements"][0]["insurer_code"] == "SBI_GENERAL" and doc["placements"][0]["group_insurer"] is True
    assert "Reg 37" in doc["regulation"]
    with (out / "neutrality-2026-11.csv").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert [row["insurer_code"] for row in rows] == DEMO_SHORTLIST
    assert rows[1]["group_insurer"] == "yes" and rows[1]["reasons"].startswith("lowest_premium")
    assert rows[0]["rule_version"] == "1"
    [made] = audit.list(conn, action="neutrality_export_made")
    assert made["detail"]["month"] == "2026-11" and made["detail"]["shown_events"] == 1
    assert made["actor"] == "system" and made["detail"]["alert"] == "over"


def test_the_export_defaults_to_last_month_and_refuses_a_bad_month(tmp_path, conn, capsys):
    script = load_script()
    assert script.main(["--out", str(tmp_path)]) == 0
    assert (tmp_path / "neutrality-2026-10.json").exists()
    assert script.main(["--month", "2026-13", "--out", str(tmp_path)]) == 2


def test_the_export_holds_no_mobile_number_or_name(conn, make_renewal, tmp_path):
    place(conn, make_renewal, "HDFC_ERGO", 10000, "2026-11-02T12:00:00+05:30")
    doc = neutrality.monthly_export(conn, "2026-11")
    text = json.dumps(doc)
    assert "+9100000001" not in text and "Rohan" not in text


# ---------------------------------------------------------------- the console endpoints


async def test_the_neutrality_endpoints(client, conn, make_renewal, group_rules):
    group_rules(["SBI_GENERAL"])
    await show_prices(conn, make_renewal)
    place(conn, make_renewal, "HDFC_ERGO", 10000, "2026-11-02T12:00:00+05:30")
    body = client.get("/api/ranking/neutrality").json()
    assert body["rolling_12_months"]["placements"] == 1 and body["rolling_12_months"]["status"] == "within the cap"
    assert body["rolling_12_months"]["alert"] is None and body["financial_year_to_date"]["from"] == "2026-04-01"
    assert body["month"]["from"] == "2026-11-01" and body["group_insurer_codes"] == ["SBI_GENERAL"]
    log = client.get("/api/ranking/log", params={"month": "2026-11"}).json()
    assert len(log["shown"]) == 1 and log["shown"][0]["shown"][1]["group_insurer"] is True
    export = client.get("/api/ranking/export", params={"month": "2026-11"}).json()
    assert export["month"] == "2026-11" and len(export["shown"]) == 1
    assert audit.list(conn, action="neutrality_export_made") == []  # reading is not exporting
    assert client.get("/api/ranking/log", params={"month": "November"}).status_code == 400
    assert client.get("/api/ranking/export", params={"month": "2026-00"}).status_code == 400


def test_the_neutrality_endpoints_are_behind_the_access_gate(client, monkeypatch):
    monkeypatch.setenv("RENEWALS_ACCESS_CODE", "test-access-code")
    for path in ("/api/ranking/neutrality", "/api/ranking/log", "/api/ranking/export"):
        assert client.get(path).status_code == 401, path


def test_the_new_audit_action_is_named():
    assert "neutrality_export_made" in audit.ACTIONS


def test_the_financial_year_starts_in_april():
    assert neutrality.financial_year_start(datetime(2026, 3, 31, tzinfo=clock.IST)) == date(2025, 4, 1)
    assert neutrality.financial_year_start(datetime(2026, 4, 1, tzinfo=clock.IST)) == date(2026, 4, 1)


# ---------------------------------------------------------------- gate findings (RR-71 review)


def unmatched_showings(conn) -> list[dict]:
    """Showings whose card can be read but whose decision is not matched, over every month with a showing."""
    months = sorted({row["at"][:7] for row in conn.execute("SELECT at FROM audit_log WHERE action = 'quotes_shown'")})
    return [event for month in months for event in neutrality.reason_log(conn, month)
            if event["shown_on_card"] is not None and not event["decision_logged"]]


async def test_after_two_demo_resets_in_one_process_every_showing_has_its_decision(conn):
    from app import seed

    seed.reset()
    assert unmatched_showings(conn) == []
    before = len(ranking_rules.read_log())
    clock.set_fixed(clock.now() + timedelta(minutes=7))  # a live server's clock moves on between resets
    seed.reset()  # same process, same quote-set ids, new created_at
    assert len(ranking_rules.read_log()) > before
    assert unmatched_showings(conn) == []
    assert conn.execute("SELECT COUNT(*) FROM audit_log WHERE action = 'quotes_shown'").fetchone()[0] > 0


@pytest.mark.parametrize("month", ["0001-01", "0001-03", "0001-12", "9999-12"])
def test_a_month_out_of_range_is_refused_not_a_crash(client, month, tmp_path):
    with pytest.raises(ValueError, match="out of range"):
        neutrality.parse_month(month)
    for path in ("/api/ranking/export", "/api/ranking/neutrality", "/api/ranking/log"):
        response = client.get(path, params={"month": month})
        assert response.status_code == 400, (path, response.status_code)
    assert load_script().main(["--month", month, "--out", str(tmp_path)]) == 2


def test_the_earliest_and_latest_months_still_work(conn):
    assert neutrality.parse_month("0002-01")[0] == date(2, 1, 1)
    assert neutrality.monthly_export(conn, "0002-04")["month"] == "0002-04"
    assert neutrality.parse_month("9999-11")[1] == date(9999, 12, 1)


# ---------------------------------------------------------------- gate finding: the cap is judged on the exact share


def place_many(conn, make_renewal, group: int, total: int) -> None:
    for index in range(total):
        place(conn, make_renewal, "SBI_GENERAL" if index < group else "HDFC_ERGO", 10000, "2026-11-02T12:00:00+05:30")


def test_a_share_just_over_the_cap_is_over_even_when_it_rounds_to_the_cap(group_rules, conn, make_renewal):
    group_rules(["SBI_GENERAL"])
    place_many(conn, make_renewal, 126, 503)  # 25.0497%
    share = neutrality.running_share(conn)
    assert share["count_share_percent"] == 25.0  # rounded for display only
    assert share["status"] == "over the cap" and share["alert"]["level"] == "over"
    message = share["alert"]["message"]
    assert "126 of 503" in message and "25.05%" in message and "above the 25% cap" in message


def test_a_share_just_under_the_warning_is_within_even_when_it_rounds_to_it(group_rules, conn, make_renewal):
    group_rules(["SBI_GENERAL"])
    place_many(conn, make_renewal, 99, 496)  # 19.9597%
    share = neutrality.running_share(conn)
    assert share["count_share_percent"] == 20.0
    assert share["status"] == "within the cap" and share["alert"] is None


def test_exactly_at_the_cap_is_near_and_exactly_at_the_warning_is_near(group_rules, conn, make_renewal):
    group_rules(["SBI_GENERAL"])
    place_many(conn, make_renewal, 1, 4)  # exactly 25%: not above the cap
    share = neutrality.running_share(conn)
    assert share["status"] == "near the cap" and share["alert"]["level"] == "near"
    assert "1 of 4" in share["alert"]["message"] and "25.0%" in share["alert"]["message"]


def test_exactly_at_the_warning_is_near(group_rules, conn, make_renewal):
    group_rules(["SBI_GENERAL"])
    place_many(conn, make_renewal, 1, 5)  # exactly 20%
    assert neutrality.running_share(conn)["status"] == "near the cap"


@pytest.mark.parametrize(
    "group, total, cap, warn, status",
    [
        (126, 503, 25, 20, "over the cap"),
        (1, 4, 25, 20, "near the cap"),
        (99, 496, 25, 20, "within the cap"),
        (1, 5, 25, 20, "near the cap"),
        (1, 3, 33.3, 20, "over the cap"),       # 33.333...% is above a 33.3% cap
        (333, 1000, 33.3, 20, "near the cap"),  # 33.3% exactly
    ],
)
def test_the_status_compares_the_exact_ratio(group, total, cap, warn, status):
    assert neutrality.cap_status(group, total, cap, warn) == status
