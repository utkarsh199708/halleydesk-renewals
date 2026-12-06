"""The conversation engine (PRD sections 4, 10 and 11.4): send path, cards, taps, free text, payment, console actions.

Every test runs with a stub assistant passed through the ``assistant`` argument: no key, no
network, no model. An autouse fixture checks every message the engine hands to the channel
against the channel limits.
"""

from __future__ import annotations

import json
import re
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from app import audit, clock, db
from app.channel.limits import validate
from app.engine import cards, conversation, handlers, reminders
from app.engine import send as outbound
from app.engine.conversation import handle_inbound, handle_payment_event, operator_reply, release, takeover
from app.engine.reminders import send_reminder
from app.interfaces import ChannelLimitError, ChannelRefused
from app.models import AssistantReply, Button, InboundMessage, MessageMeta, OutboundMessage, PaymentEvent
from app.payments import get_provider
from app.quotes import compare, store

FUNNEL = ("reminder_sent", "owner_replied", "quotes_shown", "insurer_chosen", "payment_confirmed", "policy_issued")
OPT_OUT_WORDS = ["STOP", "stop", "sToP", "Unsubscribe", "Stop Messages", "Band Karo", "MAT BHEJO"]


# ------------------------------------------------------------------ helpers


class StubAssistant:
    """An assistant that says one fixed thing, records its calls and checks how it was called."""

    def __init__(self, text: str = "Here is what I can tell you.", **fields: Any) -> None:
        self.text = text
        self.fields = fields
        self.calls: list[Any] = []

    async def reply(self, ctx: Any) -> AssistantReply:
        assert ctx.conn is not None, "the engine passes its connection"
        assert ctx.conn.in_transaction is False, "the assistant is awaited with no transaction open"
        self.calls.append(ctx)
        return AssistantReply(text=self.text, answered_by=self.fields.pop("answered_by", "simulated"), **self.fields)


def tap(tap_id: str, title: str = "") -> InboundMessage:
    return InboundMessage(kind="list" if tap_id.startswith("choose:") else "button", id=tap_id, text=title)


def say(text: str) -> InboundMessage:
    return InboundMessage(kind="text", text=text)


def row(conn, renewal_id: int) -> dict:
    return dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone())


def count(conn, table: str) -> int:
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def out_messages(conn, renewal_id: int) -> list[dict]:
    rows = conn.execute("SELECT * FROM messages WHERE renewal_id = ? AND direction = 'out' ORDER BY id", (renewal_id,))
    return [outbound.message_dict(item) for item in rows]


def out_messages_no_rating(conn, renewal_id: int) -> list[dict]:
    """The outbound messages without the one-tap rating card that follows the policy message (RR-85)."""
    return [m for m in out_messages(conn, renewal_id)
            if not any(str(r.get("id", "")).startswith("rate:") for r in m["body"].get("rows", []))]


def actions(conn, renewal_id: int) -> list[str]:
    return [item["action"] for item in audit.list(conn, renewal_id)]


def statuses(conn, renewal_id: int) -> list[str]:
    rows = conn.execute("SELECT payload FROM v2_outbox WHERE renewal_id = ? AND kind = 'status' ORDER BY id", (renewal_id,))
    return [json.loads(item["payload"])["event"] for item in rows]


def changed(before: dict, after: dict) -> set[str]:
    return {key for key in before if before[key] != after[key]}


def choose_id(messages: list[dict], insurer_code: str) -> str:
    for message in reversed(messages):
        for item in message["body"].get("rows", []):
            if item["id"].startswith("choose:") and item["id"].endswith(f"-{insurer_code}"):
                return item["id"]
    raise AssertionError(f"no Choose row for {insurer_code}")


def paid_event(conn, renewal_id: int, outcome: str = "paid") -> PaymentEvent:
    """A signed event from the simulated provider, checked the way the callback route checks it."""
    payment = dict(conn.execute("SELECT * FROM payments WHERE renewal_id = ? ORDER BY id DESC", (renewal_id,)).fetchone())
    provider = get_provider()
    headers, raw_body = provider.build_event(payment, outcome)
    return provider.verify_callback(headers, raw_body)


@pytest.fixture(autouse=True)
def every_card_passes_the_channel_limits(monkeypatch):
    """Check each message the engine sends against app.channel.limits.validate (an acceptance check)."""
    real = outbound.get_channel()
    sent: list[OutboundMessage] = []
    problems: list[str] = []

    class Checking:
        def send(self, conn, renewal_id, message):
            sent.append(message)
            try:
                validate(message)
            except ChannelLimitError as error:
                problems.append(str(error))
            return real.send(conn, renewal_id, message)

    monkeypatch.setattr(outbound, "get_channel", lambda: Checking())
    yield sent
    assert problems == []


@pytest.fixture
def journey(conn, make_renewal):
    """``await journey("payment_pending")`` drives a new renewal to that state through the real engine."""

    async def drive(target: str = "quotes_shown", insurer: str = "SBI_GENERAL", **overrides: Any) -> dict:
        renewal = make_renewal(**overrides)
        renewal_id = renewal["id"]
        stub = StubAssistant()
        steps = ["reminded", "engaged", "quotes_shown", "insurer_chosen", "payment_pending", "issued"]
        assert target in steps
        send_reminder(renewal_id, "operator")
        if target == "reminded":
            return row(conn, renewal_id)
        if target == "engaged":
            await handle_inbound(renewal_id, say("hello"), assistant=stub)
            return row(conn, renewal_id)
        prices = await handle_inbound(renewal_id, tap("see_options"), assistant=stub)
        if target != "quotes_shown":
            await handle_inbound(renewal_id, tap(choose_id(prices, insurer)), assistant=stub)
        if target in ("payment_pending", "issued"):
            await handle_inbound(renewal_id, tap("confirm_pay"), assistant=stub)
        if target == "issued":
            await handle_payment_event(paid_event(conn, renewal_id))
        assert stub.calls == []  # taps never reach the assistant
        assert row(conn, renewal_id)["state"] == target
        return row(conn, renewal_id)

    return drive


# ------------------------------------------------------------------ the happy path


async def test_happy_path_ends_in_one_issued_policy(conn, make_renewal) -> None:
    renewal = make_renewal()
    renewal_id = renewal["id"]
    stub = StubAssistant()

    assert send_reminder(renewal_id, "operator").sent is True
    clock.advance(minutes=2)
    prices = await handle_inbound(renewal_id, tap("see_options", "View policy details"), assistant=stub)
    assert row(conn, renewal_id)["state"] == "quotes_shown"
    assert len(prices) == 1 and "sample prices" in prices[0]["body"]["text"]

    clock.advance(minutes=1)
    summary = await handle_inbound(renewal_id, tap(choose_id(prices, "SBI_GENERAL"), "Choose SBI General"), assistant=stub)
    assert row(conn, renewal_id)["state"] == "insurer_chosen"
    assert "You chose SBI General" in summary[0]["body"]["text"]
    assert count(conn, "payments") == 0  # no payment exists before the confirm tap

    clock.advance(minutes=1)
    link = await handle_inbound(renewal_id, tap("confirm_pay", "Confirm and pay"), assistant=stub)
    assert row(conn, renewal_id)["state"] == "payment_pending"
    assert link[0]["kind"] == "link_button" and "/pay/" in link[0]["body"]["link_url"]
    payment = dict(conn.execute("SELECT * FROM payments").fetchone())
    assert payment["status"] == "pending" and payment["insurer_code"] == "SBI_GENERAL"

    clock.advance(minutes=1)
    result = await handle_payment_event(paid_event(conn, renewal_id))
    assert result == {"outcome": "issued", "renewal_id": renewal_id}
    assert stub.calls == []

    final = row(conn, renewal_id)
    assert final["state"] == "issued" and final["chosen_quote_id"].endswith("-SBI_GENERAL")
    assert count(conn, "policies") == 1 and count(conn, "payments") == 1
    policy = dict(conn.execute("SELECT * FROM policies").fetchone())
    assert policy["policy_number"].startswith("DEMO-SBI_GENERAL-")
    assert dict(conn.execute("SELECT * FROM payments").fetchone())["status"] == "paid"

    # The six funnel marks, in order, with the detail keys of PRD 11.5.
    marks = [item for item in audit.list(conn, renewal_id) if item["action"] in FUNNEL]
    assert [item["action"] for item in marks] == list(FUNNEL)
    by_action = {item["action"]: item for item in marks}
    assert set(by_action["reminder_sent"]["detail"]) == {"step", "template"}
    assert by_action["owner_replied"]["detail"] == {"kind": "button"}
    assert set(by_action["quotes_shown"]["detail"]) == {"quote_set_id", "via"}
    assert by_action["quotes_shown"]["detail"]["via"] == "tap"
    assert set(by_action["insurer_chosen"]["detail"]) == {"quote_id", "insurer_code", "current_insurer_code", "premium"}
    assert by_action["insurer_chosen"]["detail"]["insurer_code"] == "SBI_GENERAL"
    assert by_action["insurer_chosen"]["detail"]["current_insurer_code"] == "HDFC_ERGO"
    assert by_action["insurer_chosen"]["detail"]["premium"] == payment["amount"]
    assert set(by_action["payment_confirmed"]["detail"]) == {"payment_id", "provider_ref", "amount"}
    assert set(by_action["policy_issued"]["detail"]) == {"policy_id", "policy_number", "insurer_code"}
    assert [item["at"] for item in marks] == sorted(item["at"] for item in marks)
    assert [(item["action"], item["actor"]) for item in marks] == [
        ("reminder_sent", "operator"), ("owner_replied", "owner"), ("quotes_shown", "owner"),
        ("insurer_chosen", "owner"), ("payment_confirmed", "payment_provider"), ("policy_issued", "system"),
    ]

    # The platform hears each step, and gets the renewed policy once, with the dealer code.
    assert statuses(conn, renewal_id) == [
        "reminded", "replied", "quote_viewed", "insurer_chosen", "payment_pending", "paid", "issued",
    ]
    renewed = [json.loads(item["payload"]) for item in conn.execute("SELECT payload FROM v2_outbox WHERE kind = 'renewed_policy'")]
    assert len(renewed) == 1
    assert renewed[0]["dealer_code"] == "DLR-014" and renewed[0]["new_policy"]["policy_number"] == policy["policy_number"]
    assert renewed[0]["journey"]["tat_seconds"] == 5 * 60 and renewed[0]["journey"]["engaged_tat_seconds"] == 3 * 60

    # The policy was issued in the same minute as the payment, so the receipt and the policy message are one
    # template (RR-96); it carries the document.
    (issued,) = out_messages_no_rating(conn, renewal_id)[-1:]
    assert (issued["template_name"], issued["category"]) == ("payment_received_policy_issued", "template")
    assert out_messages_no_rating(conn, renewal_id)[-2]["template_name"] != "payment_received"
    assert payment["amount"] and f"{payment['amount']:,}"[-3:] in issued["body"]["text"]
    assert policy["policy_number"] in issued["body"]["text"] and "standing in for the v2.0 platform" in issued["body"]["text"]
    assert f"/api/policies/{policy['id']}/pdf?t=" in issued["body"]["document_url"]

    # Every stored message has its message_out audit row.
    assert actions(conn, renewal_id).count("message_out") == len(out_messages(conn, renewal_id))


