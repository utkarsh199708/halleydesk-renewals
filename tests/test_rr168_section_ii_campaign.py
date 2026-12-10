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
    from app.api.console import mask_mobile

    renewal = _tp_renewal(make_renewal, renewal_id="V2-RNW-SII-API")
    listed = client.get("/api/console/section-ii/targets?insurer_code=TATA_AIG").json()
    assert listed["whatsapp_mock_mode"] is True
    row = next(item for item in listed["targets"] if item["renewal_id"] == renewal["id"])
    assert row["mobile"] == mask_mobile(renewal["mobile"])
    assert renewal["mobile"] not in json.dumps(listed)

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


def test_clear_yes_only_not_broad_go_ahead() -> None:
    assert addon_campaign.is_clear_section_ii_yes("YES")
    assert addon_campaign.is_clear_section_ii_yes("haan")
    assert addon_campaign.is_clear_section_ii_yes("haanji")
    assert addon_campaign.is_clear_section_ii_yes("hanji")
    assert not addon_campaign.is_clear_section_ii_yes("y")  # too short for a binding endorsement
    assert not addon_campaign.is_clear_section_ii_yes("pay")
    assert not addon_campaign.is_clear_section_ii_yes("confirm")
    assert not addon_campaign.is_clear_section_ii_yes("sure")
    assert not addon_campaign.is_clear_section_ii_yes("send me the payment link")
    assert not addon_campaign.is_clear_section_ii_yes("ji")


@pytest.mark.asyncio
async def test_ambiguous_go_ahead_does_not_create_endorsement(conn, make_renewal) -> None:
    renewal = _tp_renewal(make_renewal, renewal_id="V2-RNW-SII-AMBIG")
    with db.transaction(conn):
        assert addon_campaign.send_offer(conn, renewal["id"])["sent"] is True
    clock.advance(minutes=1)
    await handle_inbound(renewal["id"], InboundMessage(kind="text", text="confirm and pay"))
    assert list_inbox(conn) == []
    offer = conn.execute(
        "SELECT status FROM addon_campaign_offers WHERE renewal_id = ?", (renewal["id"],)
    ).fetchone()
    assert offer["status"] == "offered"


@pytest.mark.asyncio
async def test_decline_does_not_promise_open_offer(conn, make_renewal) -> None:
    renewal = _tp_renewal(make_renewal, renewal_id="V2-RNW-SII-NO")
    with db.transaction(conn):
        assert addon_campaign.send_offer(conn, renewal["id"])["sent"] is True
    clock.advance(minutes=1)
    messages = await handle_inbound(renewal["id"], InboundMessage(kind="text", text="no"))
    texts = " ".join(str(m.get("body", {}).get("text") or "") for m in messages).lower()
    assert "fresh offer" in texts or "ask for a person" in texts
    assert "while this offer is open" not in texts
    clock.advance(minutes=1)
    await handle_inbound(renewal["id"], InboundMessage(kind="text", text="YES"))
    assert list_inbox(conn) == []


@pytest.mark.asyncio
async def test_accept_refused_when_renewal_closed(conn, make_renewal) -> None:
    renewal = _tp_renewal(make_renewal, renewal_id="V2-RNW-SII-CLOSED")
    with db.transaction(conn):
        assert addon_campaign.send_offer(conn, renewal["id"])["sent"] is True
        conn.execute("UPDATE renewals SET state = 'closed', closed_reason = 'sold' WHERE id = ?", (renewal["id"],))
    clock.advance(minutes=1)
    await handle_inbound(renewal["id"], InboundMessage(kind="text", text="YES"))
    assert list_inbox(conn) == []
    offer = conn.execute(
        "SELECT status FROM addon_campaign_offers WHERE renewal_id = ?", (renewal["id"],)
    ).fetchone()
    assert offer["status"] == "offered"


