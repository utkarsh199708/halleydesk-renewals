"""Shared helpers for the fast RR-27 drill tests (tests/drills).

Each test file runs one drill once (module scope) in its fast form: in process, a throwaway database
in a temporary folder, the simulated assistant, no API key, no server and no network. The drill's own
sandbox sets and restores the environment and the clock, so it does not depend on the suite's autouse
fixtures (which are function-scoped).

A check that shows a known product defect is marked ``xfail(strict=True)`` with its finding id: the
test states the behaviour the product should have, and the day the defect is fixed the test passes,
strict mode turns that into a failure, and the marker must be removed. Nothing is skipped to get green.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

DRILLS_DIR = Path(__file__).resolve().parents[2] / "scripts" / "drills"
if str(DRILLS_DIR) not in sys.path:
    sys.path.insert(0, str(DRILLS_DIR))

import _common  # noqa: E402


def load_drill(name: str) -> Any:
    return _common.load_drill(name)


def by_id(result: Any, check_id: str) -> Any:
    found = [check for check in result.checks if check.check_id == check_id]
    assert len(found) == 1, f"drill {result.name} has {len(found)} checks called {check_id}"
    return found[0]


def expect_pass(result: Any, check_id: str) -> None:
    check = by_id(result, check_id)
    assert check.status == _common.PASS, f"{check_id} {check.title}: {check.status}. Observed: {check.observed}"


def known_defect(check_id: str, finding: str, why: str) -> Any:
    """A check the product fails today, pinned to its finding (strict: it must start failing once fixed)."""
    return pytest.param(check_id, marks=pytest.mark.xfail(strict=True, reason=f"{finding}: {why}"), id=check_id)


def assert_findings_explain_failures(result: Any) -> None:
    """Every FAIL names a finding, and every named finding is listed with a severity, ticket and repro."""
    listed = {item.finding_id: item for item in result.findings}
    for check in result.checks:
        if check.status == _common.FAIL:
            assert check.finding, f"{check.check_id} failed with no finding: {check.observed}"
            assert check.finding in listed, f"{check.check_id} names {check.finding}, which is not listed"
    for item in result.findings:
        assert item.severity in _common.SEVERITIES
        assert item.ticket and item.repro and item.where
        assert "scripts/drills/" in item.repro, f"{item.finding_id}: the repro should name the drill that shows it"
