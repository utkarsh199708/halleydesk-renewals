"""RR-27: the drill harness itself (scripts/drills/_common.py and run_all.py): ports, sandbox, report."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

import _common
from conftest import load_drill


def test_percentiles_are_nearest_rank() -> None:
    values = [float(n) for n in range(1, 11)]
    assert _common.percentile(values, 0.5) == 5.0
    assert _common.percentile(values, 0.9) == 9.0
    assert _common.percentile([], 0.5) == 0.0
    summary = _common.timing_summary([3.0, 1.0, 2.0])
    assert summary["p50_ms"] == 2.0 and summary["count"] == 3


def test_drill_ports_are_4650_to_4699_and_never_4300() -> None:
    port = _common.free_drill_port()
    assert 4650 <= port <= 4699 and port != 4300
    with pytest.raises(ValueError):
        _common.LiveServer(Path("."), port=4300)
    with pytest.raises(ValueError):
        _common.LiveServer(Path("."), port=4601)
    with pytest.raises(ValueError):
        _common.raw_http(4300, "GET", "/healthz")
    with pytest.raises(ValueError):
        _common.raw_http(8080, "GET", "/healthz")


def test_the_sandbox_restores_the_environment_and_the_clock(fixed_now) -> None:
    from app import clock
    from app.config import get_settings

    os.environ["ANTHROPIC_API_KEY"] = "placeholder-not-a-key"
    before = dict(os.environ)
    with _common.sandbox({"RENEWALS_PORT": "4650"}) as folder:
        assert "ANTHROPIC_API_KEY" not in os.environ
        assert get_settings().llm == "simulated" and not get_settings().has_api_key
        assert str(get_settings().db_path).startswith(str(folder))
        assert clock.now() == _common.START
        clock.advance(days=3)
    assert dict(os.environ) == before
    assert clock.now() == fixed_now
    assert not folder.exists(), "the sandbox removes its temporary folder"
    del os.environ["ANTHROPIC_API_KEY"]


def test_synthetic_records_use_only_synthetic_contact_details() -> None:
    record = _common.synthetic_record(42)
    assert record["customer"]["mobile_e164"].startswith("+9100000001")
    assert record["customer"]["email"].endswith("@example.com")
    assert record["policy"]["policy_number"].startswith("DEMO-")
    assert record["qualified_person"]["name"].endswith("(sample POSP)")


def test_run_all_writes_one_report_and_explains_every_failure(tmp_path: Path) -> None:
    run_all = load_drill("run_all")
    code = run_all.main(["--fast", "--only", "idempotency", "--out", str(tmp_path)])
    assert code == 0, "every FAIL in the fast idempotency drill is explained by a finding"
    (report,) = tmp_path.glob("*-fast.md")
    text = report.read_text(encoding="utf-8")
    assert text.startswith("# RR-27 drill report: fast run")
    for part in ("## Summary", "## Findings", "F-IDEM-1", "Suggested ticket title", "* Setup:", "* Expected:",
                 "* Observed:", "PASS", "FAIL", "SKIPPED"):
        assert part in text, part
    assert "₹1" not in text and "₹2" not in text, "amounts are redacted"
    assert (tmp_path / report.name.replace(".md", ".json")).is_file()


def test_run_all_refuses_an_unknown_drill(tmp_path: Path) -> None:
    assert load_drill("run_all").main(["--only", "nonsense", "--out", str(tmp_path)]) == 2


def test_a_known_defect_is_a_result_and_an_unexplained_fail_is_a_drill_error() -> None:
    result = _common.DrillResult("demo", "demo", "fast")
    result.add(_common.Check("A", "a", "-", "-", "-")).judge(True, "fine")
    result.add(_common.Check("B", "b", "-", "-", "-")).judge(False, "known", finding="F-X")
    assert _common.exit_code(result) == 0
    assert "defects found: F-X; drill errors: none" in _common.outcome_line(result)
    result.add(_common.Check("C", "c", "-", "-", "-")).judge(False, "broken")
    assert _common.exit_code(result) == 1
    assert "drill errors: C" in _common.outcome_line(result)


def test_a_live_server_that_fails_to_start_leaves_no_open_log(tmp_path: Path) -> None:
    server = _common.LiveServer(tmp_path, env={"RENEWALS_BIND_HOST": "0.0.0.0"})  # refuses to start: no access code
    with pytest.raises(RuntimeError):
        server.start(timeout=30)
    assert server._log is None and server.process is None