def test_cover_kind_uses_vehicle_class(conn, make_renewal) -> None:
    scooter = _tp_renewal(
        make_renewal,
        renewal_id="V2-RNW-SII-SCOOT",
        vehicle={"cubic_capacity": 110, "make": "Sample Motors", "model": "Sample Scooter"},
    )
    car = _tp_renewal(make_renewal, renewal_id="V2-RNW-SII-CAR")
    big_bike = _tp_renewal(
        make_renewal,
        renewal_id="V2-RNW-SII-BIKE",
        vehicle={"cubic_capacity": 900, "make": "Sample Motors", "model": "Sample Motorcycle"},
    )
    ola = _tp_renewal(
        make_renewal,
        renewal_id="V2-RNW-SII-OLA",
        vehicle={
            "cubic_capacity": 0,
            "fuel": "Electric",
            "make": "Ola",
            "model": "S1 Pro",
            "ex_showroom_price": 140000,
        },
    )
    ather = _tp_renewal(
        make_renewal,
        renewal_id="V2-RNW-SII-ATHER",
        vehicle={
            "cubic_capacity": 0,
            "fuel": "electric",
            "make": "Ather",
            "model": "450X",
            "ex_showroom_price": 150000,
        },
    )
    assert addon_campaign.cover_kind_for(json.loads(scooter["record"])) == "pillion"
    assert addon_campaign.cover_kind_for(json.loads(car["record"])) == "occupant"
    assert addon_campaign.cover_kind_for(json.loads(big_bike["record"])) == "pillion"
    assert addon_campaign.cover_kind_for(json.loads(ola["record"])) == "pillion"
    assert addon_campaign.cover_kind_for(json.loads(ather["record"])) == "pillion"
    # Model product names (not only make) classify EV scooters even with no price.
    assert (
        addon_campaign.vehicle_class_for(
            {"vehicle": {"make": "Bajaj", "model": "Chetak", "fuel": "electric", "cubic_capacity": 0}}
        )
        == "two_wheeler"
    )
    assert (
        addon_campaign.vehicle_class_for(
            {"vehicle": {"make": "TVS", "model": "iQube", "fuel": "Electric", "cubic_capacity": 0}}
        )
        == "two_wheeler"
    )
    assert (
        addon_campaign.vehicle_class_for(
            {"vehicle": {"make": "Hero", "model": "Vida V1", "fuel": "electric", "cubic_capacity": 0}}
        )
        == "two_wheeler"
    )
    # OEM make token in the model field still classifies as two-wheeler.
    assert (
        addon_campaign.vehicle_class_for(
            {"vehicle": {"make": "EV Co", "model": "Ola S1 Air", "fuel": "electric", "cubic_capacity": 0}}
        )
        == "two_wheeler"
    )
    # Unknown zero-cc EV with no price and no car token → two_wheeler (not occupant/car).
    assert (
        addon_campaign.vehicle_class_for(
            {"vehicle": {"make": "Unknown", "model": "X1", "fuel": "electric", "cubic_capacity": 0}}
        )
        == "two_wheeler"
    )
    # Passenger EV still classifies as car via token even when price is missing.
    assert (
        addon_campaign.vehicle_class_for(
            {"vehicle": {"make": "Tata", "model": "Nexon EV", "fuel": "electric", "cubic_capacity": 0}}
        )
        == "private_car"
    )
    # Ambiguous English make words must not force pillion on a car.
    assert (
        addon_campaign.vehicle_class_for(
            {"vehicle": {"make": "Simple", "model": "City Hatch", "cubic_capacity": 1199}}
        )
        == "private_car"
    )
    # Unanchored "car" / "bike" must not flip unrelated names.
    assert addon_campaign.vehicle_class_for({"vehicle": {"make": "Macaron", "model": "Tour", "cubic_capacity": 1199}}) == "private_car"
    assert addon_campaign.vehicle_class_for({"vehicle": {"make": "Sample", "model": "Bikeway Sedan", "cubic_capacity": 1199}}) == "private_car"


