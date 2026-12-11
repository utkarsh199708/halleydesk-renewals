"""RR-27 drill 2, fast: the model, the channel and v2.0 down (injected failures, product code unchanged)."""

from __future__ import annotations

from typing import Any

import pytest

from conftest import assert_findings_explain_failures, by_id, expect_known, expect_pass, known_defect, load_drill


@pytest.fixture(scope="module")
def result() -> Any:
    import app.channel
    import app.v2
    from app.channel.simulator import SimulatorChannel
    from app.engine import reminders

    before = (app.v2.get_adapter, reminders.deliver)
    drill = load_drill("failures").run(fast=True)
    assert (app.v2.get_adapter, reminders.deliver) == before, "the drill must put back the adapter factory and deliver"
    # The shared channel is made on first use: after the drill it is the simulator (or not made yet), never a stand-in.
    assert app.channel._channel is None or type(app.channel._channel) is SimulatorChannel
    return drill


@pytest.mark.parametrize("check_id", ["M1", "M2", "M3", "M4", "M5", "C1", "C2", "C4", "V1", "V1b", "V2", "V3", "V4", "V5"])
def test_failure_check_passes(result: Any, check_id: str) -> None:
    expect_pass(result, check_id)


@pytest.mark.parametrize(("check_id", "finding"), [
    known_defect("C3", "F-FAIL-2", "a refused receipt or policy message is never sent again"),
])
def test_failure_known_defect(result: Any, check_id: str, finding: str) -> None:
    expect_known(result, check_id, finding)


def test_the_payment_stands_in_every_known_defect(result: Any) -> None:
    """The defects are about messages; the money rule (R-13) holds in each of them."""
    assert "paid 1" in by_id(result, "C3").observed and "policies 1" in by_id(result, "C3").observed
    # F-FAIL-3 is fixed (RR-133): V1b now passes, with no policy, the payment standing and a receipt sent.
    assert "paid 1" in by_id(result, "V1b").observed and "policies 0" in by_id(result, "V1b").observed


def test_v2_pricing_and_issuance_is_skipped_with_its_reason(result: Any) -> None:
    check = by_id(result, "V6")
    assert check.status == "SKIPPED" and "PR #55" in check.observed


def test_every_failure_is_explained(result: Any) -> None:
    assert_findings_explain_failures(result)
    # F-FAIL-1 is fixed (RR-334): C2 passes, a passing channel failure waits for a retry instead of being dropped.
    assert {f.finding_id for f in result.findings} == {"F-FAIL-2"}
