"""RR-178: import an OEM driving score and show the eligible own-damage benefit in the renewal journey.

Gated behind RENEWALS_CONNECTED_CAR_SCORE (default off). Discount ranges come only from
app/data/connected_car_programme.json. Without RENEWALS_OEM_DATA_AGREEMENT, owner-facing copy is
labelled as a mocked OEM import. No live OEM API is called.
"""

from __future__ import annotations

import copy
from datetime import date, timedelta
from typing import Any

import pytest

from app.channel import templates
from app.engine import cards
from app.policy import connected_car
from app.quotes import pricing

TODAY = date(2026, 12, 6)


def _record(*, score: int = 82, expires_in_days: int = 30, top_level: bool = False, **extra: Any) -> dict[str, Any]:
    expiry = TODAY + timedelta(days=expires_in_days)
    block = {
        "oem": "Demo OEM connected programme (sample)",
        "programme_id": "demo-oem-payd-phyd-2026",
        "driving_score": score,
        "score_as_of": (TODAY - timedelta(days=3)).isoformat(),
        "source": "mock_oem_import",
        **extra,
    }
    base = {
        "renewal_id": "V2-RNW-000001",
        "policy": {
            "policy_number": "DEMO-HDFC_ERGO-2025-100101",
            "insurer_code": "HDFC_ERGO",
            "cover_type": "comprehensive",
            "start_date": (expiry - timedelta(days=364)).isoformat(),
            "expiry_date": expiry.isoformat(),
            "idv": 875000,
            "ncb_percent": 25,
            "addons": ["zero_dep"],
            "claims_in_term": 0,
        },
        "vehicle": {
            "registration_number": "DL3CAB1234",
            "make": "Tata",
            "model": "Nexon",
            "variant": "XZ+",
            "fuel": "Petrol",
            "cubic_capacity": 1199,
            "manufacture_year": 2022,
            "registration_date": "2023-01-10",
            "rto_code": "DL03",
            "ex_showroom_price": 1200000,
        },
        "customer": {
            "customer_id": "V2-CUS-000001",
            "full_name": "Rohan Mehta",
            "mobile_e164": "+910000000101",
            "email": "rohan.mehta@example.com",
            "whatsapp_opt_in": True,
            "opt_in_at": "2023-01-10T11:00:00+05:30",
            "opt_in_source": "dealer sale form (sample)",
        },
        "dealer": {
            "dealer_code": "DLR-014",
            "dealer_name": "Demo Motors Dwarka (sample dealer)",
            "city": "Delhi",
            "brand_tier": "passenger",
            "workshop_cashless_insurers": ["HDFC_ERGO", "SBI_GENERAL"],
        },
        "kyc": {"status": "on_record"},
        "_demo": {"expires_in_days": expires_in_days, "scenario": "hero_english"},
    }
    if top_level:
        base["connected_car"] = block
    else:
        base["_demo"]["connected_car"] = {
            key: value for key, value in block.items() if key != "score_as_of"
        }
        base["_demo"]["connected_car"]["score_as_of_days_ago"] = 3
    return base


def _row(record: dict[str, Any]) -> dict[str, Any]:
    return {
        "owner_first_name": "Rohan",
        "language": "en",
        "record": copy.deepcopy(record),
        "expiry_date": record["policy"]["expiry_date"],
    }


# ------------------------------------------------------------------ flags and programme


@pytest.mark.parametrize(
    "value, on",
    [
        (None, False),
        ("", False),
        ("0", False),
        ("false", False),
        ("off", False),
        ("1", True),
        ("true", True),
        ("on", True),
        ("yes", True),
    ],
)
def test_feature_flag_defaults_off(value: str | None, on: bool) -> None:
    environ = {} if value is None else {connected_car.FLAG_ENV: value}
    assert connected_car.enabled(environ) is on


@pytest.mark.parametrize(
    "value, on",
    [(None, False), ("", False), ("1", True), ("true", True), ("yes", True)],
)
def test_oem_agreement_flag(value: str | None, on: bool) -> None:
    environ = {} if value is None else {connected_car.AGREEMENT_ENV: value}
    assert connected_car.oem_agreement_in_place(environ) is on