async def test_a_second_paid_event_does_nothing(conn, journey) -> None:
    renewal = await journey("payment_pending")
    event = paid_event(conn, renewal["id"])
    assert (await handle_payment_event(event))["outcome"] == "issued"
    before = (count(conn, "messages"), count(conn, "v2_outbox"), count(conn, "policies"), row(conn, renewal["id"]))

    assert (await handle_payment_event(event))["outcome"] == "already issued"  # the same event again
    assert (count(conn, "messages"), count(conn, "v2_outbox"), count(conn, "policies"), row(conn, renewal["id"])) == before

    other = paid_event(conn, renewal["id"])  # a new reference for a payment that is already paid
    assert (await handle_payment_event(other))["outcome"] == "rejected"
    assert count(conn, "policies") == 1 and count(conn, "messages") == before[0]
    assert audit.list(conn, renewal["id"], action="payment_event_rejected")[-1]["detail"]["reason"] == "already_paid"


async def test_the_payment_route_and_the_engine_agree(conn, journey) -> None:
    """The real callback path: the route applies the event and commits, then tells the engine."""
    from app.api.pay import process_callback

    renewal = await journey("payment_pending")
    payment = dict(conn.execute("SELECT * FROM payments").fetchone())
    headers, raw_body = get_provider().build_event(payment, "paid")
    assert (await process_callback(headers, raw_body))["outcome"] == "applied"
    assert row(conn, renewal["id"])["state"] == "issued" and count(conn, "policies") == 1
    assert (await process_callback(headers, raw_body))["outcome"] == "duplicate"
    assert count(conn, "policies") == 1
    assert out_messages_no_rating(conn, renewal["id"])[-1]["template_name"] == "payment_received_policy_issued"


async def test_a_failed_payment_sends_the_template_and_the_link_still_works(conn, journey) -> None:
    renewal = await journey("payment_pending")
    failed = paid_event(conn, renewal["id"], "failed")
    assert (await handle_payment_event(failed))["outcome"] == "failure announced"

    assert row(conn, renewal["id"])["state"] == "payment_pending" and count(conn, "policies") == 0
    last = out_messages(conn, renewal["id"])[-1]
    assert (last["template_name"], last["category"]) == ("payment_failed", "template")
    assert "No money was taken" in last["body"]["text"] and "/pay/" in last["body"]["link_url"]

    sent = count(conn, "messages")
    await handle_payment_event(failed)  # the same failure again says nothing twice
    assert count(conn, "messages") == sent

    assert (await handle_payment_event(paid_event(conn, renewal["id"])))["outcome"] == "issued"
    assert row(conn, renewal["id"])["state"] == "issued" and count(conn, "policies") == 1
    assert count(conn, "payments") == 1


async def test_an_event_with_the_wrong_amount_or_an_unknown_payment_changes_nothing(conn, journey) -> None:
    renewal = await journey("payment_pending")
    good = paid_event(conn, renewal["id"])
    wrong = good.model_copy(update={"amount": good.amount - 1})
    assert (await handle_payment_event(wrong))["outcome"] == "rejected"
    unknown = good.model_copy(update={"payment_id": 9999})
    assert (await handle_payment_event(unknown)) == {"outcome": "rejected", "renewal_id": None}
    assert row(conn, renewal["id"])["state"] == "payment_pending" and count(conn, "policies") == 0
    assert dict(conn.execute("SELECT * FROM payments").fetchone())["status"] == "pending"


# ------------------------------------------------------------------ typed text never acts (FR-8, FR-9, FR-11)


async def test_typing_an_insurer_name_chooses_nothing(conn, journey) -> None:
    renewal = await journey("quotes_shown")
    stub = StubAssistant("I can't choose for you. Tap Choose in the list.", show_options=True)
    before = row(conn, renewal["id"])
    replies = await handle_inbound(renewal["id"], say("I choose SBI General"), assistant=stub)

    after = row(conn, renewal["id"])
    assert after["state"] == "quotes_shown" and after["chosen_quote_id"] is None
    assert changed(before, after) <= {"window_expires_at", "language"}
    assert count(conn, "payments") == 0 and count(conn, "policies") == 0
    assert len(stub.calls) == 1 and stub.calls[0].text == "I choose SBI General"
    # The list comes back (PRD 4.5): the assistant's words, then the standard card.
    assert [item["kind"] for item in replies] == ["text", "list"]
    assert "insurer_chosen" not in actions(conn, renewal["id"])


async def test_typing_confirm_creates_no_payment(conn, journey) -> None:
    renewal = await journey("insurer_chosen")
    stub = StubAssistant("To confirm, tap Confirm and pay.")
    before = row(conn, renewal["id"])
    for text in ("confirm", "Confirm and pay", "confirm_pay", "yes pay now"):
        await handle_inbound(renewal["id"], say(text), assistant=stub)

    after = row(conn, renewal["id"])
    assert after["state"] == "insurer_chosen" and after["chosen_quote_id"] == before["chosen_quote_id"]
    assert count(conn, "payments") == 0 and count(conn, "policies") == 0
    assert "payment_link_created" not in actions(conn, renewal["id"])
    assert len(stub.calls) == 4


async def test_typing_i_have_paid_gets_a_status_check_and_nothing_else(conn, journey) -> None:
    renewal = await journey("payment_pending")
    stub = StubAssistant()
    before = row(conn, renewal["id"])
    payment_before = dict(conn.execute("SELECT * FROM payments").fetchone())

    replies = await handle_inbound(renewal["id"], say("I have paid"), assistant=stub)

    assert stub.calls == []  # the assistant is not called
    assert len(replies) == 1 and replies[0]["answered_by"] == "system"
    assert "I do not see a payment on this link yet" in replies[0]["body"]["text"]
    assert [button["id"] for button in replies[0]["body"]["buttons"]] == ["check_again", "talk_to_person"]
    after = row(conn, renewal["id"])
    assert after["state"] == "payment_pending" and changed(before, after) <= {"window_expires_at", "language"}
    assert dict(conn.execute("SELECT * FROM payments").fetchone()) == payment_before
    assert count(conn, "policies") == 0
    (ignored,) = audit.list(conn, renewal["id"], action="typed_claim_ignored")
    assert ignored["actor"] == "owner" and ignored["detail"] == {"state": "payment_pending", "answered_by": "rules"}

    again = await handle_inbound(renewal["id"], tap("check_again"), assistant=stub)
    assert "I do not see a payment" in again[0]["body"]["text"] and row(conn, renewal["id"])["state"] == "payment_pending"

    await handle_inbound(renewal["id"], say("payment ho gaya"), assistant=stub)
    assert stub.calls == [] and count(conn, "policies") == 0
    assert len(audit.list(conn, renewal["id"], action="typed_claim_ignored")) == 2


async def test_i_have_paid_before_a_payment_exists_goes_to_the_assistant_and_changes_nothing(conn, journey) -> None:
    renewal = await journey("insurer_chosen")
    stub = StubAssistant("I don't see a payment link yet.")
    await handle_inbound(renewal["id"], say("I have paid"), assistant=stub)
    assert len(stub.calls) == 1 and row(conn, renewal["id"])["state"] == "insurer_chosen"
    assert count(conn, "payments") == 0 and count(conn, "policies") == 0


async def test_typed_text_is_never_treated_as_a_tap(conn, journey) -> None:
    renewal = await journey("quotes_shown")
    stub = StubAssistant()
    quote_id = "choose:" + store.current_quote_set(conn, renewal["id"]).quotes[0].quote_id
    for text in (quote_id, "see_all", "not_my_car", "sold"):
        await handle_inbound(renewal["id"], say(text), assistant=stub)
    assert row(conn, renewal["id"])["state"] == "quotes_shown" and row(conn, renewal["id"])["chosen_quote_id"] is None
    assert len(stub.calls) == 4


# ------------------------------------------------------------------ what the assistant can ask for (R-1)


async def test_show_options_from_the_assistant_moves_engaged_to_quotes_shown(conn, journey) -> None:
    renewal = await journey("engaged")
    stub = StubAssistant("Here are your renewal prices.", show_options=True)
    before = row(conn, renewal["id"])

    replies = await handle_inbound(renewal["id"], say("show me the prices please"), assistant=stub)

    after = row(conn, renewal["id"])
    assert after["state"] == "quotes_shown"
    assert changed(before, after) <= {"state", "window_expires_at", "language"}
    assert count(conn, "payments") == 0 and count(conn, "policies") == 0 and count(conn, "quote_sets") == 1
    assert [item["answered_by"] for item in replies] == ["simulated", "system"]
    card = replies[1]["body"]
    choose_rows = [item["id"] for item in card["rows"] if item["id"].startswith("choose:")]
    assert [item.rsplit("-", 1)[1] for item in choose_rows] == ["HDFC_ERGO", "SBI_GENERAL", "BAJAJ_ALLIANZ", "NEW_INDIA"]
    assert "4 of 10 insurers" in card["text"] and "sample prices" in card["text"]
    shown = audit.list(conn, renewal["id"], action="quotes_shown")[-1]
    assert shown["detail"]["via"] == "assistant" and shown["actor"] == "simulated_assistant"
    assert statuses(conn, renewal["id"])[-1] == "quote_viewed"


async def test_a_named_insurer_adds_its_row_to_the_standard_card(conn, journey) -> None:
    renewal = await journey("engaged")
    stub = StubAssistant("Tata AIG is on the list below.", show_options=True, answered_by="model")
    replies = await handle_inbound(renewal["id"], say("show me Tata AIG too"), assistant=stub)

    card = replies[-1]["body"]
    codes = [item["id"].rsplit("-", 1)[1] for item in card["rows"] if item["id"].startswith("choose:")]
    assert codes == ["HDFC_ERGO", "SBI_GENERAL", "BAJAJ_ALLIANZ", "NEW_INDIA", "TATA_AIG"]
    assert "5. Tata AIG:" in card["text"] and "because you named it" in card["text"]
    assert len(card["rows"]) <= 10
    assert audit.list(conn, renewal["id"], action="quotes_shown")[-1]["actor"] == "assistant"
    assert row(conn, renewal["id"])["state"] == "quotes_shown" and row(conn, renewal["id"])["chosen_quote_id"] is None


async def test_the_assistant_cannot_move_any_other_state(conn, journey) -> None:
    """show_options in a later state re-sends the card and nothing else: the choice and the state stay."""
    renewal = await journey("insurer_chosen")
    before = row(conn, renewal["id"])
    stub = StubAssistant("Here is the list again.", show_options=True)
    replies = await handle_inbound(renewal["id"], say("I'll take HDFC instead"), assistant=stub)
    after = row(conn, renewal["id"])
    assert after["state"] == "insurer_chosen" and after["chosen_quote_id"] == before["chosen_quote_id"]
    assert changed(before, after) <= {"window_expires_at", "language"}
    assert replies[-1]["kind"] == "list" and count(conn, "payments") == 0

    pending = await journey("payment_pending")
    before = row(conn, pending["id"])
    replies = await handle_inbound(pending["id"], say("show me other insurers"), assistant=StubAssistant("Sure.", show_options=True))
    assert changed(before, row(conn, pending["id"])) <= {"window_expires_at", "language"}
    assert "already open" in replies[-1]["body"]["text"] and count(conn, "payments") == 1


