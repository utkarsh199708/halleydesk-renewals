"""RR-105 (F25-B5): a correctly signed paid callback that arrives after the price hold has ended.

Decision (orchestrator, for the founder): treat it like the closed-renewal case. The payment is recorded
as paid (the provider's fact stays true), no policy is issued at the price that is no longer held, neither
the plain receipt nor a policy message goes out (one template says no policy follows, see
test_rr_pay_bugs_late_paid_chat.py), and a person is brought in on the console (reason "paid after the
hold ended", audit ``paid_after_hold``). The person decides whether to honour the held price or refund;
code does not. The hold ends at ``link_expires_at`` exactly (the same second the pay page answers 410).
A callback that arrives before that second is unchanged: the policy is issued.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest

from app import audit, clock, db
from app.models import PremiumBreakdown, Quote, make_quote_id
from app.payments import get_provider
from app.payments.service import get_payment

REASON = "paid after the hold ended"


@pytest.fixture
def paying(conn, make_renewal):
    """``paying(**renewal_columns)``: a renewal in payment_pending with a pending payment held for a day."""

    def build(hold_days: int = 1, **columns: Any) -> tuple[dict[str, Any], dict[str, Any], str]:
        renewal = make_renewal(state="payment_pending", **columns)
        quote = Quote(
            quote_id=make_quote_id(1, "SBI_GENERAL"), insurer_code="SBI_GENERAL", insurer_name="SBI General",
            cover_type="comprehensive", idv=750000, addons=[], ncb_percent=35,
            premium=PremiumBreakdown(
                own_damage=14000, ncb_discount=4900, addons=2500, third_party=2094, gst=516, total=14210
            ),
        )
        hold = clock.now() + timedelta(days=hold_days)
        cursor = conn.execute(
            "INSERT INTO quote_sets (renewal_id, inputs, quotes, valid_until, created_at) VALUES (?, '{}', '[]', ?, ?)",
            (renewal["id"], clock.iso(hold), clock.iso()),
        )
        set_id = int(cursor.lastrowid)
        quote.quote_id = make_quote_id(set_id, "SBI_GENERAL")
        conn.execute("UPDATE quote_sets SET quotes = ? WHERE id = ?", (db.to_json([quote.model_dump(mode="json")]), set_id))
        from app.payments.service import create_payment

        payment = create_payment(conn, renewal["id"], quote, hold)
        token = get_provider().create_link(payment["id"], ttl_seconds=30 * 24 * 3600).rsplit("/pay/", 1)[1]
        return renewal, payment, token

    return build


def _row(conn: Any, renewal_id: int) -> dict[str, Any]:
    return dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone())


def _policies(conn: Any) -> int:
    return conn.execute("SELECT COUNT(*) FROM policies").fetchone()[0]


def _templates_out(conn: Any, renewal_id: int) -> list[str | None]:
    rows = conn.execute("SELECT template_name FROM messages WHERE renewal_id = ? AND direction = 'out'", (renewal_id,))
    return [item["template_name"] for item in rows]


async def _signed_paid(payment: dict[str, Any]) -> dict[str, Any]:
    from app.engine.conversation import handle_payment_event

    provider = get_provider()
    headers, raw = provider.build_event(payment, "paid")
    return await handle_payment_event(provider.verify_callback(headers, raw))


def _to_hold_end(payment: dict[str, Any], seconds: int = 0) -> None:
    clock.set_fixed(clock.parse(payment["link_expires_at"]) + timedelta(seconds=seconds))


def _assert_handed_to_a_person(conn: Any, renewal: dict[str, Any], payment: dict[str, Any]) -> None:
    assert get_payment(conn, payment["id"])["status"] == "paid"  # the money that moved is recorded
    assert _policies(conn) == 0  # nothing is issued at the price that is no longer held
    after = _row(conn, renewal["id"])
    assert after["state"] == "payment_pending"
    assert after["handled_by"] == "operator" and after["handoff_reason"] == REASON
    (late,) = audit.list(conn, renewal["id"], action="paid_after_hold")
    assert late["detail"]["payment_id"] == payment["id"] and late["detail"]["amount"] == payment["amount"]
    assert late["detail"]["link_expires_at"] == payment["link_expires_at"]
    assert audit.list(conn, renewal["id"], action="policy_issued") == []
    assert audit.list(conn, renewal["id"], action="policy_issue_held") == []
    sent = _templates_out(conn, renewal["id"])
    assert "payment_received" not in sent and "policy_issued" not in sent  # no receipt, no policy message


@pytest.mark.parametrize("late_by", [0, 1, 3 * 24 * 3600], ids=["at the second", "one second after", "days after"])
async def test_a_paid_callback_after_the_hold_ended_brings_in_a_person(conn, client, paying, late_by) -> None:
    renewal, payment, token = paying()
    _to_hold_end(payment, late_by)
    assert client.get(f"/pay/{token}").status_code == 410  # the pay page's answer is unchanged
    assert (await _signed_paid(payment))["outcome"] == "needs a person"
    _assert_handed_to_a_person(conn, renewal, payment)


async def test_a_paid_callback_one_second_before_the_hold_ends_still_issues(conn, paying) -> None:
    renewal, payment, _ = paying()
    _to_hold_end(payment, -1)
    assert (await _signed_paid(payment))["outcome"] == "issued"
    assert _row(conn, renewal["id"])["state"] == "issued" and _policies(conn) == 1
    assert audit.list(conn, renewal["id"], action="paid_after_hold") == []


async def test_the_late_callback_over_http_is_recorded_and_issues_nothing(conn, client, paying) -> None:
    renewal, payment, _ = paying()
    _to_hold_end(payment, 60)
    headers, raw = get_provider().build_event(payment, "paid")
    answer = client.post("/api/payments/callback", content=raw, headers=headers)
    assert answer.status_code == 200 and answer.json()["outcome"] == "applied"
    _assert_handed_to_a_person(conn, renewal, payment)

    again = client.post("/api/payments/callback", content=raw, headers=headers)  # a replay changes nothing
    assert again.status_code == 200 and again.json()["outcome"] == "duplicate"
    assert len(audit.list(conn, renewal["id"], action="paid_after_hold")) == 1


async def test_a_late_callback_while_a_person_holds_the_conversation_is_not_held_for_issue(conn, paying) -> None:
    """The person-held path would issue at the hand-back; a late payment must not reach it."""
    renewal, payment, _ = paying(handled_by="operator", handoff_reason="asked for a person")
    _to_hold_end(payment, 5)
    assert (await _signed_paid(payment))["outcome"] == "needs a person"
    assert get_payment(conn, payment["id"])["status"] == "paid" and _policies(conn) == 0
    after = _row(conn, renewal["id"])
    assert after["state"] == "payment_pending" and after["handled_by"] == "operator"
    assert len(audit.list(conn, renewal["id"], action="paid_after_hold")) == 1
    assert audit.list(conn, renewal["id"], action="policy_issue_held") == []
    assert "payment_received" not in _templates_out(conn, renewal["id"])


async def test_the_already_paid_page_says_why_no_policy_followed(conn, client, paying) -> None:
    _, payment, token = paying()
    _to_hold_end(payment, 1)
    await _signed_paid(payment)
    page = client.get(f"/pay/{token}")
    assert page.status_code == 200 and "Already paid" in page.text
    assert "No policy has been issued on this payment, because the price hold had ended before it was confirmed." in page.text
    assert "closed first" not in page.text and "Your policy is in the chat" not in page.text


# ------------------------------------------------------------------ the gate's cases: the demo's 7-day hold


@pytest.mark.parametrize(
    "late", [timedelta(days=7, seconds=1), timedelta(days=8), timedelta(days=30)], ids=["7d 1s", "8 days", "30 days"]
)
async def test_a_seven_day_hold_paid_callback_after_it_ended_does_not_issue(conn, client, paying, late) -> None:
    renewal, payment, _ = paying(hold_days=7)
    clock.advance(seconds=int(late.total_seconds()))
    headers, raw = get_provider().build_event(payment, "paid")
    answer = client.post("/api/payments/callback", content=raw, headers=headers)
    assert answer.status_code == 200 and answer.json()["outcome"] == "applied"
    _assert_handed_to_a_person(conn, renewal, payment)


async def test_a_seven_day_hold_paid_callback_in_its_last_second_still_issues(conn, client, paying) -> None:
    renewal, payment, _ = paying(hold_days=7)
    clock.advance(days=7, seconds=-1)  # store.hold_ended: the hold ends at link_expires_at exactly
    headers, raw = get_provider().build_event(payment, "paid")
    assert client.post("/api/payments/callback", content=raw, headers=headers).json()["outcome"] == "applied"
    assert _row(conn, renewal["id"])["state"] == "issued" and _policies(conn) == 1


async def test_a_duplicate_late_callback_changes_nothing(conn, client, paying) -> None:
    renewal, payment, _ = paying(hold_days=7)
    clock.advance(days=8)
    headers, raw = get_provider().build_event(payment, "paid")
    assert client.post("/api/payments/callback", content=raw, headers=headers).json()["outcome"] == "applied"
    before_messages = conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
    before_audit = conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
    again = client.post("/api/payments/callback", content=raw, headers=headers)
    assert again.status_code == 200 and again.json()["outcome"] == "duplicate"
    assert conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == before_messages
    assert conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0] == before_audit
    assert _policies(conn) == 0 and len(audit.list(conn, renewal["id"], action="paid_after_hold")) == 1
