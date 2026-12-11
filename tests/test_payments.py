"""Payments: signed link, signed events, idempotency, the amount check and the pay page (FR-10 to FR-13, R-3)."""

from __future__ import annotations

import json
import re
import sys
import types
from datetime import timedelta
from typing import Any

import pytest

from app import audit, clock, db
from app.models import Quote, PremiumBreakdown, make_quote_id
from app.payments import get_provider
from app.payments.provider import CallbackRejected, SIGNATURE_HEADER, TIMESTAMP_HEADER
from app.payments.service import apply_event, create_payment, get_payment
from app.security import sign_token


def make_quote(code: str = "SBI_GENERAL", total: int = 14210, quote_set_id: int = 1) -> Quote:
    return Quote(
        quote_id=make_quote_id(quote_set_id, code),
        insurer_code=code,
        insurer_name="SBI General",
        cover_type="comprehensive",
        idv=750000,
        addons=["zero_dep", "roadside_assistance"],
        ncb_percent=35,
        premium=PremiumBreakdown(own_damage=14000, ncb_discount=4900, addons=2500, third_party=2094, gst=2516, total=total),
    )


def store_quote_set(conn: Any, renewal_id: int, *quotes: Quote) -> int:
    """Store a quote set holding the given quotes (ids are set to match the stored set)."""
    now = clock.iso()
    cursor = conn.execute(
        "INSERT INTO quote_sets (renewal_id, inputs, quotes, valid_until, created_at) VALUES (?, '{}', '[]', ?, ?)",
        (renewal_id, clock.iso(clock.now() + timedelta(days=7)), now),
    )
    set_id = int(cursor.lastrowid)
    rows = []
    for quote in quotes:
        quote.quote_id = make_quote_id(set_id, quote.insurer_code)
        rows.append(quote.model_dump(mode="json"))
    conn.execute("UPDATE quote_sets SET quotes = ? WHERE id = ?", (db.to_json(rows), set_id))
    return set_id


@pytest.fixture
def pending(conn, make_renewal):
    """A pending payment of Rs 14,210 to SBI General for Rohan's renewal: (renewal row, payment row)."""

    def build(**renewal_columns: Any):
        renewal = make_renewal(state="payment_pending", **renewal_columns)
        quote = make_quote()
        set_id = store_quote_set(conn, renewal["id"], quote)
        quote.quote_id = make_quote_id(set_id, quote.insurer_code)
        payment = create_payment(conn, renewal["id"], quote, clock.now() + timedelta(days=7))
        return renewal, payment

    return build


def token_of(url: str) -> str:
    return url.rsplit("/pay/", 1)[1]


# --------------------------------------------------------------------------
# create_payment and the provider
# --------------------------------------------------------------------------


def test_create_payment_takes_amount_and_insurer_from_the_quote(conn, pending):
    renewal, payment = pending()
    assert payment["status"] == "pending"
    assert payment["amount"] == 14210
    assert payment["insurer_code"] == "SBI_GENERAL"
    assert payment["attempts"] == 0 and payment["provider_ref"] is None
    assert payment["renewal_id"] == renewal["id"]


def test_create_payment_refuses_another_renewals_quote(conn, make_renewal):
    first, second = make_renewal(), make_renewal()
    quote = make_quote()
    set_id = store_quote_set(conn, first["id"], quote)
    quote.quote_id = make_quote_id(set_id, quote.insurer_code)
    with pytest.raises(ValueError):
        create_payment(conn, second["id"], quote, clock.now() + timedelta(days=1))


def test_link_is_signed_and_carries_only_the_payment_id(conn, pending):
    from app.security import verify_row_token

    _, payment = pending()
    url = get_provider().create_link(payment["id"])
    assert "/pay/" in url
    assert set(verify_row_token(token_of(url), payment["created_at"])) == {"payment_id", "exp"}  # RR-101: row-bound


def test_provider_refs_look_like_demo_pay(pending):
    _, payment = pending()
    for _ in range(5):
        _, raw = get_provider().build_event(payment, "paid")
        assert re.fullmatch(r"DEMO-PAY-[0-9A-F]{6}", json.loads(raw)["provider_ref"])


def test_valid_event_verifies(pending):
    _, payment = pending()
    provider = get_provider()
    headers, raw = provider.build_event(payment, "paid")
    event = provider.verify_callback(headers, raw)
    assert event.status == "paid" and event.amount == 14210 and event.payment_id == payment["id"]