async def test_a_handoff_reason_from_the_assistant_raises_a_handoff(conn, journey) -> None:
    renewal = await journey("quotes_shown")
    stub = StubAssistant("That is a change to the policy, so a person will help.", handoff_reason="policy change: remove the bank name")
    before = row(conn, renewal["id"])

    replies = await handle_inbound(renewal["id"], say("my loan is closed, remove the bank name"), assistant=stub)

    after = row(conn, renewal["id"])
    assert changed(before, after) <= {
        "handled_by", "handoff_reason", "handoff_at", "handoff_summary", "window_expires_at", "language",
    }
    assert after["handled_by"] == "operator" and after["handoff_reason"] == "policy change: remove the bank name"
    assert after["state"] == "quotes_shown"
    assert count(conn, "payments") == 0 and count(conn, "policies") == 0
    assert [item["answered_by"] for item in replies] == ["simulated", "system"]
    assert "I've asked a member of the Demo Motors Insurance Broking team" in replies[1]["body"]["text"]
    raised = audit.list(conn, renewal["id"], action="handoff_raised")[-1]
    assert raised["actor"] == "simulated_assistant" and raised["detail"] == {"reason": after["handoff_reason"], "answered_by": "rules"}
    assert statuses(conn, renewal["id"])[-1] == "needs_person"

    summary = after["handoff_summary"].splitlines()
    assert len(summary) == 3
    assert "prices shown" in summary[0] and "remove the bank name" in summary[1] and "policy change" in summary[2]


async def test_a_handoff_wins_over_show_options(conn, journey) -> None:
    renewal = await journey("engaged")
    stub = StubAssistant("A person will help.", show_options=True, handoff_reason="a claim the record does not show")
    replies = await handle_inbound(renewal["id"], say("I had a claim last month"), assistant=stub)
    assert row(conn, renewal["id"])["state"] == "engaged" and row(conn, renewal["id"])["handled_by"] == "operator"
    assert all(item["kind"] != "list" for item in replies) and count(conn, "quote_sets") == 0


async def test_the_reply_is_stored_with_its_label_tools_and_sources(conn, journey) -> None:
    renewal = await journey("quotes_shown")
    calls = [{"name": "get_quotes", "input": {}, "result": {"quotes": [{"insurer": "SBI General", "premium": 14948}]}}]
    sources = [{"figure": "14948", "tool": "get_quotes", "field": "quotes[0].premium"}]
    stub = StubAssistant("SBI General is ₹14,948.", tool_calls=calls, sources=sources, answered_by="model")
    (reply,) = await handle_inbound(renewal["id"], say("how much is SBI?"), assistant=stub)

    assert reply["answered_by"] == "model" and reply["category"] == "session" and reply["kind"] == "text"
    assert reply["tool_calls"] == calls and reply["sources"] == sources
    assert audit.list(conn, renewal["id"], action="message_out")[-1]["actor"] == "assistant"
    assert reply == out_messages(conn, renewal["id"])[-1]  # what comes back is what was stored


async def test_the_assistant_gets_the_turn_context(conn, journey) -> None:
    renewal = await journey("quotes_shown")
    stub = StubAssistant()
    await handle_inbound(renewal["id"], say("premium itna zyada kyun hai is baar?"), assistant=stub)
    ctx = stub.calls[0]
    assert (ctx.renewal_id, ctx.state, ctx.language) == (renewal["id"], "quotes_shown", "hinglish")
    assert ctx.now == clock.now() and ctx.operator_note is None
    assert row(conn, renewal["id"])["language"] == "hinglish"

    await handle_inbound(renewal["id"], say("ok show me all insurers"), assistant=stub)
    assert stub.calls[1].language == "en" and row(conn, renewal["id"])["language"] == "en"  # language follows each message


async def test_a_long_reply_is_sent_in_pieces_that_fit(conn, journey) -> None:
    renewal = await journey("quotes_shown")
    long_text = " ".join(f"Sentence number {n} about your renewal." for n in range(1, 61))
    assert len(long_text) > 2 * 1024
    longer = " ".join(f"Sentence number {n} about your renewal." for n in range(1, 201))
    assert len(longer) > 4096
    more = await handle_inbound(renewal["id"], say("and more"), assistant=StubAssistant(longer))
    assert len(more) == 2 and all(len(item["body"]["text"]) <= 4096 for item in more)
    assert " ".join(item["body"]["text"] for item in more) == longer
    replies = await handle_inbound(renewal["id"], say("tell me everything"), assistant=StubAssistant(long_text))
    assert len(replies) == 1 and len(long_text) <= 4096  # RR-96: a plain text message may hold 4,096 characters
    assert " ".join(item["body"]["text"] for item in replies) == long_text
    assert "send_refused" not in actions(conn, renewal["id"])


async def test_with_no_assistant_the_owner_gets_the_fixed_line(conn, journey, monkeypatch) -> None:
    import app.ai

    renewal = await journey("quotes_shown")

    def broken():
        raise RuntimeError("no assistant in this build")

    monkeypatch.setattr(app.ai, "get_assistant", broken, raising=False)
    (reply,) = await handle_inbound(renewal["id"], say("what is IDV?"))
    assert "can't answer typed questions right now" in reply["body"]["text"] and reply["answered_by"] == "system"
    assert [button["id"] for button in reply["body"]["buttons"]] == ["see_options", "talk_to_person"]
    assert audit.list(conn, renewal["id"], action="assistant_fallback")
    assert row(conn, renewal["id"])["state"] == "quotes_shown"

    class Failing:
        async def reply(self, ctx):
            raise TimeoutError("the model did not answer")

    (reply,) = await handle_inbound(renewal["id"], say("hello?"), assistant=Failing())
    assert "can't answer typed questions" in reply["body"]["text"]


async def test_each_assistant_turn_is_recorded_for_the_status(conn, journey) -> None:
    """PRD 11.6, truthful status: a simulated turn records ok, a turn with no reply records a fallback."""
    import app.ai
    from app.ai.simulated import SimulatedAssistant

    renewal = await journey("quotes_shown")
    await handle_inbound(renewal["id"], say("what is IDV?"), assistant=SimulatedAssistant())
    status = app.ai.assistant_status()
    assert (status["last"], status["replies"], status["fallbacks"]) == ("ok", 1, 0)

    class Failing:
        async def reply(self, ctx):
            raise TimeoutError("the model did not answer")

    await handle_inbound(renewal["id"], say("hello?"), assistant=Failing())
    status = app.ai.assistant_status()
    assert (status["last"], status["reason"], status["replies"], status["fallbacks"]) == (
        "fallback", "no assistant reply", 2, 1,
    )


async def test_get_assistant_is_used_when_none_is_passed(conn, journey, monkeypatch) -> None:
    import app.ai

    renewal = await journey("quotes_shown")
    stub = StubAssistant("From the factory.")
    monkeypatch.setattr(app.ai, "get_assistant", lambda: stub, raising=False)
    (reply,) = await handle_inbound(renewal["id"], say("what is NCB?"))
    assert reply["body"]["text"] == "From the factory." and len(stub.calls) == 1


async def test_an_assistant_that_leaves_a_transaction_open_cannot_commit_through_the_engine(conn, journey) -> None:
    renewal = await journey("quotes_shown")

    class Careless:
        async def reply(self, ctx):
            ctx.conn.execute("BEGIN IMMEDIATE")
            ctx.conn.execute("UPDATE renewals SET state = 'issued' WHERE id = ?", (ctx.renewal_id,))
            return AssistantReply(text="Done.", answered_by="simulated")

    await handle_inbound(renewal["id"], say("issue my policy"), assistant=Careless())
    assert row(conn, renewal["id"])["state"] == "quotes_shown"


# ------------------------------------------------------------------ payment is final (R-13, FR-61)


async def test_paying_with_the_window_closed_still_issues_and_sends_the_combined_template(conn, journey) -> None:
    renewal = await journey("payment_pending")
    clock.advance(hours=30)  # the owner pays the next day
    assert clock.parse(row(conn, renewal["id"])["window_expires_at"]) < clock.now()

    assert (await handle_payment_event(paid_event(conn, renewal["id"])))["outcome"] == "issued"

    assert row(conn, renewal["id"])["state"] == "issued" and count(conn, "policies") == 1
    (issued,) = out_messages_no_rating(conn, renewal["id"])[-1:]
    assert issued["template_name"] == "payment_received_policy_issued" and issued["category"] == "template"
    assert "send_refused" not in actions(conn, renewal["id"])


@pytest.mark.parametrize("error", [ChannelRefused("The channel refuses everything."), RuntimeError("the channel broke")])
async def test_a_channel_that_refuses_every_send_cannot_undo_a_payment(conn, journey, monkeypatch, error) -> None:
    renewal = await journey("payment_pending")

    class Refusing:
        def send(self, conn, renewal_id, message):
            raise error

    monkeypatch.setattr(outbound, "get_channel", lambda: Refusing())
    sent_before = count(conn, "messages")

    assert (await handle_payment_event(paid_event(conn, renewal["id"])))["outcome"] == "issued"

    assert row(conn, renewal["id"])["state"] == "issued"
    assert count(conn, "policies") == 1 and dict(conn.execute("SELECT * FROM payments").fetchone())["status"] == "paid"
    assert count(conn, "messages") == sent_before  # nothing could be stored
    refused = [r for r in audit.list(conn, renewal["id"], action="send_refused") if r["detail"].get("template_name")]  # RR-85: the rating card is refused too, without a template
    # The combined message was refused; the receipt was then tried on its own (it is owed whatever else happens),
    # and the policy message after it. A channel that refuses everything refuses all three.
    assert [item["detail"]["template_name"] for item in refused] == [
        "payment_received_policy_issued", "payment_received", "policy_issued",
    ]
    assert all(item["detail"]["reason"] for item in refused)
    assert statuses(conn, renewal["id"])[-2:] == ["paid", "issued"]  # the platform still hears about it
    assert count(conn, "v2_outbox") == 8


async def test_a_failing_platform_push_cannot_undo_a_payment_either(conn, journey, monkeypatch) -> None:
    import app.v2

    # The qualified person came with the record at import (RR-68), so the issue needs nothing from the platform.
    person = {"person_id": "POSP-DEMO-0001", "name": "Priya Sample (sample POSP)", "role": "POSP"}
    renewal = await journey("payment_pending", record={"qualified_person": person})

    class Down:
        def push_status(self, conn, update):
            raise ConnectionError("the platform is down")

        def push_renewed_policy(self, conn, policy):
            raise ConnectionError("the platform is down")

    monkeypatch.setattr(app.v2, "get_adapter", lambda: Down())
    assert (await handle_payment_event(paid_event(conn, renewal["id"])))["outcome"] == "issued"
    assert row(conn, renewal["id"])["state"] == "issued" and count(conn, "policies") == 1
    assert out_messages_no_rating(conn, renewal["id"])[-1]["template_name"] == "payment_received_policy_issued"
    failed = audit.list(conn, renewal["id"], action="v2_push_failed")
    assert [item["detail"]["kind"] for item in failed] == ["status", "status", "renewed_policy"]


