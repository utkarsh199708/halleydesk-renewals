"""RR-18: the Cloud API channel, sending. Every call goes to the local mock server; nothing leaves 127.0.0.1.

Covers the factory switch (default stays the simulator), configuration read by variable name at call
time, the 24-hour window, the template mapping, opt-out, refusals that store nothing, and the rule that
an ambiguous send is never retried.
"""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any, Iterator

import pytest

from app import audit, clock, db
from app.channel import get_channel
from app.channel import whatsapp_cloud as wc
from app.channel.mock_cloud_server import MockCloudServer
from app.channel.simulator import SimulatorChannel
from app.channel.templates import TEMPLATE_NAMES, render
from app.engine import cards
from app.engine import send as outbound
from app.interfaces import Channel, ChannelLimitError, ChannelRefused
from app.models import Button, ListRow, OutboundMessage

TOKEN = "placeholder-token-for-tests-only"
SECRET = "placeholder-app-secret-for-tests-only"
PHONE_ID = "000000000000001"
WABA_ID = "000000000000002"


@pytest.fixture
def mock() -> Iterator[MockCloudServer]:
    with MockCloudServer(expected_token=TOKEN) as server:
        yield server


@pytest.fixture
def cloud_env(monkeypatch: pytest.MonkeyPatch, mock: MockCloudServer) -> MockCloudServer:
    monkeypatch.setenv(wc.CHANNEL_ENV, "whatsapp_cloud")
    monkeypatch.setenv(wc.TOKEN_ENV, TOKEN)
    monkeypatch.setenv(wc.APP_SECRET_ENV, SECRET)
    monkeypatch.setenv(wc.PHONE_NUMBER_ID_ENV, PHONE_ID)
    monkeypatch.setenv(wc.BUSINESS_ACCOUNT_ID_ENV, WABA_ID)
    monkeypatch.setenv(wc.API_BASE_ENV, mock.base_url)
    monkeypatch.setenv(wc.API_VERSION_ENV, "vTEST")
    monkeypatch.setenv(wc.TIMEOUT_ENV, "0.5")
    monkeypatch.setenv("RENEWALS_PUBLIC_BASE_URL", "https://renewals.example.com")
    return mock


def _open(**extra: Any) -> dict[str, Any]:
    return {"window_expires_at": clock.iso(clock.now() + timedelta(hours=5)), **extra}


def _closed(**extra: Any) -> dict[str, Any]:
    return {"window_expires_at": clock.iso(clock.now() - timedelta(minutes=1)), **extra}


def _count(conn) -> int:
    return conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]


def _posts(mock: MockCloudServer) -> list[Any]:
    return [r for r in mock.requests if r.method == "POST"]


def _send(conn, renewal_id: int, message: OutboundMessage) -> int:
    with db.transaction(conn):
        return wc.WhatsAppCloudChannel().send(conn, renewal_id, message)


def _text(text: str = "Here are your options.") -> OutboundMessage:
    return OutboundMessage(kind="text", category="session", text=text)


# ---------------------------------------------------------------- the factory


def test_with_no_variable_the_channel_is_the_simulator(conn) -> None:
    assert isinstance(get_channel(), SimulatorChannel)


@pytest.mark.parametrize("value", ["simulator", "SIMULATOR", " simulator "])
def test_naming_the_simulator_gives_the_simulator(monkeypatch, value) -> None:
    monkeypatch.setenv(wc.CHANNEL_ENV, value)
    assert isinstance(get_channel(), SimulatorChannel)


def test_the_cloud_channel_is_chosen_only_by_the_variable(monkeypatch) -> None:
    monkeypatch.setenv(wc.CHANNEL_ENV, "whatsapp_cloud")
    channel = get_channel()
    assert isinstance(channel, wc.WhatsAppCloudChannel)
    assert isinstance(channel, Channel)


