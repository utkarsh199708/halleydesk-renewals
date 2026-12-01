"""RR-105 gate findings 2 and 3: what the chat tells a payer whose payment arrived after the price hold ended.

Finding 2: the hold is 7 days, so the 24-hour window is almost always closed when such a payment arrives,
and the standard handoff line (a session message) was refused: the payer heard nothing. Now one approved
template, ``payment_received_hold_ended``, confirms the payment and its reference and says that no policy
was issued because the price hold had ended. It goes out with the window open or closed.

Finding 3: after the hand-back the renewal is still ``payment_pending`` with a paid payment. "I have paid"
and Check again must not say "I do not see a payment" or "it usually confirms within a few minutes": they
repeat the same template. The renewal is not moved to ``paid`` (the hand-back would then issue a policy at
the expired price), and no policy is issued.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from app import audit, clock
from app.config import get_settings
from app.db import from_json
from app.payments import get_provider
from app.payments.service import get_payment

TEMPLATE = "payment_received_hold_ended"


def _inbound(client: Any, renewal_id: int, body: dict[str, Any]) -> None:
    response = client.post(f"/api/sim/conversations/{renewal_id}/inbound", json=body)
    assert response.status_code == 200, response.text


def _out(conn: Any, renewal_id: int, after_id: int = 0) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM messages WHERE renewal_id = ? AND direction = 'out' AND id > ? ORDER BY id", (renewal_id, after_id)
    )
    return [{**dict(item), "text": (from_json(item["body"], {}) or {}).get("text", "")} for item in rows]


def _last_id(conn: Any) -> int:
    return conn.execute("SELECT COALESCE(MAX(id), 0) FROM messages").fetchone()[0]


def _to_payment_pending(conn: Any, client: Any, renewal_id: int) -> dict[str, Any]:
    assert client.post(f"/api/console/renewals/{renewal_id}/remind").json()["sent"] is True
    clock.advance(minutes=1)
    _inbound(client, renewal_id, {"kind": "button", "id": "see_options"})
    choose = next(
        item["id"]
        for message in reversed(_out(conn, renewal_id))
        for item in (from_json(message["body"], {}) or {}).get("rows", [])
        if item["id"].startswith("choose:") and item["id"].endswith("SBI_GENERAL")
    )
    clock.advance(minutes=1)
    _inbound(client, renewal_id, {"kind": "list", "id": choose})
    clock.advance(minutes=1)
    _inbound(client, renewal_id, {"kind": "button", "id": "confirm_pay"})
    return dict(conn.execute("SELECT * FROM payments WHERE renewal_id = ?", (renewal_id,)).fetchone())


def _late_paid(conn: Any, client: Any, payment: dict[str, Any]) -> dict[str, Any]:
    headers, raw = get_provider().build_event(payment, "paid")
    answer = client.post("/api/payments/callback", content=raw, headers=headers)
    assert answer.status_code == 200 and answer.json()["outcome"] == "applied"
    return get_payment(conn, payment["id"])


def _expected(paid: dict[str, Any]) -> str:
    from app.channel.templates import rupees

    return (
        f"Payment of {rupees(int(paid['amount']))} received. Reference {paid['provider_ref']}. "
        "The price hold had ended before the payment was confirmed, so no policy has been issued. "
        f"A member of the {get_settings().partner_name} team will contact you about the payment. "
        "(Demo: simulated payment.)"
    )


def _policies(conn: Any) -> int:
    return conn.execute("SELECT COUNT(*) FROM policies").fetchone()[0]


def test_with_the_window_closed_the_late_payer_gets_one_template(conn, client, make_renewal) -> None:
    renewal_id = make_renewal()["id"]
    payment = _to_payment_pending(conn, client, renewal_id)
    clock.set_fixed(clock.parse(payment["link_expires_at"]) + timedelta(days=1))  # no owner message since
    last = _last_id(conn)
    refused = len(audit.list(conn, renewal_id, action="send_refused"))

    paid = _late_paid(conn, client, payment)
    new = _out(conn, renewal_id, last)
    assert [item["template_name"] for item in new] == [TEMPLATE]
    assert new[0]["status"] == "sent" and new[0]["text"] == _expected(paid)
    assert len(audit.list(conn, renewal_id, action="send_refused")) == refused
    assert _policies(conn) == 0 and paid["status"] == "paid"
    row = dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone())
    assert row["handled_by"] == "operator" and row["handoff_reason"] == "paid after the hold ended"


def test_with_the_window_open_the_late_payer_gets_the_same_template(conn, client, make_renewal) -> None:
    renewal_id = make_renewal()["id"]
    payment = _to_payment_pending(conn, client, renewal_id)
    clock.set_fixed(clock.parse(payment["link_expires_at"]) + timedelta(minutes=5))
    _inbound(client, renewal_id, {"kind": "text", "text": "I have paid"})  # opens the 24-hour window
    clock.advance(minutes=1)
    last = _last_id(conn)
    paid = _late_paid(conn, client, payment)
    new = _out(conn, renewal_id, last)
    assert [item["template_name"] for item in new] == [TEMPLATE]
    assert new[0]["status"] == "sent" and new[0]["text"] == _expected(paid)


def test_after_the_hand_back_the_chat_never_says_there_is_no_payment(conn, client, make_renewal) -> None:
    renewal_id = make_renewal()["id"]
    payment = _to_payment_pending(conn, client, renewal_id)
    clock.set_fixed(clock.parse(payment["link_expires_at"]) + timedelta(days=1))
    paid = _late_paid(conn, client, payment)
    clock.advance(minutes=5)
    released = client.post(f"/api/console/conversations/{renewal_id}/release").json()
    assert released["handled_by"] == "assistant"
    row = dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone())
    assert row["state"] == "payment_pending" and _policies(conn) == 0  # nothing issued at the hand-back

    from tests.test_rr_engine_bugs_optout import offer_card

    for step in ({"kind": "text", "text": "I have paid, where is my policy?"}, {"kind": "button", "id": "check_again"}):
        clock.advance(minutes=1)
        if step.get("id") == "check_again":
            # RR-102: a tap counts only from the last card; this is the payment-not-seen card that offers it
            offer_card(renewal_id, "check_again", "talk_to_person", kind="buttons")
        last = _last_id(conn)
        _inbound(client, renewal_id, step)
        new = _out(conn, renewal_id, last)
        said = " ".join(item["text"] for item in new)
        assert "do not see a payment" not in said and "a few minutes" not in said, step
        assert [item["template_name"] for item in new] == [TEMPLATE], step
        assert new[0]["text"] == _expected(paid)
    assert _policies(conn) == 0 and get_payment(conn, payment["id"])["status"] == "paid"
    assert dict(conn.execute("SELECT state FROM renewals WHERE id = ?", (renewal_id,)).fetchone())["state"] == (
        "payment_pending"
    )


def test_an_opted_out_payer_still_gets_the_receipt_that_says_no_policy_follows(conn, client, make_renewal) -> None:
    """PRD 4.8: after STOP, the payment messages still go out (they are owed for money that moved)."""
    from app.engine import send as outbound

    renewal_id = make_renewal()["id"]
    payment = _to_payment_pending(conn, client, renewal_id)
    clock.set_fixed(clock.parse(payment["link_expires_at"]) + timedelta(days=1))
    conn.execute("UPDATE renewals SET opted_out_at = ? WHERE id = ?", (clock.iso(), renewal_id))
    last = _last_id(conn)
    paid = _late_paid(conn, client, payment)
    new = _out(conn, renewal_id, last)
    assert [item["template_name"] for item in new] == [TEMPLATE] and new[0]["text"] == _expected(paid)
    assert {"payment_received_no_policy", TEMPLATE} <= set(outbound.PAYMENT_TEMPLATES)