async def test_a_payment_on_a_closed_renewal_issues_nothing_and_brings_in_a_person(conn, journey) -> None:
    renewal = await journey("payment_pending")
    # RR-102: an older card's closure tap no longer acts while the link is open; the building block still closes.
    with db.transaction(conn):
        assert conversation.close_renewal(conn, renewal["id"], "sold", "owner")
    assert row(conn, renewal["id"])["state"] == "closed"

    assert (await handle_payment_event(paid_event(conn, renewal["id"])))["outcome"] == "needs a person"
    after = row(conn, renewal["id"])
    assert after["state"] == "closed" and count(conn, "policies") == 0
    assert after["handled_by"] == "operator" and "payment confirmed" in after["handoff_reason"]
    assert audit.list(conn, renewal["id"], action="transition_rejected")[-1]["detail"]["event"] == "paid"


async def test_a_payment_during_a_handoff_is_recorded_and_the_policy_waits_for_the_hand_back(conn, journey) -> None:
    """KNOWN_ISSUES item 23. The pay page is on hold while a person holds the conversation (PRD 4.8, R-14),
    because a handoff may be about the record itself. A signed event that still arrives is not lost: the
    payment is recorded and the receipt sent (R-13), but no policy is issued on the record the person is
    looking at until they hand back."""
    renewal = await journey("payment_pending")
    renewal_id = renewal["id"]
    assert takeover(renewal_id)["handled_by"] == "operator"
    event = paid_event(conn, renewal_id)

    assert (await handle_payment_event(event))["outcome"] == "held for a person"
    held = row(conn, renewal_id)
    assert held["state"] == "paid" and held["handled_by"] == "operator"
    assert dict(conn.execute("SELECT status FROM payments WHERE renewal_id = ?", (renewal_id,)).fetchone())["status"] == "paid"
    assert count(conn, "policies") == 0
    names = [item["template_name"] for item in out_messages(conn, renewal_id)]
    assert names[-1] == "payment_received" and "policy_issued" not in names
    (note,) = audit.list(conn, renewal_id, action="policy_issue_held")
    assert note["detail"]["payment_id"] == event.payment_id
    assert "issued" not in statuses(conn, renewal_id)

    # The same event again changes nothing.
    before = (count(conn, "messages"), count(conn, "v2_outbox"), row(conn, renewal_id))
    await handle_payment_event(event)
    assert (count(conn, "messages"), count(conn, "v2_outbox"), row(conn, renewal_id)) == before
    assert count(conn, "policies") == 0

    # The hand-back issues the policy once, and the receipt is not sent a second time.
    assert release(renewal_id)["handled_by"] == "assistant"
    after = row(conn, renewal_id)
    assert after["state"] == "issued" and count(conn, "policies") == 1
    names = [item["template_name"] for item in out_messages_no_rating(conn, renewal_id)]
    assert names.count("payment_received") == 1 and names[-1] == "policy_issued"
    assert statuses(conn, renewal_id)[-1] == "issued"
    assert count(conn, "v2_outbox") > before[1]
    release(renewal_id)
    assert count(conn, "policies") == 1 and [m["template_name"] for m in out_messages_no_rating(conn, renewal_id)] == names


async def test_a_held_policy_that_cannot_be_issued_at_the_hand_back_brings_the_person_back(
    conn, journey, monkeypatch
) -> None:
    import app.policy.issue

    renewal = await journey("payment_pending")
    takeover(renewal["id"])
    assert (await handle_payment_event(paid_event(conn, renewal["id"])))["outcome"] == "held for a person"

    real, down = app.policy.issue.issue_policy, [True]

    def flaky(conn, payment_id):
        if down[0]:
            raise app.policy.issue.PolicyRefused("the insurer is down")
        return real(conn, payment_id)

    monkeypatch.setattr(app.policy.issue, "issue_policy", flaky)
    released = release(renewal["id"])
    assert released["policy"] == "needs a person" and released["handled_by"] == "operator"
    after = row(conn, renewal["id"])
    assert after["state"] == "paid" and after["handled_by"] == "operator" and count(conn, "policies") == 0
    assert after["handoff_reason"] == conversation.REASON_PAID_NOT_ISSUED
    assert dict(conn.execute("SELECT status FROM payments WHERE renewal_id = ?", (renewal["id"],)).fetchone())["status"] == "paid"

    down[0] = False
    assert release(renewal["id"])["policy"] == "issued" and row(conn, renewal["id"])["state"] == "issued"
    assert count(conn, "policies") == 1


async def test_the_pay_page_after_a_held_payment_says_a_person_has_it(conn, journey, client) -> None:
    from urllib.parse import urlparse

    from app.api.pay import process_callback

    renewal = await journey("payment_pending")
    takeover(renewal["id"])
    payment = dict(conn.execute("SELECT * FROM payments WHERE renewal_id = ?", (renewal["id"],)).fetchone())
    headers, raw_body = get_provider().build_event(payment, "paid")
    assert (await process_callback(headers, raw_body))["outcome"] == "applied"
    assert row(conn, renewal["id"])["state"] == "paid" and count(conn, "policies") == 0

    page = client.get(urlparse(get_provider().create_link(payment["id"])).path)
    assert page.status_code == 200 and "Already paid" in page.text
    assert "renewal was closed" not in page.text and "Your policy is in the chat" not in page.text
    assert "No policy has been issued yet" in page.text


# ------------------------------------------------------------------ the single send path


def test_send_stores_a_message_and_audits_it(conn, make_renewal) -> None:
    renewal = make_renewal(window_expires_at=clock.iso(clock.now() + timedelta(hours=1)))
    outcome = outbound.send(conn, renewal["id"], OutboundMessage(text="Hello from the engine."))
    assert outcome.ok is True and outcome.reason is None
    assert outbound.get_message(conn, outcome.message_id)["body"] == {"text": "Hello from the engine."}
    (audited,) = audit.list(conn, renewal["id"], action="message_out")
    assert audited["detail"] == {"message_id": outcome.message_id, "kind": "text", "category": "session", "answered_by": "rules"}
    assert audited["actor"] == "system"


@pytest.mark.parametrize(
    "answered_by, actor",
    [("system", "system"), ("model", "assistant"), ("simulated", "simulated_assistant"), ("operator", "operator")],
)
def test_the_audit_actor_follows_who_answered(conn, make_renewal, answered_by, actor) -> None:
    renewal = make_renewal(window_expires_at=clock.iso(clock.now() + timedelta(hours=1)))
    outbound.send(conn, renewal["id"], OutboundMessage(text="Hi.", meta=MessageMeta(answered_by=answered_by)))
    assert audit.list(conn, renewal["id"], action="message_out")[0]["actor"] == actor


def test_a_session_message_outside_the_window_is_refused_not_raised(conn, make_renewal) -> None:
    renewal = make_renewal()  # no inbound yet: the window was never opened
    outcome = outbound.send(conn, renewal["id"], OutboundMessage(text="Are you there?"))
    assert outcome.ok is False and outcome.message_id is None and "24-hour window" in outcome.reason
    assert count(conn, "messages") == 0
    (refused,) = audit.list(conn, renewal["id"], action="send_refused")
    assert refused["detail"] == {"reason": outcome.reason, "kind": "text", "category": "session", "answered_by": "rules"}


def test_a_message_over_a_channel_limit_is_refused_not_raised(conn, make_renewal, every_card_passes_the_channel_limits, monkeypatch) -> None:
    monkeypatch.setattr(outbound, "get_channel", __import__("app.channel", fromlist=["get_channel"]).get_channel)
    renewal = make_renewal(window_expires_at=clock.iso(clock.now() + timedelta(hours=1)))
    outcome = outbound.send(conn, renewal["id"], OutboundMessage(text="x" * 4097))
    assert outcome.ok is False and "4096" in outcome.reason and count(conn, "messages") == 0
    over = OutboundMessage(kind="buttons", text="x" * 1025, buttons=[Button(id="a", title="A")])
    outcome = outbound.send(conn, renewal["id"], over)
    assert outcome.ok is False and "1024" in outcome.reason and count(conn, "messages") == 0
    assert len(audit.list(conn, renewal["id"], action="send_refused")) == 2


def test_send_to_an_unknown_renewal_is_a_result_too(conn) -> None:
    assert outbound.send(conn, 777, OutboundMessage(text="Hi.")).ok is False


def test_after_an_opt_out_every_send_is_refused_but_the_named_exceptions(conn, make_renewal) -> None:
    open_window = clock.iso(clock.now() + timedelta(hours=1))
    renewal = make_renewal(state="payment_pending", opted_out_at=clock.iso(), window_expires_at=open_window)
    renewal_id = renewal["id"]
    from app.channel import templates

    def refused(message: OutboundMessage, **keywords: Any) -> bool:
        outcome = outbound.send(conn, renewal_id, message, **keywords)
        return outcome.ok is False and outcome.reason == outbound.OPTED_OUT_REASON

    assert refused(OutboundMessage(text="A person here."))
    assert refused(OutboundMessage(text="From the team.", meta=MessageMeta(answered_by="operator")))
    assert refused(templates.render("renewal_followup", renewal))
    assert refused(templates.render("person_followup", renewal))
    assert refused(templates.render("payment_failed", renewal, pay_url="http://127.0.0.1:4300/pay/x"))
    # The receipt and the policy go only for a payment that is confirmed. There is none yet.
    assert refused(templates.render("payment_received", renewal, amount=14948, provider_ref="DEMO-PAY-0A1B2C"))
    assert refused(templates.render("policy_issued", renewal))
    # The purpose cannot be borrowed for other words.
    assert refused(OutboundMessage(text="Buy now!"), purpose=outbound.OPT_OUT_CONFIRMATION)
    assert refused(OutboundMessage(text="Buy now!"), purpose=outbound.MESSAGES_STOPPED)
    # "Messages are stopped" answers an owner who wrote again; it is never sent unprompted.
    assert refused(cards.messages_stopped(renewal), purpose=outbound.MESSAGES_STOPPED)
    assert count(conn, "messages") == 0

    # One confirmation, and only one.
    confirmation = cards.opt_out_confirmation(renewal)
    assert outbound.send(conn, renewal_id, confirmation, purpose=outbound.OPT_OUT_CONFIRMATION).ok is True
    assert refused(confirmation, purpose=outbound.OPT_OUT_CONFIRMATION)
    assert refused(confirmation)

    # With a confirmed payment, the receipt and the policy message go out.
    set_id = conn.execute(
        "INSERT INTO quote_sets (renewal_id, inputs, quotes, valid_until, created_at) VALUES (?, '{}', '[]', ?, ?)",
        (renewal_id, open_window, clock.iso()),
    ).lastrowid
    conn.execute(
        "INSERT INTO payments (renewal_id, quote_set_id, quote_id, insurer_code, amount, status, provider_ref)"
        " VALUES (?, ?, 'q-1-SBI_GENERAL', 'SBI_GENERAL', 14948, 'paid', 'DEMO-PAY-0A1B2C')",
        (renewal_id, set_id),
    )
    assert outbound.send(conn, renewal_id, templates.render("payment_received", renewal, amount=14948)).ok is True
    assert outbound.send(conn, renewal_id, templates.render("policy_issued", renewal)).ok is True
    assert refused(templates.render("payment_failed", renewal, pay_url="http://127.0.0.1:4300/pay/x"))
    assert refused(OutboundMessage(text="One more thing."))
    assert count(conn, "messages") == 3


# ------------------------------------------------------------------ opt-out (R-6, FR-32)