def test_an_unknown_channel_name_fails_closed_through_the_engine(conn, make_renewal, monkeypatch) -> None:
    renewal = make_renewal(**_open())
    monkeypatch.setenv(wc.CHANNEL_ENV, "carrier_pigeon")
    with pytest.raises(ValueError, match=wc.CHANNEL_ENV):
        get_channel()
    with db.transaction(conn):
        outcome = outbound.send(conn, renewal["id"], _text())
    assert not outcome.ok and _count(conn) == 0


def test_the_simulator_path_creates_no_cloud_tables(conn, make_renewal) -> None:
    renewal = make_renewal(**_open())
    with db.transaction(conn):
        assert outbound.send(conn, renewal["id"], _text()).ok
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert not [name for name in tables if name.startswith("wa_cloud")]


# ---------------------------------------------------------------- configuration and secrets


def test_nothing_is_read_at_construction_and_a_missing_setting_refuses_by_name(conn, make_renewal, mock) -> None:
    renewal = make_renewal(**_open())
    channel = wc.WhatsAppCloudChannel()  # no variable set: constructing must not fail
    with pytest.raises(wc.CloudNotConfigured) as caught:
        with db.transaction(conn):
            channel.send(conn, renewal["id"], _text())
    for name in (wc.TOKEN_ENV, wc.PHONE_NUMBER_ID_ENV, wc.API_BASE_ENV, wc.API_VERSION_ENV):
        assert name in caught.value.reason
    assert isinstance(caught.value, ChannelRefused)
    assert _count(conn) == 0 and mock.requests == []


def test_settings_are_read_at_call_time(conn, make_renewal, cloud_env, monkeypatch) -> None:
    renewal = make_renewal(**_open())
    _send(conn, renewal["id"], _text())
    monkeypatch.setenv(wc.PHONE_NUMBER_ID_ENV, "000000000000009")
    _send(conn, renewal["id"], _text())
    paths = [r.path for r in _posts(cloud_env)]
    assert paths == [f"/vTEST/{PHONE_ID}/messages", "/vTEST/000000000000009/messages"]
    assert all(r.auth_ok for r in _posts(cloud_env))


