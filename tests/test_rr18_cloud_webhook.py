"""RR-18: the Cloud API channel, receiving. Recorded synthetic webhook payloads only (tests/fixtures/whatsapp_cloud).

Covers the signature check on the raw body, the subscription check, inbound mapping to ``InboundMessage``,
repeat protection by message id, delivery and pricing statuses (``pricing.category`` and ``billable``),
opt-out reported by Meta, template status and quality, number quality, and template submission payloads.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import timedelta
from pathlib import Path
from typing import Any, Iterator

import pytest

from app import clock, db
from app.channel import whatsapp_cloud as wc
from app.channel.mock_cloud_server import MockCloudServer
from app.models import InboundMessage, OutboundMessage

FIXTURES = Path(__file__).parent / "fixtures" / "whatsapp_cloud"
TOKEN = "placeholder-token-for-tests-only"
SECRET = "placeholder-app-secret-for-tests-only"
VERIFY = "placeholder-verify-token-for-tests-only"


@pytest.fixture(autouse=True)
def _secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(wc.APP_SECRET_ENV, SECRET)


@pytest.fixture
def mock(monkeypatch: pytest.MonkeyPatch) -> Iterator[MockCloudServer]:
    with MockCloudServer(expected_token=TOKEN) as server:
        monkeypatch.setenv(wc.TOKEN_ENV, TOKEN)
        monkeypatch.setenv(wc.PHONE_NUMBER_ID_ENV, "000000000000001")
        monkeypatch.setenv(wc.BUSINESS_ACCOUNT_ID_ENV, "000000000000002")
        monkeypatch.setenv(wc.API_BASE_ENV, server.base_url)
        monkeypatch.setenv(wc.API_VERSION_ENV, "vTEST")
        monkeypatch.setenv(wc.TIMEOUT_ENV, "0.5")
        monkeypatch.setenv("RENEWALS_PUBLIC_BASE_URL", "https://renewals.example.com")
        yield server


def raw(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def sign(body: bytes, secret: str = SECRET) -> dict[str, str]:
    return {"X-Hub-Signature-256": "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()}


def deliver(conn, name: str) -> wc.WebhookResult:
    body = raw(name)
    return wc.process_webhook(conn, sign(body), body)


def _sent_message(conn, make_renewal, mock) -> int:
    """One session text sent through the mock: message id 1, wamid.MOCK-000001, as the fixtures expect."""
    renewal = make_renewal(window_expires_at=clock.iso(clock.now() + timedelta(hours=5)))
    with db.transaction(conn):
        message_id = wc.WhatsAppCloudChannel().send(conn, renewal["id"], OutboundMessage(text="Hello"))
    assert message_id == 1
    return message_id


def _table_counts(conn) -> dict[str, int]:
    wc.ensure_tables(conn)
    names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'wa_cloud%'")]
    return {name: conn.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0] for name in names}


# ---------------------------------------------------------------- the signature


def test_a_correct_signature_verifies() -> None:
    body = raw("inbound_text.json")
    assert wc.verify_signature(sign(body), body)
    assert wc.verify_signature({"x-hub-signature-256": sign(body)["X-Hub-Signature-256"]}, body)  # any header case


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"X-Hub-Signature-256": ""},
        {"X-Hub-Signature-256": "sha256=" + "0" * 64},
        {"X-Hub-Signature-256": "sha1=" + "0" * 40},
        {"X-Hub-Signature-256": "sha256=not-hex"},
        sign(b"a different body"),
        sign(raw("inbound_text.json"), "placeholder-other-secret"),
    ],
    ids=["missing", "empty", "wrong digest", "wrong algorithm", "not hex", "other body", "other secret"],
)
def test_a_bad_signature_is_rejected_and_nothing_is_stored(conn, make_renewal, headers) -> None:
    make_renewal()
    body = raw("inbound_text.json")
    assert not wc.verify_signature(headers, body)
    with pytest.raises(wc.WebhookRejected):
        wc.process_webhook(conn, headers, body)
    assert sum(_table_counts(conn).values()) == 0


def test_the_body_is_checked_byte_for_byte_not_after_parsing() -> None:
    body = raw("inbound_text.json")
    reformatted = json.dumps(json.loads(body)).encode()
    assert reformatted != body
    assert not wc.verify_signature(sign(body), reformatted)


def test_with_no_app_secret_every_delivery_is_rejected(monkeypatch) -> None:
    monkeypatch.delenv(wc.APP_SECRET_ENV)
    body = raw("inbound_text.json")
    assert not wc.verify_signature(sign(body), body)


def test_the_compare_is_constant_time(monkeypatch) -> None:
    calls: list[tuple[Any, Any]] = []
    real = hmac.compare_digest

    def spy(a: Any, b: Any) -> bool:
        calls.append((a, b))
        return real(a, b)

    monkeypatch.setattr(wc.hmac, "compare_digest", spy)
    body = raw("inbound_text.json")
    assert wc.verify_signature(sign(body), body)
    assert calls


# ---------------------------------------------------------------- the subscription check (GET)


def test_the_subscription_check_returns_the_challenge_only_for_our_token(monkeypatch) -> None:
    monkeypatch.setenv(wc.VERIFY_TOKEN_ENV, VERIFY)
    good = {"hub.mode": "subscribe", "hub.verify_token": VERIFY, "hub.challenge": "1158201444"}
    assert wc.verify_subscription(good) == "1158201444"
    assert wc.verify_subscription({**good, "hub.verify_token": "placeholder-guess"}) is None
    assert wc.verify_subscription({**good, "hub.mode": "unsubscribe"}) is None
    monkeypatch.delenv(wc.VERIFY_TOKEN_ENV)
    assert wc.verify_subscription(good) is None


# ---------------------------------------------------------------- inbound messages


def test_typed_text_becomes_a_text_message_for_the_right_renewal(conn, make_renewal) -> None:
    renewal = make_renewal()
    result = deliver(conn, "inbound_text.json")
    [event] = result.inbound
    assert event.renewal_id == renewal["id"] and event.wamid == "wamid.SYNTHETIC-IN-000001"
    assert event.message == InboundMessage(kind="text", text="What are my renewal options?")
    assert event.unsupported_type is None
    assert event.at == clock.to_ist("2026-11-25T09:59:00+05:30")


@pytest.mark.parametrize(
    "fixture, expected",
    [
        ("inbound_button_reply.json", InboundMessage(kind="button", id="see_options", text="View policy details")),
        ("inbound_list_reply.json", InboundMessage(kind="list", id="quote_1", text="Sample Insurer A")),
        ("inbound_template_button.json", InboundMessage(kind="button", id="remind_later", text="Remind me later")),
    ],
)
def test_taps_carry_the_id_we_sent(conn, make_renewal, fixture, expected) -> None:
    make_renewal()
    [event] = deliver(conn, fixture).inbound
    assert event.message == expected and event.message.is_tap


def test_an_image_is_reported_as_unsupported_not_turned_into_text(conn, make_renewal) -> None:
    make_renewal()
    [event] = deliver(conn, "inbound_image.json").inbound
    assert event.message is None and event.unsupported_type == "image"


def test_a_repeated_delivery_is_ignored(conn, make_renewal) -> None:
    make_renewal()
    first = deliver(conn, "inbound_text.json")
    again = deliver(conn, "inbound_text.json")
    assert len(first.inbound) == 1 and again.inbound == [] and again.duplicates == 1


def test_a_number_with_no_renewal_is_ignored(conn, make_renewal) -> None:
    make_renewal()
    result = deliver(conn, "inbound_unknown_number.json")
    assert result.inbound == [] and result.ignored == 1


def test_inbound_text_is_cut_to_the_owner_text_limit(conn, make_renewal) -> None:
    make_renewal()
    doc = json.loads(raw("inbound_text.json"))
    doc["entry"][0]["changes"][0]["value"]["messages"][0]["text"]["body"] = "x" * 5000
    body = json.dumps(doc).encode()
    [event] = wc.process_webhook(conn, sign(body), body).inbound
    assert len(event.message.text) == 2000


def test_a_body_that_is_not_json_is_rejected_after_the_signature(conn) -> None:
    body = b"not json"
    with pytest.raises(wc.WebhookRejected, match="JSON"):
        wc.process_webhook(conn, sign(body), body)


# ---------------------------------------------------------------- delivery and pricing


def test_pricing_category_and_billable_are_recorded(conn, make_renewal, mock) -> None:
    message_id = _sent_message(conn, make_renewal, mock)
    result = deliver(conn, "status_sent_utility.json")
    assert result.statuses == 1
    record = wc.delivery_record(conn, message_id)
    assert record["status"] == "sent"
    assert record["pricing_category"] == "utility" and record["billable"] is True
    assert record["pricing_model"] == "PMP" and record["pricing_type"] == "regular"
    deliver(conn, "status_delivered_utility.json")
    assert wc.delivery_record(conn, message_id)["status"] == "delivered"


def test_a_free_service_message_is_recorded_as_not_billable(conn, make_renewal, mock) -> None:
    message_id = _sent_message(conn, make_renewal, mock)
    deliver(conn, "status_delivered_service.json")
    record = wc.delivery_record(conn, message_id)
    assert record["pricing_category"] == "service" and record["billable"] is False


def test_statuses_never_go_backwards_and_repeats_count_once(conn, make_renewal, mock) -> None:
    message_id = _sent_message(conn, make_renewal, mock)
    deliver(conn, "status_read.json")
    late = deliver(conn, "status_delivered_utility.json")  # arrives after read
    again = deliver(conn, "status_read.json")
    record = wc.delivery_record(conn, message_id)
    assert record["status"] == "read" and late.statuses == 1 and again.duplicates == 1
    assert record["pricing_category"] == "utility"  # the late status still carried the price
    assert conn.execute("SELECT status FROM messages WHERE id = ?", (message_id,)).fetchone()[0] == "read"


def test_a_failed_send_records_the_error_and_an_opt_out_suppresses_the_number(conn, make_renewal, mock) -> None:
    message_id = _sent_message(conn, make_renewal, mock)
    deliver(conn, "status_failed_opted_out.json")
    record = wc.delivery_record(conn, message_id)
    assert record["status"] == "failed" and record["error_code"] == 131050
    assert wc.is_suppressed(conn, "910000000101")


def test_an_undeliverable_failure_does_not_suppress_the_number(conn, make_renewal, mock) -> None:
    _sent_message(conn, make_renewal, mock)
    deliver(conn, "status_failed_undeliverable.json")
    assert not wc.is_suppressed(conn, "910000000101")


def test_a_status_for_a_message_we_never_sent_is_ignored(conn, make_renewal) -> None:
    make_renewal()
    result = deliver(conn, "status_sent_utility.json")
    assert result.statuses == 0 and result.ignored == 1


# ---------------------------------------------------------------- quality


def test_template_status_and_quality_and_number_quality_are_recorded(conn) -> None:
    deliver(conn, "template_status_paused.json")
    deliver(conn, "template_quality_red.json")
    deliver(conn, "phone_quality_flagged.json")
    status = wc.quality_status(conn)
    assert status["templates"] == [
        {"name": "renewal_first", "language": "en", "status": "PAUSED", "quality": "RED", "reason": "SYNTHETIC_LOW_QUALITY"}
    ]
    assert status["number"] == {"display_phone_number": "910000000199", "event": "FLAGGED", "current_limit": "TIER_1K"}
    assert status["warnings"]  # a flagged number and a paused template are both called out


# ---------------------------------------------------------------- template submission


def test_every_cloud_template_has_a_submission_payload() -> None:
    for spec in wc.all_template_specs():
        payload = wc.build_template_submission(spec.name, base_url="https://renewals.example.com")
        assert payload["name"] == spec.name and payload["language"] == "en"
        assert payload["category"] in ("UTILITY", "MARKETING")
        body = next(c for c in payload["components"] if c["type"] == "BODY")
        assert body["text"] == spec.body
        placeholders = body["text"].count("{{")
        assert placeholders == len(spec.params)
        if placeholders:
            assert len(body["example"]["body_text"][0]) == placeholders
        assert not body["text"].startswith("{{") and not body["text"].endswith("}}")


def test_the_reminder_submission_has_quick_replies_and_the_policy_one_a_document_header() -> None:
    reminder = wc.build_template_submission("renewal_first", base_url="https://renewals.example.com")
    buttons = next(c for c in reminder["components"] if c["type"] == "BUTTONS")["buttons"]
    assert [b["text"] for b in buttons] == ["View policy details", "Remind me later", "Not my car"]
    assert {b["type"] for b in buttons} == {"QUICK_REPLY"}
    assert reminder["category"] == "UTILITY"
    policy = wc.build_template_submission("policy_issued_document", base_url="https://renewals.example.com")
    assert next(c for c in policy["components"] if c["type"] == "HEADER")["format"] == "DOCUMENT"
    failed = wc.build_template_submission("payment_failed", base_url="https://renewals.example.com")
    url = next(c for c in failed["components"] if c["type"] == "BUTTONS")["buttons"][0]
    assert url["type"] == "URL" and url["url"] == "https://renewals.example.com/pay/{{1}}"


def test_the_marketing_wording_is_not_mapped_so_it_is_refused_not_sent(conn, make_renewal, monkeypatch) -> None:
    from app.channel.templates import render

    monkeypatch.setenv("RENEWALS_REMINDER_STYLE", "marketing")
    renewal = make_renewal()
    row = dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal["id"],)).fetchone())
    with pytest.raises(wc.ChannelRefused, match="approved template"):
        wc.match_template(render("renewal_first", row))
    # The submission keeps the category the mapped (utility) wording was written for.
    assert wc.build_template_submission("renewal_first", base_url="https://renewals.example.com")["category"] == "UTILITY"


def test_a_url_button_needs_a_public_https_address() -> None:
    with pytest.raises(ValueError, match="https"):
        wc.build_template_submission("payment_failed", base_url="http://127.0.0.1:4601")


def test_submitting_a_template_posts_to_the_mock_and_records_it_pending(conn, mock) -> None:
    answer = wc.submit_template(conn, "renewal_first")
    assert answer["status"] == "PENDING"
    [request] = [r for r in mock.requests if r.method == "POST"]
    assert request.path == "/vTEST/000000000000002/message_templates" and request.auth_ok
    assert wc.quality_status(conn)["templates"][0]["status"] == "PENDING"