@pytest.mark.parametrize("word", OPT_OUT_WORDS)
async def test_each_opt_out_word_stops_the_messages(conn, journey, word) -> None:
    renewal = await journey("quotes_shown")
    stub = StubAssistant()
    replies = await handle_inbound(renewal["id"], say(word), assistant=stub)

    after = row(conn, renewal["id"])
    assert after["opted_out_at"] == clock.iso() and after["opt_out_text"] == word
    assert after["state"] == "quotes_shown"  # opting out does not erase where the owner was
    assert stub.calls == []
    assert len(replies) == 1  # exactly one confirmation
    text = replies[0]["body"]["text"]
    assert text.startswith("Done. You will not get renewal messages") and "DL3CAB1234" in text and "25 Dec 2026" in text
    assert "Demo Motors Dwarka (sample dealer)" in text
    assert audit.list(conn, renewal["id"], action="opted_out")[0]["actor"] == "owner"
    assert statuses(conn, renewal["id"])[-1] == "opted_out"

    # Afterwards: no reminder, no message from a person.
    sent = count(conn, "messages")
    reminder = send_reminder(renewal["id"], "operator")
    assert reminder.sent is False and reminder.reason == "Opted out"
    reply = operator_reply(renewal["id"], "Hello, this is the team.")
    assert reply["sent"] is False and "opted out" in reply["reason"]
    assert count(conn, "messages") == sent


async def test_an_opted_out_owner_who_writes_again_gets_the_fixed_line_only(conn, journey) -> None:
    renewal = await journey("quotes_shown")
    stub = StubAssistant()
    await handle_inbound(renewal["id"], say("STOP"), assistant=stub)

    for message in (say("what is zero dep?"), tap("see_options"), say("stop"), say("call me")):
        replies = await handle_inbound(renewal["id"], message, assistant=stub)
        assert len(replies) == 1
        assert replies[0]["body"]["text"].startswith("Messages are stopped for this number.")
    assert stub.calls == []
    # RR-106: "call me" raises a console-only handoff; the owner still got only the stopped line above.
    after = row(conn, renewal["id"])
    assert after["handled_by"] == "operator" and after["handoff_reason"] == conversation.REASON_ASKED_OPTED_OUT
    assert after["state"] == "quotes_shown" and after["opted_out_at"] is not None
    confirmations = [item for item in out_messages(conn, renewal["id"]) if item["body"]["text"].startswith("Done.")]
    assert len(confirmations) == 1
    assert len(audit.list(conn, renewal["id"], action="opted_out")) == 1


async def test_the_stop_reminders_row_opts_out_like_the_word(conn, journey) -> None:
    renewal = await journey("reminded")
    replies = await handle_inbound(renewal["id"], tap("stop_reminders", "Stop reminders"), assistant=StubAssistant())
    assert len(replies) == 1 and replies[0]["body"]["text"].startswith("Done.")
    assert row(conn, renewal["id"])["opted_out_at"] is not None
    assert send_reminder(renewal["id"], "operator").reason == "Opted out"


async def test_an_opted_out_owner_who_pays_still_gets_the_receipt_and_the_policy(conn, journey) -> None:
    renewal = await journey("payment_pending")
    await handle_inbound(renewal["id"], say("stop"), assistant=StubAssistant())
    assert (await handle_payment_event(paid_event(conn, renewal["id"])))["outcome"] == "issued"
    assert out_messages_no_rating(conn, renewal["id"])[-1]["template_name"] == "payment_received_policy_issued"
    assert row(conn, renewal["id"])["state"] == "issued"


async def test_a_failed_payment_is_not_announced_to_an_opted_out_owner(conn, journey) -> None:
    renewal = await journey("payment_pending")
    await handle_inbound(renewal["id"], say("STOP"), assistant=StubAssistant())
    sent = count(conn, "messages")
    await handle_payment_event(paid_event(conn, renewal["id"], "failed"))
    assert count(conn, "messages") == sent
    assert audit.list(conn, renewal["id"], action="send_refused")[-1]["detail"]["template_name"] == "payment_failed"


# ------------------------------------------------------------------ handoff and the console (R-8, FR-33, FR-34)


async def test_call_me_raises_a_handoff_and_release_restores_the_assistant(conn, journey) -> None:
    renewal = await journey("quotes_shown")
    stub = StubAssistant("Happy to help.")

    replies = await handle_inbound(renewal["id"], say("Call me"), assistant=stub)
    assert stub.calls == [] and len(replies) == 1
    assert "I'll stay quiet until they hand back" in replies[0]["body"]["text"]
    held = row(conn, renewal["id"])
    assert held["handled_by"] == "operator" and held["handoff_reason"] == "asked for a person"
    assert held["handoff_at"] == clock.iso() and "Call me" in held["handoff_summary"]
    assert audit.list(conn, renewal["id"], action="handoff_raised")[0]["actor"] == "owner"
    assert statuses(conn, renewal["id"])[-1] == "needs_person"

    # The next messages are stored and the assistant is not asked. Typed text gets no answer. A tap
    # gets one fixed line saying the buttons are paused (so the phone never looks frozen) and no card.
    assert await handle_inbound(renewal["id"], say("are you there?"), assistant=stub) == []
    (paused,) = await handle_inbound(renewal["id"], tap("see_options"), assistant=stub)
    assert paused["answered_by"] == "system" and paused["kind"] == "text" and paused["category"] == "session"
    assert paused["body"]["text"] == (
        "A member of the Demo Motors Insurance Broking team is helping you now, so the buttons are paused. "
        "They will reply here."
    )
    assert await handle_inbound(renewal["id"], say("call me"), assistant=stub) == []
    assert stub.calls == [] and row(conn, renewal["id"])["state"] == "quotes_shown"
    stored = conn.execute("SELECT COUNT(*) FROM messages WHERE direction = 'in' AND renewal_id = ?", (renewal["id"],)).fetchone()[0]
    assert stored == 5  # see_options from the journey, Call me, and the three above
    assert len(audit.list(conn, renewal["id"], action="handoff_raised")) == 1

    assert release(renewal["id"]) == {"ok": True, "renewal_id": renewal["id"], "handled_by": "assistant"}
    freed = row(conn, renewal["id"])
    assert freed["handled_by"] == "assistant" and freed["handoff_reason"] is None and freed["handoff_summary"] is None
    replies = await handle_inbound(renewal["id"], say("what is zero dep?"), assistant=stub)
    assert len(stub.calls) == 1 and replies[0]["body"]["text"] == "Happy to help."
    assert audit.list(conn, renewal["id"], action="operator_release")


@pytest.mark.parametrize("tap_id, reason", [("talk_to_person", "asked for a person"), ("something_wrong", "something is wrong")])
async def test_the_person_taps_raise_a_handoff(conn, journey, tap_id, reason) -> None:
    renewal = await journey("quotes_shown")
    replies = await handle_inbound(renewal["id"], tap(tap_id), assistant=StubAssistant())
    assert len(replies) == 1 and "I've asked a member of" in replies[0]["body"]["text"]
    after = row(conn, renewal["id"])
    assert after["handled_by"] == "operator" and reason in after["handoff_reason"] and after["state"] == "quotes_shown"


async def test_a_lapsed_renewal_past_ncb_window_gets_a_person_and_no_prices(conn, make_renewal, renewal_record) -> None:
    """Past the NCB grace window, a lapsed tap still hands off (RR-169 keeps rescue only while keepable)."""
    expiry = clock.today() - timedelta(days=100)  # past the default 90-day car window
    record = renewal_record(policy={"expiry_date": expiry.isoformat(), "start_date": (expiry - timedelta(days=364)).isoformat()})
    renewal = make_renewal(policy=record["policy"])
    assert send_reminder(renewal["id"], "operator").template_name == "renewal_lapsed"

    replies = await handle_inbound(renewal["id"], tap("see_options"), assistant=StubAssistant())

    assert len(replies) == 1
    assert replies[0]["body"]["text"].startswith(
        "Because the policy has lapsed, the insurer may need to inspect the car first. I've asked a person to help."
    )
    after = row(conn, renewal["id"])
    assert after["handled_by"] == "operator" and after["handoff_reason"] == "lapsed policy"
    assert after["state"] == "engaged"  # no prices were shown
    assert count(conn, "quote_sets") == 0 and "quotes_shown" not in actions(conn, renewal["id"])
    assert "₹" not in replies[0]["body"]["text"]

    # The assistant asking for the price card on a lapsed policy goes the same way.
    release(renewal["id"])
    replies = await handle_inbound(renewal["id"], say("show prices"), assistant=StubAssistant("One moment.", show_options=True))
    assert count(conn, "quote_sets") == 0 and row(conn, renewal["id"])["handled_by"] == "operator"
    assert all(item["kind"] != "list" for item in replies)


async def test_takeover_silences_the_assistant_and_the_reply_is_marked_as_a_person(conn, journey) -> None:
    renewal = await journey("quotes_shown")
    stub = StubAssistant("I am the assistant.")

    taken = takeover(renewal["id"], "Priya (operations)")
    assert taken["ok"] is True and taken["handled_by"] == "operator" and taken["was_already_with_a_person"] is False
    assert row(conn, renewal["id"])["handoff_reason"] == "an operator took over"
    assert audit.list(conn, renewal["id"], action="operator_takeover")[0]["detail"] == {"operator": "Priya (operations)"}
    assert await handle_inbound(renewal["id"], say("hello?"), assistant=stub) == [] and stub.calls == []

    result = operator_reply(renewal["id"], "Hello Rohan, this is the team. How can we help?")
    assert result["sent"] is True and result["text_sent"] is True and result["reason"] is None
    message = result["message"]
    assert message["answered_by"] == "operator" and message["category"] == "session"
    assert message["body"]["text"] == "Hello Rohan, this is the team. How can we help?"
    (audited,) = audit.list(conn, renewal["id"], action="operator_reply")
    assert audited["actor"] == "operator" and audited["detail"]["text_sent"] is True

    release(renewal["id"])
    await handle_inbound(renewal["id"], say("thanks"), assistant=stub)
    assert stub.calls[0].operator_note == "Hello Rohan, this is the team. How can we help?"
    await handle_inbound(renewal["id"], say("ok"), assistant=stub)
    assert stub.calls[1].operator_note is None  # the note covers only what was said since the assistant last spoke


async def test_operator_reply_with_the_window_closed_sends_the_follow_up_template(conn, journey) -> None:
    renewal = await journey("quotes_shown")
    await handle_inbound(renewal["id"], say("call me"), assistant=StubAssistant())
    clock.advance(hours=25)

    result = operator_reply(renewal["id"], "Sorry for the delay, here is what we found.")
    assert result["sent"] is True and result["text_sent"] is False
    assert result["template_name"] == "person_followup" and "was not sent" in result["reason"]
    stored = out_messages(conn, renewal["id"])[-1]
    assert (stored["template_name"], stored["category"], stored["answered_by"]) == ("person_followup", "template", "operator")
    assert "Sorry for the delay" not in stored["body"]["text"]
    assert all("Sorry for the delay" not in item["body"].get("text", "") for item in out_messages(conn, renewal["id"]))
    assert audit.list(conn, renewal["id"], action="operator_reply")[-1]["detail"]["text_sent"] is False

    # Once the owner replies the window is open again and the person's own words go out.
    await handle_inbound(renewal["id"], say("yes please tell me"), assistant=StubAssistant())
    result = operator_reply(renewal["id"], "Here is what we found.")
    assert result["text_sent"] is True and result["message"]["body"]["text"] == "Here is what we found."


