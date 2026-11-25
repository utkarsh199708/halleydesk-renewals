"""Policy issue, the sample PDF and the signed PDF link (FR-12, R-4)."""

from __future__ import annotations

import json
import re
from datetime import timedelta
from typing import Any

import pytest

from app import audit, clock
from app.api.policy import pdf_link
from app.models import PremiumBreakdown, Quote, make_quote_id
from app.payments import get_provider
from app.payments.service import apply_event, create_payment
from app.policy.issue import PolicyRefused, issue_policy
from app.policy.pdf import SAMPLE_LINE, build_policy_pdf
from app.security import sign_token

NUMBER = re.compile(r"DEMO-[A-Z_]+-[0-9]{4}-[0-9]{6}")


def make_payment(conn: Any, renewal: dict[str, Any], code: str = "SBI_GENERAL", name: str = "SBI General") -> dict[str, Any]:
    """A pending payment for a stored quote of this renewal."""
    quote = Quote(
        quote_id="q-0-X", insurer_code=code, insurer_name=name, cover_type="comprehensive", idv=750000,
        addons=["zero_dep", "roadside_assistance"], ncb_percent=35,
        premium=PremiumBreakdown(own_damage=14000, ncb_discount=4900, addons=2500, third_party=2094, gst=2516, total=14210),
    )
    cursor = conn.execute(
        "INSERT INTO quote_sets (renewal_id, inputs, quotes, valid_until, created_at) VALUES (?, '{}', '[]', ?, ?)",
        (renewal["id"], clock.iso(clock.now() + timedelta(days=7)), clock.iso()),
    )
    quote.quote_id = make_quote_id(int(cursor.lastrowid), code)
    conn.execute("UPDATE quote_sets SET quotes = ? WHERE id = ?", (json.dumps([quote.model_dump(mode="json")]), cursor.lastrowid))
    return create_payment(conn, renewal["id"], quote, clock.now() + timedelta(days=7))


def settle(conn: Any, payment: dict[str, Any], outcome: str = "paid") -> None:
    provider = get_provider()
    headers, raw = provider.build_event(payment, outcome)
    assert apply_event(conn, provider.verify_callback(headers, raw))["outcome"] == "applied"


@pytest.fixture
def paid(conn, make_renewal):
    renewal = make_renewal(state="paid")
    payment = make_payment(conn, renewal)
    settle(conn, payment)
    return renewal, payment


def test_issue_refuses_pending_and_failed_payments(conn, make_renewal):
    renewal = make_renewal()
    payment = make_payment(conn, renewal)
    with pytest.raises(PolicyRefused):
        issue_policy(conn, payment["id"])
    settle(conn, payment, "failed")
    with pytest.raises(PolicyRefused):
        issue_policy(conn, payment["id"])
    with pytest.raises(PolicyRefused):
        issue_policy(conn, 9999)
    assert conn.execute("SELECT COUNT(*) FROM policies").fetchone()[0] == 0
    assert audit.list(conn, renewal["id"], action="policy_issued") == []


def test_issue_is_idempotent_and_numbered(conn, paid):
    renewal, payment = paid
    first = issue_policy(conn, payment["id"])
    second = issue_policy(conn, payment["id"])
    assert first["policy_number"] == second["policy_number"] and first["id"] == second["id"]
    assert NUMBER.fullmatch(first["policy_number"])
    assert first["policy_number"].startswith("DEMO-SBI_GENERAL-2026-")
    assert conn.execute("SELECT COUNT(*) FROM policies").fetchone()[0] == 1
    rows = audit.list(conn, renewal["id"], action="policy_issued")
    assert len(rows) == 1
    assert rows[0]["detail"] == {
        "policy_id": first["id"], "policy_number": first["policy_number"], "insurer_code": "SBI_GENERAL",
    }


