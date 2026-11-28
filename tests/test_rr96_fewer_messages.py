"""RR-96 [C-11]: fewer billable WhatsApp messages per renewal, with the same words for the owner.

* the packing of long text: plain text may be up to 4,096 characters (a WhatsApp text message), a message with
  buttons or a list stays at 1,024, and no sentence is ever cut;
* an answer and a card in one interactive message where they fit (``cards.merge_lead``, ``send.lead_with``);
* "payment received" and "policy issued" in one utility template when the policy is issued in the same minute
  as the payment, and both kept when the issue is delayed;
* the counting script.
"""

from __future__ import annotations

import re
from datetime import timedelta
from typing import Any

import pytest

from app import audit, clock
from app.channel import templates
from app.channel.limits import MAX_BODY, MAX_TEXT, validate
from app.engine import cards, handlers
from app.engine import send as outbound
from app.engine.conversation import handle_inbound, handle_payment_event
from app.engine.reminders import send_reminder
from app.interfaces import ChannelLimitError, ChannelRefused
from app.models import AssistantReply, InboundMessage, MessageMeta, OutboundMessage, PaymentEvent
from app.payments import get_provider

COMBINED = "payment_received_policy_issued"


# ------------------------------------------------------------------ helpers


def words(text: str) -> list[str]:
    return re.findall(r"\S+", text)


def sentence_text(count: int) -> str:
    return " ".join(f"This is sentence number {n} of the long answer and it ends here." for n in range(count))


class Stub:
    async def reply(self, ctx: Any) -> AssistantReply:
        return AssistantReply(text="Here is what I can tell you.", answered_by="simulated")


def out_messages(conn, renewal_id: int) -> list[dict]:
    """The outbound messages, without the one-tap rating card that follows the policy message (RR-85)."""
    rows = conn.execute("SELECT * FROM messages WHERE renewal_id = ? AND direction = 'out' ORDER BY id", (renewal_id,))
    found = [outbound.message_dict(item) for item in rows]
    return [m for m in found if not any(str(r.get("id", "")).startswith("rate:") for r in m["body"].get("rows", []))]


def names(conn, renewal_id: int) -> list[str | None]:
    return [item["template_name"] for item in out_messages(conn, renewal_id) if item["category"] == "template"]


def paid_event(conn, renewal_id: int) -> PaymentEvent:
    payment = dict(conn.execute("SELECT * FROM payments WHERE renewal_id = ? ORDER BY id DESC", (renewal_id,)).fetchone())
    provider = get_provider()
    headers, raw_body = provider.build_event(payment, "paid")
    return provider.verify_callback(headers, raw_body)


async def opened_window(conn, make_renewal) -> int:
    """A renewal whose owner has just written, so session messages are allowed."""
    renewal_id = make_renewal()["id"]
    send_reminder(renewal_id, "operator")
    await handle_inbound(renewal_id, InboundMessage(kind="text", text="hello"), assistant=Stub())
    return renewal_id


async def drive_to_payment_pending(conn, make_renewal) -> int:
    renewal_id = make_renewal()["id"]
    stub = Stub()
    send_reminder(renewal_id, "operator")
    prices = await handle_inbound(renewal_id, InboundMessage(kind="button", id="see_options"), assistant=stub)
    choose = next(
        item["id"] for message in prices for item in message["body"].get("rows", [])
        if item["id"].endswith("-SBI_GENERAL")
    )
    await handle_inbound(renewal_id, InboundMessage(kind="list", id=choose), assistant=stub)
    await handle_inbound(renewal_id, InboundMessage(kind="button", id="confirm_pay"), assistant=stub)
    return renewal_id


# ------------------------------------------------------------------ the limits and the packing of long text


def test_plain_text_may_be_up_to_the_whatsapp_text_limit_and_controls_stay_at_1024() -> None:
    assert MAX_BODY == 1024 and MAX_TEXT == 4096
    validate(OutboundMessage(kind="text", category="session", text="x" * MAX_TEXT))
    with pytest.raises(ChannelLimitError):
        validate(OutboundMessage(kind="text", category="session", text="x" * (MAX_TEXT + 1)))
    from app.models import Button

    with pytest.raises(ChannelLimitError):
        validate(OutboundMessage(kind="buttons", category="session", text="x" * (MAX_BODY + 1), buttons=[Button(id="a", title="A")]))


