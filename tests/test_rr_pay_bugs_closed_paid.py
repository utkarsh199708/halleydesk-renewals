"""RR-104 (F25-B4): after a late paid event on a closed renewal, the owner is told that no policy will follow.

The line that says so used to be a session message: once the 24-hour window had closed it was refused
(``send_refused``), and only the ``payment_received`` receipt went out, which reads like a normal
purchase. Now one approved template, ``payment_received_no_policy``, says both things (the payment and
its reference, and that no policy was issued because the renewal was closed first), so it goes out
with the window open or closed (PRD 4.3, 4.9). No ``payment_received`` receipt is sent in this case.
"""

from __future__ import annotations

from typing import Any

from app import audit, clock
from app.config import get_settings
from app.payments import get_provider
from app.payments.service import get_payment

TEMPLATE = "payment_received_no_policy"


def _inbound(client: Any, renewal_id: int, body: dict[str, Any]) -> None:
    assert client.post(f"/api/sim/conversations/{renewal_id}/inbound", json=body).status_code == 200


def _choose_id(conn: Any, renewal_id: int) -> str:
    from app.engine import send as outbound

    rows = conn.execute("SELECT * FROM messages WHERE renewal_id = ? AND direction = 'out' ORDER BY id", (renewal_id,))
    for message in reversed([outbound.message_dict(item) for item in rows]):
        for item in message["body"].get("rows", []):
            if item["id"].startswith("choose:") and item["id"].endswith("SBI_GENERAL"):
                return item["id"]
    raise AssertionError("no Choose row")


def _to_closed_with_open_payment(conn: Any, client: Any, renewal_id: int) -> dict[str, Any]:
    assert client.post(f"/api/console/renewals/{renewal_id}/remind").json()["sent"] is True
    clock.advance(minutes=1)
    _inbound(client, renewal_id, {"kind": "button", "id": "see_options"})
    clock.advance(minutes=1)
    _inbound(client, renewal_id, {"kind": "list", "id": _choose_id(conn, renewal_id)})
    clock.advance(minutes=1)
    _inbound(client, renewal_id, {"kind": "button", "id": "confirm_pay"})
    payment = dict(conn.execute("SELECT * FROM payments WHERE renewal_id = ?", (renewal_id,)).fetchone())
    clock.advance(minutes=1)
    # RR-102: the reminder's Not my car no longer closes a renewal while its link is open (no card offers a
    # closure then); a closure that still happens goes through the same building block.
    from app import db
    from app.engine import conversation

    with db.transaction(conn):
        assert conversation.close_renewal(conn, renewal_id, "not_my_car", "owner")
    assert conn.execute("SELECT state FROM renewals WHERE id = ?", (renewal_id,)).fetchone()[0] == "closed"
    return payment


def _after(conn: Any, renewal_id: int, last_id: int) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT * FROM messages WHERE renewal_id = ? AND direction = 'out' AND id > ? ORDER BY id",
                        (renewal_id, last_id))
    from app.db import from_json

    return [{**dict(item), "text": (from_json(item["body"], {}) or {}).get("text", "")} for item in rows]


def _last_id(conn: Any) -> int:
    return conn.execute("SELECT COALESCE(MAX(id), 0) FROM messages").fetchone()[0]


def _expected_text(payment: dict[str, Any]) -> str:
    from app.channel.templates import rupees

    return (
        f"Payment of {rupees(int(payment['amount']))} received. Reference {payment['provider_ref']}. "
        "This renewal was closed before the payment was confirmed, so no policy has been issued. "
        f"A member of the {get_settings().partner_name} team will contact you about the payment. "
        "(Demo: simulated payment.)"
    )


def _send_late_paid(conn: Any, client: Any, payment: dict[str, Any]) -> dict[str, Any]:
    headers, raw = get_provider().build_event(payment, "paid")
    answer = client.post("/api/payments/callback", content=raw, headers=headers)
    assert answer.status_code == 200 and answer.json()["outcome"] == "applied"
    return get_payment(conn, payment["id"])


def test_with_the_window_closed_the_owner_is_told_no_policy_will_follow(conn, client, make_renewal) -> None:
    renewal_id = make_renewal()["id"]
    payment = _to_closed_with_open_payment(conn, client, renewal_id)
    clock.advance(days=2)  # no owner message since: the 24-hour window has closed
    last = _last_id(conn)
    refused_before = len(audit.list(conn, renewal_id, action="send_refused"))

    paid = _send_late_paid(conn, client, payment)
    assert paid["status"] == "paid"
    assert conn.execute("SELECT COUNT(*) FROM policies").fetchone()[0] == 0
    row = dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone())
    assert row["state"] == "closed" and row["handled_by"] == "operator"
    assert audit.list(conn, renewal_id, action="handoff_raised")

    new = _after(conn, renewal_id, last)
    assert [item["template_name"] for item in new] == [TEMPLATE]  # one message, and it is not the plain receipt
    assert new[0]["status"] == "sent" and new[0]["text"] == _expected_text(paid)
    assert len(audit.list(conn, renewal_id, action="send_refused")) == refused_before  # nothing was refused


def test_with_the_window_open_the_same_single_template_goes_out(conn, client, make_renewal) -> None:
    renewal_id = make_renewal()["id"]
    payment = _to_closed_with_open_payment(conn, client, renewal_id)
    last = _last_id(conn)
    paid = _send_late_paid(conn, client, payment)
    new = _after(conn, renewal_id, last)
    assert [item["template_name"] for item in new] == [TEMPLATE]
    assert new[0]["status"] == "sent" and new[0]["text"] == _expected_text(paid)
    assert "payment_received" not in [item["template_name"] for item in new]


def test_the_template_is_registered_and_names_no_policy_details(make_renewal) -> None:
    from app.channel import templates
    from app.channel.limits import validate

    assert TEMPLATE in templates.TEMPLATE_NAMES and templates.category_for(TEMPLATE) == "utility"
    message = templates.render(TEMPLATE, make_renewal(), amount=14210, provider_ref="DEMO-PAY-ABC123")
    validate(message)
    assert message.category == "template" and message.meta.template_name == TEMPLATE
    for detail in ("DL3C", "Nexon", "Dec", "policy number", "DEMO-SBI"):
        assert detail not in message.text