def test_the_token_never_reaches_a_log_an_error_or_the_database(conn, make_renewal, cloud_env, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    renewal = make_renewal(**_open())
    _send(conn, renewal["id"], _text())
    cloud_env.script(("error", 400, 131047, "Re-engagement message (synthetic)"), "http_500")
    errors: list[str] = []
    for _ in range(2):
        try:
            _send(conn, renewal["id"], _text())
        except ChannelRefused as error:
            errors.append(f"{error} {error.reason!r}")
    channel_repr = repr(wc.load_config())
    dump = "\n".join(str(tuple(row)) for row in conn.iterdump())
    for text in [caplog.text, dump, channel_repr, *errors]:
        assert TOKEN not in text and SECRET not in text


def test_a_plain_http_address_off_this_machine_is_refused(conn, make_renewal, cloud_env, monkeypatch) -> None:
    renewal = make_renewal(**_open())
    monkeypatch.setenv(wc.API_BASE_ENV, "http://api.example.com")
    with pytest.raises(wc.CloudNotConfigured, match="https"):
        _send(conn, renewal["id"], _text())
    assert _posts(cloud_env) == [] and _count(conn) == 0


# ---------------------------------------------------------------- session messages


def test_a_session_text_inside_the_window_is_sent_and_stored(conn, make_renewal, cloud_env) -> None:
    renewal = make_renewal(**_open())
    message_id = _send(conn, renewal["id"], _text("Your policy details are below."))
    [request] = _posts(cloud_env)
    assert request.body == {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": "910000000101",
        "type": "text",
        "text": {"body": "Your policy details are below.", "preview_url": False},
        "biz_opaque_callback_data": f"msg:{message_id}",
    }
    stored = conn.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
    assert stored["direction"] == "out" and stored["status"] == "sent" and stored["category"] == "session"
    record = wc.delivery_record(conn, message_id)
    assert record["wamid"] == "wamid.MOCK-000001" and record["status"] == "sent"


def test_session_kinds_map_to_the_cloud_shapes() -> None:
    buttons = OutboundMessage(kind="buttons", text="Pick one", buttons=[Button(id="a", title="A"), Button(id="b", title="B")])
    assert wc.build_session_payload("910000000101", buttons)["interactive"] == {
        "type": "button",
        "body": {"text": "Pick one"},
        "action": {"buttons": [{"type": "reply", "reply": {"id": "a", "title": "A"}},
                               {"type": "reply", "reply": {"id": "b", "title": "B"}}]},
    }
    rows = OutboundMessage(kind="list", text="Choose", list_button="Choose or compare",
                           rows=[ListRow(id="q1", title="Quote 1", description="Sample"), ListRow(id="q2", title="Quote 2")])
    listed = wc.build_session_payload("910000000101", rows)["interactive"]
    assert listed["type"] == "list" and listed["action"]["button"] == "Choose or compare"
    assert listed["action"]["sections"][0]["rows"] == [
        {"id": "q1", "title": "Quote 1", "description": "Sample"}, {"id": "q2", "title": "Quote 2"}]
    link = OutboundMessage(kind="link_button", text="Pay here", link_title="Pay now", link_url="https://renewals.example.com/pay/t")
    assert wc.build_session_payload("910000000101", link)["interactive"] == {
        "type": "cta_url",
        "body": {"text": "Pay here"},
        "action": {"name": "cta_url", "parameters": {"display_text": "Pay now", "url": "https://renewals.example.com/pay/t"}},
    }
    doc = OutboundMessage(kind="document", text="Your policy", document_name="DEMO.pdf",
                          document_url="https://renewals.example.com/policy/t")
    assert wc.build_session_payload("910000000101", doc)["document"] == {
        "link": "https://renewals.example.com/policy/t", "filename": "DEMO.pdf", "caption": "Your policy"}


@pytest.mark.parametrize(
    "message",
    [
        OutboundMessage(kind="list", text="Choose", rows=[ListRow(id="q1", title="Quote 1")]),  # no list button
        OutboundMessage(kind="link_button", text="Pay", link_title="Pay now"),  # no address
        OutboundMessage(kind="document", text="Policy"),  # no document
        OutboundMessage(kind="text", text="Hi", buttons=[Button(id="a", title="A")]),  # extra parts a text cannot carry
    ],
    ids=["list without button", "link without url", "document without url", "text with buttons"],
)
def test_a_message_the_cloud_api_cannot_carry_is_refused_not_cut_short(message) -> None:
    with pytest.raises(ChannelRefused):
        wc.build_session_payload("910000000101", message)


def test_a_session_message_outside_the_window_is_refused_and_nothing_is_sent(conn, make_renewal, cloud_env) -> None:
    renewal = make_renewal(**_closed())
    with pytest.raises(ChannelRefused, match="24-hour window"):
        _send(conn, renewal["id"], _text())
    assert _posts(cloud_env) == [] and _count(conn) == 0


def test_the_window_also_closes_24_hours_after_the_owners_last_message_as_meta_timed_it(
    conn, make_renewal, cloud_env, signed
) -> None:
    renewal = make_renewal(**_open())
    wc.process_webhook(conn, *signed("inbound_old_text.json"))  # the owner wrote 25 hours ago, by Meta's clock
    assert not wc.window_open(conn, _row(conn, renewal["id"]))
    with pytest.raises(ChannelRefused, match="24-hour window"):
        _send(conn, renewal["id"], _text())
    assert _posts(cloud_env) == []


def test_over_a_limit_raises_the_limit_error_and_sends_nothing(conn, make_renewal, cloud_env) -> None:
    renewal = make_renewal(**_open())
    with pytest.raises(ChannelLimitError):
        _send(conn, renewal["id"], _text("z" * 4097))  # RR-96: a plain text message may hold 4,096 characters
    assert _posts(cloud_env) == [] and _count(conn) == 0


# ---------------------------------------------------------------- templates


def _row(conn, renewal_id: int) -> dict[str, Any]:
    return dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone())


