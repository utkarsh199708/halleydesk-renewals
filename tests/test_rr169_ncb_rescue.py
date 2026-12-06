"""RR-169: renewal rescue with No Claim Bonus countdown.

Acceptance covered here:

* days until NCB is lost and the rupee value at stake from the owner's own quote
* car vs two-wheeler windows are configurable (not hard-coded as confirmed IRDAI figures)
* break-in self-inspection / payment path when the bonus is still keepable
* outcome renewed / lapsed / recovered is tracked
* demo customer Kabir has 12 days left under the default car window
"""

from __future__ import annotations

import json
from datetime import date, timedelta

import pytest

from app import audit, clock, db
from app.channel.templates import format_date, render, rupees
from app.config import get_settings
from app.engine import reminders
from app.quotes import ncb_rescue, pricing, rules


def _kabir_record(**vehicle_overrides):
    """A Kabir-shaped lapsed record: 78 days after expiry → 12 days left under a 90-day car window."""
    today = clock.today()
    expiry = today - timedelta(days=78)
    vehicle = {
        "registration_number": "UP32DM0303",
        "make": "Tata",
        "model": "Punch",
        "variant": "Accomplished",
        "fuel": "Petrol",
        "cubic_capacity": 1199,
        "manufacture_year": 2021,
        "registration_date": "2021-11-14",
        "rto_code": "UP32",
        "ex_showroom_price": 900000,
        "vehicle_class": "car",
    }
    vehicle.update(vehicle_overrides)
    return {
        "renewal_id": "V2-RNW-000003",
        "policy": {
            "policy_number": "DEMO-BAJAJ_ALLIANZ-2025-100303",
            "insurer_code": "BAJAJ_ALLIANZ",
            "cover_type": "comprehensive",
            "start_date": (expiry.replace(year=expiry.year - 1) + timedelta(days=1)).isoformat(),
            "expiry_date": expiry.isoformat(),
            "idv": 500000,
            "ncb_percent": 35,
            "addons": ["roadside_assistance"],
            "claims_in_term": 0,
            "last_claim_month": None,
            "financier": None,
        },
        "vehicle": vehicle,
        "customer": {
            "customer_id": "V2-CUS-000003",
            "full_name": "Kabir Sampath",
            "mobile_e164": "+910000000103",
            "email": "kabir.sampath@example.com",
            "preferred_language": "en",
            "whatsapp_opt_in": True,
            "opt_in_at": "2021-11-14T11:00:00+05:30",
            "opt_in_source": "dealer sale form (sample)",
        },
        "dealer": {
            "dealer_code": "DLR-G41",
            "dealer_name": "Demo Auto Group (sample dealer)",
            "city": "Lucknow and Ghaziabad",
            "brand_tier": "passenger",
            "workshop_cashless_insurers": ["BAJAJ_ALLIANZ", "SBI_GENERAL"],
        },
        "kyc": {"status": "on_record"},
    }


def test_windows_file_defaults_are_configurable_placeholders():
    windows = ncb_rescue.load_windows()
    assert windows["car"] == 90 and windows["two_wheeler"] == 120
    data = json.loads(ncb_rescue.WINDOWS_PATH.read_text(encoding="utf-8"))
    assert data.get("confirmed_against_irdai") is False


def test_car_and_two_wheeler_windows_are_env_configurable(monkeypatch, renewal_record):
    monkeypatch.setenv("RENEWALS_NCB_GRACE_DAYS_CAR", "45")
    monkeypatch.setenv("RENEWALS_NCB_GRACE_DAYS_TWO_WHEELER", "150")
    settings = get_settings()
    assert settings.ncb_grace_days_car == 45
    assert settings.ncb_grace_days_two_wheeler == 150
    assert settings.ncb_grace_days == 45  # legacy alias

    car = renewal_record(vehicle={"vehicle_class": "car"})
    bike = renewal_record(
        vehicle={
            "make": "Honda",
            "model": "Activa",
            "variant": "6G",
            "fuel": "Petrol",
            "cubic_capacity": 110,
            "ex_showroom_price": 78000,
            "vehicle_class": "two_wheeler",
        }
    )
    assert ncb_rescue.grace_days_for(car) == 45
    assert ncb_rescue.grace_days_for(bike) == 150


def test_demo_customer_has_twelve_days_until_ncb_loss_and_rupee_stake():
    record = _kabir_record()
    view = ncb_rescue.facts(record)
    assert view["days_until_ncb_loss"] == 12
    assert view["still_keepable"] is True
    assert view["ncb_percent"] == 35
    assert view["vehicle_class"] == "car"
    assert view["grace_days"] == 90
    assert view["ncb_rupees_at_stake"] > 0
    # Stake matches the current insurer's quote discount.
    quotes = pricing.price_renewal(record)
    current = next(q for q in quotes.quotes if q.is_current_insurer)
    assert view["ncb_rupees_at_stake"] == current.premium.ncb_discount


