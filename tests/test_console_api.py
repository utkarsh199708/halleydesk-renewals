"""The console API (FR-34, FR-39 to FR-45, FR-57, FR-58, FR-60).

State is built with ``app.v2.importer.import_due``, the conftest fixtures and the real engine.
Nothing here imports app.seed.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from app import ai, audit, clock
from app.engine.conversation import handle_inbound, handle_payment_event
from app.models import AssistantReply, InboundMessage
from app.payments import get_provider
from app.v2.importer import import_due

RAW_MOBILE = "0000000101"


class Stub:
    """An assistant that answers every free-text message with a fixed line."""

    def __init__(self) -> None:
        self.calls = 0

    async def reply(self, ctx: Any) -> AssistantReply:
        self.calls += 1
        tools = [{"name": "get_record", "input": {}, "result": {"insurer": "HDFC ERGO"}}]
        return AssistantReply(text="I can help.", answered_by="simulated", tool_calls=tools)


def tap(tap_id: str) -> InboundMessage:
    return InboundMessage(kind="list" if tap_id.startswith("choose:") else "button", id=tap_id)


@pytest.fixture
def book(conn, client) -> dict[str, int]:
    """The sample feed imported; returns ``{owner name: renewal id}``."""
    import_due(conn)
    return {row["owner_name"]: row["id"] for row in conn.execute("SELECT id, owner_name FROM renewals")}


def rohan(book: dict[str, int]) -> int:
    return book["Rohan Mehta"]


async def drive(conn: Any, renewal_id: int, client: Any, upto: str = "issued") -> None:
    """Remind through the API, then drive the owner's taps and the payment through the engine."""
    assert client.post(f"/api/console/renewals/{renewal_id}/remind").json()["sent"] is True
    stub = Stub()
    clock.advance(minutes=1)
    prices = await handle_inbound(renewal_id, tap("see_options"), assistant=stub)
    if upto == "quotes_shown":
        return
    row_id = next(item["id"] for item in prices[-1]["body"]["rows"] if item["id"].endswith("-SBI_GENERAL"))
    clock.advance(minutes=1)
    await handle_inbound(renewal_id, tap(row_id), assistant=stub)
    clock.advance(minutes=1)
    await handle_inbound(renewal_id, tap("confirm_pay"), assistant=stub)
    payment = dict(conn.execute("SELECT * FROM payments WHERE renewal_id = ?", (renewal_id,)).fetchone())
    headers, raw = get_provider().build_event(payment, "paid")
    clock.advance(minutes=1)
    await handle_payment_event(get_provider().verify_callback(headers, raw))


# ---------------------------------------------------------------- summary, header, baseline


def test_the_summary_before_anything_happens(client) -> None:
    body = client.get("/api/console/summary").json()
    assert set(body) >= {"header", "live", "funnel", "tat", "needs_person", "dealers", "insurer_mix", "now"}
    assert body["live"]["active"] is False and body["live"]["hint"] == "Send a reminder to start the clock."
    assert body["tat"]["baseline"] == {"text": None, "label": "entered by you, not measured"}
    assert [stage["count"] for stage in body["funnel"]["stages"]] == [0] * 6


def test_the_header_has_six_modes_with_the_stand_in_texts(client) -> None:
    header = client.get("/api/console/summary").json()["header"]
    assert header["partner"] == "Demo Motors Insurance Broking"
    assert set(header["modes"]) == {"assistant", "channel", "prices", "payments", "issuance", "adapter"}
    assert header["modes"]["prices"] == "sample rate card (stand-in for v2.0)"
    assert header["modes"]["issuance"] == "simulated (stand-in for v2.0)"
    assert header["modes"]["assistant"] == "Simulated (no key)"
    assert [row["label"] for row in header["mode_rows"]] == [
        "Assistant", "Channel", "Prices", "Payments", "Issuance", "v2.0 adapter",
    ]
    assert header["mode_rows"][2]["text"] == "Sample rate card (stand-in for v2.0)"


def test_a_fall_back_shows_in_the_assistant_mode(client, monkeypatch) -> None:
    monkeypatch.setattr(
        ai, "assistant_status",
        lambda: {"mode": "claude", "last": "fallback", "reason": "timeout", "replies": 12, "fallbacks": 3},
    )
    text = client.get("/api/console/summary").json()["header"]["modes"]["assistant"]
    assert "falling back" in text and "timeout" in text and "3 of 12" in text


