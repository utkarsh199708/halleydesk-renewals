"""RR-105 and RR-101 gate round 4.

1. The late payer's own pay link (the one in the chat) runs out a couple of minutes after the hold, so it
   answered "This payment link has expired ... nothing was charged" although the money moved. A genuine link
   (signature and row binding hold) to a PAID payment now always opens the "already paid" page; an unpaid
   link past its time keeps its 410.
2. After the hand-back, a typed status question went to the assistant, which said the policy follows. Every
   typed turn of a late payer gets the late-payer template instead (a person decides; no policy follows).
3. A token with an id SQLite cannot hold gave HTTP 500; it is refused as not valid (400 pay, 403 document).
"""

from __future__ import annotations

import base64
import json
from datetime import timedelta
from typing import Any
from urllib.parse import urlparse

import pytest

from app import clock
from app.db import from_json
from app.payments import get_provider

TEMPLATE = "payment_received_hold_ended"
HOLD_ENDED = "No policy has been issued on this payment, because the price hold had ended before it was confirmed."


def _inbound(client: Any, renewal_id: int, body: dict[str, Any]) -> None:
    response = client.post(f"/api/sim/conversations/{renewal_id}/inbound", json=body)
    assert response.status_code == 200, response.text


def _out(conn: Any, renewal_id: int, after_id: int = 0) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM messages WHERE renewal_id = ? AND direction = 'out' AND id > ? ORDER BY id", (renewal_id, after_id)
    )
    return [{**dict(item), "parsed": from_json(item["body"], {}) or {}} for item in rows]


def _last_id(conn: Any) -> int:
    return conn.execute("SELECT COALESCE(MAX(id), 0) FROM messages").fetchone()[0]


def _walk(conn: Any, client: Any, renewal_id: int) -> tuple[dict[str, Any], str]:
    """Reminder, prices, Choose, Confirm and pay. Returns the payment and the chat's own pay link (path)."""
    assert client.post(f"/api/console/renewals/{renewal_id}/remind").json()["sent"] is True
    clock.advance(minutes=1)
    _inbound(client, renewal_id, {"kind": "button", "id": "see_options"})
    choose = next(
        item["id"]
        for message in reversed(_out(conn, renewal_id))
        for item in message["parsed"].get("rows", [])
        if item["id"].startswith("choose:") and item["id"].endswith("SBI_GENERAL")
    )
    clock.advance(minutes=1)
    _inbound(client, renewal_id, {"kind": "list", "id": choose})
    clock.advance(minutes=1)
    _inbound(client, renewal_id, {"kind": "button", "id": "confirm_pay"})
    links = [item["parsed"]["link_url"] for item in _out(conn, renewal_id) if item["kind"] == "link_button"]
    payment = dict(conn.execute("SELECT * FROM payments WHERE renewal_id = ?", (renewal_id,)).fetchone())
    return payment, urlparse(links[-1]).path


def _late_paid(client: Any, payment: dict[str, Any]) -> None:
    headers, raw = get_provider().build_event(payment, "paid")
    answer = client.post("/api/payments/callback", content=raw, headers=headers)
    assert answer.status_code == 200 and answer.json()["outcome"] == "applied"


# ------------------------------------------------------------------ 1. the chat's own link after a late payment


@pytest.mark.parametrize("late", [timedelta(minutes=10), timedelta(hours=1), timedelta(days=1)], ids=["10 min", "1 h", "1 day"])
def test_the_chats_own_link_shows_already_paid_after_a_late_payment(conn, client, make_renewal, late) -> None:
    renewal_id = make_renewal()["id"]
    payment, link = _walk(conn, client, renewal_id)
    clock.set_fixed(clock.parse(payment["link_expires_at"]) + late)  # the link's own time is over too
    _late_paid(client, payment)
    for page in (client.get(link), client.post(link + "/submit", data={"outcome": "paid"})):
        assert page.status_code == 200 and "Already paid" in page.text
        assert HOLD_ENDED in page.text
        assert "nothing was charged" not in page.text.lower() and "has expired" not in page.text


