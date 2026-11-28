"""RR-24: synthetic pilot assignment, metrics, and console exports."""

from __future__ import annotations

import csv
import io
from collections import Counter
from datetime import date

from app import pilot


WEEK = date(2026, 11, 23)


def test_weekly_assignment_is_reproducible_and_balanced():
    first = pilot.assignments_for_week(WEEK)
    second = pilot.assignments_for_week("2026-11-25")

    assert first == second
    assert len(first) == pilot.COHORT_SIZE
    assert Counter(first.values()) == {"treatment": pilot.COHORT_SIZE // 2, "holdout": pilot.COHORT_SIZE // 2}
    assert all(participant.startswith("SYN-2026-11-23-") for participant in first)


def test_report_rates_and_tat_are_computed_from_synthetic_rules():
    report = pilot.weekly_report(WEEK)
    groups = {group["key"]: group for group in report["groups"]}

    assert report["week_start"] == "2026-11-23" and report["week_end"] == "2026-11-29"
    assert report["assignment"]["cohort_size"] == pilot.COHORT_SIZE
    assert "Synthetic" in report["data_source"]
    assert report["definitions"]["tat"].startswith("Median hours")
    assert groups["treatment"]["assigned"] == groups["holdout"]["assigned"] == pilot.COHORT_SIZE // 2
    for group in groups.values():
        assert 0 <= group["renewed"] <= group["completed"] <= group["assigned"]
        assert group["completion_rate"] == round(group["completed"] / group["assigned"], 4)
        assert group["renewal_rate"] == round(group["renewed"] / group["assigned"], 4)
        assert group["median_tat_hours"] is not None

    assert pilot.weekly_report(WEEK) == report


def test_csv_and_html_exports_are_standalone_and_show_both_groups():
    report = pilot.weekly_report(WEEK)
    csv_rows = list(csv.DictReader(io.StringIO(pilot.to_csv(report))))
    page = pilot.to_html(report)

    assert [row["assignment_group"] for row in csv_rows] == [
        "Renewals assistant", "Hold-out: current process",
    ]
    assert all(row["week_start"] == "2026-11-23" for row in csv_rows)
    assert "Synthetic pilot weekly report" in page
    assert "2026-11-23 to 2026-11-29" in page
    assert "Renewals assistant" in page and "Hold-out: current process" in page
    assert "production renewal records are read" in page


def test_console_tab_and_downloads_use_the_same_synthetic_report(client):
    response = client.get("/api/console/pilot-weekly", params={"week": "2026-11-23"})
    assert response.status_code == 200
    body = response.json()
    assert body["week_start"] == "2026-11-23"
    assert body["groups"] == pilot.weekly_report(WEEK)["groups"]

    csv_response = client.get("/api/console/pilot-weekly.csv", params={"week": "2026-11-23"})
    html_response = client.get("/api/console/pilot-weekly.html", params={"week": "2026-11-23"})
    assert csv_response.status_code == html_response.status_code == 200
    assert "text/csv" in csv_response.headers["content-type"]
    assert csv_response.headers["content-disposition"].endswith('pilot-weekly-2026-11-23.csv"')
    assert "text/html" in html_response.headers["content-type"]
    assert html_response.headers["content-disposition"].endswith('pilot-weekly-2026-11-23.html"')
    assert "2026-11-23" in csv_response.text and "Renewals assistant" in html_response.text

    console = client.get("/console")
    assert 'data-tab="tab-pilot"' in console.text
    assert 'id="pilot-group-rows"' in console.text
    assert "/api/console/pilot-weekly.csv" in console.text
    assert "/api/console/pilot-weekly.html" in console.text


def test_pilot_week_rejects_bad_and_out_of_range_dates(client):
    assert client.get("/api/console/pilot-weekly", params={"week": "not-a-date"}).status_code == 422
    assert client.get("/api/console/pilot-weekly", params={"week": "9999-12-31"}).status_code == 422