def test_a_reminder_outside_the_window_goes_as_the_approved_template(conn, make_renewal, cloud_env) -> None:
    renewal = make_renewal(**_closed())
    message = render("renewal_first", _row(conn, renewal["id"]))
    message_id = _send(conn, renewal["id"], message)
    [request] = _posts(cloud_env)
    template = request.body["template"]
    assert request.body["type"] == "template"
    assert template["name"] == "renewal_first" and template["language"] == {"code": "en"}
    body = next(c for c in template["components"] if c["type"] == "body")
    values = [p["text"] for p in body["parameters"]]
    assert values[0] == "Rohan" and values[2] == "Tata Nexon (DL3C••1234)"
    assert values[3].startswith("ends on ") and values[4] == "Demo Motors Dwarka (sample dealer)"
    assert len(values) == 5  # RR-124: the end date is inside "ends on ...", not a parameter of its own
    quick = [c for c in template["components"] if c["type"] == "button"]
    assert [(c["index"], c["parameters"][0]["payload"]) for c in quick] == [
        ("0", "see_options"), ("1", "remind_later"), ("2", "not_my_car")]
    # What the owner gets is exactly what was stored and shown in the console.
    spec = wc.template_spec("renewal_first")
    assert spec.fill(values) == message.text
    assert conn.execute("SELECT template_name FROM messages WHERE id = ?", (message_id,)).fetchone()[0] == "renewal_first"


@pytest.mark.parametrize(
    "name, params, cloud_name",
    [
        ("renewal_first", {}, "renewal_first"),
        ("renewal_followup", {"days_left": 15}, "renewal_followup"),
        ("renewal_last_week", {"days_left": 1}, "renewal_last_week"),
        ("renewal_lapsed", {}, "renewal_lapsed"),
        ("person_followup", {}, "person_followup"),
        ("payment_failed", {"pay_url": "https://renewals.example.com/pay/SIGNED.TOKEN"}, "payment_failed"),
    ],
)
def test_every_pilot_template_matches_its_cloud_wording(conn, make_renewal, name, params, cloud_name, monkeypatch) -> None:
    monkeypatch.setenv("RENEWALS_PUBLIC_BASE_URL", "https://renewals.example.com")
    renewal = make_renewal()
    message = render(name, _row(conn, renewal["id"]), **params)
    spec, values = wc.match_template(message)
    assert spec.name == cloud_name and spec.fill(values) == message.text


def test_a_lapsed_reminder_with_no_bonus_uses_its_own_cloud_template(conn, make_renewal) -> None:
    renewal = make_renewal(policy={"ncb_percent": 0})
    spec, values = wc.match_template(render("renewal_lapsed", _row(conn, renewal["id"])))
    assert spec.name == "renewal_lapsed_no_ncb"


@pytest.mark.parametrize("name", ["payment_received", "policy_issued", "payment_received_policy_issued"])
def test_a_template_still_carrying_a_demo_line_is_refused_rather_than_sent_to_a_real_owner(conn, make_renewal, name) -> None:
    renewal = make_renewal()
    message = render(name, _row(conn, renewal["id"]), amount=12345, provider_ref="DEMO-PAY-00A0B0")
    assert "(Demo:" in message.text
    with pytest.raises(ChannelRefused, match="approved template"):
        wc.match_template(message)


def test_the_payment_link_button_carries_only_the_token(conn, make_renewal, cloud_env) -> None:
    renewal = make_renewal(**_closed())
    message = render("payment_failed", _row(conn, renewal["id"]), pay_url="https://renewals.example.com/pay/SIGNED.TOKEN")
    _send(conn, renewal["id"], message)
    template = _posts(cloud_env)[0].body["template"]
    url = next(c for c in template["components"] if c["type"] == "button")
    assert url == {"type": "button", "sub_type": "url", "index": "0", "parameters": [{"type": "text", "text": "SIGNED.TOKEN"}]}


def test_a_pay_link_on_another_host_is_refused(conn, make_renewal) -> None:
    renewal = make_renewal()
    message = render("payment_failed", _row(conn, renewal["id"]), pay_url="https://elsewhere.example.com/pay/T")
    with pytest.raises(ChannelRefused):
        wc.match_template(message)