def test_lapsed_template_states_countdown_and_stake(make_renewal):
    record = _kabir_record()
    renewal = make_renewal(
        owner_name="Kabir Sampath",
        owner_first_name="Kabir",
        expiry_date=record["policy"]["expiry_date"],
        record=record,
        reminders_sent=5,
        state="reminded",
    )
    params = ncb_rescue.reminder_params(record)
    message = render("renewal_lapsed", renewal, **params)
    assert "You have 12 days left to keep your 35% No Claim Bonus" in message.text
    assert "on your renewal quote" in message.text
    assert rupees(params["ncb_rupees_at_stake"]) in message.text
    assert format_date(date.fromisoformat(record["policy"]["expiry_date"])) in message.text


def test_rr142_last_week_does_not_claim_ncb_kept_when_already_lost(make_renewal, renewal_record):
    """An owner whose bonus is already gone must not be told it is kept if they renew in time."""
    record = renewal_record(policy={"ncb_percent": 0, "claims_in_term": 1, "last_claim_month": "2026-03"})
    renewal = make_renewal(record=record)
    params = ncb_rescue.reminder_params(record, countdown=False)
    text = render("renewal_last_week", renewal, days_left=7, **params).text
    assert "No Claim Bonus is kept" not in text
    assert "ends on" in text and "in 7 days" in text


def test_outcomes_renewed_recovered_lapsed(renewal_record):
    today = clock.today()
    running = renewal_record(policy={"expiry_date": (today + timedelta(days=10)).isoformat(), "ncb_percent": 25})
    assert ncb_rescue.classify_outcome(running, state="issued", was_lapsed_at_issue=False) == "renewed"
    assert ncb_rescue.classify_outcome(running, state="due") == "at_risk"

    lapsed_keepable = renewal_record(policy={"expiry_date": (today - timedelta(days=10)).isoformat(), "ncb_percent": 25})
    assert ncb_rescue.still_keepable(lapsed_keepable)
    assert ncb_rescue.classify_outcome(lapsed_keepable, state="issued", was_lapsed_at_issue=True) == "recovered"
    assert ncb_rescue.classify_outcome(lapsed_keepable, state="reminded") == "at_risk"

    lost = renewal_record(policy={"expiry_date": (today - timedelta(days=100)).isoformat(), "ncb_percent": 25})
    assert ncb_rescue.classify_outcome(lost, state="reminded") == "lapsed"


def test_on_time_issued_is_renewed_not_recovered_after_expiry(renewal_record):
    """Without was_lapsed_at_issue, do not infer recovered just because expiry is in the past."""
    today = clock.today()
    on_time = renewal_record(policy={"expiry_date": (today - timedelta(days=20)).isoformat(), "ncb_percent": 25})
    assert ncb_rescue.classify_outcome(on_time, state="issued") == "renewed"
    assert ncb_rescue.classify_outcome(on_time, state="paid") == "renewed"


def test_issue_after_ncb_window_is_renewed_not_recovered(conn, make_renewal, renewal_record):
    """A late issue after the grace window does not count as an NCB recovery."""
    today = clock.today()
    record = renewal_record(policy={"expiry_date": (today - timedelta(days=100)).isoformat(), "ncb_percent": 25})
    assert ncb_rescue.still_keepable(record) is False
    renewal = make_renewal(
        expiry_date=record["policy"]["expiry_date"],
        record=record,
        state="payment_pending",
        reminders_sent=5,
    )
    with db.transaction(conn):
        outcome = ncb_rescue.record_issue_outcome(conn, renewal["id"], record, was_lapsed=True)
    assert outcome == "renewed"
    assert ncb_rescue.classify_outcome(record, state="issued", was_lapsed_at_issue=True) == "renewed"


def test_rupee_stake_uses_current_insurer_only(renewal_record):
    """Missing / non-positive current-insurer discount must not fall back to another insurer."""
    from app.models import PremiumBreakdown, Quote, QuoteSet

    today = clock.today()
    record = renewal_record(policy={"expiry_date": (today + timedelta(days=10)).isoformat(), "ncb_percent": 25})
    quotes = QuoteSet(
        cover_type="comprehensive",
        idv=500000,
        ncb_percent=25,
        quotes=[
            Quote(
                insurer_code="OTHER",
                insurer_name="Other",
                cover_type="comprehensive",
                idv=500000,
                ncb_percent=25,
                premium=PremiumBreakdown(
                    own_damage=10000, ncb_discount=9999, addons=0, third_party=2000, gst=0
                ),
                is_current_insurer=False,
            ),
            Quote(
                insurer_code=record["policy"]["insurer_code"],
                insurer_name="Current",
                cover_type="comprehensive",
                idv=500000,
                ncb_percent=25,
                premium=PremiumBreakdown(
                    own_damage=10000, ncb_discount=0, addons=0, third_party=2000, gst=0
                ),
                is_current_insurer=True,
            ),
        ],
    )
    assert ncb_rescue.rupee_stake(record, quotes) == 0