def test_bad_signature_and_stale_timestamp_do_not_verify(pending):
    _, payment = pending()
    provider = get_provider()
    headers, raw = provider.build_event(payment, "paid")
    with pytest.raises(CallbackRejected) as bad:
        provider.verify_callback({**headers, SIGNATURE_HEADER: "0" * 64}, raw)
    assert bad.value.code == "bad_signature"
    with pytest.raises(CallbackRejected):
        provider.verify_callback(headers, raw.replace(b"14210", b"1"))  # body changed after signing
    clock.advance(minutes=6)
    with pytest.raises(CallbackRejected) as stale:
        provider.verify_callback(headers, raw)
    assert stale.value.code == "stale_timestamp"


def test_event_just_inside_five_minutes_verifies(pending):
    _, payment = pending()
    provider = get_provider()
    headers, raw = provider.build_event(payment, "paid")
    clock.advance(minutes=4, seconds=59)
    assert provider.verify_callback(headers, raw).status == "paid"


# --------------------------------------------------------------------------
# apply_event
# --------------------------------------------------------------------------


def event_for(payment: dict[str, Any], outcome: str = "paid"):
    """A verified event for this payment, as the provider would deliver it."""
    headers, raw = get_provider().build_event(payment, outcome)
    return get_provider().verify_callback(headers, raw)


def _resign(body: dict[str, Any]):
    """An event with changed fields, signed properly (the provider's key is ours in the simulator)."""
    from app.security import hmac_sign

    raw = json.dumps(body, separators=(",", ":"), sort_keys=True).encode()
    stamp = str(int(clock.now().timestamp()))
    headers = {TIMESTAMP_HEADER: stamp, SIGNATURE_HEADER: hmac_sign(stamp.encode() + b"." + raw)}
    return get_provider().verify_callback(headers, raw)


def test_paid_event_sets_paid_and_audits_once(conn, pending):
    renewal, payment = pending()
    event = event_for(payment)
    first = apply_event(conn, event)
    again = apply_event(conn, event)
    assert first["outcome"] == "applied" and again["outcome"] == "duplicate"
    row = get_payment(conn, payment["id"])
    assert row["status"] == "paid" and row["provider_ref"] == event.provider_ref and row["attempts"] == 1
    confirmed = audit.list(conn, renewal["id"], action="payment_confirmed")
    assert len(confirmed) == 1
    assert confirmed[0]["actor"] == "payment_provider"
    assert confirmed[0]["detail"] == {"payment_id": payment["id"], "provider_ref": event.provider_ref, "amount": 14210}
    assert conn.execute("SELECT COUNT(*) FROM payments WHERE status = 'paid'").fetchone()[0] == 1


def test_wrong_amount_is_refused_and_payment_stays_pending(conn, pending):
    renewal, payment = pending()
    result = apply_event(conn, _resign({**json.loads(get_provider().build_event(payment, "paid")[1]), "amount": 100}))
    assert result["outcome"] == "rejected" and result["reason"] == "amount_mismatch"
    assert get_payment(conn, payment["id"])["status"] == "pending"
    rejected = audit.list(conn, renewal["id"], action="payment_event_rejected")
    assert len(rejected) == 1 and rejected[0]["actor"] == "payment_provider"
    assert audit.list(conn, renewal["id"], action="payment_confirmed") == []


def test_failed_event_counts_attempts_and_keeps_payment_open(conn, pending):
    renewal, payment = pending()
    apply_event(conn, event_for(payment, "failed"))
    row = get_payment(conn, payment["id"])
    assert row["status"] == "failed" and row["attempts"] == 1
    assert len(audit.list(conn, renewal["id"], action="payment_failed")) == 1
    paid = event_for(payment, "paid")
    assert apply_event(conn, paid)["outcome"] == "applied"
    row = get_payment(conn, payment["id"])
    assert row["status"] == "paid" and row["attempts"] == 2


def test_replayed_failed_event_does_not_count_twice(conn, pending):
    renewal, payment = pending()
    failed = event_for(payment, "failed")
    apply_event(conn, failed)
    apply_event(conn, event_for(payment, "failed"))  # a different failure: attempt 2
    assert apply_event(conn, failed)["outcome"] == "duplicate"  # the first one, replayed
    assert get_payment(conn, payment["id"])["attempts"] == 2


def test_a_second_paid_event_with_another_reference_is_refused(conn, pending):
    renewal, payment = pending()
    apply_event(conn, event_for(payment))
    result = apply_event(conn, event_for(payment))
    assert result["outcome"] == "rejected" and result["reason"] == "already_paid"
    assert len(audit.list(conn, renewal["id"], action="payment_confirmed")) == 1


def test_event_for_unknown_payment_is_refused_and_audited(conn, pending):
    _, payment = pending()
    event = _resign({**json.loads(get_provider().build_event(payment, "paid")[1]), "payment_id": 9999})
    assert apply_event(conn, event)["reason"] == "unknown_payment"
    assert len(audit.list(conn, None, action="payment_event_rejected")) == 1