def test_an_unpaid_link_past_its_time_still_says_expired(conn, client, make_renewal) -> None:
    renewal_id = make_renewal()["id"]
    payment, link = _walk(conn, client, renewal_id)
    clock.set_fixed(clock.parse(payment["link_expires_at"]) + timedelta(days=1))
    page = client.get(link)
    assert page.status_code == 410 and "This payment link has expired" in page.text and "Pay ₹" not in page.text


def test_a_paid_page_opened_late_still_needs_the_genuine_link(conn, client, make_renewal) -> None:
    """Only the signature and the row binding are let off the clock, never the signature itself."""
    renewal_id = make_renewal()["id"]
    payment, link = _walk(conn, client, renewal_id)
    clock.set_fixed(clock.parse(payment["link_expires_at"]) + timedelta(days=1))
    _late_paid(client, payment)
    raw, signature = link.rsplit("/", 1)[1].split(".")
    flipped = ("A" if signature[0] != "A" else "B") + signature[1:]
    page = client.get(f"/pay/{raw}.{flipped}")
    assert page.status_code == 400 and "Already paid" not in page.text


# ------------------------------------------------------------------ 2. typed questions after the hand-back


@pytest.mark.parametrize("asked", ["where is my policy?", "status?", "kab aayegi policy?"])
def test_after_the_hand_back_a_typed_question_never_promises_the_policy(conn, client, make_renewal, asked) -> None:
    renewal_id = make_renewal()["id"]
    payment, _ = _walk(conn, client, renewal_id)
    clock.set_fixed(clock.parse(payment["link_expires_at"]) + timedelta(days=1))  # the window is closed too
    _late_paid(client, payment)
    clock.advance(minutes=5)
    assert client.post(f"/api/console/conversations/{renewal_id}/release").json()["handled_by"] == "assistant"
    clock.advance(minutes=1)
    last = _last_id(conn)
    _inbound(client, renewal_id, {"kind": "text", "text": asked})
    new = _out(conn, renewal_id, last)
    said = " ".join(item["parsed"].get("text", "") for item in new).lower()
    assert "policy follows" not in said and "is confirmed" not in said
    assert [item["template_name"] for item in new] == [TEMPLATE]
    assert conn.execute("SELECT COUNT(*) FROM policies").fetchone()[0] == 0


def test_a_late_payer_can_still_ask_for_a_person_and_stop(conn, client, make_renewal) -> None:
    renewal_id = make_renewal()["id"]
    payment, _ = _walk(conn, client, renewal_id)
    clock.set_fixed(clock.parse(payment["link_expires_at"]) + timedelta(days=1))
    _late_paid(client, payment)
    clock.advance(minutes=5)
    client.post(f"/api/console/conversations/{renewal_id}/release")
    clock.advance(minutes=1)
    _inbound(client, renewal_id, {"kind": "text", "text": "STOP"})
    assert conn.execute("SELECT opted_out_at FROM renewals WHERE id = ?", (renewal_id,)).fetchone()[0] is not None


# ------------------------------------------------------------------ 3. an id SQLite cannot hold


def _forged(payload: dict[str, Any]) -> str:
    raw = base64.urlsafe_b64encode(json.dumps(payload).encode()).rstrip(b"=").decode()
    return f"{raw}.{'A' * 43}"


@pytest.mark.parametrize("huge", [2**63, 10**30, -1, 0])
def test_an_id_out_of_range_is_not_valid_not_a_server_error(client, huge) -> None:
    token = _forged({"payment_id": huge, "exp": 9999999999})
    assert client.get(f"/pay/{token}").status_code == 400
    assert client.post(f"/pay/{token}/submit", data={"outcome": "paid"}).status_code == 400
    document = _forged({"policy_id": huge, "scope": "policy_pdf", "exp": 9999999999})
    assert client.get(f"/api/policies/{huge}/pdf", params={"t": document}).status_code in (403, 422)