def test_a_long_answer_is_one_text_message_up_to_4096_characters() -> None:
    text = sentence_text(40)
    assert MAX_BODY < len(text) <= MAX_TEXT
    pieces = cards.split_text(text)
    assert pieces == [text]


def test_a_longer_answer_still_splits_at_a_sentence_and_keeps_every_word() -> None:
    text = sentence_text(120)
    pieces = cards.split_text(text)
    assert len(pieces) == 2 and all(len(piece) <= MAX_TEXT for piece in pieces)
    assert words(" ".join(pieces)) == words(text)
    assert pieces[0].endswith("ends here.")  # cut after a full sentence, never inside one


def test_a_long_card_goes_out_in_two_messages_not_five_and_loses_no_word() -> None:
    paragraphs = [sentence_text(14) for _ in range(5)]  # about 5 x 950 characters, five paragraphs
    texts_before = cards._pack(paragraphs, MAX_BODY)
    assert len(texts_before) >= 5
    from app.models import Button

    messages = cards._messages(paragraphs, buttons=[Button(id="a", title="A")])
    assert len(messages) == 2
    assert [m.kind for m in messages] == ["text", "buttons"]
    assert len(messages[0].text) <= MAX_TEXT and len(messages[1].text) <= MAX_BODY
    assert words(" ".join(m.text for m in messages)) == words(" ".join(paragraphs))
    for message in messages:
        validate(message)


def test_a_card_that_fits_one_message_or_two_is_packed_as_before() -> None:
    from app.models import Button

    short = ["one paragraph", "another paragraph"]
    assert [m.text for m in cards._messages(short, buttons=[Button(id="a", title="A")])] == ["one paragraph\nanother paragraph"]
    paragraphs = [sentence_text(8), sentence_text(8), sentence_text(8)]  # about 1,500 characters
    before = cards._pack(paragraphs, MAX_BODY)
    assert len(before) == 2
    assert [m.text for m in cards._messages(paragraphs, buttons=[Button(id="a", title="A")])] == before
    # With no controls it is one plain text message, which may hold 4,096 characters.
    assert [m.text for m in cards._messages(paragraphs)] == ["\n".join(paragraphs)]


def test_only_the_last_message_of_a_card_carries_the_controls() -> None:
    from app.models import ListRow

    rows = [ListRow(id=f"choose:{n}", title=f"Choose {n}") for n in range(3)]
    messages = cards._messages([sentence_text(14) for _ in range(5)], rows=rows, list_button="Choose")
    assert [m.kind for m in messages[:-1]] == ["text"] * (len(messages) - 1)
    assert messages[-1].kind == "list" and len(messages[-1].rows) == 3


# ------------------------------------------------------------------ the answer and the card in one message


def card_message(text: str = "Prices go here.") -> list[OutboundMessage]:
    from app.models import ListRow

    return [OutboundMessage(kind="list", category="session", text=text, list_button="Choose", rows=[ListRow(id="choose:1", title="Choose A")])]


def answer(text: str = "SBI General costs less.") -> OutboundMessage:
    return OutboundMessage(
        kind="text", category="session", text=text,
        meta=MessageMeta(
            answered_by="model", tool_calls=[{"name": "t", "input": {}, "result": {}}],
            sources=[{"figure": "1", "tool": "t", "field": "f"}],
        ),
    )


def test_an_answer_and_a_card_that_fit_become_one_interactive_message() -> None:
    merged = cards.merge_lead(answer(), card_message())
    assert merged is not None and len(merged) == 1
    one = merged[0]
    assert one.kind == "list" and one.text == "SBI General costs less.\nPrices go here."
    assert [row.id for row in one.rows] == ["choose:1"] and one.list_button == "Choose"
    assert one.meta.answered_by == "model" and one.meta.tool_calls and one.meta.sources  # the answer's labels stay
    validate(one)


def test_an_answer_and_a_card_that_do_not_fit_are_left_alone() -> None:
    assert cards.merge_lead(answer("x" * 400), card_message("y" * 700)) is None
    assert cards.merge_lead(answer("x" * 100), card_message("y" * (MAX_BODY - 100))) is None  # one over the limit
    assert cards.merge_lead(answer("x" * 100), card_message("y" * (MAX_BODY - 101))) is not None  # exactly at it