# --------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------


@pytest.fixture
def paying(client, pending):
    """A pending payment and its pay link, with a client ready to use it."""

    def build(**renewal_columns: Any):
        renewal, payment = pending(**renewal_columns)
        return renewal, payment, token_of(get_provider().create_link(payment["id"]))

    return build


def payment_row(payment_id: int) -> dict[str, Any]:
    connection = db.connect()
    try:
        return get_payment(connection, payment_id)
    finally:
        connection.close()


def audit_actions(renewal_id: int, action: str) -> list[dict[str, Any]]:
    connection = db.connect()
    try:
        return audit.list(connection, renewal_id, action=action)
    finally:
        connection.close()


def test_pay_page_shows_the_label_and_database_facts(client, paying):
    _, payment, token = paying()
    response = client.get(f"/pay/{token}?amount=1&insurer=HDFC_ERGO")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    html = response.text
    assert "No money moves" in html and "DEMO. Simulated payment. No money moves." in html
    assert "SBI General" in html and "Tata Nexon" in html and "DL3C••1234" in html
    assert "Pay ₹14,210" in html and "Simulate a failed payment" in html
    assert "DL3CAB1234" not in html
    assert "<svg" not in html and "<img" not in html
    assert "HDFC" not in html and "₹1<" not in html  # nothing from the query string


def test_tampered_token_is_400_and_expired_is_410_with_no_details(client, paying):
    _, payment, token = paying()
    for bad in (token[:-2] + ("AA" if not token.endswith("AA") else "BB"), "nonsense", token.split(".")[0]):
        response = client.get(f"/pay/{bad}")
        assert response.status_code == 400
        assert "14,210" not in response.text and "SBI" not in response.text
    short = sign_token({"payment_id": payment["id"]}, 60)
    clock.advance(minutes=5)
    response = client.get(f"/pay/{short}")
    assert response.status_code == 410
    assert "14,210" not in response.text and "SBI" not in response.text
    assert response.headers["cache-control"] == "no-store"


def test_a_link_past_its_stored_expiry_is_410(client, paying):
    _, payment, token = paying()
    clock.advance(days=8)  # the stored link time was 7 days, and the token (168 h) is also over
    assert client.get(f"/pay/{token}").status_code == 410


def test_a_token_of_another_kind_does_not_open_the_page(client, paying):
    paying()
    assert client.get("/pay/" + sign_token({"scope": "access"}, 600)).status_code == 400


def test_submit_pays_and_a_second_visit_says_already_paid(client, paying):
    renewal, payment, token = paying()
    response = client.post(f"/pay/{token}/submit", content="outcome=paid", headers={"content-type": "application/x-www-form-urlencoded"})
    assert response.status_code == 200 and "Payment received" in response.text
    assert response.headers["cache-control"] == "no-store"
    assert payment_row(payment["id"])["status"] == "paid"
    assert len(audit_actions(renewal["id"], "payment_confirmed")) == 1
    again = client.post(f"/pay/{token}/submit", content="outcome=paid", headers={"content-type": "application/x-www-form-urlencoded"})
    assert "already" in again.text.lower()
    assert "already" in client.get(f"/pay/{token}").text.lower()
    assert len(audit_actions(renewal["id"], "payment_confirmed")) == 1


def test_simulated_failure_keeps_the_link_usable(client, paying):
    renewal, payment, token = paying()
    form = {"content": "outcome=failed", "headers": {"content-type": "application/x-www-form-urlencoded"}}
    assert "did not go through" in client.post(f"/pay/{token}/submit", **form).text
    row = payment_row(payment["id"])
    assert row["status"] == "failed" and row["attempts"] == 1
    page = client.get(f"/pay/{token}")
    assert page.status_code == 200 and "Pay ₹14,210" in page.text
    assert "Payment received" in client.post(f"/pay/{token}/submit", content="outcome=paid", headers=form["headers"]).text
    assert payment_row(payment["id"])["attempts"] == 2


def test_fail_first_payment_scenario_fails_once_then_succeeds(client, paying):
    renewal, payment, token = paying(scenario="fail_first_payment")
    headers = {"content-type": "application/x-www-form-urlencoded"}
    first = client.post(f"/pay/{token}/submit", content="outcome=paid", headers=headers)
    assert "did not go through" in first.text
    assert payment_row(payment["id"])["status"] == "failed"
    second = client.post(f"/pay/{token}/submit", content="outcome=paid", headers=headers)
    assert "Payment received" in second.text
    assert payment_row(payment["id"])["status"] == "paid"


