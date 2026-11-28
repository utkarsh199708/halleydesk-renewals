"""RR-85: owner self-service after issue: policy copy, next year's renewal record, one-tap rating."""

from __future__ import annotations

from typing import Any

import pytest

from app import clock
from app.engine import registry
from app.engine.conversation import handle_inbound, handle_payment_event
from app.models import AssistantReply, InboundMessage
from tests.test_engine import StubAssistant, choose_id, out_messages, paid_event, row, say, tap
from app.engine.reminders import send_reminder

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


async def _issued(conn, make_renewal) -> int:
    renewal = make_renewal()
    rid = renewal["id"]
    stub = StubAssistant()
    send_reminder(rid, "operator")
    prices = await handle_inbound(rid, tap("see_options"), assistant=stub)
    await handle_inbound(rid, tap(choose_id(prices, "SBI_GENERAL")), assistant=stub)
    await handle_inbound(rid, tap("confirm_pay"), assistant=stub)
    await handle_payment_event(paid_event(conn, rid))
    assert row(conn, rid)["state"] == "issued"
    return rid


def _policy(conn, rid):
    return dict(conn.execute("SELECT * FROM policies WHERE renewal_id = ?", (rid,)).fetchone())


async def test_next_year_is_recorded_30_days_before_new_end(conn, make_renewal) -> None:
    rid = await _issued(conn, make_renewal)
    from app.engine import self_service
    rec = self_service.next_renewal_of(conn, rid)
    assert rec is not None
    from datetime import date, timedelta
    from app.policy.issue import get_policy
    end = date.fromisoformat(str(get_policy(conn, _policy(conn, rid)["id"])["end_date"])[:10])
    assert date.fromisoformat(rec["policy_end"]) == end
    assert date.fromisoformat(rec["next_end"]).year == end.year + 1
    assert date.fromisoformat(rec["remind_on"]) == date.fromisoformat(rec["next_end"]) - timedelta(days=30)


async def test_recording_twice_keeps_one_row(conn, make_renewal) -> None:
    from app.engine import self_service
    rid = await _issued(conn, make_renewal)
    from app.policy.issue import get_policy
    self_service.record_next_renewal(conn, rid, get_policy(conn, _policy(conn, rid)["id"]))
    assert conn.execute("SELECT COUNT(*) FROM settings WHERE key LIKE 'self_service.next_renewal.%'").fetchone()[0] == 1


async def test_policy_copy_on_request_uses_the_signed_link(conn, make_renewal) -> None:
    rid = await _issued(conn, make_renewal)
    before = len(out_messages(conn, rid))
    stub = StubAssistant()
    await handle_inbound(rid, tap("policy_copy"), assistant=stub)
    assert stub.calls == []
    new = out_messages(conn, rid)[before:]
    docs = [m for m in new if m["body"].get("document_url")]
    assert len(docs) == 1
    assert f"/api/policies/{_policy(conn, rid)['id']}/pdf?t=" in docs[0]["body"]["document_url"]


async def test_policy_copy_not_offered_before_issue(conn, make_renewal) -> None:
    renewal = make_renewal()
    send_reminder(renewal["id"], "operator")
    await handle_inbound(renewal["id"], tap("policy_copy"), assistant=StubAssistant())
    assert not [m for m in out_messages(conn, renewal["id"]) if m["body"].get("document_url")]


async def test_rating_card_offered_and_tap_stores_it(conn, make_renewal) -> None:
    from app.engine import self_service
    rid = await _issued(conn, make_renewal)
    await handle_inbound(rid, say("rate"), assistant=StubAssistant())
    card = [m for m in out_messages(conn, rid) if m["kind"] == "list" and any(r["id"].startswith("rate:") for r in m["body"].get("rows", []))]
    assert card and [r["id"] for r in card[-1]["body"]["rows"]] == [f"rate:{n}" for n in range(1, 6)]
    await handle_inbound(rid, tap("rate:4"), assistant=StubAssistant())
    assert self_service.rating_of(conn, rid) == 4
    await handle_inbound(rid, tap("rate:2"), assistant=StubAssistant())
    assert self_service.rating_of(conn, rid) == 2


async def test_rating_refused_before_issue_and_out_of_range(conn, make_renewal) -> None:
    renewal = make_renewal()
    send_reminder(renewal["id"], "operator")
    await handle_inbound(renewal["id"], tap("rate:5"), assistant=StubAssistant())
    assert conn.execute("SELECT COUNT(*) FROM settings WHERE key LIKE 'self_service.rating.%'").fetchone()[0] == 0
    rid = await _issued(conn, make_renewal)
    await handle_inbound(rid, tap("rate:9"), assistant=StubAssistant())
    assert conn.execute("SELECT COUNT(*) FROM settings WHERE key LIKE 'self_service.rating.%'").fetchone()[0] == 0


async def test_no_message_is_added_by_issue(conn, make_renewal) -> None:
    rid = await _issued(conn, make_renewal)
    assert [m["template_name"] for m in out_messages(conn, rid)[-2:]] == ["payment_received", "policy_issued"]


async def test_opted_out_owner_gets_no_copy(conn, make_renewal) -> None:
    rid = await _issued(conn, make_renewal)
    await handle_inbound(rid, say("STOP"), assistant=StubAssistant())
    n = len(out_messages(conn, rid))
    await handle_inbound(rid, tap("policy_copy"), assistant=StubAssistant())
    assert not [m for m in out_messages(conn, rid)[n:] if m["body"].get("document_url")]


def test_rating_ids_registered() -> None:
    import app.engine  # noqa: F401
    assert registry.is_registered("rate:3") and registry.is_registered("policy_copy")
