"""RR-168: four-layer Section II add-on campaign on WhatsApp."""

from __future__ import annotations

import json
from typing import Any

import pytest

from app import clock, db
from app.engine import addon_campaign
from app.engine.conversation import handle_inbound
from app.models import InboundMessage
from app.solutionai import list_inbox, whatsapp_in_mock_mode


def _tp_renewal(make_renewal, **overrides: Any) -> dict[str, Any]:
    policy = {
        "cover_type": "third_party",
        "insurer_code": "TATA_AIG",
        "addons": [],
        "idv": 0,
        "ncb_percent": 0,
        "premium_total": 6941,
    }
    policy.update(overrides.pop("policy", {}))
    vehicle = overrides.pop("vehicle", {})
    return make_renewal(policy=policy, vehicle=vehicle, **overrides)


def test_whatsapp_defaults_to_mock_mode() -> None:
    assert whatsapp_in_mock_mode() is True


def test_targets_are_third_party_only_of_issuing_insurer(conn, make_renewal) -> None:
    tp = _tp_renewal(make_renewal, renewal_id="V2-RNW-SII-T1")
    make_renewal(renewal_id="V2-RNW-SII-COMP")  # comprehensive default
    other = _tp_renewal(
        make_renewal,
        renewal_id="V2-RNW-SII-T2",
        policy={"insurer_code": "HDFC_ERGO", "cover_type": "third_party", "addons": [], "idv": 0, "ncb_percent": 0},
    )

    all_targets = addon_campaign.list_targets(conn)
    ids = {row["renewal_id"] for row in all_targets}
    assert tp["id"] in ids
    assert other["id"] in ids
    assert all(row["cover_type"] == "third_party" for row in all_targets)

    tata = addon_campaign.list_targets(conn, insurer_code="TATA_AIG")
    assert {row["renewal_id"] for row in tata} == {tp["id"]}
    assert tata[0]["premium_source"] == addon_campaign.PREMIUM_SOURCE
    assert tata[0]["premium_inr"] == addon_campaign.insurer_premium("TATA_AIG", "occupant")


def test_halley_refuses_when_insurer_premium_missing(conn, make_renewal, monkeypatch, tmp_path) -> None:
    path = tmp_path / "premiums.json"
    path.write_text(json.dumps({"cover_kinds": {"occupant": {"label": "x", "short_label": "x"}}, "by_insurer": {}}), encoding="utf-8")
    monkeypatch.setattr(addon_campaign, "PREMIUMS_PATH", path)
    renewal = _tp_renewal(make_renewal, renewal_id="V2-RNW-SII-NOPRICE")
    ok, reason = addon_campaign.eligible(conn, renewal)
    assert ok is False
    assert "does not invent" in reason or "No insurer" in reason


@pytest.mark.asyncio
async def test_yes_creates_solutionai_case_with_timestamp_and_insurer_premium(conn, make_renewal, client) -> None:
    renewal = _tp_renewal(make_renewal, renewal_id="V2-RNW-SII-YES")
    with db.transaction(conn):
        sent = addon_campaign.send_offer(conn, renewal["id"])
    assert sent["sent"] is True
    assert sent["whatsapp_mock_mode"] is True
    assert sent["premium_inr"] == addon_campaign.insurer_premium("TATA_AIG", "occupant")
    assert sent["premium_source"] == addon_campaign.PREMIUM_SOURCE

    clock.advance(minutes=1)
    await handle_inbound(renewal["id"], InboundMessage(kind="text", text="YES"))

    cases = list_inbox(conn)
    assert len(cases) == 1
    case = cases[0]
    assert case["endorsement_type"].startswith("Section II")
    assert case["premium_inr"] == sent["premium_inr"]
    assert case["premium_source"] == addon_campaign.PREMIUM_SOURCE
    assert case["effective_at"]
    assert case["created_at"]
    assert case["transport"] == "mock"

    offer = conn.execute(
        "SELECT status, endorsement_case_id, endorsement_effective_at, premium_inr FROM addon_campaign_offers WHERE renewal_id = ?",
        (renewal["id"],),
    ).fetchone()
    assert offer["status"] == "accepted"
    assert offer["endorsement_case_id"] == case["case_id"]
    assert offer["endorsement_effective_at"] == case["effective_at"]
    assert offer["premium_inr"] == sent["premium_inr"]

    body = client.get("/api/console/section-ii/inbox").json()
    assert body["count"] == 1
    assert body["cases"][0]["case_id"] == case["case_id"]
    assert body["whatsapp_mock_mode"] is True


@pytest.mark.asyncio
async def test_yes_tap_also_creates_case(conn, make_renewal) -> None:
    renewal = _tp_renewal(
        make_renewal,
        renewal_id="V2-RNW-SII-TAP",
        vehicle={"cubic_capacity": 110, "make": "Sample Motors", "model": "Sample Scooter", "registration_number": "XX00AB0099"},
    )
    with db.transaction(conn):
        sent = addon_campaign.send_offer(conn, renewal["id"])
    assert sent["cover_kind"] == "pillion"
    clock.advance(minutes=1)
    await handle_inbound(renewal["id"], InboundMessage(kind="button", id="section_ii:yes", text="Yes, add cover"))
    cases = list_inbox(conn)
    assert len(cases) == 1
    assert cases[0]["cover_kind"] == "pillion"
    assert cases[0]["premium_inr"] == addon_campaign.insurer_premium("TATA_AIG", "pillion")


def test_console_targets_and_send_api(conn, make_renewal, client) -> None:
    renewal = _tp_renewal(make_renewal, renewal_id="V2-RNW-SII-API")
    listed = client.get("/api/console/section-ii/targets?insurer_code=TATA_AIG").json()
    assert listed["whatsapp_mock_mode"] is True
    assert any(row["renewal_id"] == renewal["id"] for row in listed["targets"])

    result = client.post(
        "/api/console/section-ii/send",
        json={"insurer_code": "TATA_AIG", "renewal_ids": [renewal["id"]], "limit": 5},
    ).json()
    assert result["sent"] == 1
    assert result["whatsapp_mock_mode"] is True
    assert result["results"][0]["premium_source"] == addon_campaign.PREMIUM_SOURCE

    rules = client.get("/api/console/section-ii/rules").json()
    assert rules["confirmed_against_official_pdf"] is False
    assert rules["circular_ref"] == "IRDAI/CIR/MOT/10/2026"


def test_import_demo_targets_adds_tp_only_rows(conn) -> None:
    added = addon_campaign.import_demo_targets(conn)
    assert added == 3
    assert addon_campaign.import_demo_targets(conn) == 0
    targets = addon_campaign.list_targets(conn)
    assert len(targets) >= 3
    assert all(row["cover_type"] == "third_party" for row in targets)


def test_cloud_template_matches_offer_wording(conn, make_renewal) -> None:
    from app.channel.whatsapp_cloud import match_template

    renewal = _tp_renewal(make_renewal, renewal_id="V2-RNW-SII-TMPL")
    premium = addon_campaign.insurer_premium("TATA_AIG", "occupant")
    message = addon_campaign.build_offer_message(renewal, cover_kind="occupant", premium_inr=premium)
    spec, values = match_template(message)
    assert spec.source == "section_ii_offer"
    assert any("775" in value or "₹" in value for value in values)
