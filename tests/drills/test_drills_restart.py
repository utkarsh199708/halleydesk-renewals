"""RR-27 drill 4, fast: restart mid-payment. Real child processes die with os._exit at three points."""

from __future__ import annotations

from typing import Any

import pytest

from conftest import assert_findings_explain_failures, by_id, expect_known, expect_pass, known_defect, load_drill


@pytest.fixture(scope="module")
def result() -> Any:
    return load_drill("restart").run(fast=True)


@pytest.mark.parametrize("check_id", ["R1a", "R2a", "R3a"])
def test_a_crash_leaves_the_rows_of_the_last_commit(result: Any, check_id: str) -> None:
    expect_pass(result, check_id)


@pytest.mark.parametrize(("check_id", "finding"), [
    known_defect("R1b", "F-RESTART-1", "a payment committed before a crash is never finished after the restart"),
    known_defect("R2b", "F-RESTART-1", "a crash inside the issue leaves paid with no policy for good"),
    known_defect("R3b", "F-RESTART-1", "the receipt and policy message of a committed issue are never sent"),
])
def test_restart_known_defect(result: Any, check_id: str, finding: str) -> None:
    expect_known(result, check_id, finding)


def test_the_child_really_died_at_its_point(result: Any) -> None:
    for check_id in ("R1a", "R2a", "R3a"):
        assert "child exit 77" in by_id(result, check_id).observed


def test_the_live_kill_is_left_to_the_full_drill(result: Any) -> None:
    check = by_id(result, "R4")
    assert check.status == "SKIPPED" and "scripts/drills/restart.py" in check.observed


def test_every_failure_is_explained(result: Any) -> None:
    assert_findings_explain_failures(result)
    (finding,) = result.findings
    assert finding.finding_id == "F-RESTART-1" and finding.severity == "high"
