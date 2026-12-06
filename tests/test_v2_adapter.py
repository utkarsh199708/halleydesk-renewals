"""The v2.0 platform adapter: feed, pushes, import, builders and the Integration endpoint (RR-06).

No key, no network. The clock is fixed by the shared fixtures at 25 Nov 2026, 10:00 India time.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from pathlib import Path

import pytest

from app import audit, clock, db
from app.models import Ack, RenewalDue, RenewedPolicy, StatusUpdate
from app.v2 import get_adapter
from app.v2.builders import build_renewed_policy, build_status
from app.v2.importer import import_due
from app.v2.mock import MOCK_LABEL, MockAdapter

WIDE = (date(2020, 1, 1), date(2040, 1, 1))
ROOT = Path(__file__).resolve().parent.parent


def _all_items(adapter, limit=200):
    items, cursor = [], None
    while True:
        page = adapter.fetch_renewals_due(*WIDE, cursor=cursor, limit=limit)
        items += page["items"]
        cursor = page["next_cursor"]
        if cursor is None:
            return items


# ------------------------------------------------------------------ IN


def test_factory_gives_the_mock():
    assert isinstance(get_adapter(), MockAdapter)


def test_fetch_returns_sixty_valid_items_with_dates_from_today():
    page = get_adapter().fetch_renewals_due(*WIDE)
    assert len(page["items"]) == 60
    assert page["next_cursor"] is None
    assert all(isinstance(item, RenewalDue) for item in page["items"])
    rohan = next(item for item in page["items"] if item.customer.full_name == "Rohan Mehta")
    assert rohan.policy.expiry_date == clock.today() + timedelta(days=30)
    assert rohan.vehicle.registration_number == "DL3CAB1234"
    assert rohan.policy.start_date < rohan.policy.expiry_date


def test_fetch_filters_by_window():
    adapter = get_adapter()
    today = clock.today()
    page = adapter.fetch_renewals_due(today, today + timedelta(days=30))
    assert 0 < len(page["items"]) < 60
    assert all(today <= item.policy.expiry_date <= today + timedelta(days=30) for item in page["items"])


def test_fetch_pages_with_a_cursor():
    adapter = get_adapter()
    sizes, cursor = [], None
    while True:
        page = adapter.fetch_renewals_due(*WIDE, cursor=cursor, limit=25)
        sizes.append(len(page["items"]))
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert sizes == [25, 25, 10]
    ids = [item.renewal_id for item in _all_items(adapter, limit=25)]
    assert len(ids) == len(set(ids)) == 60


def test_fetch_refuses_a_bad_cursor():
    with pytest.raises(ValueError):
        get_adapter().fetch_renewals_due(*WIDE, cursor="not-a-cursor")


# ------------------------------------------------------------------ import


def test_import_creates_sixty_and_is_repeatable(conn):
    assert import_due(conn) == 60
    assert conn.execute("SELECT COUNT(*) FROM renewals WHERE state = 'due'").fetchone()[0] == 60
    leela = conn.execute("SELECT * FROM renewals WHERE owner_name = 'Leela Srinivasan'").fetchone()
    assert leela["consent_opted_in"] == 0
    assert leela["consent_at"] is None
    rohan = conn.execute("SELECT * FROM renewals WHERE owner_name = 'Rohan Mehta'").fetchone()
    assert rohan["consent_opted_in"] == 1 and rohan["consent_source"]
    assert rohan["expiry_date"] == (clock.today() + timedelta(days=30)).isoformat()
    assert rohan["scenario"] == "hero_english"
    assert RenewalDue.model_validate(db.from_json(rohan["record"]))
    assert len(audit.list(conn, action="record_imported")) == 60

    assert import_due(conn) == 0
    assert conn.execute("SELECT COUNT(*) FROM renewals").fetchone()[0] == 60
    assert len(audit.list(conn, action="record_imported")) == 60


# ------------------------------------------------------------------ OUT


def test_build_status_key_and_time(make_renewal, conn):
    renewal = make_renewal()
    update = build_status(renewal, "replied", {})
    assert update.idempotency_key == "V2-RNW-000001-replied-1"
    assert update.occurred_at == clock.now()
    assert update.channel == "whatsapp"
    adapter = get_adapter()
    assert adapter.push_status(conn, update).accepted
    assert build_status(renewal, "replied", {}, conn=conn).idempotency_key == "V2-RNW-000001-replied-2"
    assert build_status(renewal, "paid", {}, conn=conn).idempotency_key == "V2-RNW-000001-paid-1"


def test_push_status_is_stored_once(make_renewal, conn):
    renewal = make_renewal()
    adapter = get_adapter()
    update = build_status(renewal, "reminded", {"step": 1})
    first = adapter.push_status(conn, update)
    assert isinstance(first, Ack) and first.accepted
    assert first.v2_reference and first.received_at
    second = adapter.push_status(conn, update)
    assert second.accepted is False and second.code == "DUPLICATE"
    rows = conn.execute("SELECT * FROM v2_outbox").fetchall()
    assert len(rows) == 1
    assert rows[0]["kind"] == "status" and rows[0]["renewal_id"] == renewal["id"]
    assert db.from_json(rows[0]["ack"])["accepted"] is True
    pushed = audit.list(conn, renewal["id"], action="v2_status_pushed")
    assert len(pushed) == 1 and pushed[0]["actor"] == "v2_adapter"


def test_push_status_accepts_a_plain_dict(make_renewal, conn):
    renewal = make_renewal()
    update = build_status(renewal, "reminded", {}).model_dump(mode="json")
    assert get_adapter().push_status(conn, update).accepted


def test_unknown_renewal_and_invalid_payload_store_nothing(make_renewal, conn):
    renewal = make_renewal()
    adapter = get_adapter()
    stranger = build_status({"v2_renewal_id": "V2-RNW-999999"}, "reminded", {})
    ack = adapter.push_status(conn, stranger)
    assert (ack.accepted, ack.code) == (False, "UNKNOWN_RENEWAL")

    bad = build_status(renewal, "reminded", {}).model_dump(mode="json")
    bad["event"] = "teleported"
    ack = adapter.push_status(conn, bad)
    assert (ack.accepted, ack.code) == (False, "VALIDATION")
    assert "teleported" not in (ack.message or "")
    ack = adapter.push_renewed_policy(conn, {"renewal_id": renewal["v2_renewal_id"]})
    assert ack.code == "VALIDATION"

    assert conn.execute("SELECT COUNT(*) FROM v2_outbox").fetchone()[0] == 0
    assert audit.list(conn, action="v2_status_pushed") == []


def _issued(conn, renewal, *, person=False, link=True):
    """Give the renewal a reminder, a reply, a paid payment and a policy at known times."""
    rid = renewal["id"]
    t0 = clock.now() - timedelta(days=2)
    reply = t0 + timedelta(hours=5)
    paid = reply + timedelta(minutes=9)
    issued = paid + timedelta(seconds=3)
    audit.record(conn, rid, "system", "reminder_sent", {"step": 1}, at=t0)
    audit.record(conn, rid, "owner", "owner_replied", {"kind": "button"}, at=reply)
    audit.record(conn, rid, "owner", "owner_replied", {"kind": "text"}, at=reply + timedelta(minutes=1))
    if person:
        audit.record(conn, rid, "operator", "operator_reply", {}, at=reply + timedelta(minutes=2))
    premium = {"own_damage": 12000, "ncb_discount": -3000, "addons": 2500, "third_party": 7000,
               "net": 18500, "gst": 3330, "total": 21830}
    quote_set = conn.execute(
        "INSERT INTO quote_sets (renewal_id, inputs, quotes, valid_until, created_at) VALUES (?, '{}', '[]', ?, ?)",
        (rid, clock.iso(clock.now() + timedelta(days=1)), clock.iso(reply)),
    ).lastrowid
    payment = conn.execute(
        "INSERT INTO payments (renewal_id, quote_set_id, quote_id, insurer_code, amount, status, provider_ref,"
        " method, created_at, paid_at) VALUES (?, ?, ?, 'SBI_GENERAL', 21830, 'paid', 'DEMO-PAY-A1B2C3', 'upi', ?, ?)",
        (rid, quote_set, f"q-{quote_set}-SBI_GENERAL", clock.iso(reply), clock.iso(paid)),
    ).lastrowid
    policy = {
        "policy_number": "DEMO-SBI_GENERAL-2026-123456", "insurer_code": "SBI_GENERAL", "cover_type": "comprehensive",
        "start_date": (clock.today() + timedelta(days=30)).isoformat(),
        "end_date": (clock.today() + timedelta(days=395)).isoformat(),
        "idv": 850000, "ncb_percent": 35, "addons": ["zero_dep"], "premium": premium,
    }
    conn.execute(
        "INSERT INTO policies (renewal_id, payment_id, policy_number, policy, issued_at) VALUES (?, ?, ?, ?, ?)",
        (rid, payment, policy["policy_number"], db.to_json(policy), clock.iso(issued)),
    )
    return t0, reply, issued


def test_build_renewed_policy_carries_dealer_and_journey_times(make_renewal, conn):
    renewal = make_renewal()
    t0, reply, issued = _issued(conn, renewal)
    payload = build_renewed_policy(conn, renewal["id"])
    assert isinstance(payload, RenewedPolicy)
    RenewedPolicy.model_validate(payload.model_dump(mode="json"))
    assert payload.dealer_code == "DLR-014"
    assert payload.renewal_id == "V2-RNW-000001"
    assert payload.previous_policy_number == "DEMO-HDFC_ERGO-2025-100101"
    assert payload.new_policy.premium.total == 21830
    assert payload.payment.provider_ref == "DEMO-PAY-A1B2C3"
    assert payload.journey.first_reminder_at == t0 and payload.journey.first_reply_at == reply
    assert payload.journey.issued_at == issued
    assert payload.journey.tat_seconds == int((issued - t0).total_seconds())
    assert payload.journey.engaged_tat_seconds == int((issued - reply).total_seconds())
    assert payload.journey.assisted_by_person is False
    # The document link is empty until the policy routes exist, never made up.
    assert payload.documents.policy_pdf_url == "" or "/api/policies/" in payload.documents.policy_pdf_url
    ack = get_adapter().push_renewed_policy(conn, payload)
    assert ack.accepted
    assert len(audit.list(conn, renewal["id"], action="v2_policy_pushed")) == 1


def test_assisted_by_person_and_missing_pieces(make_renewal, conn):
    renewal = make_renewal()
    with pytest.raises(ValueError):
        build_renewed_policy(conn, renewal["id"])
    _issued(conn, renewal, person=True)
    assert build_renewed_policy(conn, renewal["id"]).journey.assisted_by_person is True


# ------------------------------------------------------------------ Integration endpoint


def test_integration_endpoint(client, conn, make_renewal):
    body = client.get("/api/console/integration").json()
    assert body["label"] == "Mock v2.0 adapter. No real system called."
    assert body["label"] == MOCK_LABEL
    assert len(body["calls"]) == 3 and all(call["description"] for call in body["calls"])
    assert body["out"] == [] and 0 < len(body["in"]) <= 5

    renewal = make_renewal()
    adapter = get_adapter()
    adapter.push_status(conn, build_status(renewal, "reminded", {}))
    clock.advance(minutes=1)
    adapter.push_status(conn, build_status(renewal, "replied", {}))
    body = client.get("/api/console/integration").json()
    assert [row["payload"]["event"] for row in body["out"]] == ["replied", "reminded"]
    assert body["out"][0]["ack"]["accepted"] is True

    pilot = body["pilot"]
    rows = {row["capability"]: row for row in pilot["rows"]}
    assert len(pilot["rows"]) == 6
    for name in ("Prices", "Payment link", "Issuance and policy document"):
        assert "v2.0" in rows[name]["in_pilot"]
        assert rows[name]["status"] == "Proposed, not in this demo"
    assert rows["Renewed policy record"]["status"] == "Changes in the pilot"
    assert [call["name"] for call in pilot["proposed_calls"]] == ["get_renewal_quotes", "request_issuance"]
    assert all(call["label"] == "Proposed, not in this demo" for call in pilot["proposed_calls"])
    assert pilot["deep_link"]["label"] == "Proposed, not in this demo"
    assert "never hold money" in pilot["never"]


def test_integration_in_list_after_import(client, conn):
    import_due(conn)
    body = client.get("/api/console/integration").json()
    assert len(body["in"]) == 5 and all(item["renewal_id"].startswith("V2-RNW-") for item in body["in"])


# ------------------------------------------------------------------ The document


def test_contract_document():
    text = (ROOT / "docs" / "v2-adapter-contract.md").read_text(encoding="utf-8")
    for heading in ("RenewalDue", "StatusUpdate", "RenewedPolicy"):
        assert re.search(rf"^#+ .*{heading}", text, re.M), heading
    assert "In the pilot: prices, payment and issuance stay in v2.0" in text
    for word in ("get_renewal_quotes", "request_issuance", "Idempotency", "webhook", "scheduled file"):
        assert word.lower() in text.lower(), word
    assert text.count("Proposed, not in this demo") >= 4
    assert "never connect to insurers, never hold money and never issue a policy" in text
    assert "mock-only" in text.lower()
    # Every field of the three tables is named in the document.
    for field in ("renewal_id", "policy.policy_number", "customer.whatsapp_opt_in", "dealer.dealer_code",
                  "occurred_at", "idempotency_key", "new_policy.premium", "engaged_tat_seconds", "url_expires_at"):
        assert field in text, field
    for name in ("HDFC", "ICICI", "Bajaj", "Tata", "SBI", "Digit", "Royal", "Chola", "IFFCO", "New India"):
        # Brand names stay out of the contract.
        assert not re.search(rf"\b{name}\b", text, re.I), name