def test_a_partner_name_setting_reaches_the_header(client, monkeypatch) -> None:
    monkeypatch.setenv("RENEWALS_PARTNER_NAME", "Sample Partner")
    assert client.get("/api/console/summary").json()["header"]["partner"] == "Sample Partner"


def test_the_baseline_is_stored_read_back_cleared_and_limited(client, conn, monkeypatch) -> None:
    posted = client.post("/api/console/baseline", json={"text": "6 days"})
    assert posted.status_code == 200 and posted.json() == {"text": "6 days", "label": "entered by you, not measured"}
    assert client.get("/api/console/summary").json()["tat"]["baseline"]["text"] == "6 days"
    assert audit.list(conn, action="baseline_set")[-1]["detail"] == {"text": "6 days"}

    assert client.post("/api/console/baseline", json={"text": ""}).status_code == 200
    assert client.get("/api/console/summary").json()["tat"]["baseline"]["text"] is None

    assert client.post("/api/console/baseline", json={"text": "x" * 40}).status_code == 200
    refused = client.post("/api/console/baseline", json={"text": "x" * 41})
    assert refused.status_code == 422
    assert client.get("/api/console/summary").json()["tat"]["baseline"]["text"] == "x" * 40


def test_the_baseline_falls_back_to_the_setting_until_something_is_typed(client, monkeypatch) -> None:
    monkeypatch.setenv("RENEWALS_BASELINE_TAT", "4 days")
    assert client.get("/api/console/summary").json()["tat"]["baseline"]["text"] == "4 days"
    client.post("/api/console/baseline", json={"text": "6 days"})
    assert client.get("/api/console/summary").json()["tat"]["baseline"]["text"] == "6 days"


# ---------------------------------------------------------------- the book


def test_the_book_has_sixty_rows_with_masked_mobiles_and_contactability(client, book) -> None:
    body = client.get("/api/console/renewals").json()
    assert body["source"] == "v2.0 adapter (mock file)" and body["count"] == 60 == len(body["rows"])
    rows = {row["owner_name"]: row for row in body["rows"]}
    assert rows["Leela Srinivasan"]["contactable"] is False and rows["Leela Srinivasan"]["reason"] == "No consent, not contacted"
    assert rows["Rohan Mehta"]["contactable"] is True and rows["Rohan Mehta"]["reason"] is None
    assert rows["Rohan Mehta"]["state"] == "due" and rows["Rohan Mehta"]["registration"] == "DL3CAB1234"
    assert rows["Rohan Mehta"]["days_left"] == 30 and rows["Rohan Mehta"]["consent"]["opted_in"] is True
    assert RAW_MOBILE not in json.dumps(body)
    assert all("•" in row["mobile"] for row in body["rows"] if row["mobile"])
    assert {"id", "dealer_code", "expiry_date", "handled_by", "is_sample_history", "vehicle"} <= set(rows["Rohan Mehta"])


def test_the_book_filters_by_dealer_and_state(client, book) -> None:
    everyone = client.get("/api/console/renewals").json()["rows"]
    code = next(row["dealer_code"] for row in everyone if row["owner_name"] == "Ananya Deshpande")
    by_dealer = client.get("/api/console/renewals", params={"dealer": code}).json()["rows"]
    assert 0 < len(by_dealer) < 60 and {row["dealer_code"] for row in by_dealer} == {code}
    assert client.get("/api/console/renewals", params={"state": "due"}).json()["count"] == 60
    assert client.get("/api/console/renewals", params={"state": "issued"}).json()["count"] == 0


async def test_stop_shows_as_opted_out_in_the_book(client, book) -> None:
    renewal_id = rohan(book)
    client.post(f"/api/console/renewals/{renewal_id}/remind")
    await handle_inbound(renewal_id, InboundMessage(kind="text", text="STOP"), assistant=Stub())
    row = next(item for item in client.get("/api/console/renewals").json()["rows"] if item["id"] == renewal_id)
    assert row["contactable"] is False and row["reason"] == "Opted out"
    assert row["consent"]["opted_out_at"]


