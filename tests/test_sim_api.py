"""The simulator API: conversations, messages and the owner's inbound message (D-3, FR-35)."""

from __future__ import annotations

import sys
import types
from datetime import timedelta

import pytest

from app import clock
from app.channel import get_channel
from app.channel.templates import render
from app.models import InboundMessage, OutboundMessage, MessageMeta


@pytest.fixture
def renewal(make_renewal, client):
    return make_renewal(window_expires_at=clock.iso(clock.now() + timedelta(hours=5)))


@pytest.fixture
def engine(monkeypatch):
    """A stand-in engine module whose handler records what it was given and answers with one message."""
    seen: list[tuple[int, InboundMessage]] = []

    async def handle_inbound(renewal_id, inbound, *, assistant=None):
        seen.append((renewal_id, inbound))
        return [{"id": 99, "kind": "text", "body": {"text": "stand-in reply"}}]

    package = types.ModuleType("app.engine")
    package.__path__ = []
    module = types.ModuleType("app.engine.conversation")
    module.handle_inbound = handle_inbound
    package.conversation = module
    monkeypatch.setitem(sys.modules, "app.engine", package)
    monkeypatch.setitem(sys.modules, "app.engine.conversation", module)
    return seen


def _no_engine(monkeypatch) -> None:
    """Make 'import app.engine.conversation' fail as it does before the engine is built."""
    monkeypatch.setitem(sys.modules, "app.engine", None)
    monkeypatch.setitem(sys.modules, "app.engine.conversation", None)


# ---------------------------------------------------------------- conversations


def test_conversations_list_the_cast_before_sample_history(client, make_renewal) -> None:
    make_renewal(record={"customer": {"full_name": "Sample Owner 13"}}, is_sample_history=1)
    rohan = make_renewal()
    ananya = make_renewal(
        customer={"full_name": "Ananya Deshpande", "customer_id": "V2-CUS-000002", "mobile_e164": "+910000000102"},
        vehicle={"make": "Tata", "model": "Harrier", "registration_number": "MH12AB1234"},
        state="reminded",
    )
    rows = client.get("/api/sim/conversations").json()
    assert [r["id"] for r in rows][:2] == [rohan["id"], ananya["id"]]
    assert rows[-1]["is_sample_history"] is True
    first = rows[0]
    assert first["owner_first_name"] == "Rohan"
    assert first["vehicle"] == "Tata Nexon" and first["registration"] == "DL3C••1234"
    assert first["state"] == "due"
    assert rows[1]["vehicle"] == "Tata Harrier" and rows[1]["state"] == "reminded"
    assert "mobile" not in first and "DL3CAB1234" not in str(rows)


def test_conversations_say_whether_the_window_is_open(client, make_renewal) -> None:
    open_one = make_renewal(window_expires_at=clock.iso(clock.now() + timedelta(hours=1)))
    closed = make_renewal()
    by_id = {r["id"]: r for r in client.get("/api/sim/conversations").json()}
    assert by_id[open_one["id"]]["window_open"] is True
    assert by_id[closed["id"]]["window_open"] is False


# ---------------------------------------------------------------- messages


def _send(conn, renewal, message) -> int:
    return get_channel().send(conn, renewal["id"], message)


def test_messages_after_returns_only_newer_ones(client, conn, renewal) -> None:
    ids = [_send(conn, renewal, OutboundMessage(text=f"message {n}")) for n in range(4)]
    everything = client.get(f"/api/sim/conversations/{renewal['id']}/messages").json()
    assert [m["id"] for m in everything] == ids
    newer = client.get(f"/api/sim/conversations/{renewal['id']}/messages", params={"after": ids[1]}).json()
    assert [m["id"] for m in newer] == ids[2:]
    assert client.get(f"/api/sim/conversations/{renewal['id']}/messages", params={"after": ids[-1]}).json() == []


def test_messages_only_from_this_conversation(client, conn, make_renewal, renewal) -> None:
    other = make_renewal(window_expires_at=clock.iso(clock.now() + timedelta(hours=1)))
    _send(conn, other, OutboundMessage(text="not yours"))
    mine = _send(conn, renewal, OutboundMessage(text="yours"))
    rows = client.get(f"/api/sim/conversations/{renewal['id']}/messages").json()
    assert [m["id"] for m in rows] == [mine]