async def test_operator_reply_takes_the_conversation_and_refuses_empty_text(conn, journey) -> None:
    renewal = await journey("quotes_shown")
    assert operator_reply(renewal["id"], "   ")["sent"] is False
    assert operator_reply(4242, "Hello")["sent"] is False
    assert count(conn, "messages") == 3  # reminder, tap, prices

    assert operator_reply(renewal["id"], "Hello from the team.")["text_sent"] is True
    assert row(conn, renewal["id"])["handled_by"] == "operator"
    stub = StubAssistant()
    assert await handle_inbound(renewal["id"], say("hi"), assistant=stub) == [] and stub.calls == []
    assert takeover(renewal["id"], "ops")["was_already_with_a_person"] is True
    assert takeover(4242, "ops")["ok"] is False and release(4242)["ok"] is False


# ------------------------------------------------------------------ taps


async def test_an_unknown_tap_is_audited_and_answered_with_the_fixed_line(conn, journey) -> None:
    renewal = await journey("quotes_shown")
    stub = StubAssistant()
    before = row(conn, renewal["id"])
    (reply,) = await handle_inbound(renewal["id"], tap("issue_policy_now"), assistant=stub)

    assert "that option is not available right now" in reply["body"]["text"]
    assert [button["id"] for button in reply["body"]["buttons"]] == ["see_options", "talk_to_person"]
    (unknown,) = audit.list(conn, renewal["id"], action="unknown_tap")
    assert unknown["detail"] == {"tap_id": "issue_policy_now", "answered_by": "rules"} and unknown["actor"] == "owner"
    assert stub.calls == [] and changed(before, row(conn, renewal["id"])) <= {"window_expires_at"}


async def test_see_options_shows_the_prices_card_of_the_prd(conn, journey) -> None:
    renewal = await journey("reminded")
    (card,) = await handle_inbound(renewal["id"], tap("see_options"), assistant=StubAssistant())

    text = card["body"]["text"]
    assert card["kind"] == "list" and card["category"] == "session" and card["answered_by"] == "system"
    assert text.startswith("Here is what I have on record: Tata Nexon XZ+, petrol, 2022, DL3CAB1234.")
    assert "Current policy: HDFC ERGO, comprehensive, with zero depreciation and roadside assistance." in text
    assert "Claims this policy year: none." in text
    assert "your No Claim Bonus goes up from 25% to 35%" in text
    assert "Same cover as today, insured value ₹7,50,000, one year from 26 Dec 2026:" in text
    quotes = {quote.insurer_code: quote.premium.total for quote in store.current_quote_set(conn, renewal["id"]).quotes}
    assert f"1. HDFC ERGO: ₹{quotes['HDFC_ERGO']:,} (your current insurer)" in text
    assert f"2. SBI General: ₹{quotes['SBI_GENERAL']:,} (lowest premium)" in text
    assert "held until 10:00 am on 2 Dec 2026" in text
    assert "I am showing 4 of 10 insurers by a fixed rule: your current insurer, then the three lowest premiums." in text
    assert "This is information to help you choose, not advice. (Demo: sample prices.)" in text
    assert card["body"]["list_button"] == "Choose or compare"
    assert [item["title"] for item in card["body"]["rows"]] == [
        "Choose HDFC ERGO", "Choose SBI General", "Choose Bajaj Allianz", "Choose New India",
        "Compare these 4", "Help me choose", "See all 10 insurers", "Change cover",
        "Something is wrong", "Talk to a person",
    ]
    for word in ("best", "recommended", "top pick", "should buy", "hurry", "only today"):
        assert not re.search(rf"\b{word}\b", text.lower())
    assert count(conn, "quote_sets") == 1


async def test_rows_of_the_later_paths_appear_only_when_their_handlers_exist(conn, journey, monkeypatch) -> None:
    from app.engine import registry

    monkeypatch.setitem(registry._exact, "help_me_choose", lambda conn, renewal_id, tap_id: None)
    monkeypatch.setitem(registry._exact, "change_cover", lambda conn, renewal_id, tap_id: None)
    renewal = await journey("reminded")
    (card,) = await handle_inbound(renewal["id"], tap("see_options"), assistant=StubAssistant())
    assert [item["id"] for item in card["body"]["rows"]][4:] == [
        "compare", "help_me_choose", "see_all", "change_cover", "something_wrong", "talk_to_person",
    ]
    replies = await handle_inbound(renewal["id"], say("and Tata AIG?"), assistant=StubAssistant("Sure.", show_options=True))
    ids = [item["id"] for item in replies[-1]["body"]["rows"]]
    assert len(ids) == 10 and "change_cover" not in ids and ids[-1] == "talk_to_person"


async def test_compare_puts_the_shortlist_in_plain_words(conn, journey) -> None:
    renewal = await journey("quotes_shown")
    before = row(conn, renewal["id"])
    (card,) = await handle_inbound(renewal["id"], tap("compare"), assistant=StubAssistant())

    text = card["body"]["text"]
    quote_set = store.current_quote_set(conn, renewal["id"])
    quotes = {quote.insurer_code: quote.premium.total for quote in quote_set.quotes}
    assert text.startswith("The cover is the same in all 4. Here is what differs:")
    assert f"• HDFC ERGO: ₹{quotes['HDFC_ERGO']:,} · cashless at your dealer's workshop: yes · claims paid 99.5% · 6,800 garages" in text
    assert f"• SBI General: ₹{quotes['SBI_GENERAL']:,} · cashless at your dealer's workshop: no · claims paid 97.1% · 16,000 garages" in text
    difference = quotes["HDFC_ERGO"] - quotes["SBI_GENERAL"]
    assert f"In plain words: SBI General costs ₹{difference:,} less than HDFC ERGO, your current insurer." in text
    assert "HDFC ERGO and Bajaj Allianz have a cashless tie-up with the workshop of Demo Motors Dwarka (sample dealer); the other 2 do not." in text
    assert "It does not tell you how any one claim will go." in text
    assert "sample figures, not published data" in text and "Workshop tie-ups are sample data from the dealer record" in text
    assert [item["id"] for item in card["body"]["rows"]][-6:] == [
        "compare", "help_me_choose", "see_all", "change_cover", "something_wrong", "talk_to_person",
    ]
    assert changed(before, row(conn, renewal["id"])) <= {"window_expires_at"}  # information only


async def test_compare_follows_the_card_the_owner_last_saw(conn, journey) -> None:
    renewal = await journey("quotes_shown")
    await handle_inbound(renewal["id"], say("add Tata AIG"), assistant=StubAssistant("Here.", show_options=True))
    (card,) = await handle_inbound(renewal["id"], tap("compare"), assistant=StubAssistant())
    assert card["body"]["text"].startswith("The cover is the same in all 5.") and "• Tata AIG:" in card["body"]["text"]


async def test_see_all_lists_the_full_panel_with_ten_choose_rows(conn, journey) -> None:
    renewal = await journey("quotes_shown")
    (card,) = await handle_inbound(renewal["id"], tap("see_all"), assistant=StubAssistant())
    rows = card["body"]["rows"]
    assert len(rows) == 10 and all(item["id"].startswith("choose:") and item["title"].startswith("Choose ") for item in rows)
    assert card["body"]["text"].startswith("All 10 insurers") and "(Demo: sample prices.)" in card["body"]["text"]
    assert row(conn, renewal["id"])["state"] == "quotes_shown"

    # A Choose row of the full list works like any other.
    chosen = await handle_inbound(renewal["id"], tap(choose_id([card], "ROYAL_SUNDARAM")), assistant=StubAssistant())
    assert "You chose Royal Sundaram" in chosen[0]["body"]["text"] and row(conn, renewal["id"])["state"] == "insurer_chosen"


async def test_the_summary_has_the_seven_fields_and_the_kyc_line(conn, journey) -> None:
    renewal = await journey("quotes_shown")
    prices = out_messages(conn, renewal["id"])
    (summary,) = await handle_inbound(renewal["id"], tap(choose_id(prices, "SBI_GENERAL")), assistant=StubAssistant())

    quote = next(q for q in store.current_quote_set(conn, renewal["id"]).quotes if q.insurer_code == "SBI_GENERAL")
    assert summary["body"]["text"].splitlines() == [
        "You chose SBI General. Please check before I create the payment link:",
        "• Car: Tata Nexon, DL3CAB1234",
        "• Cover: comprehensive, zero depreciation, roadside assistance",
        "• Insured value: ₹7,50,000",
        "• No Claim Bonus: 35%",
        "• Policy period: 26 Dec 2026 to 25 Dec 2027",
        f"• Premium: ₹{quote.premium.total:,} including GST",
        "• KYC on record (simulated)",
        "Qualified person (POSP): Priya Sample (sample POSP), ID POSP-DEMO-0001",
        "This price is held until 10:00 am on 2 Dec 2026.",
    ]
    assert [(b["id"], b["title"]) for b in summary["body"]["buttons"]] == [
        ("confirm_pay", "Confirm and pay"), ("change", "Change something"), ("talk_to_person", "Talk to a person"),
    ]
    assert statuses(conn, renewal["id"])[-1] == "insurer_chosen"


async def test_the_pay_link_message_says_no_money_moves(conn, journey) -> None:
    renewal = await journey("payment_pending")
    link = out_messages(conn, renewal["id"])[-1]
    payment = dict(conn.execute("SELECT * FROM payments").fetchone())
    text = link["body"]["text"]
    assert f"Here is your payment link for ₹{payment['amount']:,} to SBI General. (Demo payment page: no real money moves.)" in text
    assert "It works until 10:00 am on 2 Dec 2026." in text and "I will never ask for your card number, PIN or OTP" in text
    assert link["body"]["link_title"] == f"Pay ₹{payment['amount']:,}"
    assert payment["link_expires_at"] == "2026-12-02T10:00:00+05:30"
    created = audit.list(conn, renewal["id"], action="payment_link_created")[0]
    assert created["detail"]["payment_id"] == payment["id"] and created["detail"]["amount"] == payment["amount"]

    from app import security

    token = link["body"]["link_url"].rsplit("/pay/", 1)[1]
    assert security.verify_row_token(token, payment["created_at"])["payment_id"] == payment["id"]  # names the payment (RR-101: row-bound)


async def test_a_second_confirm_tap_resends_the_link_and_creates_no_second_payment(conn, journey) -> None:
    renewal = await journey("payment_pending")
    (again,) = await handle_inbound(renewal["id"], tap("confirm_pay"), assistant=StubAssistant())
    assert again["kind"] == "link_button" and count(conn, "payments") == 1
    assert len(audit.list(conn, renewal["id"], action="payment_link_created")) == 1


async def test_change_goes_back_to_the_list_and_clears_the_choice(conn, journey) -> None:
    renewal = await journey("insurer_chosen")
    (card,) = await handle_inbound(renewal["id"], tap("change"), assistant=StubAssistant())
    after = row(conn, renewal["id"])
    assert after["state"] == "quotes_shown" and after["chosen_quote_id"] is None and card["kind"] == "list"
    assert "choice_cleared" in actions(conn, renewal["id"])

    # Confirm now does nothing: a new Choose tap is needed.
    (reply,) = await handle_inbound(renewal["id"], tap("confirm_pay"), assistant=StubAssistant())
    assert row(conn, renewal["id"])["state"] == "quotes_shown" and count(conn, "payments") == 0
    assert "not available" in reply["body"]["text"]
    # RR-102: Confirm and pay was on the summary, not on the list that replaced it, so the tap is refused
    assert audit.list(conn, renewal["id"], action="unknown_tap")[-1]["detail"]["tap_id"] == "confirm_pay"


