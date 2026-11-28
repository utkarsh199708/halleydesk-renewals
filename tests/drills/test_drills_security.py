"""RR-27 drill 5, fast: the endpoint security review, requests handed straight to the ASGI app."""

from __future__ import annotations

from typing import Any

import pytest

from conftest import assert_findings_explain_failures, by_id, expect_known, expect_pass, known_defect, load_drill


@pytest.fixture(scope="module")
def result() -> Any:
    from app import security

    before = list(security._failed_logins)
    drill = load_drill("security").run(fast=True)
    assert list(security._failed_logins) == before, "the drill must leave the login counter as it found it"
    return drill


@pytest.mark.parametrize("check_id", ["S1", "S2", "S3", "S4", "S5", "S7", "S8", "S9", "S10"])
def test_security_check_passes(result: Any, check_id: str) -> None:
    expect_pass(result, check_id)


@pytest.mark.parametrize(("check_id", "finding"), [
    known_defect("S6", "F-SEC-5", "a deeply nested JSON body makes /login and the payment callback answer 500"),
    known_defect("S11a", "F-SEC-1", "with no access code, another site can post to the demo"),
    known_defect("S11b", "F-SEC-1", "with no access code, a foreign Host header is answered (DNS rebinding)"),
])
def test_security_known_defect(result: Any, check_id: str, finding: str) -> None:
    expect_known(result, check_id, finding)


def test_the_route_table_lists_every_route_with_its_rule(result: Any) -> None:
    title, columns, rows = result.tables[0]
    assert columns[:4] == ["Route", "Methods", "Module", "Access rule"]
    paths = {row[0] for row in rows}
    for path in ("/api/console/summary", "/api/console/reminders/bulk", "/api/demo/reset", "/api/payments/callback",
                 "/pay/{token}", "/pay/{token}/submit", "/api/policies/{policy_id}/pdf", "/login", "/healthz",
                 "/api/sim/conversations/{renewal_id}/inbound", "/api/console/pause/resume", "/api/dealer/weekly"):
        assert path in paths, path
    assert len(rows) >= 40
    open_rows = {row[0] for row in rows if row[3] == "open without the code"}
    assert open_rows == {"/login", "/healthz", "/api/healthz", "/pay/{token}", "/pay/{token}/submit",
                         "/api/policies/{policy_id}/pdf", "/webhooks/whatsapp"}


def test_no_route_answers_without_the_cookie(result: Any) -> None:
    assert "0 problems" in by_id(result, "S1").observed


def test_every_failure_is_explained(result: Any) -> None:
    assert_findings_explain_failures(result)
    ids = {f.finding_id for f in result.findings}
    assert {"F-SEC-1", "F-SEC-2", "F-SEC-3", "F-SEC-4", "F-SEC-5"} <= ids