def test_the_answer_joins_the_first_message_of_a_card_that_is_in_two_and_the_card_stays_in_two() -> None:
    from app.models import Button

    two = cards._messages([sentence_text(14) for _ in range(5)], buttons=[Button(id="a", title="A")])
    assert len(two) == 2
    merged = cards.merge_lead(answer("Short answer."), two)
    assert merged is not None and len(merged) == 2
    assert merged[0].kind == "text" and merged[0].text == "Short answer.\n" + two[0].text
    assert merged[1] == two[1]
    assert cards.merge_lead(answer("Short answer."), []) is None


def test_the_merge_adds_no_word_and_cuts_none() -> None:
    lead, card = answer("Two sentences. Here is the second."), card_message("Card sentence one. Card sentence two.")
    merged = cards.merge_lead(lead, card)
    assert merged is not None
    assert words(merged[0].text) == words(lead.text) + words(card[0].text)


async def test_lead_with_sends_the_answer_and_the_card_as_one_message(conn, make_renewal) -> None:
    renewal_id = await opened_window(conn, make_renewal)
    before = len(out_messages(conn, renewal_id))
    with outbound.lead_with(conn, renewal_id, answer("Short answer.")):
        assert handlers.show_options(conn, renewal_id, via="assistant", actor="assistant") is True
    sent = out_messages(conn, renewal_id)[before:]
    # The real prices card of the demo is about 750 characters, so a 13-character answer fits with it.
    assert len(sent) == 1 and sent[0]["kind"] == "list"
    assert sent[0]["body"]["text"].startswith("Short answer.\nHere is what I have on record")
    assert sent[0]["answered_by"] == "model" and sent[0]["body"]["rows"]
    row = conn.execute("SELECT state FROM renewals WHERE id = ?", (renewal_id,)).fetchone()
    assert row["state"] == "quotes_shown"


async def test_lead_with_sends_the_answer_first_and_alone_when_the_card_does_not_fit(conn, make_renewal) -> None:
    renewal_id = await opened_window(conn, make_renewal)
    before = len(out_messages(conn, renewal_id))
    long_answer = sentence_text(8)
    with outbound.lead_with(conn, renewal_id, answer(long_answer)):
        handlers.show_options(conn, renewal_id, via="assistant", actor="assistant")
    sent = out_messages(conn, renewal_id)[before:]
    assert [item["kind"] for item in sent] == ["text", "list"]
    assert sent[0]["body"]["text"] == long_answer


async def test_lead_with_sends_the_answer_when_nothing_else_is_sent(conn, make_renewal) -> None:
    renewal_id = await opened_window(conn, make_renewal)
    before = len(out_messages(conn, renewal_id))
    with outbound.lead_with(conn, renewal_id, answer("Only an answer.")):
        pass
    sent = out_messages(conn, renewal_id)[before:]
    assert [item["body"]["text"] for item in sent] == ["Only an answer."]


async def test_lead_with_sends_the_answer_before_a_line_that_is_not_a_card(conn, make_renewal) -> None:
    renewal_id = await opened_window(conn, make_renewal)
    before = len(out_messages(conn, renewal_id))
    plain = OutboundMessage(kind="text", category="session", text="A plain line.")
    with outbound.lead_with(conn, renewal_id, answer("Only an answer.")):
        outbound.send(conn, renewal_id, plain)
    assert [item["body"]["text"] for item in out_messages(conn, renewal_id)[before:]] == ["Only an answer.", "A plain line."]


# ------------------------------------------------------------------ payment received and policy issued