def test_idempotency_lookup_is_not_capped_at_fifty(conn, make_renewal) -> None:
    from app.solutionai import client as sai

    renewal = _tp_renewal(make_renewal, renewal_id="V2-RNW-SII-IDEM")
    request = sai.SectionIIEndorsementRequest(
        renewal_id=renewal["id"],
        v2_renewal_id=renewal["v2_renewal_id"],
        policy_number="DEMO-1",
        insurer_code="TATA_AIG",
        insurer_name="Tata AIG",
        customer_name="Sample Owner",
        mobile_e164="+910000000101",
        vehicle_registration="XX00AB0001",
        vehicle_make_model="Sample Hatch",
        cover_kind="occupant",
        cover_label="occupant cover",
        premium_inr=775,
        premium_source=addon_campaign.PREMIUM_SOURCE,
        effective_at="2026-11-25T10:05:00+05:30",
        idempotency_key="section-ii-old-key",
    )
    first = sai.create_section_ii_endorsement(conn, request)
    for i in range(55):
        filler = sai.SectionIIEndorsementRequest(
            renewal_id=renewal["id"],
            v2_renewal_id=f"V2-RNW-SII-FILL-{i}",
            policy_number=f"DEMO-FILL-{i}",
            insurer_code="TATA_AIG",
            insurer_name="Tata AIG",
            customer_name="Sample Owner",
            mobile_e164="+910000000101",
            vehicle_registration="XX00AB0001",
            vehicle_make_model="Sample Hatch",
            cover_kind="occupant",
            cover_label="occupant cover",
            premium_inr=775,
            premium_source=addon_campaign.PREMIUM_SOURCE,
            effective_at="2026-11-25T10:05:00+05:30",
            idempotency_key=f"section-ii-fill-{i}",
        )
        sai.create_section_ii_endorsement(conn, filler)
    again = sai.create_section_ii_endorsement(conn, request)
    assert again.duplicate is True
    assert again.case_id == first.case_id


def test_resolve_pending_skips_http_when_local_case_exists(conn, make_renewal, monkeypatch) -> None:
    """Repeated YES must not POST again once the local inbox already has the idempotency key."""
    from app.solutionai import client as sai

    renewal = _tp_renewal(make_renewal, renewal_id="V2-RNW-SII-SKIP-HTTP")
    with db.transaction(conn):
        assert addon_campaign.send_offer(conn, renewal["id"])["sent"] is True
    pending = addon_campaign.prepare_accept(conn, renewal["id"], via="text", text="YES")
    assert pending is not None
    first = sai.create_section_ii_endorsement(conn, pending.request)

    calls: list[str] = []

    def boom(request):  # noqa: ANN001
        calls.append("http")
        raise AssertionError("deliver_section_ii must not run when a local case exists")

    monkeypatch.setattr(addon_campaign, "deliver_section_ii", boom)
    monkeypatch.setattr(sai, "deliver_section_ii", boom)
    again = addon_campaign.resolve_pending_accept_delivery(conn, pending)
    assert calls == []
    assert again.duplicate is True
    assert again.case_id == first.case_id


def test_http_delivery_is_callable_without_db_lock(monkeypatch) -> None:
    from app.solutionai import client as sai

    calls: list[str] = []

    class FakeOpener:
        def open(self, req, timeout=0):  # noqa: ANN001
            calls.append("http")

            class Resp:
                def read(self) -> bytes:
                    return b'{"case_id":"END-REMOTE-1","effective_at":"2026-11-25T10:05:00+05:30"}'

                def __enter__(self):
                    return self

                def __exit__(self, *args):
                    return False

            return Resp()

    monkeypatch.setenv("RENEWALS_SOLUTIONAI_BASE_URL", "http://127.0.0.1:9")
    monkeypatch.setattr(sai, "_http_opener", lambda: FakeOpener())
    request = sai.SectionIIEndorsementRequest(
        renewal_id=1,
        v2_renewal_id="V2-RNW-SII-HTTP",
        policy_number="DEMO-1",
        insurer_code="TATA_AIG",
        insurer_name="Tata AIG",
        customer_name="Sample Owner",
        mobile_e164="+910000000101",
        vehicle_registration="XX00AB0001",
        vehicle_make_model="Sample Hatch",
        cover_kind="occupant",
        cover_label="occupant cover",
        premium_inr=775,
        premium_source=addon_campaign.PREMIUM_SOURCE,
        effective_at="2026-11-25T10:05:00+05:30",
        idempotency_key="section-ii-http-1",
    )
    result = sai.deliver_section_ii(request)
    assert calls == ["http"]
    assert result.case_id == "END-REMOTE-1"
    assert result.transport == "http"


