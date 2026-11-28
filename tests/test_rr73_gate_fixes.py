"""RR-73 gate fixes.

1. The NCB check runs whenever the renewal is priced with a bonus (``renewal_ncb > 0`` and the cover is not
   third-party), including a bonus earned for the first time on a claim-free year with 0% on record. The verified
   percent is compared with the bonus on the expiring policy.
2. With RENEWALS_PREISSUE_CHECKS on, the demo resets and the seeded journeys complete: the cast carries synthetic,
   passing pre-issue facts in its mock-only ``_demo.preissue`` block (day offsets, like ``_demo.expires_in_days``),
   which the rules read only through the mock adapter.
"""

from __future__ import annotations

import copy
import json
from datetime import date, timedelta
from typing import Any

import pytest

from app import clock, db, seed
from app.policy import checks
from app.v2 import mock

from tests.test_rr73_checks_engine import (  # noqa: F401 - the fixtures are used by name
    confirm,
    every_card_passes_the_channel_limits,
    flag_on,
    row,
    to_summary,
    with_block,
)
from tests.test_rr73_checks_rules import TODAY, all_good

FEED = mock.FEED_PATH


def ncb_block(percent: int, **changes: Any) -> dict[str, Any]:
    block = {"declaration": "no_claim", "verification": "match", "verified_percent": percent,
             "checked_on": (TODAY - timedelta(days=1)).isoformat()}
    block.update(changes)
    return block


def first_bonus(**ncb: Any) -> dict[str, Any]:
    """A claim-free year with 0% on record: the renewal earns its first bonus step."""
    rec = all_good(ncb=ncb or None)
    rec["policy"]["ncb_percent"] = 0
    rec["policy"]["claims_in_term"] = 0
    return rec


# ------------------------------------------------------------------ 1. NCB on a first bonus


def test_a_first_bonus_on_a_claim_free_year_is_checked() -> None:
    from app.quotes import rules

    rec = first_bonus()
    assert rules.renewal_ncb(rec, TODAY) > 0  # the price applies a bonus...
    result = checks.check_ncb(rec, today=TODAY)
    assert result.outcome == checks.UNVERIFIABLE  # ...so the declaration and the verification are needed


def test_a_first_bonus_passes_with_a_declaration_and_a_verification_of_zero_on_record() -> None:
    assert checks.check_ncb(first_bonus(**ncb_block(0)), today=TODAY).outcome == checks.PASS


def test_a_first_bonus_verified_at_another_percent_is_a_mismatch() -> None:
    assert checks.check_ncb(first_bonus(**ncb_block(20)), today=TODAY).outcome == checks.FAIL


def test_a_first_bonus_with_a_declared_claim_fails() -> None:
    assert checks.check_ncb(first_bonus(**ncb_block(0, declaration="claim_made")), today=TODAY).outcome == checks.FAIL


def test_third_party_cover_carries_no_bonus_and_needs_no_ncb_check() -> None:
    rec = all_good(ncb=None)
    rec["policy"]["cover_type"] = "third_party"
    assert checks.check_ncb(rec, today=TODAY).outcome == checks.PASS
    # The cover being bought decides: a comprehensive record renewed as third-party carries no bonus...
    assert checks.check_ncb(all_good(ncb=None), today=TODAY, cover_type="third_party").outcome == checks.PASS
    # ...and a third-party record renewed with own-damage cover does.
    assert checks.check_ncb(rec, today=TODAY, cover_type="comprehensive").outcome == checks.UNVERIFIABLE


def test_a_bonus_lost_to_a_long_gap_needs_no_check() -> None:
    rec = all_good(ncb=None)
    rec["policy"]["expiry_date"] = (TODAY - timedelta(days=400)).isoformat()
    assert checks.check_ncb(rec, today=TODAY).outcome == checks.PASS


async def test_flag_on_a_first_bonus_without_a_declaration_gets_a_person_not_a_pay_link(
    conn: Any, to_summary: Any, flag_on: None
) -> None:
    renewal_id = await to_summary(preissue=with_block(ncb=None), policy={"ncb_percent": 0, "claims_in_term": 0})
    await confirm(renewal_id)
    current = row(conn, renewal_id)
    assert current["state"] == "insurer_chosen"
    assert current["handled_by"] == "operator"
    assert "bonus" in (current["handoff_reason"] or "").lower()
    assert conn.execute("SELECT COUNT(*) FROM payments WHERE renewal_id = ?", (renewal_id,)).fetchone()[0] == 0


async def test_flag_on_a_first_bonus_with_a_matching_verification_gets_the_pay_link(
    conn: Any, to_summary: Any, flag_on: None
) -> None:
    block = with_block(ncb={"declaration": "no_claim", "verification": "match", "verified_percent": 0,
                            "checked_on": clock.today().isoformat()})
    renewal_id = await to_summary(preissue=block, policy={"ncb_percent": 0, "claims_in_term": 0})
    await confirm(renewal_id)
    assert row(conn, renewal_id)["state"] == "payment_pending"


# ------------------------------------------------------------------ 2. the mock-only _demo.preissue block


def demo_block(**changes: Any) -> dict[str, Any]:
    block = {"kyc": {"status": "verified", "method": "ckyc"},
             "ncb": {"declaration": "no_claim", "verification": "match", "verified_percent": 25, "checked_days_ago": 1},
             "puc": {"valid_for_days": 180}}
    block.update(changes)
    return block