def test_the_combined_template_holds_both_texts_word_for_word(make_renewal) -> None:
    renewal = make_renewal()
    receipt = templates.render("payment_received", renewal, amount=14948, provider_ref="DEMO-PAY-0A1B2C")
    issued = templates.render(
        "policy_issued", renewal, insurer="SBI_GENERAL", policy_number="DEMO-SBI_GENERAL-2026-000101",
        period_start="2026-12-26", period_end="2027-12-25", document_url="https://x.example/p.pdf", document_name="p.pdf",
    )
    both = templates.render(
        COMBINED, renewal, amount=14948, provider_ref="DEMO-PAY-0A1B2C", insurer="SBI_GENERAL",
        policy_number="DEMO-SBI_GENERAL-2026-000101", period_start="2026-12-26", period_end="2027-12-25",
        document_url="https://x.example/p.pdf", document_name="p.pdf",
    )
    assert both.text == receipt.text + "\n" + issued.text
    assert both.kind == "template" and both.category == "template" and both.meta.template_name == COMBINED
    assert [b.id for b in both.buttons] == ["report_claim"]
    assert both.document_url == "https://x.example/p.pdf" and both.document_name == "p.pdf"
    assert COMBINED in templates.TEMPLATE_NAMES and templates.category_for(COMBINED) == "utility"
    assert templates.rate_for(COMBINED) == templates.rate_for("payment_received")
    assert len(both.text) <= MAX_BODY
    validate(both)


async def test_an_instant_issue_sends_one_combined_message_and_no_other_receipt(conn, make_renewal) -> None:
    renewal_id = await drive_to_payment_pending(conn, make_renewal)
    sent_before = len(out_messages(conn, renewal_id))

    assert (await handle_payment_event(paid_event(conn, renewal_id)))["outcome"] == "issued"

    sent = out_messages(conn, renewal_id)[sent_before:]
    assert [item["template_name"] for item in sent] == [COMBINED]
    text = sent[0]["body"]["text"]
    assert "Payment of" in text and "received" in text and "DEMO-PAY-" in text and "Your policy is issued." in text
    assert sent[0]["body"]["document_url"] and [b["id"] for b in sent[0]["body"]["buttons"]] == ["report_claim"]
    policy = dict(conn.execute("SELECT * FROM policies").fetchone())
    assert policy["policy_number"] in text
    # The audit trail still shows the receipt and the policy, and the funnel marks are as before.
    row = [r for r in audit.list(conn, renewal_id, action="message_out") if r["detail"].get("template_name") == COMBINED]
    assert len(row) == 1 and row[0]["detail"]["policy_number"] == policy["policy_number"]
    assert row[0]["detail"]["merged"] == ["payment_received", "policy_issued"]
    assert len(audit.list(conn, renewal_id, action="policy_issued")) == 1
    assert dict(conn.execute("SELECT state FROM renewals WHERE id = ?", (renewal_id,)).fetchone())["state"] == "issued"


async def test_a_delayed_issue_keeps_both_messages(conn, make_renewal, monkeypatch) -> None:
    renewal_id = await drive_to_payment_pending(conn, make_renewal)
    real = outbound.send

    def slow_policy(conn_, renewal_id_, message, **kw):
        if message.meta.template_name == "payment_received":
            # The policy was written two minutes after the payment was confirmed.
            conn_.execute("UPDATE policies SET issued_at = ?", (clock.iso(clock.now() + timedelta(minutes=2)),))
        return real(conn_, renewal_id_, message, **kw)

    monkeypatch.setattr(outbound, "send", slow_policy)
    sent_before = len(out_messages(conn, renewal_id))
    await handle_payment_event(paid_event(conn, renewal_id))
    sent = out_messages(conn, renewal_id)[sent_before:]
    assert [item["template_name"] for item in sent] == ["payment_received", "policy_issued"]


async def test_a_payment_held_for_a_person_keeps_the_receipt_and_the_policy_apart(conn, make_renewal) -> None:
    from app.engine.conversation import release, takeover

    renewal_id = await drive_to_payment_pending(conn, make_renewal)
    takeover(renewal_id)
    await handle_payment_event(paid_event(conn, renewal_id))
    assert names(conn, renewal_id)[-1] == "payment_received"
    clock.advance(hours=3)
    release(renewal_id)
    assert names(conn, renewal_id)[-2:] == ["payment_received", "policy_issued"]
    assert COMBINED not in names(conn, renewal_id)


