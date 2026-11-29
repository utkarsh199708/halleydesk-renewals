"""RR-10 regression: a signed payment event while the owner waits for a person (KNOWN_ISSUES item 23).

Fixed on main by rr-24-payment-handoff and pinned in tests/test_engine.py at engine level, after
**Take over**. This drives the case that test does not: the owner taps **Talk to a person** with the pay
link open (nobody has taken over yet), and the provider's signed event comes in over the real callback
route. The payment is recorded and the receipt sent, no policy is issued while a person holds the chat,
and **Hand back to the assistant** issues it once.
"""

from __future__ import annotations

from typing import Any

from app import audit, clock
from app.payments import get_provider
from tests.test_review_fixes import Phone, count, row


def test_a_signed_payment_while_waiting_for_a_person_holds_the_policy_until_the_hand_back(client, conn, make_renewal) -> None:
    phone = Phone(client)
    rohan = make_renewal()["id"]
    phone.drive_to(rohan, "payment_pending")
    clock.advance(minutes=1)
    phone.tap(rohan, "talk_to_person")
    waiting = row(conn, rohan)
    assert waiting["handled_by"] == "operator" and waiting["handoff_reason"] is not None

    payment: dict[str, Any] = dict(conn.execute("SELECT * FROM payments WHERE renewal_id = ?", (rohan,)).fetchone())
    headers, raw = get_provider().build_event(payment, "paid")
    clock.advance(minutes=1)
    assert client.post("/api/payments/callback", content=raw, headers=headers).status_code == 200

    held = row(conn, rohan)
    assert held["state"] == "paid" and held["handled_by"] == "operator"
    assert count(conn, "policies", rohan) == 0
    assert len(audit.list(conn, rohan, action="policy_issue_held")) == 1
    outs = [r["template_name"] for r in conn.execute(
        "SELECT template_name FROM messages WHERE renewal_id = ? AND direction = 'out' ORDER BY id", (rohan,))]
    assert outs.count("payment_received") == 1 and "policy_issued" not in outs

    # The same signed event again changes nothing.
    assert client.post("/api/payments/callback", content=raw, headers=headers).status_code == 200
    assert count(conn, "policies", rohan) == 0

    clock.advance(minutes=1)
    assert client.post(f"/api/console/conversations/{rohan}/release").status_code == 200
    after = row(conn, rohan)
    assert after["state"] == "issued" and after["handled_by"] == "assistant"
    assert count(conn, "policies", rohan) == 1
    outs = [r["template_name"] for r in conn.execute(
        "SELECT template_name FROM messages WHERE renewal_id = ? AND direction = 'out' ORDER BY id", (rohan,))]
    assert outs.count("payment_received") == 1 and "policy_issued" in outs
