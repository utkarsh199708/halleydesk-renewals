"""RR-18 gate findings: demo reset with the Cloud channel on, seeding never reaching the Cloud API,
malformed webhook shapes, the billable flag, and synthetic numbers kept off the real service."""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import timedelta
from typing import Any, Iterator

import pytest

from app import clock, db, seed
from app.channel import get_channel
from app.channel import whatsapp_cloud as wc
from app.channel.mock_cloud_server import MockCloudServer
from app.channel.simulator import SimulatorChannel
from app.interfaces import ChannelRefused
from app.models import OutboundMessage

TOKEN = "placeholder-token-for-tests-only"
SECRET = "placeholder-app-secret-for-tests-only"


@pytest.fixture
def mock(monkeypatch: pytest.MonkeyPatch) -> Iterator[MockCloudServer]:
    with MockCloudServer(expected_token=TOKEN) as server:
        monkeypatch.setenv(wc.CHANNEL_ENV, "whatsapp_cloud")
        monkeypatch.setenv(wc.TOKEN_ENV, TOKEN)
        monkeypatch.setenv(wc.APP_SECRET_ENV, SECRET)
        monkeypatch.setenv(wc.PHONE_NUMBER_ID_ENV, "000000000000001")
        monkeypatch.setenv(wc.API_BASE_ENV, server.base_url)
        monkeypatch.setenv(wc.API_VERSION_ENV, "vTEST")
        monkeypatch.setenv(wc.TIMEOUT_ENV, "0.5")
        yield server


def _posts(server: MockCloudServer) -> list[Any]:
    return [r for r in server.requests if r.method == "POST"]


def _cloud_send(conn, renewal_id: int, text: str = "Hello") -> int:
    with db.transaction(conn):
        return wc.WhatsAppCloudChannel().send(conn, renewal_id, OutboundMessage(text=text))


def _signed(document: Any) -> tuple[dict[str, str], bytes]:
    body = json.dumps(document).encode()
    return {"X-Hub-Signature-256": "sha256=" + hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()}, body


# ---------------------------------------------------------------- 1. demo reset after a Cloud send


def test_the_demo_resets_after_messages_went_through_the_cloud_channel(conn, make_renewal, mock, monkeypatch) -> None:
    renewal = make_renewal(window_expires_at=clock.iso(clock.now() + timedelta(hours=5)))
    message_id = _cloud_send(conn, renewal["id"])
    headers, body = _signed({"object": "whatsapp_business_account", "entry": [{"changes": [{"field": "messages", "value": {
        "messages": [{"from": "910000000101", "id": "wamid.SYNTHETIC-IN-900001", "timestamp": "1795580940",
                      "type": "text", "text": {"body": "Hi"}}],
        "statuses": [{"id": "wamid.MOCK-000001", "status": "delivered", "timestamp": "1795581010",
                      "recipient_id": "910000000101"}]}}]}]})
    wc.process_webhook(conn, headers, body)
    assert wc.delivery_record(conn, message_id)["status"] == "delivered"

    seed.reset()  # used to fail: FOREIGN KEY constraint failed

    counts = {
        name: conn.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
        for name in ("wa_cloud_outbound", "wa_cloud_inbound", "wa_cloud_status_events")
    }
    assert counts == {"wa_cloud_outbound": 0, "wa_cloud_inbound": 0, "wa_cloud_status_events": 0}
    # Message and renewal ids are reused after a reset: the next Cloud send must not collide with a stale row.
    rohan = conn.execute("SELECT id FROM renewals WHERE mobile = '+910000000101' ORDER BY id DESC LIMIT 1").fetchone()
    with db.transaction(conn):
        conn.execute("UPDATE renewals SET window_expires_at = ?, opted_out_at = NULL WHERE id = ?",
                     (clock.iso(clock.now() + timedelta(hours=5)), rohan["id"]))
    assert _cloud_send(conn, rohan["id"]) > 0


def test_deleting_a_message_or_a_renewal_takes_the_cloud_rows_with_it(conn, make_renewal, mock) -> None:
    renewal = make_renewal(window_expires_at=clock.iso(clock.now() + timedelta(hours=5)))
    message_id = _cloud_send(conn, renewal["id"])
    with db.transaction(conn):
        conn.execute("DELETE FROM messages WHERE id = ?", (message_id,))
        conn.execute("DELETE FROM audit_log")
        conn.execute("DELETE FROM renewals WHERE id = ?", (renewal["id"],))
    assert wc.delivery_record(conn, message_id) is None


# ---------------------------------------------------------------- 2. seeding never reaches the Cloud API


def test_seeding_with_the_cloud_channel_on_sends_nothing_to_the_cloud_api(mock) -> None:
    assert seed.seed_if_empty()
    assert _posts(mock) == []
    seed.reset()
    assert _posts(mock) == []


def test_simulator_only_pins_every_thread_and_lets_go(mock) -> None:
    import threading

    seen: list[Any] = []
    from app.channel import simulator_only

    with simulator_only():
        assert isinstance(get_channel(), SimulatorChannel)
        worker = threading.Thread(target=lambda: seen.append(get_channel()))
        worker.start()
        worker.join()
    assert isinstance(seen[0], SimulatorChannel)
    assert isinstance(get_channel(), wc.WhatsAppCloudChannel)


