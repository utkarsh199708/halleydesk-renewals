"""RR-27 drill 3, fast: duplicate and out-of-order payment and channel events."""

from __future__ import annotations

from typing import Any

import pytest

from conftest import assert_findings_explain_failures, by_id, expect_pass, known_defect, load_drill


@pytest.fixture(scope="module")
def result() -> Any:
    return load_drill("idempotency").run(fast=True)


@pytest.mark.parametrize("check_id", ["I1", "I2", "I3", "I4", "I5", "I6", "I7", "I9", "I10", "I11", "I12"])
def test_idempotency_check_passes(result: Any, check_id: str) -> None:
    expect_pass(result, check_id)


@pytest.mark.parametrize("check_id", [
    known_defect("I8", "F-IDEM-1", "a paid event after the price hold ended is issued at the expired price"),
])
def test_idempotency_known_defect(result: Any, check_id: str) -> None:
    expect_pass(result, check_id)


def test_inbound_redelivery_is_skipped_with_its_reason(result: Any) -> None:
    check = by_id(result, "I13")
    assert check.status == "SKIPPED" and "RR-18" in check.observed


def test_every_failure_is_explained(result: Any) -> None:
    assert_findings_explain_failures(result)
