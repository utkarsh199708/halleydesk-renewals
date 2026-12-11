"""RR-27 drill 4, fast: restart mid-payment. Real child processes die with os._exit at three points."""

from __future__ import annotations

from typing import Any

import pytest

from conftest import assert_findings_explain_failures, by_id, expect_pass, load_drill


@pytest.fixture(scope="module")
def result() -> Any:
    return load_drill("restart").run(fast=True)


@pytest.mark.parametrize("check_id", ["R1a", "R2a", "R3a"])
def test_a_crash_leaves_the_rows_of_the_last_commit(result: Any, check_id: str) -> None:
    expect_pass(result, check_id)


@pytest.mark.parametrize("check_id", ["R1b", "R2b", "R3b"])
def test_after_the_restart_the_payment_is_finished(result: Any, check_id: str) -> None:
    """F-RESTART-1, fixed by RR-333: the start-up pass and the provider's retry finish what the crash left."""
    expect_pass(result, check_id)


def test_the_child_really_died_at_its_point(result: Any) -> None:
    for check_id in ("R1a", "R2a", "R3a"):
        assert "child exit 77" in by_id(result, check_id).observed


def test_the_live_kill_is_left_to_the_full_drill(result: Any) -> None:
    check = by_id(result, "R4")
    assert check.status == "SKIPPED" and "scripts/drills/restart.py" in check.observed


def test_every_failure_is_explained(result: Any) -> None:
    assert_findings_explain_failures(result)
    assert result.findings == []  # F-RESTART-1 is fixed (RR-333)