def test_remind_sends_for_rohan_and_refuses_the_opted_out(client, conn, book) -> None:
    sent = client.post(f"/api/console/renewals/{rohan(book)}/remind")
    assert sent.status_code == 200 and sent.json()["sent"] is True and sent.json()["step"] == 1
    assert sent.json()["message"]["template_name"] == "renewal_first"
    rows = {row["id"]: row for row in client.get("/api/console/renewals").json()["rows"]}
    assert rows[rohan(book)]["state"] == "reminded" and rows[rohan(book)]["reminders_sent"] == 1

    leela = book["Leela Srinivasan"]
    refused = client.post(f"/api/console/renewals/{leela}/remind")
    assert refused.status_code == 200
    assert refused.json()["sent"] is False and refused.json()["reason"] == "No consent, not contacted"
    assert conn.execute("SELECT COUNT(*) FROM messages WHERE renewal_id = ?", (leela,)).fetchone()[0] == 0
    assert audit.list(conn, leela, action="reminder_refused")[0]["actor"] == "operator"

    opted_out = conn.execute("SELECT id FROM renewals WHERE id = ?", (book["Ananya Deshpande"],)).fetchone()["id"]
    conn.execute("UPDATE renewals SET opted_out_at = ? WHERE id = ?", (clock.iso(), opted_out))
    again = client.post(f"/api/console/renewals/{opted_out}/remind").json()
    assert again["sent"] is False and again["reason"] == "Opted out"
    assert conn.execute("SELECT COUNT(*) FROM messages WHERE renewal_id = ?", (opted_out,)).fetchone()[0] == 0


def test_unknown_ids_are_404(client) -> None:
    for method, path in [
        ("get", "/api/console/renewals/999"), ("post", "/api/console/renewals/999/remind"),
        ("post", "/api/console/conversations/999/takeover"), ("post", "/api/console/conversations/999/release"),
        ("get", "/api/console/messages/999"),
    ]:
        assert getattr(client, method)(path).status_code == 404, path
    assert client.post("/api/console/conversations/999/reply", json={"text": "hi"}).status_code == 404


# ---------------------------------------------------------------- the live strip


async def test_the_live_block_follows_the_journey(client, conn, book) -> None:
    renewal_id = rohan(book)
    assert client.get("/api/console/summary").json()["live"]["active"] is False

    client.post(f"/api/console/renewals/{renewal_id}/remind")
    live = client.get("/api/console/summary").json()["live"]
    assert live["active"] and live["owner_name"] == "Rohan Mehta" and live["marks_reached"] == 1
    assert live["issued"] is False and live["reminder_to_policy_seconds"] is None
    assert live["now"] == clock.iso()

    client.post(f"/api/console/renewals/{book['Leela Srinivasan']}/remind")  # refused: changes nothing
    assert client.get("/api/console/summary").json()["live"]["renewal_id"] == renewal_id

    clock.advance(minutes=1)
    stub = Stub()
    prices = await handle_inbound(renewal_id, tap("see_options"), assistant=stub)
    row_id = next(item["id"] for item in prices[-1]["body"]["rows"] if item["id"].endswith("-SBI_GENERAL"))
    clock.advance(minutes=1)
    await handle_inbound(renewal_id, tap(row_id), assistant=stub)
    clock.advance(minutes=1)
    await handle_inbound(renewal_id, tap("confirm_pay"), assistant=stub)
    payment = dict(conn.execute("SELECT * FROM payments WHERE renewal_id = ?", (renewal_id,)).fetchone())
    headers, raw = get_provider().build_event(payment, "paid")
    clock.advance(minutes=1)
    await handle_payment_event(get_provider().verify_callback(headers, raw))

    live = client.get("/api/console/summary").json()["live"]
    assert live["marks_reached"] == 6 and live["issued"] is True
    marks = {mark["name"]: clock.parse(mark["at"]) for mark in live["marks"]}
    assert live["reminder_to_policy_seconds"] == int((marks["T5"] - marks["T0"]).total_seconds()) == 240
    assert live["reply_to_policy_seconds"] == int((marks["T5"] - marks["T1"]).total_seconds()) == 180

    audit.record(conn, None, "system", "demo_reset", {})
    assert client.get("/api/console/summary").json()["live"]["active"] is False


