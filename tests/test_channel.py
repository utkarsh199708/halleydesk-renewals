"""The channel: limits, the 24-hour window, the eight templates and what is stored (FR-36, FR-37, R-10)."""

from __future__ import annotations

from datetime import timedelta

import pytest

from app import clock, db
from app.channel import get_channel
from app.channel.limits import validate
from app.channel.simulator import SimulatorChannel
from app.channel.templates import (
    TEMPLATE_NAMES,
    UnknownTemplate,
    format_date,
    mask_registration,
    render,
    rupees,
)
from app.interfaces import Channel, ChannelLimitError, ChannelRefused
from app.models import Button, ListRow, MessageMeta, OutboundMessage


def _count(conn) -> int:
    return conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]


def _buttons(n: int, title: str = "Option") -> list[Button]:
    return [Button(id=f"b{i}", title=title) for i in range(n)]


def _rows(n: int, title: str = "Row") -> list[ListRow]:
    return [ListRow(id=f"r{i}", title=title) for i in range(n)]


# ---------------------------------------------------------------- limits


@pytest.mark.parametrize(
    "message",
    [
        OutboundMessage(kind="buttons", text="Hi", buttons=_buttons(4)),
        OutboundMessage(kind="buttons", text="Hi", buttons=_buttons(1, "x" * 21)),
        OutboundMessage(kind="list", text="Hi", list_button="Choose", rows=_rows(11)),
        OutboundMessage(kind="list", text="Hi", list_button="Choose", rows=_rows(1, "y" * 25)),
        OutboundMessage(kind="buttons", text="z" * 1025, buttons=_buttons(1)),
        OutboundMessage(kind="text", text="z" * 4097),  # RR-96: a plain text message may hold 4,096 characters
    ],
    ids=["four buttons", "button title 21", "eleven rows", "row title 25", "body 1025", "plain text 4097"],
)
def test_over_a_limit_raises_and_stores_nothing(conn, make_renewal, message) -> None:
    renewal = make_renewal(window_expires_at=clock.iso(clock.now() + timedelta(hours=5)))
    with pytest.raises(ChannelLimitError):
        validate(message)
    with pytest.raises(ChannelLimitError):
        get_channel().send(conn, renewal["id"], message)
    assert _count(conn) == 0


@pytest.mark.parametrize(
    "message",
    [
        OutboundMessage(kind="buttons", text="Hi", buttons=_buttons(3, "x" * 20)),
        OutboundMessage(kind="list", text="Hi", list_button="Choose", rows=_rows(10, "y" * 24)),
        OutboundMessage(kind="text", text="z" * 1024),
    ],
    ids=["three buttons of 20", "ten rows of 24", "body 1024"],
)
def test_at_the_limit_is_allowed(message) -> None:
    validate(message)


# ---------------------------------------------------------------- the 24-hour window


def test_session_message_refused_when_window_never_opened(conn, make_renewal) -> None:
    renewal = make_renewal()
    with pytest.raises(ChannelRefused):
        get_channel().send(conn, renewal["id"], OutboundMessage(text="Hello"))
    assert _count(conn) == 0


def test_session_message_refused_when_window_has_closed(conn, make_renewal) -> None:
    renewal = make_renewal(window_expires_at=clock.iso(clock.now() - timedelta(minutes=1)))
    with pytest.raises(ChannelRefused) as caught:
        get_channel().send(conn, renewal["id"], OutboundMessage(text="Hello"))
    assert "24-hour window" in caught.value.reason
    assert _count(conn) == 0


def test_session_message_accepted_inside_the_window_and_follows_the_clock(conn, make_renewal) -> None:
    renewal = make_renewal(window_expires_at=clock.iso(clock.now() + timedelta(hours=2)))
    channel = get_channel()
    assert channel.send(conn, renewal["id"], OutboundMessage(text="Hello")) > 0
    clock.advance(hours=3)  # the fixed clock moves past the end of the window
    with pytest.raises(ChannelRefused):
        channel.send(conn, renewal["id"], OutboundMessage(text="Hello again"))
    assert _count(conn) == 1


@pytest.mark.parametrize("window", [None, "past", "open"])
def test_template_message_accepted_either_way(conn, make_renewal, window) -> None:
    value = {None: None, "past": clock.iso(clock.now() - timedelta(days=2)), "open": clock.iso(clock.now() + timedelta(hours=1))}
    renewal = make_renewal(window_expires_at=value[window])
    message_id = get_channel().send(conn, renewal["id"], render("payment_received", renewal, amount=14210))
    assert message_id > 0


