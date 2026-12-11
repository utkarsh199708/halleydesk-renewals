"""RR-140 (R2-6): Remind me later acts only on a renewal that was sent a card offering it.

On a due renewal with no card sent, a tap on Remind me later used to open the Remind me later list, and a tap
on its Sold row closed the renewal and pushed the status to the outbox. Now the first tap is refused and audited
as ``unknown_tap`` (RR-102), so the list never opens and the follow-up Sold tap is refused too. Talk to a person
stays reachable with no card (PRD 4.1 rule 5). A tap on a card that was sent still works.

No key, no network.
"""

from __future__ import annotations

from typing import Any

from app import audit
from app.engine import send as outbound  # noqa: F401  (loads the engine's registrations)
from app.engine.conversation import handle_inbound
from app.engine.reminders import send_reminder
from app.models import AssistantReply, InboundMessage
from tests.test_rr_engine_bugs_optout import offer_card


class Stub:
    def __init__(self) -> None:
        self.calls = 0

    async def reply(self, ctx: Any) -> AssistantReply:
        self.calls += 1
        return AssistantReply(text="Here is what I can tell you.", answered_by="simulated")


def tap(tap_id: str, kind: str = "button") -> InboundMessage:
    return InboundMessage(kind=kind, id=tap_id, text="")


def row(conn, renewal_id: int) -> dict:
    return dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone())


def outbox_count(conn) -> int:
    return conn.execute("SELECT COUNT(*) FROM v2_outbox").fetchone()[0]


def out_count(conn, renewal_id: int) -> int:
    return conn.execute("SELECT COUNT(*) FROM messages WHERE renewal_id = ? AND direction = 'out'", (renewal_id,)).fetchone()[0]


def row_ids(messages: list[dict]) -> list[str]:
    return [item["id"] for message in messages for item in message["body"].get("rows", [])]


async def test_remind_later_on_a_renewal_with_no_card_is_refused_and_audited(conn, make_renewal) -> None:
    renewal_id = make_renewal()["id"]
    assert row(conn, renewal_id)["state"] == "due"
    sent = await handle_inbound(renewal_id, tap("remind_later"), assistant=Stub())
    assert [item["detail"]["tap_id"] for item in audit.list(conn, renewal_id, action="unknown_tap")] == ["remind_later"]
    assert row(conn, renewal_id)["state"] != "closed" and row(conn, renewal_id)["snooze_until"] is None
    assert "sold" not in row_ids(sent) and "snooze:3d" not in row_ids(sent)  # the Remind me later list did not open


async def test_the_sold_row_cannot_close_a_renewal_that_was_never_sent_a_card(conn, make_renewal) -> None:
    renewal_id = make_renewal()["id"]
    await handle_inbound(renewal_id, tap("remind_later"), assistant=Stub())
    before = outbox_count(conn)
    await handle_inbound(renewal_id, tap("sold", "list"), assistant=Stub())
    assert row(conn, renewal_id)["state"] != "closed" and row(conn, renewal_id)["closed_reason"] is None
    assert outbox_count(conn) == before
    taps = [item["detail"]["tap_id"] for item in audit.list(conn, renewal_id, action="unknown_tap")]
    assert taps == ["remind_later", "sold"]


async def test_snooze_rows_cannot_act_on_a_renewal_that_was_never_sent_a_card(conn, make_renewal) -> None:
    renewal_id = make_renewal()["id"]
    await handle_inbound(renewal_id, tap("snooze:3d", "list"), assistant=Stub())
    assert row(conn, renewal_id)["snooze_until"] is None and row(conn, renewal_id)["state"] != "closed"


async def test_talk_to_person_stays_reachable_with_no_card(conn, make_renewal) -> None:
    renewal_id = make_renewal()["id"]
    await handle_inbound(renewal_id, tap("talk_to_person"), assistant=Stub())
    assert audit.list(conn, renewal_id, action="unknown_tap") == []
    assert row(conn, renewal_id)["handled_by"] == "operator"


async def test_remind_later_still_opens_its_list_after_a_reminder_was_sent(conn, make_renewal) -> None:
    renewal_id = make_renewal()["id"]
    send_reminder(renewal_id, "operator")
    sent = await handle_inbound(renewal_id, tap("remind_later"), assistant=Stub())
    assert len(sent) == 1 and sent[0]["kind"] == "list" and "sold" in row_ids(sent)
    assert audit.list(conn, renewal_id, action="unknown_tap") == []


async def test_sold_from_the_list_still_closes_a_renewal_that_was_sent_a_card(conn, make_renewal) -> None:
    renewal_id = make_renewal()["id"]
    send_reminder(renewal_id, "operator")
    await handle_inbound(renewal_id, tap("remind_later"), assistant=Stub())
    await handle_inbound(renewal_id, tap("sold", "list"), assistant=Stub())
    assert row(conn, renewal_id)["state"] == "closed" and row(conn, renewal_id)["closed_reason"] == "sold"


async def test_remind_later_works_from_any_card_that_offered_it(conn, make_renewal) -> None:
    renewal_id = make_renewal(state="quotes_shown")["id"]
    offer_card(renewal_id, "remind_later", "talk_to_person", kind="buttons")
    offer_card(renewal_id, "choose:x", kind="list")  # a later card that no longer lists it
    sent = await handle_inbound(renewal_id, tap("remind_later"), assistant=Stub())
    assert "sold" in row_ids(sent) and audit.list(conn, renewal_id, action="unknown_tap") == []