async def test_the_summary_figures_follow_a_real_journey(client, conn, book) -> None:
    await drive(conn, rohan(book), client)
    body = client.get("/api/console/summary").json()
    assert body["funnel"]["counts"] == {"sent": 1, "replied": 1, "quote_viewed": 1, "chosen": 1, "paid": 1, "issued": 1}
    assert body["tat"]["engaged"] == {"median": 180, "p90": 180, "count": 1}
    assert body["tat"]["completion_rate"] == 1.0 and body["tat"]["renewed_before_expiry"] == 1.0
    assert body["insurer_mix"]["rows"][0]["insurer_code"] == "SBI_GENERAL"
    assert body["insurer_mix"]["stayed"]["count"] == 0
    assert any(row["issued"] == 1 for row in body["dealers"])
    assert client.get("/api/console/summary", params={"dealer": "DLR-NONE"}).json()["funnel"]["counts"]["sent"] == 0
    assert client.get("/api/console/summary", params={"dealer": "DLR-014"}).json()["funnel"]["counts"]["issued"] == 1


# ---------------------------------------------------------------- takeover, reply, release


async def test_takeover_reply_and_release(client, conn, book) -> None:
    renewal_id = rohan(book)
    await drive(conn, renewal_id, client, upto="quotes_shown")
    stub = Stub()

    assert client.post(f"/api/console/conversations/{renewal_id}/takeover").json()["handled_by"] == "operator"
    waiting = client.get("/api/console/summary").json()["needs_person"]
    assert [item["renewal_id"] for item in waiting] == [renewal_id] and waiting[0]["wait_seconds"] == 0

    reply = client.post(f"/api/console/conversations/{renewal_id}/reply", json={"text": "Hello Rohan, this is the team."}).json()
    assert reply["sent"] is True and reply["text_sent"] is True and reply["message"]["answered_by"] == "operator"
    assert conn.execute(
        "SELECT answered_by FROM messages WHERE id = ?", (reply["message_id"],)
    ).fetchone()["answered_by"] == "operator"

    assert await handle_inbound(renewal_id, InboundMessage(kind="text", text="thanks"), assistant=stub) == [] and stub.calls == 0

    assert client.post(f"/api/console/conversations/{renewal_id}/release").json()["handled_by"] == "assistant"
    assert client.get("/api/console/summary").json()["needs_person"] == []
    await handle_inbound(renewal_id, InboundMessage(kind="text", text="and the add-ons?"), assistant=stub)
    assert stub.calls == 1


async def test_a_reply_with_the_window_closed_says_the_text_was_not_sent(client, conn, book) -> None:
    renewal_id = rohan(book)
    await drive(conn, renewal_id, client, upto="quotes_shown")
    clock.advance(hours=25)
    reply = client.post(f"/api/console/conversations/{renewal_id}/reply", json={"text": "Sorry for the wait."}).json()
    assert reply["sent"] is True and reply["text_sent"] is False
    assert reply["template_name"] == "person_followup" and "was not sent" in reply["reason"]
    assert "Sorry for the wait" not in json.dumps(reply["message"])


def test_an_empty_reply_is_refused_in_plain_words(client, book) -> None:
    reply = client.post(f"/api/console/conversations/{rohan(book)}/reply", json={"text": "  "}).json()
    assert reply["sent"] is False and reply["reason"]


# ---------------------------------------------------------------- detail, messages, audit


async def test_the_detail_of_an_issued_renewal(client, conn, book) -> None:
    renewal_id = rohan(book)
    await drive(conn, renewal_id, client)
    body = client.get(f"/api/console/renewals/{renewal_id}").json()

    times = [clock.parse(mark["at"]) for mark in body["timeline"]]
    assert len(body["timeline"]) == 6 and all(times) and times == sorted(times)
    assert body["policy"]["policy_number"].startswith("DEMO-SBI_GENERAL-")
    assert body["payment"]["status"] == "paid" and body["quotes"]["quotes"]
    assert body["renewal"]["state"] == "issued" and body["record"]["customer"]["mobile_e164"] != "+910000000101"
    assert [m["direction"] for m in body["conversation"]][0] == "out" and len(body["conversation"]) >= 6
    actions = [row["action"] for row in body["audit"]]
    assert {"reminder_sent", "owner_replied", "policy_issued", "message_out"} <= set(actions)
    assert body["contactable"] is False and body["reason"] == "Policy already issued"
    assert RAW_MOBILE not in json.dumps(body)