def test_programme_terms_are_data_not_code() -> None:
    programme = connected_car.load_programme()
    assert programme["programme_id"] == "demo-oem-payd-phyd-2026"
    assert programme["benefit_basis"] == "own_damage_premium"
    assert programme["renewal_window_days"] == 90
    assert any(int(band["min_score"]) <= 82 <= int(band["max_score"]) for band in programme["bands"])


# ------------------------------------------------------------------ score import and benefit


def test_score_82_maps_to_indicative_od_range(monkeypatch) -> None:
    monkeypatch.setenv(connected_car.FLAG_ENV, "1")
    record = _record(score=82, top_level=True)
    score = connected_car.imported_score(record, today=TODAY)
    assert score is not None and score.value == 82
    benefit = connected_car.benefit_for(score, record, today=TODAY)
    assert benefit.eligible is True
    assert benefit.pct_max == 15
    assert "15%" in benefit.range_label
    assert "own-damage" in benefit.range_label
    assert benefit.subject_to_insurer_label == "Subject to the insurer"


def test_no_invented_discount_below_threshold(monkeypatch) -> None:
    monkeypatch.setenv(connected_car.FLAG_ENV, "1")
    record = _record(score=60, top_level=True)
    score = connected_car.imported_score(record, today=TODAY)
    benefit = connected_car.benefit_for(score, record, today=TODAY)
    assert benefit.eligible is False
    assert benefit.pct_min is None and benefit.pct_max is None


def test_outside_renewal_window_is_not_eligible(monkeypatch) -> None:
    monkeypatch.setenv(connected_car.FLAG_ENV, "1")
    record = _record(score=82, expires_in_days=120, top_level=True)
    score = connected_car.imported_score(record, today=TODAY)
    benefit = connected_car.benefit_for(score, record, today=TODAY)
    assert benefit.eligible is False
    assert benefit.within_renewal_window is False


def test_mock_demo_block_is_used_only_under_mock_adapter(monkeypatch) -> None:
    monkeypatch.setenv(connected_car.FLAG_ENV, "1")
    record = _record(score=82, top_level=False)
    score = connected_car.imported_score(record, today=TODAY)
    assert score is not None
    assert score.value == 82
    assert score.source == "mock_demo"
    assert score.mock_import is True


def test_view_is_none_when_feature_off(monkeypatch) -> None:
    monkeypatch.delenv(connected_car.FLAG_ENV, raising=False)
    assert connected_car.view_for(_record(top_level=True), today=TODAY) is None


def test_owner_lines_require_subject_to_insurer_and_mock_label_without_agreement(monkeypatch) -> None:
    monkeypatch.setenv(connected_car.FLAG_ENV, "1")
    monkeypatch.delenv(connected_car.AGREEMENT_ENV, raising=False)
    viewed = connected_car.view_for(_record(score=82, top_level=True), today=TODAY)
    assert viewed is not None
    text = "\n".join(viewed.lines)
    assert "82" in text
    assert "subject to the insurer" in text.lower()
    assert "mocked OEM score import" in text
    assert "own-damage" in text
    assert "15%" in text


def test_agreement_plus_top_level_score_can_omit_mock_label(monkeypatch) -> None:
    monkeypatch.setenv(connected_car.FLAG_ENV, "1")
    monkeypatch.setenv(connected_car.AGREEMENT_ENV, "1")
    record = _record(score=82, top_level=True, source="oem_feed")
    viewed = connected_car.view_for(record, today=TODAY)
    assert viewed is not None
    text = "\n".join(viewed.lines)
    assert "mocked OEM score import" not in text
    assert viewed.live_demo_allowed is True
    assert "subject to the insurer" in text.lower()


# ------------------------------------------------------------------ renewal message and prices card


def test_first_reminder_includes_score_when_flag_on(conn, make_renewal, monkeypatch) -> None:
    monkeypatch.setenv(connected_car.FLAG_ENV, "1")
    monkeypatch.setattr(templates.clock, "today", lambda: TODAY)
    monkeypatch.setattr(connected_car.clock, "today", lambda: TODAY)
    row = make_renewal(record={"_demo": {"connected_car": {
        "oem": "Demo OEM connected programme (sample)",
        "programme_id": "demo-oem-payd-phyd-2026",
        "driving_score": 82,
        "score_as_of_days_ago": 3,
        "source": "mock_oem_import",
    }}})
    message = templates.render("renewal_first", dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (row["id"],)).fetchone()))
    assert "82" in message.text
    assert "own-damage" in message.text
    assert "subject to the insurer" in message.text.lower()
    assert "mocked OEM score import" in message.text


