"""RR-24: synthetic pilot hold-out, measures from recorded events, and console exports.

The report is a synthetic illustration. These tests pin that it carries no built-in lift: both groups
use the same journey rules, the hold-out is about one in five, and every figure comes from app.metrics.
"""

from __future__ import annotations

import csv
import inspect
import io
import statistics
from collections import Counter
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app import clock, db, metrics, pilot

WEEK = date(2026, 11, 23)


def _groups(report):
    return {group["key"]: group for group in report["groups"]}


# ---- the hold-out ------------------------------------------------------------------------


def test_holdout_is_one_in_five_by_default_and_reproducible():
    first = pilot.assignments_for_week(WEEK)
    assert first == pilot.assignments_for_week("2026-11-25")
    assert len(first) == pilot.COHORT_SIZE
    assert pilot.HOLDOUT_SHARE == 0.2
    assert Counter(first.values()) == {"holdout": pilot.COHORT_SIZE // 5, "treatment": pilot.COHORT_SIZE * 4 // 5}
    assert all(participant.startswith("SYN-2026-11-23-") for participant in first)


def test_holdout_share_is_a_named_setting_and_must_be_a_real_share():
    even = Counter(pilot.assignments_for_week(WEEK, holdout_share=0.5).values())
    assert even == {"holdout": pilot.COHORT_SIZE // 2, "treatment": pilot.COHORT_SIZE // 2}
    assert pilot.weekly_report(WEEK, holdout_share=0.5)["assignment"]["holdout_share"] == 0.5
    for bad in (0, 1, -0.1, 1.5):
        with pytest.raises(ValueError):
            pilot.weekly_report(WEEK, holdout_share=bad)


def test_report_says_which_share_it_used():
    report = pilot.weekly_report(WEEK)
    groups = _groups(report)
    assert report["assignment"]["holdout_share"] == pilot.HOLDOUT_SHARE
    assert groups["holdout"]["assigned"] == 24 and groups["treatment"]["assigned"] == 96
    assert "one in five" in report["assignment"]["method"]


# ---- no built-in lift ----------------------------------------------------------------------


def test_a_participants_journey_does_not_depend_on_the_group():
    # journey() takes the id and the week, no group, so one rule set serves both groups.
    assert list(inspect.signature(pilot.journey).parameters) == ["participant", "first"]
    ids = list(pilot.assignments_for_week(WEEK))
    assert pilot.assignments_for_week(WEEK, holdout_share=0.5) != pilot.assignments_for_week(WEEK)
    for participant in ids:
        assert pilot.journey(participant, WEEK)[0][0] == "reminder_sent"
        assert pilot.journey(participant, WEEK) == pilot.journey(participant, WEEK)


def test_pooled_outcomes_are_the_same_whatever_the_split():
    def pooled(share):
        report = pilot.weekly_report(WEEK, holdout_share=share)
        return sum(group["issued"] for group in report["groups"]), sum(group["replied"] for group in report["groups"])

    assert pooled(0.2) == pooled(0.5) == pooled(0.05)


def test_assistant_does_not_win_every_week_over_a_year():
    weeks = [date(2026, 1, 5) + timedelta(weeks=n) for n in range(52)]
    shorter_tat = more_issued = 0
    for week in weeks:
        groups = _groups(pilot.weekly_report(week))
        treatment, holdout = groups["treatment"], groups["holdout"]
        shorter_tat += treatment["engaged_tat_median_hours"] < holdout["engaged_tat_median_hours"]
        more_issued += treatment["completion_rate"] > holdout["completion_rate"]
    # With identical rules each group wins by chance, about half the weeks. Never all, never none.
    assert 8 <= shorter_tat <= 44, shorter_tat
    assert 8 <= more_issued <= 44, more_issued


def test_report_and_notice_do_not_claim_a_measured_lift():
    report = pilot.weekly_report(WEEK)
    assert "not a measurement" in report["synthetic_notice"]
    assert "same journey rules" in report["synthetic_notice"]
    assert "not a measured result" in report["data_source"]
    page = pilot.to_html(report)
    assert "not a measurement" in page


# ---- the figures come from app.metrics -------------------------------------------------------


def test_figures_are_app_metrics_over_recorded_audit_rows():
    report = pilot.weekly_report(WEEK)
    assignment = pilot.assignments_for_week(WEEK)
    for key, group in _groups(report).items():
        ids = [item for item, assigned in assignment.items() if assigned == key]
        conn = pilot.synthetic_connection(WEEK, ids)
        try:
            figures = metrics.tat(conn)
            assert group["reminded"] == figures["reminded"] == len(ids)
            assert group["issued"] == figures["issued"]
            assert group["completion_rate"] == figures["completion_rate"]
            assert group["renewed_before_expiry"] == figures["renewed_before_expiry"]
            assert group["engaged_tat_median_hours"] == round(figures["engaged"]["median"] / 3600, 1)
            assert group["engaged_tat_p90_hours"] == round(figures["engaged"]["p90"] / 3600, 1)
            assert group["renewal_tat_median_days"] == figures["renewal"]["median_days"]
            assert group["renewal_tat_p90_days"] == figures["renewal"]["p90_days"]
            assert group["issued"] > 0
        finally:
            conn.close()


def test_engaged_and_renewal_tat_use_the_prd_definitions_on_raw_rows():
    # T5 minus T1 and T5 minus T0, worked out here from the raw audit rows and not from app.metrics.
    ids = list(pilot.assignments_for_week(WEEK))
    conn = pilot.synthetic_connection(WEEK, ids)
    try:
        marks: dict[int, dict[str, object]] = {}
        for row in conn.execute("SELECT renewal_id, action, at FROM audit_log"):
            marks.setdefault(row["renewal_id"], {})[row["action"]] = clock.parse(row["at"])
    finally:
        conn.close()
    engaged = [(m["policy_issued"] - m["owner_replied"]).total_seconds() for m in marks.values() if "policy_issued" in m]
    renewal = [(m["policy_issued"] - m["reminder_sent"]).total_seconds() for m in marks.values() if "policy_issued" in m]
    assert engaged and renewal
    pooled = metrics.tat(pilot.synthetic_connection(WEEK, ids))
    assert pooled["engaged"]["median"] == round(statistics.median(engaged))
    assert pooled["renewal"]["median"] == round(statistics.median(renewal))
    assert pooled["engaged"]["count"] == pooled["renewal"]["count"] == len(engaged)


def test_report_has_the_prd_measures():
    group = _groups(pilot.weekly_report(WEEK))["treatment"]
    for name in (
        "completion_rate", "renewed_before_expiry", "engaged_tat_median_hours", "engaged_tat_p90_hours",
        "renewal_tat_median_days", "renewal_tat_p90_days",
    ):
        assert group[name] is not None, name
    assert group["engaged_tat_p90_hours"] >= group["engaged_tat_median_hours"]
    assert group["renewal_tat_p90_days"] >= group["renewal_tat_median_days"]


def test_report_is_repeatable_and_leaves_the_database_alone(client):
    conn = db.connect()
    try:
        before = conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0], conn.execute("SELECT COUNT(*) FROM renewals").fetchone()[0]
        report = pilot.weekly_report(WEEK)
        assert pilot.weekly_report(WEEK) == report
        report["groups"].clear()  # a caller may change its copy
        assert pilot.weekly_report(WEEK)["groups"]
        after = conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0], conn.execute("SELECT COUNT(*) FROM renewals").fetchone()[0]
    finally:
        conn.close()
    assert before == after