def test_a_failing_engine_never_undoes_the_payment(client, paying, monkeypatch):
    renewal, payment, token = paying()
    calls: list[int] = []

    async def boom(event):
        calls.append(event.payment_id)
        raise RuntimeError("the engine broke")

    conversation = types.ModuleType("app.engine.conversation")
    conversation.handle_payment_event = boom
    monkeypatch.setitem(sys.modules, "app.engine.conversation", conversation)
    response = client.post(f"/pay/{token}/submit", content="outcome=paid", headers={"content-type": "application/x-www-form-urlencoded"})
    assert response.status_code == 200 and "Payment received" in response.text
    assert calls == [payment["id"]]
    assert payment_row(payment["id"])["status"] == "paid"


def test_the_engine_hears_an_applied_event_and_a_paid_retry_but_the_event_is_applied_once(client, paying, monkeypatch):
    """RR-333 (F-RESTART-1): a paid event retried for a paid payment is told to the engine again, so the engine can
    finish what a crash left; the engine changes nothing when all is done. The event itself is applied once, and
    a retried failed event is not told again."""
    renewal, payment, token = paying()
    heard: list[Any] = []

    async def listen(event):
        heard.append(event)

    conversation = types.ModuleType("app.engine.conversation")
    conversation.handle_payment_event = listen
    monkeypatch.setitem(sys.modules, "app.engine.conversation", conversation)
    headers, raw = get_provider().build_event(payment, "paid")
    answers = [client.post("/api/payments/callback", content=raw, headers=headers) for _ in range(2)]
    assert [answer.status_code for answer in answers] == [200, 200]
    assert [answer.json()["outcome"] for answer in answers] == ["applied", "duplicate"]
    assert [event.status for event in heard] == ["paid", "paid"]
    conn = db.connect()
    try:
        row = conn.execute("SELECT status, attempts FROM payments WHERE id = ?", (payment["id"],)).fetchone()
        confirmed = conn.execute("SELECT COUNT(*) FROM audit_log WHERE action = 'payment_confirmed'").fetchone()[0]
    finally:
        conn.close()
    assert (row["status"], row["attempts"], confirmed) == ("paid", 1, 1)

    other, other_payment, _ = paying()
    failed_headers, failed_raw = get_provider().build_event(other_payment, "failed")
    for _ in range(2):
        assert client.post("/api/payments/callback", content=failed_raw, headers=failed_headers).status_code == 200
    assert [event.status for event in heard] == ["paid", "paid", "failed"]


def test_callback_rejects_bad_signature_stale_and_wrong_amount(client, paying):
    renewal, payment, token = paying()
    provider = get_provider()
    headers, raw = provider.build_event(payment, "paid")

    assert client.post("/api/payments/callback", content=raw, headers={**headers, SIGNATURE_HEADER: "ab" * 32}).status_code == 400
    assert client.post("/api/payments/callback", content=raw).status_code == 400

    wrong = json.loads(raw)
    wrong["amount"] = 1
    from app.security import hmac_sign

    wrong_raw = json.dumps(wrong, separators=(",", ":"), sort_keys=True).encode()
    stamp = headers[TIMESTAMP_HEADER]
    signed = {TIMESTAMP_HEADER: stamp, SIGNATURE_HEADER: hmac_sign(stamp.encode() + b"." + wrong_raw)}
    refused = client.post("/api/payments/callback", content=wrong_raw, headers=signed)
    assert refused.status_code == 400 and refused.json()["reason"] == "amount_mismatch"

    clock.advance(minutes=6)
    assert client.post("/api/payments/callback", content=raw, headers=headers).status_code == 400

    assert payment_row(payment["id"])["status"] == "pending"
    reasons = [item["detail"]["reason"] for item in audit_actions(renewal["id"], "payment_event_rejected")]
    assert sorted(reasons) == ["amount_mismatch", "bad_signature", "bad_signature", "stale_timestamp"]
    assert audit_actions(renewal["id"], "payment_confirmed") == []


def test_callback_applies_two_identical_paid_events_once(client, paying):
    renewal, payment, token = paying()
    headers, raw = get_provider().build_event(payment, "paid")
    for _ in range(2):
        assert client.post("/api/payments/callback", content=raw, headers=headers).status_code == 200
    assert payment_row(payment["id"])["status"] == "paid"
    assert len(audit_actions(renewal["id"], "payment_confirmed")) == 1
    assert audit_actions(renewal["id"], "payment_event_rejected") == []
    assert client.post("/api/payments/callback", content=raw, headers=headers).headers["cache-control"] == "no-store"


def test_submit_with_a_bad_token_changes_nothing(client, paying):
    renewal, payment, token = paying()
    response = client.post(f"/pay/{token[:-3]}xyz/submit", content="outcome=paid", headers={"content-type": "application/x-www-form-urlencoded"})
    assert response.status_code == 400
    assert payment_row(payment["id"])["status"] == "pending"