def test_first_reminder_unchanged_when_flag_off(conn, make_renewal, monkeypatch) -> None:
    monkeypatch.delenv(connected_car.FLAG_ENV, raising=False)
    row = make_renewal()
    message = templates.render("renewal_first", dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (row["id"],)).fetchone()))
    assert "driving score" not in message.text.lower()
    assert "own-damage benefit" not in message.text.lower()


def test_prices_card_shows_score_82_benefit(conn, make_renewal, monkeypatch) -> None:
    import json

    monkeypatch.setenv(connected_car.FLAG_ENV, "1")
    monkeypatch.setattr(connected_car.clock, "today", lambda: TODAY)
    renewal = make_renewal(record={"connected_car": {
        "oem": "Demo OEM connected programme (sample)",
        "programme_id": "demo-oem-payd-phyd-2026",
        "driving_score": 82,
        "score_as_of": (TODAY - timedelta(days=3)).isoformat(),
        "source": "oem_feed",
    }})
    row = dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal["id"],)).fetchone())
    record = row["record"] if isinstance(row["record"], dict) else json.loads(row["record"])
    quote_set = pricing.price_renewal(record)
    shown = quote_set.quotes[:4]
    messages = cards.prices_card(row, quote_set, shown)
    text = "\n".join(message.text for message in messages)
    assert "82" in text
    assert "15%" in text
    assert "subject to the insurer" in text.lower()


def test_console_case_view_exposes_score(monkeypatch) -> None:
    monkeypatch.setenv(connected_car.FLAG_ENV, "1")
    view = connected_car.case_view(_record(score=82, top_level=True), today=TODAY)
    assert view["enabled"] is True
    assert view["score"]["value"] == 82
    assert view["benefit"]["eligible"] is True
    assert view["benefit"]["pct_max"] == 15
    assert view["benefit"]["subject_to_insurer_label"] == "Subject to the insurer"


def test_seeded_rohan_carries_mock_score_82() -> None:
    import json
    from pathlib import Path

    feed = json.loads((Path(__file__).resolve().parents[1] / "app" / "data" / "v2_renewals_due.json").read_text())
    rohan = next(item for item in feed["items"] if item["customer"]["full_name"] == "Rohan Mehta")
    assert rohan["_demo"]["connected_car"]["driving_score"] == 82


def test_console_detail_route_still_loads_renewal(client, make_renewal, monkeypatch) -> None:
    """Regression: the GET detail decorator must stay on detail, not on the RR-178 helper."""
    monkeypatch.setenv(connected_car.FLAG_ENV, "1")
    row = make_renewal(record={"connected_car": {
        "oem": "Demo OEM connected programme (sample)",
        "programme_id": "demo-oem-payd-phyd-2026",
        "driving_score": 82,
        "score_as_of": (TODAY - timedelta(days=3)).isoformat(),
        "source": "oem_feed",
    }})
    response = client.get(f"/api/console/renewals/{row['id']}")
    assert response.status_code == 200
    body = response.json()
    assert body["renewal"]["id"] == row["id"]
    assert body["connected_car"]["score"]["value"] == 82
    assert "subject to the insurer" in "\n".join(body["connected_car"]["lines"]).lower()


@pytest.mark.parametrize("language", ["hi", "mr"])
def test_localised_reminder_keeps_connected_car_lines(conn, make_renewal, monkeypatch, language: str) -> None:
    """RR-178: utility hi/mr rebuild must keep connected_car_lines (not only English/marketing)."""
    monkeypatch.setenv(connected_car.FLAG_ENV, "1")
    monkeypatch.setattr(templates.clock, "today", lambda: TODAY)
    monkeypatch.setattr(connected_car.clock, "today", lambda: TODAY)
    row = make_renewal(
        language=language,
        record={"_demo": {"connected_car": {
            "oem": "Demo OEM connected programme (sample)",
            "programme_id": "demo-oem-payd-phyd-2026",
            "driving_score": 82,
            "score_as_of_days_ago": 3,
            "source": "mock_oem_import",
        }}},
    )
    stored = dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (row["id"],)).fetchone())
    message = templates.render("renewal_first", stored)
    assert "82" in message.text
    assert "own-damage" in message.text
    assert "subject to the insurer" in message.text.lower()