async def test_no_response_carries_a_signing_token(client, conn, book) -> None:
    renewal_id = rohan(book)
    await drive(conn, renewal_id, client)
    stored = " ".join(row["body"] for row in conn.execute("SELECT body FROM messages WHERE renewal_id = ?", (renewal_id,)))
    assert "/pay/" in stored and "?t=" in stored  # the raw rows do carry links, so the check below means something
    token = json.loads(next(r["body"] for r in conn.execute("SELECT body FROM messages WHERE body LIKE '%/pay/%'")))["link_url"].rsplit("/pay/", 1)[1]
    paths = [
        f"/api/console/renewals/{renewal_id}", "/api/console/summary", "/api/console/audit",
        f"/api/console/renewals/{renewal_id}/remind",
    ]
    for path in paths:
        text = client.get(path).text if "remind" not in path else client.post(path).text
        assert token not in text, path
        assert "?t=" not in text and "?token=" not in text, path
    for message_id in [r["id"] for r in conn.execute("SELECT id FROM messages WHERE renewal_id = ?", (renewal_id,))]:
        text = client.get(f"/api/console/messages/{message_id}").text
        assert token not in text and "?t=" not in text
    assert "Anthropic" not in client.get("/api/console/summary").text and "sk-" not in client.get("/api/console/summary").text


async def test_a_refused_send_shows_in_the_detail(client, conn, book) -> None:
    renewal_id = rohan(book)
    conn.execute("UPDATE renewals SET opted_out_at = ? WHERE id = ?", (clock.iso(), renewal_id))
    audit.record(conn, renewal_id, "operator", "send_refused", {"reason": "The owner has opted out", "kind": "text"})
    body = client.get(f"/api/console/renewals/{renewal_id}").json()
    refused = [row for row in body["audit"] if row["action"] == "send_refused"]
    assert refused and refused[0]["detail"]["reason"] == "The owner has opted out"
    assert body["next_reminder"] is not None and body["reason"] == "Opted out"


async def test_the_detail_previews_the_next_reminder(client, book) -> None:
    body = client.get(f"/api/console/renewals/{rohan(book)}").json()
    assert body["next_reminder"]["step"] == 1 and body["next_reminder"]["template_name"] == "renewal_first"
    assert "Nexon" in body["next_reminder"]["text"]
    assert body["timeline"][0]["reached"] is False and body["policy"] is None and body["payment"] is None


async def test_an_assistant_message_returns_its_tool_calls_and_results(client, conn, book) -> None:
    renewal_id = rohan(book)
    await drive(conn, renewal_id, client, upto="quotes_shown")
    await handle_inbound(renewal_id, InboundMessage(kind="text", text="who is my insurer?"), assistant=Stub())
    message_id = conn.execute(
        "SELECT id FROM messages WHERE renewal_id = ? AND answered_by = 'simulated' ORDER BY id DESC", (renewal_id,)
    ).fetchone()["id"]
    body = client.get(f"/api/console/messages/{message_id}").json()
    assert body["answered_by"] == "simulated" and body["body"]["text"] == "I can help."
    assert body["tool_calls"] == [{"name": "get_record", "input": {}, "result": {"insurer": "HDFC ERGO"}}]
    assert "sources" in body


async def test_the_audit_is_newest_first_and_read_only(client, conn, book) -> None:
    renewal_id = rohan(book)
    await drive(conn, renewal_id, client, upto="quotes_shown")
    rows = client.get("/api/console/audit").json()["rows"]
    ids = [row["id"] for row in rows]
    assert ids == sorted(ids, reverse=True) and len(ids) > 60  # the import rows come last
    assert {"id", "at", "renewal_id", "actor", "action", "detail"} <= set(rows[0])

    mine = client.get("/api/console/audit", params={"renewal_id": renewal_id, "limit": 3}).json()
    assert mine["count"] == 3 and {row["renewal_id"] for row in mine["rows"]} == {renewal_id}
    assert client.get("/api/console/audit", params={"limit": 0}).status_code == 422

    before = conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
    for method in ("post", "put", "patch", "delete"):
        assert getattr(client, method)("/api/console/audit").status_code == 405
        assert getattr(client, method)(f"/api/console/audit/{ids[0]}").status_code in (404, 405)
    assert conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0] == before


def test_only_get_routes_touch_the_audit_path(app) -> None:
    for route in app.routes:
        path = getattr(route, "path", "")
        if path.startswith("/api/console/audit"):
            assert set(route.methods) <= {"GET", "HEAD"}, path
    assert not [name for name in dir(audit) if name.lstrip("_") in ("update", "delete", "remove", "clear")]


def test_there_is_no_bulk_send_and_no_export(client) -> None:
    assert client.post("/api/console/remind-all").status_code in (404, 405)
    assert client.get("/api/console/export.csv").status_code in (404, 405)