def demo_record(**changes: Any) -> dict[str, Any]:
    rec = all_good(kyc=None, ncb=None, puc=None)
    rec.pop("preissue", None)
    rec["_demo"] = {"expires_in_days": 30, "scenario": "hero_english", "preissue": demo_block(**changes)}
    return rec


def test_the_mock_block_passes_ncb_and_puc_relative_to_the_day_of_the_check() -> None:
    rec = demo_record()
    for day in (TODAY, TODAY + timedelta(days=100), date(2031, 5, 1)):
        assert checks.check_ncb(rec, today=day).outcome == checks.PASS, day
        assert checks.check_puc(rec, today=day).outcome == checks.PASS, day


def test_the_mock_block_kyc_is_for_the_current_insurer_only() -> None:
    rec = demo_record()
    rec["kyc"] = {"status": "needed"}
    assert checks.check_kyc(rec, "HDFC_ERGO").outcome == checks.PASS  # staying, KYC marked needed, verified
    assert checks.check_kyc(rec, "SBI_GENERAL").outcome == checks.UNVERIFIABLE  # a switch still needs the new insurer's


def test_the_mock_block_can_say_a_check_does_not_pass() -> None:
    assert checks.check_puc(demo_record(puc={"valid_for_days": -1}), today=TODAY).outcome == checks.FAIL
    assert checks.check_puc(demo_record(puc={}), today=TODAY).outcome == checks.UNVERIFIABLE
    stale = demo_record(ncb={"declaration": "no_claim", "verification": "match", "verified_percent": 25,
                             "checked_days_ago": 999})
    assert checks.check_ncb(stale, today=TODAY).outcome == checks.UNVERIFIABLE
    assert checks.check_ncb(demo_record(ncb={"declaration": "no_claim"}), today=TODAY).outcome == checks.UNVERIFIABLE


def test_a_real_preissue_block_wins_over_the_mock_block() -> None:
    rec = demo_record()
    rec["preissue"] = {"puc": {"valid_until": "2020-01-01"}}
    assert checks.check_puc(rec, today=TODAY).outcome == checks.FAIL


def test_the_mock_block_is_ignored_unless_the_adapter_is_the_mock(monkeypatch: pytest.MonkeyPatch) -> None:
    import app.v2 as v2

    monkeypatch.setattr(v2, "get_adapter", lambda: object())
    rec = demo_record()
    assert checks.check_puc(rec, today=TODAY).outcome == checks.UNVERIFIABLE
    assert checks.check_ncb(rec, today=TODAY).outcome == checks.UNVERIFIABLE


def test_every_cast_member_carries_a_passing_mock_block_and_the_background_does_not() -> None:
    items = json.loads(FEED.read_text(encoding="utf-8"))["items"]
    for item in items:
        block = item["_demo"].get("preissue")
        if item["_demo"]["scenario"] == "background":
            assert block is None, item["renewal_id"]
            continue
        assert block is not None, item["renewal_id"]
        assert block["ncb"]["verified_percent"] == item["policy"]["ncb_percent"], item["renewal_id"]
        assert block["puc"]["valid_for_days"] > 0 and block["ncb"]["checked_days_ago"] >= 0
        assert set(block) == {"kyc", "ncb", "puc"}  # statuses and day counts only: no ID, no free text
        assert block["kyc"] == {"status": "verified", "method": "ckyc"}
        assert set(block["ncb"]) == {"declaration", "verification", "verified_percent", "checked_days_ago"}
        assert set(block["puc"]) == {"valid_for_days"}
        rec = mock.rebase_item(copy.deepcopy(item), TODAY)
        results = checks.run_all(rec, item["policy"]["insurer_code"], today=TODAY)
        lapsed = item["_demo"]["scenario"] == "lapsed"
        assert [r.check for r in results if not r.ok] == (["break_in"] if lapsed else []), item["renewal_id"]


# ------------------------------------------------------------------ 2. the demo resets with the flag on


def _cast_states(conn: Any) -> dict[str, tuple[str, str]]:
    out = {}
    for item in conn.execute("SELECT owner_name, state, handled_by, record FROM renewals WHERE is_sample_history = 0"):
        wanted = (db.from_json(item["record"], {}).get("_demo") or {}).get("state_at_reset")
        out[item["owner_name"]] = (item["state"], wanted)
    return out


def test_the_demo_resets_with_the_flag_on_and_every_seeded_journey_completes(
    conn: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(checks.FLAG_ENV, "1")
    summary = seed.reset()
    assert summary["renewals"] == 60 and summary["cast"] == 12
    states = _cast_states(conn)
    assert all(state == wanted for state, wanted in states.values()), states
    issued = conn.execute("SELECT COUNT(*) FROM policies").fetchone()[0]
    monkeypatch.delenv(checks.FLAG_ENV)
    seed.reset()
    assert _cast_states(conn) == states  # the same book as with the flag off
    assert conn.execute("SELECT COUNT(*) FROM policies").fetchone()[0] == issued


def test_the_demo_reset_route_answers_200_with_the_flag_on(client: Any, conn: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(checks.FLAG_ENV, "1")
    seed.seed_if_empty()
    response = client.post("/api/demo/reset")
    assert response.status_code == 200, response.text
    assert response.json()["renewals"] == 60
