"""RR-24: hold-out assignment, the four measures, the weekly report, the endpoint and the script."""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import pytest

from app import audit, clock
from app.pilot import config as pcfg
from app.pilot import holdout, measures, report

ROOT = Path(__file__).resolve().parent.parent


# ---- config -------------------------------------------------------------------------------
def test_shipped_config_is_loudly_a_sample():
    cfg = pcfg.load()
    assert cfg["sample_baseline"] is True
    assert "SAMPLE BASELINE" in cfg["sample_label"]


@pytest.mark.parametrize("bad", [{"holdout_share": 1.5}, {"holdout_share": -0.1}, {"min_group_size": 0},
                                 {"holdout_salt": ""}, {"pilot_start_date": "nope"}])
def test_bad_config_refused(bad):
    cfg = {**pcfg.load(), **bad}
    with pytest.raises(pcfg.PilotConfigError):
        pcfg.validate(cfg)


# ---- hold-out -----------------------------------------------------------------------------
def test_holdout_is_deterministic_and_salted():
    a = [holdout.group(f"V2-{i}", 0.2, "s1") for i in range(200)]
    assert a == [holdout.group(f"V2-{i}", 0.2, "s1") for i in range(200)]
    assert a != [holdout.group(f"V2-{i}", 0.2, "s2") for i in range(200)]


def test_holdout_share_is_about_right_and_edges():
    ids = [f"V2-{i}" for i in range(5000)]
    share = sum(holdout.is_holdout(i, 0.2, "s") for i in ids) / len(ids)
    assert 0.17 < share < 0.23
    assert not any(holdout.is_holdout(i, 0.0, "s") for i in ids)
    assert all(holdout.is_holdout(i, 1.0, "s") for i in ids)


# ---- measures -----------------------------------------------------------------------------
def _cfg(**over):
    cfg = pcfg.load()
    cfg.update(over)
    return cfg


def _renewal(conn, make_renewal, group, cfg, **kw):
    """Make a renewal that the hash puts in the wanted group."""
    for n in range(2000):
        vid = f"V2-T{group}-{n}"
        if holdout.group(vid, cfg["holdout_share"], cfg["holdout_salt"]) == group:
            try:
                return make_renewal(v2_renewal_id=vid, **kw)
            except Exception:  # id already used in this test
                continue
    raise AssertionError("no id found")


def _issue(conn, rid, days_after_reminder):
    t0 = clock.now() - timedelta(days=10)
    audit.record(conn, rid, "system", "reminder_sent", {"step": 1}, at=t0)
    audit.record(conn, rid, "system", "policy_issued", {"policy_number": "DEMO-X"}, at=t0 + timedelta(days=days_after_reminder))
    conn.execute("UPDATE renewals SET state='issued' WHERE id=?", (rid,))


def test_measures_split_by_group_with_denominators(conn, make_renewal):
    cfg = _cfg(min_group_size=2)
    t1 = _renewal(conn, make_renewal, "treated", cfg)
    t2 = _renewal(conn, make_renewal, "treated", cfg)
    h1 = _renewal(conn, make_renewal, "holdout", cfg)
    h2 = _renewal(conn, make_renewal, "holdout", cfg)
    _issue(conn, t1["id"], 2)
    _issue(conn, h1["id"], 6)
    audit.record(conn, t2["id"], "assistant", "handoff_raised", {"reason": "Asked for a person"})
    result = measures.compute(conn, cfg)
    t, h = result["treated"], result["holdout"]
    assert (t["cohort"], t["completed"], t["completion_rate"]) == (2, 1, 0.5)
    assert (h["cohort"], h["completed"]) == (2, 1)
    assert t["time_to_renewal_days"]["median"] == 2.0 and h["time_to_renewal_days"]["median"] == 6.0
    assert t["handoffs"] == {"count": 1, "of": 2, "rate": 0.5, "reasons": {"Asked for a person": 1}}
    assert t["too_few_to_read"] is False


def test_too_few_to_read_under_minimum(conn, make_renewal):
    cfg = _cfg(min_group_size=30)
    r = _renewal(conn, make_renewal, "treated", cfg)
    _issue(conn, r["id"], 1)
    result = measures.compute(conn, cfg)
    assert result["treated"]["too_few_to_read"] is True
    assert result["holdout"]["too_few_to_read"] is True and result["holdout"]["cohort"] == 0
    assert result["holdout"]["completion_rate"] is None


def test_dealer_scope_filters_cohort(conn, make_renewal):
    cfg = _cfg(pilot_dealer_codes=["DLR-014"])
    make_renewal(dealer_code="DLR-014")
    make_renewal(dealer_code="DLR-027")
    result = measures.compute(conn, cfg)
    assert result["treated"]["cohort"] + result["holdout"]["cohort"] == 1


def test_cost_is_a_labelled_placeholder(conn, make_renewal):
    cfg = _cfg(min_group_size=1)
    t1 = _renewal(conn, make_renewal, "treated", cfg)
    _issue(conn, t1["id"], 1)
    cost = measures.compute(conn, cfg)["treated"]["cost_per_renewal"]
    assert cost["placeholder"] is True and cost["value"] is not None


# ---- report -------------------------------------------------------------------------------
def test_week_number_from_clock_and_override(conn):
    cfg = _cfg(pilot_start_date="2026-11-23")  # fixed clock is Wed 25 Nov: week 1
    assert report.build(conn, cfg)["week"] == 1
    assert report.build(conn, cfg, week=4)["week"] == 4
    with pytest.raises(ValueError):
        report.build(conn, cfg, week=0)


def test_report_markdown_and_json_agree(conn, make_renewal):
    cfg = _cfg(min_group_size=2)
    rep = report.build(conn, cfg)
    json.dumps(rep)
    md = report.to_markdown(rep)
    assert "SAMPLE BASELINE" in md and "too few to read" in md.lower()
    assert f"Week {rep['week']}" in md
    assert "SAMPLE-REGION" in md


def test_markdown_shows_denominator_beside_rate(conn, make_renewal):
    cfg = _cfg(min_group_size=1)
    t1 = _renewal(conn, make_renewal, "treated", cfg)
    _renewal(conn, make_renewal, "treated", cfg)
    _issue(conn, t1["id"], 1)
    md = report.to_markdown(report.build(conn, cfg))
    assert "50.0% (1 of 2)" in md


def test_report_does_not_write(conn, make_renewal):
    cfg = _cfg()
    make_renewal()
    before = conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
    report.build(conn, cfg)
    assert conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0] == before


# ---- endpoint and script ------------------------------------------------------------------
def test_endpoint_json_and_markdown(client):
    r = client.get("/api/pilot/report")
    assert r.status_code == 200 and r.json()["sample_baseline"] is True
    m = client.get("/api/pilot/report", params={"format": "md"})
    assert m.status_code == 200 and "SAMPLE BASELINE" in m.text
    assert client.get("/api/pilot/report", params={"week": 0}).status_code == 422
    assert client.get("/api/pilot/report", params={"format": "xml"}).status_code == 422
    assert client.post("/api/pilot/report").status_code == 405


def test_script_prints_report(db_path):
    for fmt, needle in (("md", "SAMPLE BASELINE"), ("json", '"sample_baseline"')):
        out = subprocess.run([sys.executable, str(ROOT / "scripts" / "pilot_report.py"), "--format", fmt],
                             capture_output=True, text=True, cwd=ROOT, env={"PATH": "/usr/bin:/bin", "RENEWALS_DB_PATH": str(db_path)})
        assert out.returncode == 0, out.stderr
        assert needle in out.stdout