# ---------------------------------------------------------------- what is stored


def test_get_channel_is_the_simulator() -> None:
    assert isinstance(get_channel(), SimulatorChannel)
    assert isinstance(get_channel(), Channel)


def test_meta_is_stored_in_the_matching_columns(conn, make_renewal) -> None:
    renewal = make_renewal(window_expires_at=clock.iso(clock.now() + timedelta(hours=5)))
    calls = [{"name": "get_quotes", "input": {}, "result": {"cheapest": 14210}}]
    sources = [{"figure": "14210", "tool": "get_quotes", "field": "cheapest"}]
    message = OutboundMessage(text="The lowest is 14210.", meta=MessageMeta(answered_by="model", tool_calls=calls, sources=sources))
    message_id = get_channel().send(conn, renewal["id"], message)

    row = conn.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
    assert row["renewal_id"] == renewal["id"]
    assert row["direction"] == "out"
    assert row["kind"] == "text" and row["category"] == "session"
    assert db.from_json(row["body"]) == {"text": "The lowest is 14210."}
    assert row["answered_by"] == "model"
    assert row["template_name"] is None
    assert db.from_json(row["tool_calls"]) == calls
    assert db.from_json(row["sources"]) == sources
    assert row["at"] == clock.iso()


def test_template_name_is_stored(conn, make_renewal) -> None:
    renewal = make_renewal()
    message_id = get_channel().send(conn, renewal["id"], render("renewal_first", renewal))
    row = conn.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
    assert (row["kind"], row["category"], row["template_name"], row["answered_by"]) == ("template", "template", "renewal_first", "system")
    assert [b["id"] for b in db.from_json(row["body"])["buttons"]] == ["see_options", "remind_later", "not_my_car"]


def test_send_does_not_commit(conn, make_renewal) -> None:
    renewal = make_renewal()
    other = db.connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        get_channel().send(conn, renewal["id"], render("person_followup", renewal))
        assert conn.in_transaction  # still the caller's transaction
        assert other.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 0
        conn.execute("ROLLBACK")
        assert _count(conn) == 0
    finally:
        other.close()


# ---------------------------------------------------------------- templates


def test_registry_has_the_templates() -> None:
    assert set(TEMPLATE_NAMES) == {
        "renewal_first", "renewal_followup", "renewal_last_week", "renewal_lapsed",
        "payment_received", "policy_issued", "payment_failed", "person_followup",
        "payment_received_policy_issued",  # RR-96: the receipt and the policy in one message
        "payment_received_no_policy",  # RR-104
        "payment_received_hold_ended",  # RR-105
        "section_ii_offer",  # RR-168 Section II mid-term add-on campaign
    }
    with pytest.raises(UnknownTemplate):
        render("not_a_template", {})


@pytest.mark.parametrize("name", TEMPLATE_NAMES)
def test_every_template_renders_and_is_valid(make_renewal, name) -> None:
    renewal = make_renewal()
    message = render(name, renewal)
    validate(message)
    assert message.kind == "template" and message.category == "template"
    assert message.meta.template_name == name
    assert message.text
    # The record is also accepted already parsed, and as a plain dict.
    assert render(name, {**renewal, "record": db.from_json(renewal["record"])}).text == message.text


def test_renewal_first_wording(make_renewal) -> None:
    renewal = make_renewal()
    message = render("renewal_first", renewal)
    text = message.text
    expiry = clock.today() + timedelta(days=30)
    assert text.startswith("Hi Rohan, this is Ria, the automated renewal assistant of Demo Motors Insurance Broking.")
    assert "automated renewal assistant" in text
    assert "Tata Nexon (DL3C••1234)" in text and "DL3CAB1234" not in text
    assert f"ends on {format_date(expiry)}, in 30 days" in text
    assert "Demo Motors Dwarka (sample dealer)" in text
    assert "Reply STOP at any time to stop these messages." in text
    assert [(b.id, b.title) for b in message.buttons] == [
        ("see_options", "View policy details"),
        ("remind_later", "Remind me later"),
        ("not_my_car", "Not my car"),
    ]