def test_a_text_that_differs_from_the_approved_wording_is_refused(conn, make_renewal, cloud_env) -> None:
    renewal = make_renewal(**_closed())
    message = render("renewal_first", _row(conn, renewal["id"]))
    message.text = message.text.replace("Reply STOP", "Reply HALT")
    with pytest.raises(ChannelRefused, match="approved template"):
        _send(conn, renewal["id"], message)
    assert _posts(cloud_env) == []


def test_a_paused_template_is_not_sent_until_it_is_approved_again(conn, make_renewal, cloud_env, signed) -> None:
    renewal = make_renewal(**_closed())
    wc.process_webhook(conn, *signed("template_status_paused.json"))
    with pytest.raises(ChannelRefused, match="PAUSED"):
        _send(conn, renewal["id"], render("renewal_first", _row(conn, renewal["id"])))
    assert _posts(cloud_env) == []
    wc.process_webhook(conn, *signed("template_status_approved.json"))
    _send(conn, renewal["id"], render("renewal_first", _row(conn, renewal["id"])))
    assert len(_posts(cloud_env)) == 1


# ---------------------------------------------------------------- opt-out


def test_an_opted_out_owner_gets_no_reminder(conn, make_renewal, cloud_env) -> None:
    renewal = make_renewal(**_closed(opted_out_at=clock.iso()))
    with pytest.raises(ChannelRefused, match="opted out"):
        _send(conn, renewal["id"], render("renewal_first", _row(conn, renewal["id"])))
    assert _posts(cloud_env) == [] and _count(conn) == 0


def test_the_one_opt_out_confirmation_still_goes(conn, make_renewal, cloud_env) -> None:
    renewal = make_renewal(**_open(opted_out_at=clock.iso()))
    confirmation = cards.opt_out_confirmation(_row(conn, renewal["id"]))
    _send(conn, renewal["id"], confirmation)
    assert len(_posts(cloud_env)) == 1


def test_any_other_session_text_to_an_opted_out_owner_is_refused(conn, make_renewal, cloud_env) -> None:
    renewal = make_renewal(**_open(opted_out_at=clock.iso()))
    with pytest.raises(ChannelRefused, match="opted out"):
        _send(conn, renewal["id"], _text())
    assert _posts(cloud_env) == []


def test_a_number_meta_reported_as_opted_out_gets_nothing_at_all(conn, make_renewal, cloud_env, signed) -> None:
    renewal = make_renewal(**_open())
    _send(conn, renewal["id"], _text())
    wc.process_webhook(conn, *signed("status_failed_opted_out.json"))
    assert wc.is_suppressed(conn, "910000000101")
    confirmation = cards.opt_out_confirmation(_row(conn, renewal["id"]))
    for message in (_text(), confirmation):
        with pytest.raises(ChannelRefused, match="opted out"):
            _send(conn, renewal["id"], message)
    assert len(_posts(cloud_env)) == 1


# ---------------------------------------------------------------- failures: refused, or ambiguous and never retried


def test_meta_closing_the_window_is_a_refusal_that_stores_nothing(conn, make_renewal, cloud_env) -> None:
    renewal = make_renewal(**_open())
    cloud_env.script(("error", 400, 131047, "Re-engagement message (synthetic)"))
    with pytest.raises(ChannelRefused, match="24-hour window"):
        _send(conn, renewal["id"], _text())
    assert _count(conn) == 0 and len(_posts(cloud_env)) == 1


def test_a_rate_limit_is_refused_once_and_not_retried(conn, make_renewal, cloud_env) -> None:
    renewal = make_renewal(**_open())
    cloud_env.script(("error", 429, 130429, "Rate limit hit (synthetic)"))
    with pytest.raises(ChannelRefused, match="rate"):
        _send(conn, renewal["id"], _text())
    assert len(_posts(cloud_env)) == 1 and _count(conn) == 0