async def test_if_the_combined_message_is_refused_the_receipt_and_then_the_policy_message_still_go(conn, make_renewal, monkeypatch) -> None:
    renewal_id = await drive_to_payment_pending(conn, make_renewal)
    real = outbound.get_channel()

    class RefuseCombined:
        def send(self, conn_, rid, message):
            if message.meta.template_name == COMBINED:
                raise ChannelRefused("refused")
            return real.send(conn_, rid, message)

    monkeypatch.setattr(outbound, "get_channel", lambda: RefuseCombined())
    await handle_payment_event(paid_event(conn, renewal_id))
    # The receipt is owed whatever else happens (R-13, FR-61): it goes alone, then the policy message.
    assert names(conn, renewal_id)[-2:] == ["payment_received", "policy_issued"]
    assert COMBINED not in names(conn, renewal_id)
    assert audit.list(conn, renewal_id, action="send_refused")[-1]["detail"]["template_name"] == COMBINED


async def test_the_receipt_survives_a_channel_that_refuses_any_message_with_a_document(conn, make_renewal, monkeypatch) -> None:
    renewal_id = await drive_to_payment_pending(conn, make_renewal)
    real = outbound.get_channel()

    class NoDocuments:
        def send(self, conn_, rid, message):
            if message.document_url:
                raise ChannelRefused("the document could not be attached")
            return real.send(conn_, rid, message)

    monkeypatch.setattr(outbound, "get_channel", lambda: NoDocuments())
    await handle_payment_event(paid_event(conn, renewal_id))
    assert names(conn, renewal_id)[-1] == "payment_received"  # as before RR-96: only the policy message is lost
    refused = [item["detail"]["template_name"] for item in audit.list(conn, renewal_id, action="send_refused")]
    assert refused == [COMBINED, "policy_issued"]


async def test_the_policy_message_of_the_announcement_is_skipped_right_after_the_combined_one(conn, make_renewal, monkeypatch) -> None:
    monkeypatch.setenv("RENEWALS_OFFER_RATING", "0")  # no rating card after the policy, so the combined message is the last
    renewal_id = await drive_to_payment_pending(conn, make_renewal)
    await handle_payment_event(paid_event(conn, renewal_id))
    policy = dict(conn.execute("SELECT * FROM policies").fetchone())
    renewal = dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone())
    again = templates.render("policy_issued", renewal, insurer=policy["policy_number"].split("-")[1], policy_number=policy["policy_number"])
    count = len(out_messages(conn, renewal_id))
    outcome = outbound.send(conn, renewal_id, again, detail={"policy_number": policy["policy_number"]})
    assert outcome.ok is True and len(out_messages(conn, renewal_id)) == count


async def test_the_combined_message_is_allowed_after_an_opt_out_only_for_a_paid_payment(conn, make_renewal) -> None:
    renewal = make_renewal()
    conn.execute("UPDATE renewals SET opted_out_at = ? WHERE id = ?", (clock.iso(), renewal["id"]))
    message = templates.render(COMBINED, dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal["id"],)).fetchone()))
    assert outbound.send(conn, renewal["id"], message).ok is False  # no confirmed payment
    assert COMBINED in outbound.PAYMENT_TEMPLATES


# ------------------------------------------------------------------ the counting script