def test_a_synthetic_number_is_never_sent_to_the_real_service(conn, make_renewal, monkeypatch) -> None:
    renewal = make_renewal(window_expires_at=clock.iso(clock.now() + timedelta(hours=5)))
    for name, value in ((wc.TOKEN_ENV, TOKEN), (wc.PHONE_NUMBER_ID_ENV, "000000000000001"),
                        (wc.API_BASE_ENV, "https://graph.invalid"), (wc.API_VERSION_ENV, "vTEST")):
        monkeypatch.setenv(name, value)
    with pytest.raises(ChannelRefused, match="synthetic"):
        _cloud_send(conn, renewal["id"])
    assert conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 0


def test_a_synthetic_number_still_goes_to_the_local_mock(conn, make_renewal, mock) -> None:
    renewal = make_renewal(window_expires_at=clock.iso(clock.now() + timedelta(hours=5)))
    _cloud_send(conn, renewal["id"])
    assert len(_posts(mock)) == 1


# ---------------------------------------------------------------- 3. malformed but signed shapes


def _messages_value(value: Any) -> dict[str, Any]:
    return {"object": "whatsapp_business_account", "entry": [{"changes": [{"field": "messages", "value": value}]}]}


@pytest.mark.parametrize(
    "document",
    [
        {"entry": {"changes": []}},
        {"entry": ["not an object"]},
        {"entry": [{"changes": "nope"}]},
        {"entry": [{"changes": ["nope"]}]},
        _messages_value(["a", "list"]),
        _messages_value({"messages": ["not an object"]}),
        _messages_value({"messages": {"id": "x"}}),
        _messages_value({"statuses": ["not an object"]}),
        _messages_value({"messages": [{"from": "910000000101", "id": "wamid.SYNTHETIC-IN-900002", "type": "interactive",
                                       "interactive": "not an object"}]}),
        _messages_value({"messages": [{"from": "910000000101", "id": "wamid.SYNTHETIC-IN-900003", "type": "text",
                                       "text": "not an object"}]}),
        _messages_value({"messages": [{"from": "910000000101", "id": "wamid.SYNTHETIC-IN-900004", "type": "button",
                                       "button": ["x"]}]}),
        _messages_value({"statuses": [{"id": "wamid.MOCK-000001", "status": "sent", "pricing": "utility",
                                       "errors": "x"}]}),
        {"entry": [{"changes": [{"field": "message_template_status_update", "value": "x"}]}]},
        {"entry": [{"changes": [{"field": "phone_number_quality_update", "value": ["x"]}]}]},
    ],
)
def test_a_signed_but_malformed_shape_is_ignored_not_a_crash(conn, make_renewal, monkeypatch, document) -> None:
    monkeypatch.setenv(wc.APP_SECRET_ENV, SECRET)
    make_renewal()
    result = wc.process_webhook(conn, *_signed(document))
    assert result.statuses == 0 and result.other == 0
    assert all(event.message is None for event in result.inbound)


# ---------------------------------------------------------------- 4. billable only from a real boolean


@pytest.mark.parametrize("billable, stored", [(True, True), (False, False), ("false", None), ("true", None), (1, None)])
def test_billable_is_recorded_only_from_a_boolean(conn, make_renewal, mock, billable, stored) -> None:
    renewal = make_renewal(window_expires_at=clock.iso(clock.now() + timedelta(hours=5)))
    message_id = _cloud_send(conn, renewal["id"])
    wc.process_webhook(conn, *_signed(_messages_value({"statuses": [{
        "id": "wamid.MOCK-000001", "status": "sent", "timestamp": "1795581005",
        "pricing": {"billable": billable, "pricing_model": "PMP", "category": "utility"}}]})))
    assert wc.delivery_record(conn, message_id)["billable"] is stored


# ---------------------------------------------------------------- round 2: odd values in fields that reach the database


def _status_doc(**fields: Any) -> dict[str, Any]:
    status = {"id": "wamid.MOCK-000001", "status": "sent", "timestamp": "1795581005", **fields}
    return _messages_value({"statuses": [status]})