def test_a_rejected_token_is_refused_without_naming_it(conn, make_renewal, cloud_env, monkeypatch) -> None:
    renewal = make_renewal(**_open())
    monkeypatch.setenv(wc.TOKEN_ENV, "placeholder-wrong-token")
    with pytest.raises(ChannelRefused) as caught:
        _send(conn, renewal["id"], _text())
    assert wc.TOKEN_ENV in caught.value.reason and "placeholder-wrong-token" not in caught.value.reason
    assert len(_posts(cloud_env)) == 1


@pytest.mark.parametrize("behaviour", ["hang", "http_500", "drop"])
def test_an_ambiguous_send_is_kept_as_unknown_and_never_retried(conn, make_renewal, cloud_env, behaviour) -> None:
    renewal = make_renewal(**_open())
    cloud_env.script(behaviour)
    message_id = _send(conn, renewal["id"], _text())
    assert len(_posts(cloud_env)) == 1  # exactly one attempt
    assert conn.execute("SELECT status FROM messages WHERE id = ?", (message_id,)).fetchone()[0] == "unknown"
    record = wc.delivery_record(conn, message_id)
    assert record["status"] == "unknown" and record["wamid"] is None


def test_a_later_status_settles_an_unknown_send_by_its_callback_data(conn, make_renewal, cloud_env, signed) -> None:
    renewal = make_renewal(**_open())
    cloud_env.script("http_500")
    message_id = _send(conn, renewal["id"], _text())
    assert message_id == 1  # the fixtures point at msg:1
    wc.process_webhook(conn, *signed("status_delivered_utility.json"))
    record = wc.delivery_record(conn, message_id)
    assert record["wamid"] == "wamid.MOCK-000001" and record["status"] == "delivered"
    assert conn.execute("SELECT status FROM messages WHERE id = ?", (message_id,)).fetchone()[0] == "delivered"


def test_no_server_listening_is_a_refusal_that_stores_nothing(conn, make_renewal, cloud_env) -> None:
    renewal = make_renewal(**_open())
    cloud_env.stop()
    with pytest.raises(ChannelRefused, match="could not reach"):
        _send(conn, renewal["id"], _text())
    assert _count(conn) == 0


# ---------------------------------------------------------------- through the engine


def test_the_engine_sends_through_the_cloud_channel_when_chosen(conn, make_renewal, cloud_env) -> None:
    renewal = make_renewal(**_open())
    with db.transaction(conn):
        outcome = outbound.send(conn, renewal["id"], _text())
    assert outcome.ok and len(_posts(cloud_env)) == 1
    assert audit.list(conn, renewal["id"], action="message_out")


def test_a_cloud_refusal_reaches_the_engine_as_send_refused(conn, make_renewal, cloud_env) -> None:
    renewal = make_renewal(**_open())
    cloud_env.script(("error", 400, 131047, "Re-engagement message (synthetic)"))
    with db.transaction(conn):
        outcome = outbound.send(conn, renewal["id"], _text())
    assert not outcome.ok and "24-hour window" in outcome.reason
    assert _count(conn) == 0
    assert audit.list(conn, renewal["id"], action="send_refused")


def test_template_names_are_all_known_to_the_adapter() -> None:
    assert set(wc.TEMPLATE_SPECS) == set(TEMPLATE_NAMES)


# ---------------------------------------------------------------- the signed-webhook helper used above


@pytest.fixture
def signed(monkeypatch):
    """``signed(fixture_name)``: (headers, raw body) for a recorded payload, signed with the test secret."""
    import hashlib
    import hmac as _hmac
    from pathlib import Path

    monkeypatch.setenv(wc.APP_SECRET_ENV, SECRET)
    folder = Path(__file__).parent / "fixtures" / "whatsapp_cloud"

    def build(name: str) -> tuple[dict[str, str], bytes]:
        raw = (folder / name).read_bytes()
        digest = _hmac.new(SECRET.encode(), raw, hashlib.sha256).hexdigest()
        return {"X-Hub-Signature-256": f"sha256={digest}"}, raw

    return build