def test_engine_tells_a_format_error_from_an_out_of_range_week():
    with pytest.raises(ValueError, match="like 2026-11-23"):
        pilot.weekly_report("2026-11-23T03:00")
    # Late 9999 weeks: a journey and its expiry run past 9999-12-31, so these are out of range too.
    for last in (date(9999, 12, 31), date(9999, 12, 20), date(9999, 11, 29)):
        with pytest.raises(ValueError, match="outside the dates"):
            pilot.weekly_report(last)
    assert pilot.weekly_report(date(9999, 11, 22))["groups"]  # the last week that still fits
    for bad in ("0.2", None, True):
        with pytest.raises(ValueError):
            pilot.weekly_report(WEEK, holdout_share=bad)


# ---- exports ---------------------------------------------------------------------------------


def test_csv_and_html_exports_are_standalone_and_show_both_groups():
    report = pilot.weekly_report(WEEK)
    csv_rows = list(csv.DictReader(io.StringIO(pilot.to_csv(report))))
    page = pilot.to_html(report)

    assert [row["assignment_group"] for row in csv_rows] == [pilot.GROUP_LABELS["treatment"], pilot.GROUP_LABELS["holdout"]]
    assert all(row["week_start"] == "2026-11-23" for row in csv_rows)
    assert all(row["engaged_tat_p90_hours"] and row["renewed_before_expiry"] for row in csv_rows)
    assert "Synthetic pilot weekly report" in page
    assert "2026-11-23 to 2026-11-29" in page
    assert pilot.GROUP_LABELS["treatment"] in page and pilot.GROUP_LABELS["holdout"] in page
    assert "no production renewal records are read" in page