def test_last_week_reminder_params_match_cloud_countdown(make_renewal, renewal_record):
    """In-force last-week with keepable NCB must carry days_left_for_bonus so Cloud can match."""
    from app.channel import whatsapp_cloud as wc

    today = clock.today()
    record = renewal_record(policy={"expiry_date": (today + timedelta(days=7)).isoformat(), "ncb_percent": 35})
    renewal = make_renewal(
        expiry_date=record["policy"]["expiry_date"],
        record=record,
        state="due",
        reminders_sent=2,
    )
    params = ncb_rescue.reminder_params(record)
    assert "days_left_for_bonus" in params
    assert params["ncb_rupees_at_stake"] > 0
    message = render("renewal_last_week", renewal, days_left=7, **params)
    assert "left to keep your 35% No Claim Bonus" in message.text
    assert "on your renewal quote" in message.text
    # Grace sentence must not carry a grafted stake clause.
    assert "within 90 days of expiry (about" not in message.text
    spec, values = wc.match_template(message)
    assert spec.name == "renewal_last_week_countdown"
    assert spec.fill(values) == message.text


def test_zero_stake_defaults_to_grace_cloud_match(make_renewal, renewal_record, monkeypatch):
    """Keepable NCB with no positive stake falls back to grace wording so Cloud can still send."""
    from app.channel import whatsapp_cloud as wc

    today = clock.today()
    record = renewal_record(policy={"expiry_date": (today + timedelta(days=7)).isoformat(), "ncb_percent": 35})
    renewal = make_renewal(
        expiry_date=record["policy"]["expiry_date"],
        record=record,
        state="due",
        reminders_sent=2,
    )
    monkeypatch.setattr(ncb_rescue, "rupee_stake", lambda *a, **k: 0)
    params = ncb_rescue.reminder_params(record)
    assert params["ncb_rupees_at_stake"] == 0
    assert "days_left_for_bonus" not in params
    message = render("renewal_last_week", renewal, days_left=7, **params)
    assert "within 90 days of expiry" in message.text
    assert "on your renewal quote" not in message.text
    spec, values = wc.match_template(message)
    assert spec.name == "renewal_last_week"
    assert spec.fill(values) == message.text


def test_zero_stake_explicit_countdown_matches_no_stake_cloud(make_renewal, renewal_record, monkeypatch):
    """Explicit countdown with zero stake uses the no-stake Cloud variant."""
    from app.channel import whatsapp_cloud as wc

    today = clock.today()
    record = renewal_record(policy={"expiry_date": (today + timedelta(days=7)).isoformat(), "ncb_percent": 35})
    renewal = make_renewal(
        expiry_date=record["policy"]["expiry_date"],
        record=record,
        state="due",
        reminders_sent=2,
    )
    monkeypatch.setattr(ncb_rescue, "rupee_stake", lambda *a, **k: 0)
    params = ncb_rescue.reminder_params(record, countdown=True)
    assert params["ncb_rupees_at_stake"] == 0
    assert params["days_left_for_bonus"] > 0
    message = render("renewal_last_week", renewal, days_left=7, **params)
    assert "left to keep your 35% No Claim Bonus" in message.text
    assert "on your renewal quote" not in message.text
    spec, values = wc.match_template(message)
    assert spec.name == "renewal_last_week_countdown_no_stake"
    assert spec.fill(values) == message.text


def test_rescue_path_allows_prices_while_ncb_keepable(conn, make_renewal):
    """RR-169: within the NCB window, a lapsed owner is not handed off (payment path stays open)."""
    from app.engine import handlers
    from tests.test_engine import StubAssistant  # noqa: F401 — imported for side-effect registry in some suites

    record = _kabir_record()
    renewal = make_renewal(
        owner_name="Kabir Sampath",
        owner_first_name="Kabir",
        expiry_date=record["policy"]["expiry_date"],
        record=record,
        state="reminded",
        reminders_sent=5,
    )
    row = dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal["id"],)).fetchone())
    assert handlers._hand_off_if_lapsed(conn, row) is False