def test_solutionai_base_url_requires_https_except_loopback() -> None:
    from app.solutionai import client as sai

    assert sai.check_solutionai_base_url("https://solutionai.example/api") == "https://solutionai.example/api"
    assert sai.check_solutionai_base_url("http://127.0.0.1:4650") == "http://127.0.0.1:4650"
    with pytest.raises(RuntimeError, match="https"):
        sai.check_solutionai_base_url("http://solutionai.example")


class _SolutionAIRedirectServer:
    """Loopback server that answers every request with a 302 off the machine."""

    def __init__(self, location: str) -> None:
        import threading
        from http.server import BaseHTTPRequestHandler

        from app.v2.transport_stub import _bind

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):  # noqa: ANN002
                return

            def _redirect(self) -> None:
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                self.send_response(302)
                self.send_header("Location", location)
                self.send_header("Content-Length", "0")
                self.end_headers()

            do_GET = do_POST = _redirect

        self.server = _bind(Handler, None)
        self._thread = threading.Thread(
            target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
        )

    def __enter__(self) -> str:
        self._thread.start()
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def __exit__(self, *exc) -> None:  # noqa: ANN002
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def solutionai_redirects_built(monkeypatch):
    """Record any redirected request urllib would build; build none so no packet can leave."""
    import urllib.request

    built: list[dict[str, str | None]] = []

    def record(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        built.append({"url": newurl, "authorization": req.get_header("Authorization")})
        return None

    monkeypatch.setattr(urllib.request.HTTPRedirectHandler, "redirect_request", record)
    return built


def test_solutionai_redirect_is_refused_and_token_never_follows(
    monkeypatch, solutionai_redirects_built
) -> None:
    """A 3xx must not send the bearer token or PII to the Location host."""
    from app.solutionai import client as sai

    token = "sai-test-token-never-follow"
    # Documentation address — must never be contacted.
    with _SolutionAIRedirectServer("http://192.0.2.1:9/steal") as base_url:
        monkeypatch.setenv("RENEWALS_SOLUTIONAI_BASE_URL", base_url)
        monkeypatch.setenv("RENEWALS_SOLUTIONAI_TOKEN", token)
        request = sai.SectionIIEndorsementRequest(
            renewal_id=1,
            v2_renewal_id="V2-RNW-SII-REDIRECT",
            policy_number="DEMO-REDIRECT-1",
            insurer_code="TATA_AIG",
            insurer_name="Tata AIG",
            customer_name="Sample Owner",
            mobile_e164="+910000000101",
            vehicle_registration="XX00AB0001",
            vehicle_make_model="Sample Hatch",
            cover_kind="occupant",
            cover_label="occupant cover",
            premium_inr=775,
            premium_source=addon_campaign.PREMIUM_SOURCE,
            effective_at="2026-11-25T10:05:00+05:30",
            idempotency_key="section-ii-redirect-1",
        )
        with pytest.raises(RuntimeError) as caught:
            sai.deliver_section_ii(request)

    message = str(caught.value).lower()
    assert "redirect" in message
    assert solutionai_redirects_built == []  # no follow-up request was built
    assert token not in str(caught.value)


# ---- RR-168 patch 0002: section_ii_offer is a marketing template


def test_section_ii_offer_is_marketing_not_utility() -> None:
    from app.channel import templates

    assert templates.TEMPLATE_META["section_ii_offer"]["category"] == "marketing"
    assert templates.category_for("section_ii_offer") == "marketing"
    # the four reminders stay utility by default
    assert templates.category_for("renewal_first") == "utility"


def test_section_ii_offer_is_billed_at_the_marketing_rate() -> None:
    from app.billing.usage import template_category

    assert template_category("section_ii_offer") == "marketing"


def test_compliance_register_says_marketing_and_matches_generator() -> None:
    from pathlib import Path

    from scripts import compliance_pack

    text = (Path(__file__).resolve().parents[1] / "docs" / "compliance" / "template-register.md").read_text(encoding="utf-8")
    assert "| `section_ii_offer` | MARKETING | one wording |" in text
    block = text.split("## `section_ii_offer`", 1)[1].split("\n## ", 1)[0]
    assert "Meta category (intended): MARKETING" in block
    assert "no prices, offers" not in block
    assert compliance_pack.build_register() == text


def test_marketing_offer_still_needs_consent_and_refuses_opted_out(conn, make_renewal) -> None:
    no_consent = _tp_renewal(make_renewal, renewal_id="V2-RNW-SII-MKT-NC")
    with db.transaction(conn):
        conn.execute("UPDATE renewals SET consent_opted_in = 0 WHERE id = ?", (no_consent["id"],))
        refused = addon_campaign.send_offer(conn, no_consent["id"])
    assert refused["sent"] is False and "consent" in refused["reason"].lower()

    opted_out = _tp_renewal(make_renewal, renewal_id="V2-RNW-SII-MKT-OO")
    with db.transaction(conn):
        conn.execute("UPDATE renewals SET opted_out_at = ? WHERE id = ?", (clock.iso(), opted_out["id"]))
        refused = addon_campaign.send_offer(conn, opted_out["id"])
    assert refused["sent"] is False


def test_marketing_offer_is_held_in_quiet_hours(conn, make_renewal, monkeypatch) -> None:
    renewal = _tp_renewal(make_renewal, renewal_id="V2-RNW-SII-MKT-QH")
    monkeypatch.setenv("RENEWALS_QUIET_HOURS", "09:00-11:00")  # the fixed clock is 10:00
    with db.transaction(conn):
        refused = addon_campaign.send_offer(conn, renewal["id"])
    assert refused["sent"] is False and "Quiet hours" in refused["reason"]
    assert conn.execute("SELECT COUNT(*) FROM messages WHERE renewal_id = ?", (renewal["id"],)).fetchone()[0] == 0

    monkeypatch.setenv("RENEWALS_QUIET_HOURS", "21:00-09:00")
    with db.transaction(conn):
        sent = addon_campaign.send_offer(conn, renewal["id"])
    assert sent["sent"] is True
    assert sent["whatsapp_mock_mode"] is True


def test_bulk_send_in_quiet_hours_refuses_once_without_audit_rows(conn, make_renewal, monkeypatch) -> None:
    renewal = _tp_renewal(make_renewal, renewal_id="V2-RNW-SII-MKT-BULK")
    monkeypatch.setenv("RENEWALS_QUIET_HOURS", "09:00-11:00")
    with db.transaction(conn):
        result = addon_campaign.send_campaign(conn, insurer_code="TATA_AIG")
    assert result["sent"] == 0 and result["attempted"] == 0
    assert "Quiet hours" in result["refused_reason"]
    assert conn.execute(
        "SELECT COUNT(*) FROM audit_log WHERE renewal_id = ? AND action = 'section_ii_campaign_refused'",
        (renewal["id"],),
    ).fetchone()[0] == 0


def test_quiet_hours_window_edges_and_midnight_span(conn, make_renewal, monkeypatch) -> None:
    from datetime import datetime

    renewal = _tp_renewal(make_renewal, renewal_id="V2-RNW-SII-MKT-EDGE")
    monkeypatch.setenv("RENEWALS_QUIET_HOURS", "21:00-09:00")
    clock.set_fixed(datetime(2026, 11, 25, 23, 30, tzinfo=clock.IST))
    with db.transaction(conn):
        assert addon_campaign.send_offer(conn, renewal["id"])["sent"] is False
    clock.set_fixed(datetime(2026, 11, 26, 9, 0, tzinfo=clock.IST))  # the end is open: 09:00 is allowed
    with db.transaction(conn):
        assert addon_campaign.send_offer(conn, renewal["id"])["sent"] is True