def test_policy_holds_the_new_policy_block_owner_vehicle_and_dealer(conn, paid):
    _, payment = paid
    policy = issue_policy(conn, payment["id"])
    assert policy["insurer_code"] == "SBI_GENERAL" and policy["cover_type"] == "comprehensive"
    assert policy["idv"] == 750000 and policy["ncb_percent"] == 35
    assert policy["addons"] == ["zero_dep", "roadside_assistance"]
    assert policy["premium"] == {
        "own_damage": 14000, "ncb_discount": 4900, "addons": 2500, "third_party": 2094,
        "net": 13694, "gst": 2516, "total": 14210,
    }
    # Rohan's policy ends 30 days after 25 Nov 2026; the new term starts the next day and runs a year.
    assert policy["start_date"] == "2026-12-26" and policy["end_date"] == "2027-12-25"
    assert policy["owner"]["name"] == "Rohan Mehta" and policy["owner"]["email"].endswith("@example.com")
    assert policy["vehicle"]["registration_number"] == "DL3CAB1234"
    assert policy["dealer"]["dealer_code"] == "DLR-014"
    assert policy["previous_policy_number"] == "DEMO-HDFC_ERGO-2025-100101"


def test_numbers_do_not_repeat_for_the_same_insurer(conn, make_renewal):
    numbers = []
    for _ in range(3):
        renewal = make_renewal()
        payment = make_payment(conn, renewal)
        settle(conn, payment)
        numbers.append(issue_policy(conn, payment["id"])["policy_number"])
    assert len(set(numbers)) == 3 and all(NUMBER.fullmatch(number) for number in numbers)


def test_one_policy_per_renewal_even_with_a_second_paid_payment(conn, make_renewal):
    renewal = make_renewal()
    first = make_payment(conn, renewal)
    settle(conn, first)
    second = make_payment(conn, renewal, "BAJAJ_ALLIANZ", "Bajaj Allianz")
    settle(conn, second)
    one = issue_policy(conn, first["id"])
    two = issue_policy(conn, second["id"])
    assert one["policy_number"] == two["policy_number"]
    assert conn.execute("SELECT COUNT(*) FROM policies").fetchone()[0] == 1


def test_the_pdf_is_a_pdf_with_the_sample_mark(conn, paid):
    _, payment = paid
    policy = issue_policy(conn, payment["id"])
    data = build_policy_pdf(policy)
    assert data.startswith(b"%PDF") and data.rstrip().endswith(b"%%EOF")
    assert b"SAMPLE. NOT A VALID POLICY." in data and SAMPLE_LINE == "SAMPLE. NOT A VALID POLICY."
    assert policy["policy_number"].encode() in data
    assert b"Rs 14,210" in data and b"Rohan Mehta" in data


def test_the_pdf_copes_with_odd_text(conn, paid):
    _, payment = paid
    policy = issue_policy(conn, payment["id"])
    policy["owner"]["name"] = "A (B) \\ C ₹"
    assert build_policy_pdf(policy).startswith(b"%PDF")
    assert build_policy_pdf({}).startswith(b"%PDF")


def test_pdf_route_needs_a_valid_token(client, conn, paid):
    _, payment = paid
    policy = issue_policy(conn, payment["id"])
    base = f"/api/policies/{policy['id']}/pdf"
    assert client.get(base).status_code == 403
    assert client.get(base + "?t=junk").status_code == 403
    other = sign_token({"policy_id": policy["id"] + 1, "scope": "policy_pdf"}, 600)
    assert client.get(base, params={"t": other}).status_code == 403
    pay_token = sign_token({"payment_id": payment["id"]}, 600)  # a pay link must not open a document
    assert client.get(base, params={"t": pay_token}).status_code == 403

    response = client.get(pdf_link(policy["id"], 600).replace("http://127.0.0.1:4300", ""))
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["cache-control"] == "no-store"
    assert response.content.startswith(b"%PDF") and b"SAMPLE. NOT A VALID POLICY." in response.content


def test_pdf_link_expires_and_missing_policy_is_404(client, conn, paid):
    _, payment = paid
    policy = issue_policy(conn, payment["id"])
    link = pdf_link(policy["id"], 60).replace("http://127.0.0.1:4300", "")
    clock.advance(minutes=2)
    assert client.get(link).status_code == 410
    missing = sign_token({"policy_id": 4242, "scope": "policy_pdf"}, 600)
    assert client.get("/api/policies/4242/pdf", params={"t": missing}).status_code == 404


def test_pdf_link_uses_the_public_base_address(monkeypatch):
    monkeypatch.setenv("RENEWALS_PUBLIC_BASE_URL", "https://demo.example.com/")
    assert pdf_link(7, 60).startswith("https://demo.example.com/api/policies/7/pdf?t=")