@pytest.mark.asyncio
async def test_break_in_link_offered_when_preissue_checks_on(conn, make_renewal, monkeypatch):
    monkeypatch.setenv("RENEWALS_PREISSUE_CHECKS", "1")
    from app.engine.conversation import handle_inbound
    from app.engine.reminders import send_reminder
    from app.policy import checks as preissue
    from app.policy import checks_data
    from tests.test_engine import StubAssistant, tap

    record = _kabir_record()
    assert preissue.check_break_in(record).ok is False
    renewal = make_renewal(
        owner_name="Kabir Sampath",
        owner_first_name="Kabir",
        expiry_date=record["policy"]["expiry_date"],
        record=record,
        state="due",
        reminders_sent=4,  # next send is the lapsed template
    )
    sent_reminder = send_reminder(renewal["id"], "operator")
    assert sent_reminder.sent and sent_reminder.template_name == "renewal_lapsed"
    sent = await handle_inbound(renewal["id"], tap("see_options"), assistant=StubAssistant())
    links = [m for m in sent if m.get("kind") == "link_button"]
    assert len(links) == 1
    assert links[0]["body"]["link_url"].startswith(checks_data.DEFAULT_INSPECTION_LINK_BASE + "/")
    assert "inspection" in links[0]["body"]["text"].lower()


def test_issue_records_recovered_outcome(conn, make_renewal):
    record = _kabir_record()
    renewal = make_renewal(
        owner_name="Kabir Sampath",
        owner_first_name="Kabir",
        expiry_date=record["policy"]["expiry_date"],
        record=record,
        state="payment_pending",
        reminders_sent=5,
    )
    with db.transaction(conn):
        outcome = ncb_rescue.record_issue_outcome(conn, renewal["id"], record, was_lapsed=True)
    assert outcome == "recovered"
    rows = audit.list(conn, renewal["id"], action=ncb_rescue.AUDIT_ACTION)
    assert rows and rows[0]["detail"]["outcome"] == "recovered"


def test_console_detail_exposes_ncb_rescue(client, make_renewal):
    record = _kabir_record()
    renewal = make_renewal(
        owner_name="Kabir Sampath",
        owner_first_name="Kabir",
        expiry_date=record["policy"]["expiry_date"],
        record=record,
        state="reminded",
        reminders_sent=5,
    )
    response = client.get(f"/api/console/renewals/{renewal['id']}")
    assert response.status_code == 200
    view = response.json()["ncb_rescue"]
    assert view["days_until_ncb_loss"] == 12
    assert view["ncb_rupees_at_stake"] > 0
    assert view["outcome"] == "at_risk"
    assert view["windows_confirmed_against_irdai"] is False


def test_seeded_kabir_matches_demo_moment(conn):
    from app import seed

    seed.reset()
    row = conn.execute("SELECT * FROM renewals WHERE owner_name = ?", ("Kabir Sampath",)).fetchone()
    assert row is not None
    record = db.from_json(row["record"], {})
    view = ncb_rescue.facts(record, state=row["state"])
    assert view["days_until_ncb_loss"] == 12
    assert view["ncb_rupees_at_stake"] > 0
    # The last reminder on the cast is the lapsed template with the countdown.
    last = conn.execute(
        "SELECT body, template_name FROM messages WHERE renewal_id = ? AND direction = 'out' ORDER BY id DESC LIMIT 1",
        (row["id"],),
    ).fetchone()
    assert last["template_name"] == "renewal_lapsed"
    body = db.from_json(last["body"], {})
    assert "12 days left to keep your 35% No Claim Bonus" in body.get("text", "")


def test_reminder_preview_for_lapsed_includes_countdown(make_renewal):
    record = _kabir_record()
    renewal = make_renewal(
        owner_name="Kabir Sampath",
        owner_first_name="Kabir",
        expiry_date=record["policy"]["expiry_date"],
        record=record,
        state="reminded",
        reminders_sent=4,  # next step is the lapsed template
    )
    preview = reminders.preview(renewal)
    assert preview is not None
    assert preview["template_name"] == "renewal_lapsed"
    assert "12 days left" in preview["text"]
    assert "No Claim Bonus" in preview["text"]


def test_two_wheeler_uses_longer_default_window(renewal_record):
    today = clock.today()
    bike = renewal_record(
        policy={"expiry_date": (today - timedelta(days=100)).isoformat(), "ncb_percent": 25},
        vehicle={
            "make": "Honda",
            "model": "Activa",
            "variant": "6G",
            "fuel": "Petrol",
            "cubic_capacity": 110,
            "ex_showroom_price": 78000,
            "vehicle_class": "two_wheeler",
        },
    )
    assert ncb_rescue.grace_days_for(bike) == 120
    assert ncb_rescue.days_until_ncb_loss(bike) == 20
    assert rules.renewal_ncb(bike) > 0  # still keepable on the two-wheeler window
    car = renewal_record(policy={"expiry_date": (today - timedelta(days=100)).isoformat(), "ncb_percent": 25})
    assert ncb_rescue.grace_days_for(car) == 90
    assert rules.renewal_ncb(car) == 0  # past the car window