@pytest.mark.parametrize(
    "document",
    [
        _status_doc(pricing={"billable": True, "category": {"a": 1}, "pricing_model": "PMP", "type": "regular"}),
        _status_doc(pricing={"billable": True, "category": "utility", "pricing_model": ["PMP"], "type": "regular"}),
        _status_doc(pricing={"billable": True, "category": "utility", "pricing_model": "PMP", "type": {"a": 1}}),
        _status_doc(id="wamid.SYNTHETIC-UNKNOWN", biz_opaque_callback_data="msg:²"),
        _status_doc(id={"not": "a string"}),
        _status_doc(status=["sent"]),
        _status_doc(errors=[{"code": 131050, "title": {"a": 1}}], status="failed"),
        _status_doc(id="wamid.SYNTHETIC-UNKNOWN", biz_opaque_callback_data="msg:" + "9" * 30),
        _status_doc(id="wamid.SYNTHETIC-UNKNOWN", biz_opaque_callback_data="msg:9223372036854775808"),
        _status_doc(errors=[{"code": 10**30, "title": "x"}], status="failed"),
        _status_doc(errors=[{"code": 2**63, "title": "x"}], status="failed"),
        _status_doc(errors=[{"code": -1, "title": "x"}], status="failed"),
    ],
    ids=["category object", "pricing_model list", "type object", "callback non-ascii digit", "id object",
         "status list", "error title object", "callback 30 digits", "callback 2**63", "error code 10**30",
         "error code 2**63", "error code negative"],
)
def test_odd_values_after_a_real_send_are_ignored_not_a_crash(conn, make_renewal, mock, document) -> None:
    renewal = make_renewal(window_expires_at=clock.iso(clock.now() + timedelta(hours=5)))
    message_id = _cloud_send(conn, renewal["id"])
    wc.process_webhook(conn, *_signed(document))
    record = wc.delivery_record(conn, message_id)
    for column in ("pricing_category", "pricing_model", "pricing_type", "error_title", "wamid", "status"):
        assert record[column] is None or isinstance(record[column], str)


_ODD_VALUES = ({"a": 1}, ["x"], "msg:²", 1.5, None, True, "", "²", 2**63, -(2**63) - 1, "msg:9223372036854775808")


def _leaf_paths(node: Any, path: tuple = ()) -> list[tuple]:
    if isinstance(node, dict):
        return [p for key, value in node.items() for p in _leaf_paths(value, path + (key,))] + ([path] if path else [])
    if isinstance(node, list):
        return [p for i, value in enumerate(node) for p in _leaf_paths(value, path + (i,))] + ([path] if path else [])
    return [path]


def _replaced(node: Any, path: tuple, value: Any) -> Any:
    if not path:
        return value
    copy = dict(node) if isinstance(node, dict) else list(node)
    copy[path[0]] = _replaced(node[path[0]], path[1:], value)
    return copy


def test_no_odd_value_anywhere_in_a_recorded_payload_makes_the_webhook_raise(conn, make_renewal, mock) -> None:
    """Every field of every recorded payload, replaced in turn by an object, a list, odd text and other types:
    a signed body must never raise past the signature check (the route would answer 500 and Meta redeliver)."""
    from pathlib import Path

    renewal = make_renewal(window_expires_at=clock.iso(clock.now() + timedelta(hours=5)))
    _cloud_send(conn, renewal["id"])  # so status payloads reach the stored message
    folder = Path(__file__).parent / "fixtures" / "whatsapp_cloud"
    tried = 0
    for fixture in sorted(folder.glob("*.json")):
        original = json.loads(fixture.read_text(encoding="utf-8"))
        for path in _leaf_paths(original):
            for value in _ODD_VALUES:
                with db.transaction(conn):  # start each try from the same state: repeats would skip the paths
                    conn.execute("DELETE FROM wa_cloud_status_events")
                    conn.execute("DELETE FROM wa_cloud_inbound")
                document = _replaced(original, path, value)
                try:
                    wc.process_webhook(conn, *_signed(document))
                except wc.WebhookRejected:
                    pass  # a refusal the route answers with 403, not a crash
                except Exception as error:  # pragma: no cover - the message names the case
                    pytest.fail(f"{fixture.name} {path} = {value!r}: {type(error).__name__}: {error}")
                tried += 1
    assert tried > 1000


def test_an_out_of_range_error_code_is_stored_as_absent(conn, make_renewal, mock) -> None:
    renewal = make_renewal(window_expires_at=clock.iso(clock.now() + timedelta(hours=5)))
    message_id = _cloud_send(conn, renewal["id"])
    wc.process_webhook(conn, *_signed(_status_doc(errors=[{"code": 2**63, "title": "x"}], status="failed")))
    record = wc.delivery_record(conn, message_id)
    assert record["status"] == "failed" and record["error_code"] is None
    wc.process_webhook(conn, *_signed(_status_doc(errors=[{"code": 2**63 - 1, "title": "x"}], status="sent")))


@pytest.mark.parametrize(
    "value, expected",
    [(131047, 131047), ("131047", 131047), (0, 0), (2**63 - 1, 2**63 - 1), (2**63, None), (-1, None), (True, None),
     ("²", None), ("9" * 30, None), ("", None), (None, None), (1.5, None), ({"a": 1}, None), ("12a", None)],
)
def test_a_number_from_outside_is_used_only_when_sqlite_can_hold_it(value, expected) -> None:
    assert wc._sqlite_int(value) == expected


@pytest.mark.parametrize("code", ["²", "9" * 30, {"a": 1}, -5])
def test_an_odd_error_code_in_a_send_answer_is_still_a_refusal(code) -> None:
    import httpx

    response = httpx.Response(400, json={"error": {"code": code, "message": "synthetic"}})
    answer = wc._answer_from(response)
    assert answer.outcome == "refused" and answer.code is None
