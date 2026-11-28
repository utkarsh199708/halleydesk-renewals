"""RR-27: each pinned (strict xfail) drill check passes once its defect is gone, and the drills catch a mutation.

For every finding, scripts/drills/pins.py puts a small model fix in place in this process only (one function
replaced, put back afterwards) and runs the drill again: the pinned check must PASS. If it does not, the
drill fails for a second reason, and the strict xfail in the other tests would hide that until the real fix
lands. The mutation test opens /api/console/ in the access gate on purpose: the security drill must fail S1.
"""

from __future__ import annotations

from typing import Any

import pytest

from conftest import load_drill


@pytest.fixture(scope="module")
def pins() -> Any:
    return load_drill("pins")


@pytest.fixture(scope="module")
def verified(pins: Any) -> dict[str, dict[str, Any]]:
    return {row["check"]: row for row in pins.verify(fast=True)}


@pytest.mark.parametrize("check_id", ["C2", "C3", "V1b", "I8", "R1b", "R2b", "R3b", "S6", "S11a", "S11b"])
def test_a_pinned_check_passes_once_its_defect_is_gone(verified: dict[str, dict[str, Any]], check_id: str) -> None:
    row = verified[check_id]
    assert row["status"] == "PASS", f"{check_id} with the model fix for {row['finding']}: {row['status']}: {row['observed']}"


def test_every_pinned_check_in_the_tests_has_a_model_fix(pins: Any) -> None:
    pinned = {check for _, check, _, _ in pins.PINS}
    assert pinned == {"C2", "C3", "V1b", "I8", "R1b", "R2b", "R3b", "S6", "S11a", "S11b"}


def test_the_model_fixes_are_put_back(pins: Any) -> None:
    import importlib

    from app import security
    from app.api import auth, pay
    from app.scheduler import queue

    conversation = importlib.import_module("app.engine.conversation")
    before = (auth._submitted_code, pay._audit_rejection, pay.process_callback, queue.record_dropped,
              conversation._on_paid, conversation._needs_person_after_payment,
              security.AccessGateMiddleware.__call__, security.is_open_path)
    for fix in (pins.fix_sec5, pins.fix_sec1, pins.fix_sec1_origin, pins.fix_sec1_host, pins.fix_fail1, pins.fix_recovery, pins.fix_fail3, pins.fix_idem1,
                pins.mutation_open_console):
        with fix():
            pass
    after = (auth._submitted_code, pay._audit_rejection, pay.process_callback, queue.record_dropped,
             conversation._on_paid, conversation._needs_person_after_payment,
             security.AccessGateMiddleware.__call__, security.is_open_path)
    assert after == before


def test_the_security_drill_catches_a_gate_that_opens_the_console(pins: Any) -> None:
    with pins.mutation_open_console():
        result = load_drill("security").run(fast=True)
    s1 = result.by_id("S1")
    assert s1.status == "FAIL", s1.observed
    assert any("/api/console/" in item and "the gate treats it as open" in item for item in s1.evidence), s1.evidence
    assert any("answered 200 with no access cookie" in item for item in s1.evidence), s1.evidence


@pytest.mark.parametrize(("fix", "closed", "still_open"), [
    ("fix_sec1_origin", "S11a", "S11b"),
    ("fix_sec1_host", "S11b", "S11a"),
])
def test_each_half_of_the_cross_site_finding_closes_on_its_own(pins: Any, fix: str, closed: str,
                                                               still_open: str) -> None:
    """F-SEC-1 has two holes. Closing one must not let the drill report the other as closed."""
    with getattr(pins, fix)():
        result = load_drill("security").run(fast=True)
    assert result.by_id(closed).status == "PASS", result.by_id(closed).observed
    open_check = result.by_id(still_open)
    assert open_check.status == "FAIL" and open_check.finding == "F-SEC-1", open_check.observed