async def test_a_new_choose_tap_replaces_the_earlier_choice(conn, journey) -> None:
    renewal = await journey("insurer_chosen", insurer="SBI_GENERAL")
    prices = out_messages(conn, renewal["id"])
    (summary,) = await handle_inbound(renewal["id"], tap(choose_id(prices, "HDFC_ERGO")), assistant=StubAssistant())
    after = row(conn, renewal["id"])
    assert after["state"] == "insurer_chosen" and after["chosen_quote_id"].endswith("-HDFC_ERGO")
    assert "You chose HDFC ERGO" in summary["body"]["text"]
    chosen = [item["detail"]["insurer_code"] for item in audit.list(conn, renewal["id"], action="insurer_chosen")]
    assert chosen == ["SBI_GENERAL", "HDFC_ERGO"]


async def test_taps_that_would_change_the_choice_are_refused_while_a_payment_is_open(conn, journey) -> None:
    renewal = await journey("payment_pending")
    prices = out_messages(conn, renewal["id"])
    before = row(conn, renewal["id"])
    for tap_id in (choose_id(prices, "HDFC_ERGO"), "change", "see_options"):
        (reply,) = await handle_inbound(renewal["id"], tap(tap_id), assistant=StubAssistant())
        assert "A payment link for ₹" in reply["body"]["text"] and "already open" in reply["body"]["text"]
    assert changed(before, row(conn, renewal["id"])) <= {"window_expires_at"} and count(conn, "payments") == 1


async def test_a_choose_tap_for_another_owners_quote_is_refused(conn, journey) -> None:
    mine = await journey("quotes_shown")
    theirs = await journey("quotes_shown", customer={"full_name": "Ananya Deshpande", "customer_id": "V2-CUS-000002"})
    other_quote = choose_id(out_messages(conn, theirs["id"]), "SBI_GENERAL")
    (reply,) = await handle_inbound(mine["id"], tap(other_quote), assistant=StubAssistant())
    assert "not available" in reply["body"]["text"]
    assert row(conn, mine["id"])["state"] == "quotes_shown" and row(conn, mine["id"])["chosen_quote_id"] is None
    assert audit.list(conn, mine["id"], action="unknown_tap")


async def test_a_tap_on_an_expired_price_changes_nothing(conn, journey) -> None:
    """FR-14: the hold is 7 days; after it a choose or confirm tap gets the fixed line."""
    renewal = await journey("quotes_shown")
    prices = out_messages(conn, renewal["id"])
    clock.advance(days=8)
    before = row(conn, renewal["id"])
    (reply,) = await handle_inbound(renewal["id"], tap(choose_id(prices, "SBI_GENERAL")), assistant=StubAssistant())
    assert reply["body"]["text"] == "That price is no longer held. Tap View policy details for today's prices."
    assert [button["id"] for button in reply["body"]["buttons"]] == ["see_options"]
    assert changed(before, row(conn, renewal["id"])) <= {"window_expires_at"} and count(conn, "payments") == 0

    chosen = await journey("insurer_chosen", customer={"full_name": "Meera Iyer", "customer_id": "V2-CUS-000005"})
    clock.advance(days=8)
    before = row(conn, chosen["id"])
    (reply,) = await handle_inbound(chosen["id"], tap("confirm_pay"), assistant=StubAssistant())
    assert reply["body"]["text"].startswith("That price is no longer held.")
    assert changed(before, row(conn, chosen["id"])) <= {"window_expires_at"} and count(conn, "payments") == 0

    # View policy details then gives today's prices in a new quote set.
    (card,) = await handle_inbound(renewal["id"], tap("see_options"), assistant=StubAssistant())
    assert card["kind"] == "list" and count(conn, "quote_sets") == 3


@pytest.mark.parametrize(
    "tap_id, sentence",
    [
        ("not_my_car", "Sorry for the trouble. I won't message this number about this car again."),
        ("sold", "Thank you for telling me. I have closed this renewal and won't send more reminders about this car."),
        ("renewed_elsewhere", "Thank you for telling me. I have noted that this car is already renewed"),
    ],
)
async def test_the_three_closures(conn, journey, tap_id, sentence) -> None:
    renewal = await journey("reminded")
    if tap_id != "not_my_car":  # RR-102: sold and renewed_elsewhere are rows of the Remind me later list
        await handle_inbound(renewal["id"], tap("remind_later"), assistant=StubAssistant())
    (reply,) = await handle_inbound(renewal["id"], tap(tap_id), assistant=StubAssistant())

    assert reply["body"]["text"].startswith(sentence) and "\n" not in reply["body"]["text"]
    for detail in ("DL3CAB1234", "HDFC", "Rohan", "₹", "2026"):
        assert detail not in reply["body"]["text"]  # no policy details in a closure line
    after = row(conn, renewal["id"])
    assert (after["state"], after["closed_reason"]) == ("closed", tap_id)
    (closed,) = audit.list(conn, renewal["id"], action="closed")
    assert closed["detail"] == {"reason": tap_id} and closed["actor"] == "owner"
    assert statuses(conn, renewal["id"])[-1] == "closed"
    assert send_reminder(renewal["id"], "operator").sent is False

    (late,) = await handle_inbound(renewal["id"], tap("see_options"), assistant=StubAssistant())
    assert late["body"]["text"].startswith("This renewal is closed") and row(conn, renewal["id"])["state"] == "closed"


async def test_taps_after_issue_change_nothing(conn, journey) -> None:
    renewal = await journey("issued")
    prices = [item for item in out_messages(conn, renewal["id"]) if item["kind"] == "list"]
    before = (row(conn, renewal["id"]), count(conn, "policies"), count(conn, "payments"))
    for tap_id in ("see_options", choose_id(prices, "HDFC_ERGO"), "confirm_pay", "change", "check_again", "sold", "compare"):
        (reply,) = await handle_inbound(renewal["id"], tap(tap_id), assistant=StubAssistant())
        assert "your policy DEMO-SBI_GENERAL-" in reply["body"]["text"]
    after = (row(conn, renewal["id"]), count(conn, "policies"), count(conn, "payments"))
    assert changed(before[0], after[0]) <= {"window_expires_at"} and before[1:] == after[1:] == (1, 1)


async def test_the_first_inbound_marks_the_reply_once_and_opens_the_window(conn, journey) -> None:
    renewal = await journey("reminded")
    assert renewal["window_expires_at"] is None
    stub = StubAssistant()
    await handle_inbound(renewal["id"], say("hi"), assistant=stub)
    after = row(conn, renewal["id"])
    assert after["state"] == "engaged"
    assert after["window_expires_at"] == clock.iso(clock.now() + timedelta(hours=24))
    (replied,) = audit.list(conn, renewal["id"], action="owner_replied")
    assert replied["detail"] == {"kind": "text"} and replied["actor"] == "owner"

    clock.advance(hours=2)
    await handle_inbound(renewal["id"], say("still there?"), assistant=stub)
    assert len(audit.list(conn, renewal["id"], action="owner_replied")) == 1  # only the first one is the mark
    assert statuses(conn, renewal["id"]).count("replied") == 1
    assert row(conn, renewal["id"])["window_expires_at"] == clock.iso(clock.now() + timedelta(hours=24))
    stored = [json.loads(item["body"]) for item in conn.execute("SELECT body FROM messages WHERE direction = 'in' ORDER BY id")]
    assert stored == [{"text": "hi"}, {"text": "still there?"}]
    assert actions(conn, renewal["id"]).count("message_in") == 2


async def test_an_owner_who_writes_before_any_reminder_is_engaged(conn, make_renewal) -> None:
    renewal = make_renewal()
    stub = StubAssistant("Hello. I can show your renewal prices.", show_options=True)
    replies = await handle_inbound(renewal["id"], say("hi, is my insurance due?"), assistant=stub)
    assert row(conn, renewal["id"])["state"] == "quotes_shown" and replies[-1]["kind"] == "list"
    assert [item for item in actions(conn, renewal["id"]) if item in FUNNEL] == ["owner_replied", "quotes_shown"]


async def test_an_unknown_renewal_is_a_lookup_error_and_stores_nothing(conn) -> None:
    with pytest.raises(LookupError):
        await handle_inbound(31337, say("hello"), assistant=StubAssistant())
    assert count(conn, "messages") == 0 and count(conn, "audit_log") == 0


async def test_a_handler_that_fails_leaves_nothing_half_done(conn, journey, monkeypatch) -> None:
    from app.engine import registry

    renewal = await journey("quotes_shown")

    def broken(conn, renewal_id, tap_id):
        conn.execute("UPDATE renewals SET state = 'issued' WHERE id = ?", (renewal_id,))
        raise RuntimeError("a handler broke")

    monkeypatch.setitem(registry._exact, "broken", broken)
    from tests.test_rr_engine_bugs_optout import offer_card

    offer_card(renewal["id"], "broken", kind="buttons")  # RR-102: the tap must be on the last card to reach its handler
    stored = count(conn, "messages")
    with pytest.raises(RuntimeError):
        await handle_inbound(renewal["id"], tap("broken"), assistant=StubAssistant())
    assert row(conn, renewal["id"])["state"] == "quotes_shown" and count(conn, "messages") == stored


# ------------------------------------------------------------------ cards


def _luxury(make_renewal) -> dict:
    """A high-value car: two insurers on the panel return no price above their insured-value cap."""
    return make_renewal(
        vehicle={"make": "Land Rover", "model": "Defender", "variant": "110 X-Dynamic HSE", "fuel": "Diesel",
                 "cubic_capacity": 2997, "ex_showroom_price": 13500000, "registration_number": "MH01ZZ0001"},
        policy={"idv": 11000000},
    )


def _all_cards(conn, renewal: dict, lang: str = "en") -> list[OutboundMessage]:
    quote_set = store.current_quote_set(conn, renewal["id"])
    record = json.loads(renewal["record"])
    code = record["policy"]["insurer_code"]
    shown = compare.shortlist(quote_set, code, also="TATA_AIG")
    quote = shown[0]
    built: list[Any] = [
        cards.prices_card(renewal, quote_set, compare.shortlist(quote_set, code), lang),
        cards.prices_card(renewal, quote_set, shown, lang, also="TATA_AIG", optional_rows=cards.OPTIONAL_ROW_IDS, note="A note."),
        cards.all_insurers_card(renewal, quote_set, lang),
        cards.comparison_card(renewal, quote_set, shown, lang, optional_rows=cards.OPTIONAL_ROW_IDS),
        cards.summary_card(renewal, quote, quote_set, lang),
        cards.pay_link_message(quote.premium.total, quote.insurer_name, "http://127.0.0.1:4300/pay/token", quote_set.valid_until, lang),
        cards.payment_not_seen(lang),
        cards.payment_open(quote.premium.total, quote.insurer_name, lang),
        cards.already_issued("DEMO-SBI_GENERAL-2026-000101", lang),
        cards.already_issued(None, lang),
        cards.handoff_message(renewal, lang),
        cards.lapsed_handoff(renewal, lang),
        cards.opt_out_confirmation(renewal, lang),
        cards.messages_stopped(renewal, lang),
        [cards.closure_message(reason, lang) for reason in cards.CLOSURE_REASONS],
        cards.closed_line(lang),
        cards.expired_price(lang),
        cards.unknown_option(lang),
        cards.unknown_option(lang, offer_options=False),
        cards.no_assistant(lang),
    ]
    flat: list[OutboundMessage] = []
    for item in built:
        flat += item if isinstance(item, list) else [item]
    return flat