# ---- the console routes ------------------------------------------------------------------------


def _exports(client):
    return [row for row in client.get("/api/console/audit", params={"limit": 200}).json()["rows"] if row["action"] == "export_downloaded"]


def test_console_tab_and_downloads_use_the_same_report_and_are_audited(client):
    response = client.get("/api/console/pilot-weekly", params={"week": "2026-11-23"})
    assert response.status_code == 200
    body = response.json()
    assert body["week_start"] == "2026-11-23"
    assert body["groups"] == pilot.weekly_report(WEEK)["groups"]
    assert _exports(client) == []

    csv_response = client.get("/api/console/pilot-weekly.csv", params={"week": "2026-11-23"})
    html_response = client.get("/api/console/pilot-weekly.html", params={"week": "2026-11-23"})
    assert csv_response.status_code == html_response.status_code == 200
    assert "text/csv" in csv_response.headers["content-type"]
    assert csv_response.headers["content-disposition"].endswith('pilot-weekly-2026-11-23.csv"')
    assert "text/html" in html_response.headers["content-type"]
    assert html_response.headers["content-disposition"].endswith('pilot-weekly-2026-11-23.html"')
    assert "2026-11-23" in csv_response.text and pilot.GROUP_LABELS["treatment"] in html_response.text

    exports = _exports(client)
    assert sorted(row["detail"]["what"] for row in exports) == ["pilot_weekly_csv", "pilot_weekly_html"]
    assert all(row["detail"]["rows"] == 2 and row["actor"] == "operator" for row in exports)

    console = client.get("/console")
    assert 'data-tab="tab-pilot"' in console.text
    assert 'id="pilot-group-rows"' in console.text
    assert "/api/console/pilot-weekly.csv" in console.text
    assert "/api/console/pilot-weekly.html" in console.text


def test_a_refused_week_is_not_audited_as_a_download(client):
    assert client.get("/api/console/pilot-weekly.csv", params={"week": "nope"}).status_code == 422
    assert _exports(client) == []


def test_missing_week_means_the_clocks_current_week(client):
    expected = (clock.today() - timedelta(days=clock.today().weekday())).isoformat()
    assert client.get("/api/console/pilot-weekly").json()["week_start"] == expected
    for kind in ("csv", "html"):
        header = client.get(f"/api/console/pilot-weekly.{kind}").headers["content-disposition"]
        assert f"pilot-weekly-{expected}.{kind}" in header


def test_pilot_week_rejects_bad_long_and_out_of_range_dates(client):
    for path in ("/api/console/pilot-weekly", "/api/console/pilot-weekly.csv", "/api/console/pilot-weekly.html"):
        assert client.get(path, params={"week": "not-a-date"}).status_code == 422
        for late in ("9999-12-31", "9999-12-20", "9999-11-29"):
            assert client.get(path, params={"week": late}).status_code == 422, (path, late)
        for loose in ("20261123", "2026-W48-1", "2026-11-23T03:00"):  # not the YYYY-MM-DD the message names
            assert client.get(path, params={"week": loose}).status_code == 422, (path, loose)
        assert client.get(path, params={"week": "2" * 5000}).status_code == 422


def test_pilot_routes_need_the_access_code_when_the_demo_is_shared(monkeypatch, app):
    monkeypatch.setenv("RENEWALS_BIND_HOST", "0.0.0.0")
    monkeypatch.setenv("RENEWALS_ACCESS_CODE", "test-access-code")
    with TestClient(app, follow_redirects=False) as gated:
        for path in ("/api/console/pilot-weekly", "/api/console/pilot-weekly.csv", "/api/console/pilot-weekly.html"):
            response = gated.get(path, params={"week": "2026-11-23"})
            assert response.status_code == 401, path
        assert gated.post("/login", data={"code": "test-access-code"}).status_code == 303
        assert gated.get("/api/console/pilot-weekly", params={"week": "2026-11-23"}).status_code == 200


def test_every_console_tab_has_a_panel_entry():
    """Each tab button in console.html must be in console.js's `panels` map. A tab missing from it
    (the Pilot report tab once was) hides every panel and shows none when clicked."""
    import re
    from pathlib import Path

    web = Path(__file__).resolve().parents[1] / "web"
    tabs = set(re.findall(r'data-tab="([^"]+)"', (web / "console.html").read_text(encoding="utf-8")))
    script = (web / "js" / "console.js").read_text(encoding="utf-8")
    block = re.search(r"panels:\s*\{(.*?)\}", script, re.S).group(1)
    assert tabs and tabs == set(re.findall(r'"(tab-[^"]+)":', block))
