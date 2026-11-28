"""RR-27 drill 3, fast: duplicate and out-of-order payment and channel events."""

from __future__ import annotations

from typing import Any

import pytest

from conftest import assert_findings_explain_failures, by_id, expect_known, expect_pass, known_defect, load_drill


@pytest.fixture(scope="module")
def result() -> Any:
    return load_drill("idempotency").run(fast=True)


@pytest.mark.parametrize("check_id", ["I1", "I2", "I3", "I4", "I5", "I6", "I7", "I9", "I10", "I11", "I12", "I13", "I14"])
def test_idempotency_check_passes(result: Any, check_id: str) -> None:
    expect_pass(result, check_id)


@pytest.mark.parametrize(("check_id", "finding"), [
    known_defect("I8", "F-IDEM-1", "a paid event after the price hold ended is issued at the expired price"),
])
def test_idempotency_known_defect(result: Any, check_id: str, finding: str) -> None:
    expect_known(result, check_id, finding)


def test_no_check_is_skipped(result: Any) -> None:
    """Channel redelivery (I13) and status order (I14) run against RR-18's Cloud API code, now on main."""
    assert [check.check_id for check in result.checks if check.status == "SKIPPED"] == []
    assert "1 duplicate" in by_id(result, "I13").observed


def test_every_failure_is_explained(result: Any) -> None:
    assert_findings_explain_failures(result)