def test_message_meta_is_returned(client, conn, renewal) -> None:
    calls = [{"name": "get_quotes", "input": {}, "result": {"cheapest": 14210}}]
    sources = [{"figure": "14210", "tool": "get_quotes", "field": "cheapest"}]
    _send(conn, renewal, OutboundMessage(text="Lowest is 14210.", meta=MessageMeta(answered_by="model", tool_calls=calls, sources=sources)))
    _send(conn, renewal, render("renewal_first", renewal))
    model_row, template_row = client.get(f"/api/sim/conversations/{renewal['id']}/messages").json()
    assert (model_row["answered_by"], model_row["tool_calls"], model_row["sources"]) == ("model", calls, sources)
    assert (model_row["kind"], model_row["category"], model_row["body"]) == ("text", "session", {"text": "Lowest is 14210."})
    assert (template_row["kind"], template_row["category"], template_row["template_name"]) == ("template", "template", "renewal_first")
    assert template_row["body"]["buttons"][0] == {"id": "see_options", "title": "See renewal options"}
    assert template_row["tool_calls"] == [] and template_row["sources"] == []


def test_messages_of_an_unknown_conversation(client) -> None:
    assert client.get("/api/sim/conversations/999/messages").status_code == 404
    assert client.get("/api/sim/conversations/1/messages", params={"after": -1}).status_code == 422


# ---------------------------------------------------------------- inbound


def test_inbound_returns_the_handlers_messages(client, renewal, engine) -> None:
    response = client.post(f"/api/sim/conversations/{renewal['id']}/inbound", json={"kind": "text", "text": "hello"})
    assert response.status_code == 200
    assert response.json() == [{"id": 99, "kind": "text", "body": {"text": "stand-in reply"}}]
    (renewal_id, inbound), = engine
    assert renewal_id == renewal["id"]
    assert (inbound.kind, inbound.text, inbound.id) == ("text", "hello", None)


def test_a_tap_reaches_the_engine_as_a_tap(client, renewal, engine) -> None:
    client.post(f"/api/sim/conversations/{renewal['id']}/inbound", json={"kind": "button", "text": "See renewal options", "id": "see_options"})
    client.post(f"/api/sim/conversations/{renewal['id']}/inbound", json={"kind": "list", "id": "choose:q-1-SBI_GENERAL"})
    assert [(i.kind, i.id) for _, i in engine] == [("button", "see_options"), ("list", "choose:q-1-SBI_GENERAL")]


def test_typed_text_is_never_a_tap(client, renewal, engine) -> None:
    url = f"/api/sim/conversations/{renewal['id']}/inbound"
    # Words that look like a button id stay words.
    client.post(url, json={"kind": "text", "text": "see_options"})
    assert [(i.kind, i.id) for _, i in engine] == [("text", None)]
    # Text carrying an id, or a tap without one, is refused and never reaches the engine.
    assert client.post(url, json={"kind": "text", "text": "yes", "id": "confirm_pay"}).status_code == 422
    assert client.post(url, json={"kind": "button", "text": "Confirm and pay"}).status_code == 422
    assert client.post(url, json={"kind": "text", "text": "   "}).status_code == 422
    assert len(engine) == 1


def test_owner_text_is_capped_at_2000_characters(client, renewal, engine) -> None:
    url = f"/api/sim/conversations/{renewal['id']}/inbound"
    assert client.post(url, json={"kind": "text", "text": "a" * 2000}).status_code == 200
    refused = client.post(url, json={"kind": "text", "text": "a" * 2001})
    assert refused.status_code == 422
    assert len(engine) == 1


def test_inbound_without_an_engine_is_503(client, renewal, monkeypatch) -> None:
    _no_engine(monkeypatch)
    response = client.post(f"/api/sim/conversations/{renewal['id']}/inbound", json={"kind": "text", "text": "hello"})
    assert response.status_code == 503
    assert "engine" in response.json()["detail"].lower()


def test_inbound_to_an_unknown_conversation_is_404(client, engine) -> None:
    assert client.post("/api/sim/conversations/999/inbound", json={"kind": "text", "text": "hello"}).status_code == 404
    assert engine == []
