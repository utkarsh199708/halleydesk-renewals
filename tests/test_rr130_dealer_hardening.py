"""RR-130: hardening of the RR-79 dealer-view rules."""

from __future__ import annotations

import subprocess
import sys
from datetime import date

import pytest

from app.dealer import credit
from app.dealer.rules import may_contact_owner, norm_code, selling_dealer


def row(code="DLR-014", **extra):
    base = {"dealer_code": code, "consent_opted_in": 1, "consent_at": "2026-01-01T10:00:00+05:30",
            "consent_source": "dealer sale form (sample)", "opted_out_at": None}
    base.update(extra)
    return base


@pytest.mark.parametrize("selling,contacting", [("dlr-ı", "DLR-I"), ("DLR-ß", "DLR-SS"), ("DLR-I", "dlr-ı"),
                                                 ("DLR-014", "DLR-０14"), ("dlr-ı", "dlr-ı")])
def test_non_ascii_codes_fail_closed(selling, contacting):
    assert may_contact_owner(row(selling), contacting_dealer_code=contacting).allowed is False


def test_non_ascii_selling_dealer_is_unknown_and_norm_does_not_fold():
    assert selling_dealer(row("dlr-ı")) is None
    assert norm_code("dlr-ß") != "DLR-SS" and norm_code("dlr-ı") != "DLR-I"
    assert norm_code(" dlr-014 ") == "DLR-014"


def test_week_out_of_range_is_its_own_exception(conn):
    with pytest.raises(credit.WeekOutOfRange):
        credit.weekly_summary(conn, date(9999, 12, 31))
    assert issubclass(credit.WeekOutOfRange, ValueError)  # existing callers keep working


def test_other_value_errors_are_not_reported_as_week_out_of_range(client, monkeypatch):
    def boom(conn, day):
        raise ValueError("unrelated bug")

    monkeypatch.setattr(credit, "weekly_summary", boom)
    with pytest.raises(ValueError):
        client.get("/api/dealer/weekly")


def test_script_does_not_create_a_db_at_a_mistyped_path(tmp_path):
    missing = tmp_path / "typo" / "renewals.db"
    import os

    run = subprocess.run([sys.executable, "scripts/dealer_report.py"], capture_output=True, text=True,
                         env={**os.environ, "RENEWALS_DB_PATH": str(missing)}, timeout=60)
    assert run.returncode == 2 and "Traceback" not in run.stderr
    assert not missing.exists() and not missing.parent.exists()


def test_deeply_nested_record_json_fails_closed():
    deep = "[" * 100000 + "]" * 100000
    r = row("", record=deep)
    assert may_contact_owner(r, contacting_dealer_code="DLR-014").allowed is False
    assert selling_dealer(r) is None
    # a column code still decides when the record is unreadable
    assert may_contact_owner(row("DLR-014", record=deep), contacting_dealer_code="DLR-014").allowed is True


@pytest.mark.parametrize("record", [None, 5, [1], "not json", '"text"'])
def test_malformed_record_falls_back_to_the_column(record):
    assert may_contact_owner(row("DLR-014", record=record), contacting_dealer_code="DLR-014").allowed is True


def test_docs_say_renewed_counts_only_issued():
    text = open("docs/dealer-view.md").read()
    assert "`issued` only" in text and "`paid`" in text
