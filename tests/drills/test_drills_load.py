"""RR-27 drill 1, fast: the scheduler and send path under load (60 renewals; the full drill runs 1,200)."""

from __future__ import annotations

from typing import Any

import pytest

from conftest import assert_findings_explain_failures, by_id, expect_pass, load_drill


@pytest.fixture(scope="module")
def result() -> Any:
    return load_drill("load").run(fast=True)


@pytest.mark.parametrize("check_id", ["L1", "L2", "L3", "L4", "L5", "L6"])
def test_load_check_passes(result: Any, check_id: str) -> None:
    expect_pass(result, check_id)


def test_every_eligible_renewal_gets_each_step_once_and_the_others_none(result: Any) -> None:
    # 60 renewals: every 20th has no consent, every 25th (not also a 20th) has opted out.
    assert result.metrics["eligible in the main book"] == 60 - 3 - 2
    assert result.metrics["reminders sent (deliver calls)"] == 55 * 5 + 12  # five steps each, plus the queued batch
    assert result.metrics["tick errors"] == 0


def test_the_timing_is_measured_and_reported(result: Any) -> None:
    for key in ("deliver p50 ms", "deliver p90 ms", "stop-condition check p50 ms", "slowest tick s"):
        assert key in result.metrics
    assert result.metrics["deliver p90 ms"] >= result.metrics["deliver p50 ms"] > 0
    assert [row[0] for row in result.tables[0][2]][:2] == ["step 1", "repeat"]


def test_the_fast_version_skips_the_book_size_curve(result: Any) -> None:
    assert all(check.check_id != "L7" for check in result.checks)
    assert_findings_explain_failures(result)
    assert by_id(result, "L3").evidence, "the concurrent tick check keeps each tick's result as evidence"