def test_partner_name_comes_from_settings(make_renewal, monkeypatch) -> None:
    monkeypatch.setenv("RENEWALS_PARTNER_NAME", "Sample Partner Desk")
    renewal = make_renewal()
    assert "Sample Partner Desk" in render("renewal_first", renewal).text
    assert "a member of the Sample Partner Desk team has an update" in render("person_followup", renewal).text


def test_reminders_follow_the_days_left(make_renewal) -> None:
    renewal = make_renewal()
    assert "ends tomorrow at midnight" in render("renewal_last_week", renewal, days_left=1).text
    assert "in 7 days" in render("renewal_last_week", renewal, days_left=7).text
    assert "ends tomorrow at midnight" in render("renewal_followup", renewal, days_left=1).text
    assert "cover ends on that date" not in render("renewal_last_week", renewal).text  # RR-124: the end date once


def test_renewal_lapsed_states_the_facts(make_renewal) -> None:
    expiry = clock.today() - timedelta(days=12)
    renewal = make_renewal(policy={"expiry_date": expiry.isoformat(), "ncb_percent": 25}, expiry_date=expiry.isoformat())
    text = render("renewal_lapsed", renewal).text
    assert f"ended on {format_date(expiry)}" in text
    assert "not insured now" in text
    assert "Third-party cover is required by law to drive." in text
    assert "No Claim Bonus is kept only if the policy is renewed within 90 days of expiry" in text
    assert f"your policy expired on {format_date(expiry)}" in text
    lost = render("renewal_lapsed", renewal, ncb_percent=0, ncb_already_lost=True).text
    assert "is kept" not in lost
    assert "No Claim Bonus window for this policy has ended" in lost


def test_payment_received(make_renewal) -> None:
    text = render("payment_received", make_renewal(), amount=14210, provider_ref="DEMO-PAY-7F3A21").text
    assert text == "Payment of ₹14,210 received. Reference DEMO-PAY-7F3A21. (Demo: simulated payment.)"


def test_policy_issued(make_renewal) -> None:
    renewal = make_renewal()
    message = render(
        "policy_issued", renewal,
        insurer="SBI_GENERAL", policy_number="DEMO-SBI_GENERAL-2026-000123",
        period_start="2026-12-26", period_end="2027-12-25",
        document_url="/api/policy/1/pdf?token=x", document_name="policy.pdf",
    )
    assert "SBI General, policy number DEMO-SBI_GENERAL-2026-000123, valid 26 Dec 2026 to 25 Dec 2027." in message.text
    assert "The policy document is attached." in message.text
    assert "standing in for the v2.0 platform" in message.text
    assert "sample policy, not a real one" in message.text
    assert "Demo Motors Dwarka (sample dealer)" in message.text
    assert [(b.id, b.title) for b in message.buttons] == [("report_claim", "Report a claim")]
    assert (message.document_url, message.document_name) == ("/api/policy/1/pdf?token=x", "policy.pdf")
    # With no link the message does not claim a document is attached.
    assert "attached" not in render("policy_issued", renewal).text


def test_payment_failed(make_renewal) -> None:
    message = render("payment_failed", make_renewal(), pay_url="http://127.0.0.1:4300/pay/abc")
    assert message.text.startswith("The payment did not go through. No money was taken.")
    assert message.link_url == "http://127.0.0.1:4300/pay/abc" and message.link_title
    assert not message.buttons


def test_person_followup(make_renewal) -> None:
    text = render("person_followup", make_renewal()).text
    assert "a member of the Demo Motors Insurance Broking team has an update on the renewal of your Tata Nexon. Reply here to continue." in text


def test_no_template_names_a_chat_app_or_a_banned_word(make_renewal) -> None:
    for name in TEMPLATE_NAMES:
        assert "whatsapp" not in render(name, make_renewal()).text.lower()


# ---------------------------------------------------------------- small helpers


def test_helpers() -> None:
    assert mask_registration("DL3CAB1234") == "DL3C••1234"
    assert mask_registration("MH12AB1234") == "MH12••1234"
    assert mask_registration("DL 3C AB 1234") == "DL3C••1234"
    assert rupees(14210) == "₹14,210"
    assert rupees(750000) == "₹7,50,000"
    assert rupees(999) == "₹999"
    assert rupees(12345678) == "₹1,23,45,678"
    assert format_date("2026-12-25") == "25 Dec 2026"