def test_the_counting_script_tallies_templates_and_session_messages() -> None:
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parent.parent / "scripts" / "message_count.py"
    spec = importlib.util.spec_from_file_location("message_count", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    rows = [
        {"direction": "in", "category": None, "template_name": None, "kind": "text"},
        {"direction": "out", "category": "template", "template_name": "renewal_first", "kind": "template"},
        {"direction": "out", "category": "session", "template_name": None, "kind": "list"},
        {"direction": "out", "category": "session", "template_name": None, "kind": "list"},
    ]
    counts = module.tally(rows)
    assert counts == {"template:renewal_first": 1, "session:list": 2}
    assert module.billable(counts) == 1


def test_the_demo_journey_sends_the_combined_message_one_message_and_one_template_fewer_than_before() -> None:
    import json
    import os
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    env = {k: v for k, v in os.environ.items() if not k.startswith("RENEWALS_") and k != "ANTHROPIC_API_KEY"}
    done = subprocess.run(
        [sys.executable, str(root / "scripts" / "message_count.py"), "--json"],
        cwd=root, env=env, capture_output=True, text=True, timeout=300,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    result = json.loads(done.stdout)
    counts = result["demo_journey"]
    assert counts.get(f"template:{COMBINED}") == 1
    assert "template:payment_received" not in counts and "template:policy_issued" not in counts
    # Was 10 messages and 3 billable templates before RR-96: one fewer of each. The answer-and-card merge saves
    # nothing here (the demo's pair is 1,220 characters, over the 1,024 of an interactive message).
    # (RR-85 adds a rating card after the policy message; it is the same with and without RR-96.)
    assert result["demo_billable"] == 2
    assert result["demo_saved_messages"] == 1 and result["demo_saved_templates"] == 1
    assert result["demo_all_outbound_before_rr96"] - result["demo_total"] == 1
    on = result["merge_answer_card_on"]
    assert on["demo_total"] == result["demo_total"]  # the flag changes nothing in the demo journey


def test_the_counting_script_finds_the_answer_and_card_pairs_that_would_fit() -> None:
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parent.parent / "scripts" / "message_count.py"
    spec = importlib.util.spec_from_file_location("message_count", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    def out(kind: str, by: str, size: int) -> dict:
        return {"direction": "out", "kind": kind, "answered_by": by, "body": {"text": "x" * size}}

    owner = {"direction": "in", "kind": "button", "answered_by": None, "body": {"text": ""}}
    chat = [out("text", "simulated", 400), out("list", "system", 600), out("text", "model", 500), out("list", "system", 700),
            out("text", "system", 10), out("buttons", "system", 10),
            out("text", "simulated", 100), owner, out("buttons", "system", 100)]  # the owner tapped in between
    assert module.answer_card_pairs(chat) == (2, 1)


# ------------------------------------------------------------------ long text is never broken inside a sentence


def test_a_3500_character_sentence_is_never_given_a_line_break() -> None:
    from app.models import Button

    sentence = " ".join(f"word{n}" for n in range(700))  # one sentence, no full stop, about 3,900 characters
    sentence = sentence[:3500].rsplit(" ", 1)[0] + "."
    assert 3400 < len(sentence) <= 3500
    messages = cards._messages([sentence], buttons=[Button(id="a", title="A")])
    assert len(messages) == 2 and [m.kind for m in messages] == ["text", "buttons"]
    assert all("\n" not in m.text for m in messages)  # no line break inside the sentence
    assert " ".join(m.text for m in messages) == sentence
    assert len(messages[0].text) <= MAX_TEXT and len(messages[1].text) <= MAX_BODY
    plain = cards._messages([sentence])
    assert len(plain) == 1 and plain[0].text == sentence


def test_a_long_card_breaks_lines_only_between_its_paragraphs() -> None:
    from app.models import Button

    paragraphs = [sentence_text(14) for _ in range(5)]
    messages = cards._messages(paragraphs, buttons=[Button(id="a", title="A")])
    lines = [line for m in messages for line in m.text.split("\n")]
    assert lines == paragraphs  # every line is one whole paragraph, so no break falls inside one


def test_pieces_of_one_oversized_paragraph_are_not_joined_by_a_line_break() -> None:
    sentence = " ".join(f"word{n}" for n in range(1200))
    texts = cards._pack([sentence, "Closing line."], MAX_BODY)
    assert len(texts) >= 2 and all(len(t) <= MAX_BODY for t in texts)
    assert not any("\n" in t.replace("\nClosing line.", "") for t in texts)  # only the paragraph break is a line break
    assert words(" ".join(texts)) == words(sentence) + ["Closing", "line."]


# ------------------------------------------------------------------ the answer and the card, behind the flag


async def asked_with_options(conn, make_renewal, answer_text: str) -> list[dict]:
    renewal_id = await opened_window(conn, make_renewal)

    class WithCard:
        async def reply(self, ctx: Any) -> AssistantReply:
            return AssistantReply(text=answer_text, answered_by="simulated", show_options=True)

    return await handle_inbound(renewal_id, InboundMessage(kind="text", text="what are my options?"), assistant=WithCard())


async def test_the_flag_is_off_by_default_and_the_answer_and_the_card_go_as_two_messages(conn, make_renewal) -> None:
    assert outbound.merge_answer_card_enabled() is False
    sent = await asked_with_options(conn, make_renewal, "Sure.")
    assert [item["kind"] for item in sent] == ["text", "list"] and sent[0]["body"]["text"] == "Sure."


@pytest.mark.parametrize("value", ["1", "true", "YES", "on"])
async def test_with_the_flag_on_a_short_answer_and_the_card_go_as_one_message(conn, make_renewal, monkeypatch, value) -> None:
    monkeypatch.setenv("RENEWALS_MERGE_ANSWER_CARD", value)
    assert outbound.merge_answer_card_enabled() is True
    sent = await asked_with_options(conn, make_renewal, "Sure.")
    assert [item["kind"] for item in sent] == ["list"]
    assert sent[0]["body"]["text"].startswith("Sure.\nHere is what I have on record")
    assert sent[0]["answered_by"] == "simulated" and sent[0]["body"]["rows"]
    row = conn.execute("SELECT state FROM renewals WHERE id = ?", (sent[0]["renewal_id"],)).fetchone()
    assert row["state"] == "quotes_shown"


async def test_with_the_flag_on_an_answer_that_does_not_fit_still_goes_first_and_alone(conn, make_renewal, monkeypatch) -> None:
    monkeypatch.setenv("RENEWALS_MERGE_ANSWER_CARD", "1")
    answer_text = sentence_text(8)
    sent = await asked_with_options(conn, make_renewal, answer_text)
    assert [item["kind"] for item in sent] == ["text", "list"] and sent[0]["body"]["text"] == answer_text


async def test_with_the_flag_on_an_answer_that_asks_for_a_person_is_not_held(conn, make_renewal, monkeypatch) -> None:
    monkeypatch.setenv("RENEWALS_MERGE_ANSWER_CARD", "1")
    renewal_id = await opened_window(conn, make_renewal)

    class Handoff:
        async def reply(self, ctx: Any) -> AssistantReply:
            return AssistantReply(text="I will ask a person.", answered_by="simulated", handoff_reason="owner asked")

    sent = await handle_inbound(renewal_id, InboundMessage(kind="text", text="I am not sure about the price"), assistant=Handoff())
    answers = [i for i in sent if i["body"]["text"] == "I will ask a person."]
    assert [i["kind"] for i in answers] == ["text"]  # sent on its own, not folded into any other message
    assert not [i for i in sent if i["body"]["text"].startswith("I will ask a person.\n")]


def test_the_counting_script_reports_the_flag_off_and_on() -> None:
    import json
    import os
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    env = {k: v for k, v in os.environ.items() if not k.startswith("RENEWALS_") and k != "ANTHROPIC_API_KEY"}
    done = subprocess.run(
        [sys.executable, str(root / "scripts" / "message_count.py")],
        cwd=root, env=env, capture_output=True, text=True, timeout=300,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    assert "RENEWALS_MERGE_ANSWER_CARD off" in done.stdout and "RENEWALS_MERGE_ANSWER_CARD on" in done.stdout
    assert "session messages" in done.stdout and "template messages" in done.stdout


# ------------------------------------------------------------------ the script measures its own baseline


def _script():
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parent.parent / "scripts" / "message_count.py"
    spec = importlib.util.spec_from_file_location("message_count", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_baseline_is_rebuilt_from_what_was_sent_not_taken_from_a_constant() -> None:
    module = _script()

    def message(kind: str, by: str, template: str | None = None, size: int = 10) -> dict:
        return {
            "direction": "out", "kind": kind, "answered_by": by, "category": "template" if template else "session",
            "template_name": template, "body": {"text": "x" * size},
        }

    chat = [
        message("template", "system", "renewal_first"),
        message("template", "system", COMBINED),  # was a receipt and a policy message: one more message, one more template
        message("list", "simulated", size=900),  # an answer folded into its card: one more message
        message("list", "system"),
        message("text", "simulated", size=2500),  # one text where 1,024-character pieces made three: two more
        {"direction": "in", "kind": "text", "answered_by": None, "category": None, "template_name": None, "body": {"text": ""}},
    ]
    saved = module.saved_by_rr96(chat)
    assert saved == {"combined": 1, "merged_answers": 1, "long_text": 2}
    assert module.messages_before(chat) == (5 + 1 + 1 + 2, 2 + 1)  # all outbound, template messages


def test_the_golden_set_saving_is_never_negative_and_matches_the_combined_messages() -> None:
    import json
    import os
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    if not (root / "tests" / "golden" / "runner.py").exists():
        pytest.skip("the golden set is not in this checkout")
    env = {k: v for k, v in os.environ.items() if not k.startswith("RENEWALS_") and k != "ANTHROPIC_API_KEY"}
    done = subprocess.run(
        [sys.executable, str(root / "scripts" / "message_count.py"), "--golden", "--json"],
        cwd=root, env=env, capture_output=True, text=True, timeout=600,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    result = json.loads(done.stdout)
    for run in (result, result["merge_answer_card_on"]):
        golden = run["golden"]
        assert golden["saved_messages"] >= 0 and golden["saved_templates"] >= 0
        assert golden["saved_templates"] == golden["saved_by"]["combined"]
        assert golden["total_before"] == golden["total"] + golden["saved_messages"]
    off, on = result["golden"], result["merge_answer_card_on"]["golden"]
    assert on["saved_messages"] >= off["saved_messages"]
    assert result["demo_saved_messages"] == 1 and result["demo_saved_templates"] == 1


async def test_a_policy_copy_asked_for_later_is_sent_even_after_the_combined_message(conn, make_renewal) -> None:
    """RR-85 sends the policy message again when the owner asks for the document. It must never be swallowed."""
    from app.engine import self_service

    renewal_id = await drive_to_payment_pending(conn, make_renewal)
    await handle_payment_event(paid_event(conn, renewal_id))
    assert names(conn, renewal_id)[-1] == COMBINED
    await handle_inbound(renewal_id, InboundMessage(kind="text", text="please send the policy again"), assistant=Stub())
    before = len([m for m in out_messages(conn, renewal_id) if m["template_name"] == "policy_issued"])
    self_service.send_policy_copy(conn, renewal_id)
    copies = [m for m in out_messages(conn, renewal_id) if m["template_name"] == "policy_issued"]
    assert len(copies) == before + 1 and copies[-1]["body"]["document_url"]


async def test_a_policy_copy_is_sent_even_when_the_combined_message_is_the_last_message(conn, make_renewal) -> None:
    from app.engine import self_service

    renewal_id = await drive_to_payment_pending(conn, make_renewal)
    await handle_payment_event(paid_event(conn, renewal_id))
    self_service.send_policy_copy(conn, renewal_id)  # "reason: policy_copy" is enough on its own
    assert [m["template_name"] for m in out_messages(conn, renewal_id) if m["template_name"] == "policy_issued"] != []


def test_the_cloud_adapter_knows_the_combined_template_and_matches_its_approved_wording(make_renewal) -> None:
    """RR-18's adapter sends only the wording it has approved: the combined template has its own, the demo lines left out."""
    from app.channel import whatsapp_cloud as wc

    assert COMBINED in wc.TEMPLATE_SPECS and COMBINED in wc.PAYMENT_TEMPLATES
    renewal = make_renewal()
    message = templates.render(
        COMBINED, renewal, amount=14948, provider_ref="DEMO-PAY-0A1B2C", insurer="SBI_GENERAL",
        policy_number="DEMO-SBI_GENERAL-2026-000101", period_start="2026-12-26", period_end="2027-12-25",
        document_url="https://x.example/p.pdf",
    )
    with pytest.raises(ChannelRefused, match="approved template"):  # the demo lines keep it away from a real owner
        wc.match_template(message)
    lines = [re.sub(r" ?\(Demo: [^)]*\)", "", line) for line in message.text.split("\n")]
    cleaned = message.model_copy(update={"text": "\n".join(line for line in lines if line)})
    spec, values = wc.match_template(cleaned)
    assert spec.name == "payment_received_policy_issued_document" and len(values) == 7
    assert values[0] == "₹14,948" and values[1] == "DEMO-PAY-0A1B2C" and values[3] == "DEMO-SBI_GENERAL-2026-000101"
    plain = cleaned.model_copy(update={"document_url": None, "document_name": None, "text": cleaned.text.replace(" The policy document is attached.", "")})
    assert wc.match_template(plain)[0].name == "payment_received_policy_issued"