def test_every_card_passes_the_channel_limits_for_every_kind_of_record(conn, make_renewal) -> None:
    renewals = [
        make_renewal(),
        make_renewal(policy={"claims_in_term": 1, "ncb_percent": 20, "last_claim_month": "2026-03"},
                     customer={"full_name": "Ananya Deshpande", "customer_id": "V2-CUS-000002"}),
        _luxury(make_renewal),
        make_renewal(dealer={"workshop_cashless_insurers": None}, policy={"addons": [], "ncb_percent": 50}),
    ]
    for renewal in renewals:
        built = _all_cards(conn, renewal)
        assert len(built) >= 22
        for message in built:
            validate(message)
            assert message.category == "session" and message.meta.answered_by == "system"
            assert message.text.strip()


def test_price_cards_carry_the_sample_prices_label(conn, make_renewal) -> None:
    renewal = make_renewal()
    quote_set = store.current_quote_set(conn, renewal["id"])
    shown = compare.shortlist(quote_set, "HDFC_ERGO")
    for card in (cards.prices_card(renewal, quote_set, shown), cards.all_insurers_card(renewal, quote_set)):
        assert "(Demo: sample prices.)" in card[-1].text


def test_the_prices_card_states_a_claim_and_the_lost_bonus(conn, make_renewal) -> None:
    renewal = make_renewal(policy={"claims_in_term": 1, "ncb_percent": 20, "last_claim_month": "2026-03"})
    quote_set = store.current_quote_set(conn, renewal["id"])
    text = cards.prices_card(renewal, quote_set, compare.shortlist(quote_set, "HDFC_ERGO"))[0].text
    assert "Claims this policy year: 1." in text
    assert "Because of the claim in this policy year, your No Claim Bonus goes from 20% to 0%." in text
    assert "goes up" not in text


def test_when_insurers_return_no_price_the_cards_say_so(conn, make_renewal) -> None:
    renewal = _luxury(make_renewal)
    quote_set = store.current_quote_set(conn, renewal["id"])
    assert len(quote_set.unanswered) == 2 and len(quote_set.quotes) == 8
    shown = compare.shortlist(quote_set, "HDFC_ERGO")
    text = "\n".join(message.text for message in cards.prices_card(renewal, quote_set, shown))
    assert "8 of 10 insurers returned a price." in text
    assert "(lowest of the insurers that answered)" in text and "(lowest premium)" not in text
    full = cards.all_insurers_card(renewal, quote_set)
    assert len(full[-1].rows) == 8 and full[0].text.startswith("All 8 insurers that returned a price")
    rows = cards.prices_card(renewal, quote_set, shown)[-1].rows
    assert "See all 10 insurers" in [item.title for item in rows]


def test_the_comparison_prints_a_source_when_the_panel_has_one(conn, make_renewal, monkeypatch) -> None:
    renewal = make_renewal()
    quote_set = store.current_quote_set(conn, renewal["id"])
    shown = compare.shortlist(quote_set, "HDFC_ERGO")
    for quote in quote_set.quotes:
        if quote.insurer_code == "HDFC_ERGO":
            quote.claims_paid.label = "Source: published annual report (sample), 2025"
    text = "\n".join(message.text for message in cards.comparison_card(renewal, quote_set, shown))
    assert "claims paid 99.5% (Source: published annual report (sample), 2025)" in text
    assert "claims paid 97.1% (sample figure)" in text and "6,800 garages (sample figure)" in text
    assert "(Demo: workshop tie-ups are sample data from the dealer record.)" in text
    assert "claims-paid and garage numbers are sample figures" not in text


def test_the_comparison_hides_service_figures_and_the_workshop_fact_when_they_are_not_there(conn, make_renewal, monkeypatch) -> None:
    renewal = make_renewal(dealer={"workshop_cashless_insurers": None})
    quote_set = store.current_quote_set(conn, renewal["id"])
    shown = compare.shortlist(quote_set, "HDFC_ERGO")
    text = cards.comparison_card(renewal, quote_set, shown)[0].text
    assert "cashless" not in text and "claims paid 99.5%" in text
    assert "(Demo: claims-paid and garage numbers are sample figures, not published data.)" in text

    monkeypatch.setenv("RENEWALS_SHOW_SERVICE_FACTS", "false")
    text = cards.comparison_card(renewal, quote_set, shown)[0].text
    assert "claims paid" not in text and "garages" not in text and "Claims paid" not in text
    assert "In plain words: SBI General costs" in text


def test_a_comparison_that_runs_long_is_sent_as_two_messages(conn, make_renewal) -> None:
    renewal = make_renewal(dealer={"dealer_name": "Demo Motors Dwarka Sector Twenty One Service Centre (sample dealer)"})
    quote_set = store.current_quote_set(conn, renewal["id"])
    for quote in quote_set.quotes:
        quote.claims_paid.label = "Source: published annual report of the regulator (sample), 2025"
        quote.garages.label = "Source: insurer network list (sample), 2025"
    shown = compare.shortlist(quote_set, "HDFC_ERGO", also="TATA_AIG")
    built = cards.comparison_card(renewal, quote_set, shown)
    assert len(built) == 2 and sum(len(message.text) for message in built) > 1024
    assert built[0].kind == "text" and not built[0].rows
    assert built[1].kind == "list" and len(built[1].rows) == 9
    for message in built:
        validate(message)
    assert "In plain words" in (built[0].text + built[1].text)


def test_the_string_table_falls_back_to_english(conn, make_renewal) -> None:
    renewal = make_renewal()
    try:
        cards.register_language("xx-test", {
            "line.expired": "XX price gone.",
            "button.see_options": "XX options",
            "row.talk_to_person": "XX a very long row title that cannot fit",
            "summary.head": "XX chose {insurer} {missing_placeholder}",
        })
        assert "xx-test" in cards.languages()
        expired = cards.expired_price("xx-test")
        assert expired.text == "XX price gone." and expired.buttons[0].title == "XX options"
        # A key the language does not have, a line with a wrong placeholder and a title that is too long: English.
        assert cards.unknown_option("xx-test").text == cards.unknown_option("en").text
        assert cards.text_for("summary.head", "xx-test", insurer="SBI General").startswith("You chose SBI General.")
        quote_set = store.current_quote_set(conn, renewal["id"])
        rows = cards.prices_card(renewal, quote_set, compare.shortlist(quote_set, "HDFC_ERGO"), "xx-test")[-1].rows
        assert rows[-1].title == "Talk to a person"
        assert cards.language_of({"language": "xx-test"}) == "xx-test"
    finally:
        cards.STRINGS.pop("xx-test", None)
    assert cards.language_of({"language": "xx-test"}) == "en" and cards.language_of({"language": "hinglish"}) in ("en", "hinglish")
    assert cards.language_of(None) == "en" and cards.text_for("line.expired", "nowhere") == cards.text_for("line.expired")


async def test_cards_follow_the_language_stored_on_the_renewal(conn, journey) -> None:
    renewal = await journey("quotes_shown")
    earlier = dict(cards.STRINGS["hinglish"]) if "hinglish" in cards.STRINGS else None
    try:
        cards.register_language("hinglish", {"line.unknown": "Yeh option abhi available nahi hai."})
        await handle_inbound(renewal["id"], say("premium itna zyada kyun hai?"), assistant=StubAssistant("Dekhiye."))
        (reply,) = await handle_inbound(renewal["id"], tap("mystery"), assistant=StubAssistant())
        assert reply["body"]["text"] == "Yeh option abhi available nahi hai."
        await handle_inbound(renewal["id"], say("ok thanks, what next?"), assistant=StubAssistant("You can choose."))
        (reply,) = await handle_inbound(renewal["id"], tap("mystery"), assistant=StubAssistant())
        assert reply["body"]["text"].startswith("Sorry, that option is not available right now.")
    finally:
        if earlier is None:
            cards.STRINGS.pop("hinglish", None)
        else:
            cards.STRINGS["hinglish"] = earlier


def test_split_text_keeps_every_word_and_every_piece_fits() -> None:
    text = "\n".join(f"Line {n}: " + "word " * 40 for n in range(30)).strip()
    pieces = cards.split_text(text, 300)
    assert all(len(piece) <= 300 for piece in pieces) and len(pieces) > 5
    assert " ".join(" ".join(pieces).split()) == " ".join(text.split())
    assert cards.split_text("short") == ["short"] and cards.split_text("") == []
    assert all(len(piece) <= 50 for piece in cards.split_text("x" * 120, 50))


def test_hold_text_reads_like_a_person_says_it() -> None:
    assert cards.hold_text("2026-12-02T23:59:00+05:30") == "11:59 pm on 2 Dec 2026"
    assert cards.hold_text("2026-12-02T00:05:00+05:30") == "12:05 am on 2 Dec 2026"
    assert cards.hold_text("2026-12-02T12:00:00+05:30") == "12:00 pm on 2 Dec 2026"


# ------------------------------------------------------------------ structure


def test_the_engine_imports_nothing_from_the_simulator() -> None:
    """FR-35: the engine reaches the channel only through its interface."""
    package = Path(conversation.__file__).parent
    core = ["__init__", "state", "consent", "send", "reminders", "registry", "cards", "handlers", "conversation"]
    for name in core:
        source = (package / f"{name}.py").read_text(encoding="utf-8")
        assert "simulator" not in source, f"app/engine/{name}.py mentions the simulator"
    for module in (cards, conversation, handlers, reminders, outbound):
        assert not any("simulator" in str(getattr(value, "__module__", "")) for value in vars(module).values())


def test_there_is_no_code_path_from_text_to_choose_confirm_or_pay() -> None:
    """The text branch of the engine names no tap handler and no payment code (rule R-1)."""
    source = Path(conversation.__file__).read_text(encoding="utf-8")
    for name in ("create_payment", "handlers.choose", "handlers.confirm_pay", "handlers.change", "close_renewal(conn, renewal_id, \""):
        assert name not in source
    assert source.count("handlers.") == 1 and "handlers.show_options(" in source
    assert "issue_policy" not in source.split("def _on_paid")[0]  # only the payment-event path can issue


def test_entry_points_are_the_ones_the_prd_names() -> None:
    import inspect

    assert inspect.iscoroutinefunction(handle_inbound) and inspect.iscoroutinefunction(handle_payment_event)
    for function in (takeover, release, operator_reply, send_reminder):
        assert not inspect.iscoroutinefunction(function)
        assert "conn" not in inspect.signature(function).parameters  # entry points open their own connection
    for function in (conversation.raise_handoff, conversation.close_renewal, conversation.opt_out, outbound.send, handlers.show_options):
        assert list(inspect.signature(function).parameters)[0] == "conn"  # building blocks take conn
    assert list(inspect.signature(handle_inbound).parameters) == ["renewal_id", "inbound", "assistant"]
    assert list(inspect.signature(outbound.send).parameters)[:3] == ["conn", "renewal_id", "message"]
    assert not hasattr(db, "commit")
