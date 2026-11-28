"""RR-25: the pilot's stop conditions pause sending on their own (PRD 11; exemptions from PRD 4.8).

PRD 11: "Stop conditions at any time: a policy issued without confirmed payment, the assistant
stating a figure that differs from the system, a message sent to an opted-out owner, or a data
incident. Any one pauses sends until fixed and reviewed."

What these tests pin:

* each of the three detectors finds a violation planted straight into the tables, and finds
  nothing on clean data;
* a violation pauses sending at the next send and at the next scheduler tick; a person can report
  a data incident from the console API (behind the access code);
* while paused every message is refused and audited ``send_refused`` with the stop condition in the
  reason, except the opt-out confirmation and the "messages are stopped" line (PRD 4.8); a message
  the owner sends is kept, and a payment confirmed during the pause stays confirmed;
* the scheduler sends nothing while paused, and drops nothing either;
* the pause survives a restart, and only a resume with a reviewer and a note lifts it;
* the whole demo journey triggers nothing.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable

import pytest
from fastapi.testclient import TestClient

from app import audit, clock, db, runtime
from app.engine import cards, pause, stopguard
from app.engine import send as outbound
from app.engine.conversation import handle_inbound
from app.engine.reminders import send_reminder
from app.models import AssistantReply, InboundMessage, MessageMeta, OutboundMessage

ROOT = Path(__file__).resolve().parent.parent
FAKE_AMOUNT = 1111  # a placeholder number, not a price of anything


# --------------------------------------------------------------------------
# Helpers: violations planted straight into the tables
# --------------------------------------------------------------------------


def plant_policy_without_payment(conn: Any, renewal_id: int) -> int:
    """A policy row whose payment is still pending. Returns the policy id."""
    now = clock.iso()
    quote_set = conn.execute(
        "INSERT INTO quote_sets (renewal_id, inputs, quotes, valid_until, created_at) VALUES (?, '{}', '[]', ?, ?)",
        (renewal_id, now, now),
    ).lastrowid
    payment = conn.execute(
        "INSERT INTO payments (renewal_id, quote_set_id, quote_id, insurer_code, amount, status, created_at)"
        " VALUES (?, ?, 'q-test', 'TEST_INSURER', ?, 'pending', ?)",
        (renewal_id, quote_set, FAKE_AMOUNT, now),
    ).lastrowid
    return int(conn.execute(
        "INSERT INTO policies (renewal_id, payment_id, policy_number, policy, issued_at) VALUES (?, ?, ?, '{}', ?)",
        (renewal_id, payment, f"DEMO-TEST-2026-{renewal_id:06d}", now),
    ).lastrowid)


def plant_policy_issued_row(conn: Any, renewal_id: int) -> int:
    """An audit row that says a policy was issued, with no payment_confirmed before it."""
    return audit.record(conn, renewal_id, "system", "policy_issued",
                        {"policy_id": None, "policy_number": "DEMO-TEST-2026-000099", "insurer_code": "TEST_INSURER"})


def store_out(conn: Any, renewal_id: int, text: str, *, answered_by: str = "simulated",
              tool_calls: list[dict[str, Any]] | None = None, kind: str = "text") -> int:
    """Store an outbound message the way the channel does, without the send path."""
    return int(conn.execute(
        "INSERT INTO messages (renewal_id, direction, kind, category, body, answered_by, tool_calls, sources, status, at)"
        " VALUES (?, 'out', ?, 'session', ?, ?, ?, '[]', 'sent', ?)",
        (renewal_id, kind, db.to_json({"text": text}), answered_by, db.to_json(tool_calls or []), clock.iso()),
    ).lastrowid)


QUOTE_CALL = {"name": "get_quotes", "input": {}, "result": {"quotes": [{"insurer_code": "TEST_INSURER",
                                                                       "premium": {"total": FAKE_AMOUNT}}]}}


def plant_wrong_figure(conn: Any, renewal_id: int) -> int:
    """A reply of the assistant with an amount no tool result of the conversation holds."""
    return store_out(conn, renewal_id, "Your renewal comes to Rs 2,345 with that insurer.", tool_calls=[QUOTE_CALL])


def opt_out_directly(conn: Any, renewal_id: int) -> None:
    clock.advance(minutes=1)
    conn.execute("UPDATE renewals SET opted_out_at = ?, opt_out_text = 'STOP' WHERE id = ?", (clock.iso(), renewal_id))
    audit.record(conn, renewal_id, "owner", "opted_out", {})


def plant_message_to_opted_out(conn: Any, renewal_id: int) -> int:
    """The owner opted out; then a message was stored for them without the send path."""
    opt_out_directly(conn, renewal_id)
    clock.advance(minutes=1)
    return store_out(conn, renewal_id, "A reminder that should never have gone.", answered_by="system")


def plant_audited_message_to_opted_out(conn: Any, renewal_id: int) -> int:
    """The owner opted out; then a message went out that the audit trail shows as an ordinary send."""
    opt_out_directly(conn, renewal_id)
    clock.advance(minutes=1)
    message_id = store_out(conn, renewal_id, "Another message.", answered_by="system")
    audit.record(conn, renewal_id, "system", "message_out", {"message_id": message_id, "kind": "text", "category": "session"})
    return message_id


PLANTS = {
    pause.POLICY_WITHOUT_PAYMENT: (plant_policy_without_payment, "policy"),
    "policy_issued_row": (plant_policy_issued_row, "audit"),
    pause.FIGURE_MISMATCH: (plant_wrong_figure, "message"),
    pause.OPTED_OUT_MESSAGE: (plant_message_to_opted_out, "message"),
    "audited_opted_out_message": (plant_audited_message_to_opted_out, "message"),
}
CONDITION_OF = {
    "policy_issued_row": pause.POLICY_WITHOUT_PAYMENT,
    "audited_opted_out_message": pause.OPTED_OUT_MESSAGE,
}


def plant(conn: Any, name: str, renewal_id: int) -> str:
    """Plant one violation; returns its evidence id."""
    builder, kind = PLANTS[name]
    return f"{kind}:{builder(conn, renewal_id)}"


def open_window(conn: Any, renewal_id: int) -> None:
    conn.execute("UPDATE renewals SET window_expires_at = ? WHERE id = ?",
                 (clock.iso(clock.now() + timedelta(hours=20)), renewal_id))


def text_message(text: str = "Here is what I can tell you.") -> OutboundMessage:
    return OutboundMessage(kind="text", category="session", text=text, meta=MessageMeta(answered_by="system"))


def refusals(conn: Any, renewal_id: int | None = None) -> list[dict[str, Any]]:
    return audit.list(conn, renewal_id, action="send_refused")


def pauses(conn: Any) -> list[dict[str, Any]]:
    return audit.list(conn, action=pause.ACTION_PAUSED)


class Stub:
    """An assistant with a reply that holds no figure."""

    async def reply(self, ctx: Any) -> AssistantReply:
        return AssistantReply(text="Here is what I can tell you.", answered_by="simulated")


def inbound(renewal_id: int, text: str) -> list[dict[str, Any]]:
    import asyncio

    return asyncio.run(handle_inbound(renewal_id, InboundMessage(kind="text", text=text), assistant=Stub()))


def report(client: TestClient, note: str = "Sample incident for the test: a file went to the wrong folder.") -> Any:
    return client.post("/api/pause/incident", json={"reported_by": "Test Operator", "note": note})


# --------------------------------------------------------------------------
# 1. Each detector finds its planted violation, and nothing on clean data
# --------------------------------------------------------------------------


@pytest.mark.parametrize("name", list(PLANTS))
def test_each_detector_finds_a_planted_violation(conn, make_renewal, name) -> None:
    clean = make_renewal()["id"]
    target = make_renewal()["id"]
    assert stopguard.scan(conn) == ([], [])
    ref = plant(conn, name, target)

    found, failed = stopguard.scan(conn)
    assert failed == []
    assert [(item.condition, item.evidence, item.renewal_id) for item in found] == [
        (CONDITION_OF.get(name, name), (ref,), target)
    ]
    assert stopguard.scan(conn, clean) == ([], [])  # the other renewal is clean


@pytest.mark.parametrize("text", [
    "Your No Claim Bonus goes up to 45% at renewal.",
    "Your policy ends on 3 Jan 2027.",
    "That is two thousand rupees less.",
    "You save 2,000 with that one.",
])
def test_a_percentage_a_date_or_an_amount_the_system_never_returned_is_a_violation(conn, make_renewal, text) -> None:
    renewal_id = make_renewal()["id"]
    message_id = store_out(conn, renewal_id, text, tool_calls=[QUOTE_CALL])
    found, _ = stopguard.scan(conn)
    assert [(item.condition, item.evidence) for item in found] == [(pause.FIGURE_MISMATCH, (f"message:{message_id}",))]


def test_a_plain_count_in_a_reply_is_not_a_stop_condition(conn, make_renewal) -> None:
    # The assistant's own check keeps such a reply from being sent (app.ai.grounding); after the fact only the
    # figures the system holds for an owner (money, percentages, dates) are a stop condition.
    renewal_id = make_renewal()["id"]
    store_out(conn, renewal_id, "Sentence number 7 about your renewal.")
    assert stopguard.scan(conn) == ([], [])


def test_a_figure_a_tool_returned_is_not_a_violation(conn, make_renewal) -> None:
    renewal_id = make_renewal()["id"]
    store_out(conn, renewal_id, f"Your renewal comes to Rs {FAKE_AMOUNT:,} with that insurer.", tool_calls=[QUOTE_CALL])
    # a tool result of an earlier reply backs a figure of a later one, as it does for the assistant
    store_out(conn, renewal_id, f"Yes, Rs {FAKE_AMOUNT:,} is the full amount.")
    # an operator's reply is not the assistant: it is not checked here
    store_out(conn, renewal_id, "It is Rs 2,345 says the operator.", answered_by="operator")
    assert stopguard.scan(conn) == ([], [])


def test_a_policy_on_a_confirmed_payment_is_not_a_violation(conn, make_renewal) -> None:
    renewal_id = make_renewal()["id"]
    policy_id = plant_policy_without_payment(conn, renewal_id)
    payment_id = conn.execute("SELECT payment_id FROM policies WHERE id = ?", (policy_id,)).fetchone()[0]
    conn.execute("UPDATE payments SET status = 'paid', paid_at = ? WHERE id = ?", (clock.iso(), payment_id))
    audit.record(conn, renewal_id, "payment_provider", "payment_confirmed", {"payment_id": payment_id})
    audit.record(conn, renewal_id, "system", "policy_issued", {"policy_id": policy_id})
    assert stopguard.scan(conn) == ([], [])


def test_the_replies_pd_4_8_allows_after_an_opt_out_are_not_violations(conn, make_renewal) -> None:
    renewal_id = make_renewal()["id"]
    open_window(conn, renewal_id)
    inbound(renewal_id, "STOP")
    clock.advance(minutes=1)
    inbound(renewal_id, "hello?")  # the fixed "messages are stopped" line
    outs = conn.execute("SELECT COUNT(*) FROM messages WHERE renewal_id = ? AND direction = 'out'", (renewal_id,)).fetchone()[0]
    assert outs == 2
    assert stopguard.scan(conn) == ([], [])
    assert not pause.is_paused(conn)


# --------------------------------------------------------------------------
# 2. A violation pauses sending: at the next send, at the next tick
# --------------------------------------------------------------------------


@pytest.mark.parametrize("name", [pause.POLICY_WITHOUT_PAYMENT, pause.FIGURE_MISMATCH, pause.OPTED_OUT_MESSAGE])
def test_a_planted_violation_pauses_the_next_send_to_anyone(conn, make_renewal, name) -> None:
    bad = make_renewal()["id"]
    other = make_renewal()["id"]
    ref = plant(conn, name, bad)

    result = send_reminder(other)  # a different owner: the pause is global
    assert result.sent is False
    assert name in (result.reason or "")
    assert conn.execute("SELECT COUNT(*) FROM messages WHERE renewal_id = ?", (other,)).fetchone()[0] == 0

    current = pause.current(conn)
    assert pause.conditions(current) == [name]
    assert pause.evidence(current) == [ref]
    (row,) = pauses(conn)
    assert row["detail"]["condition"] == name and row["detail"]["evidence"] == [ref] and row["actor"] == "system"
    (refused,) = refusals(conn, other)
    assert f"stop condition {name}" in refused["detail"]["reason"]


def test_every_kind_of_message_is_refused_and_audited_while_paused(conn, make_renewal) -> None:
    renewal_id = make_renewal()["id"]
    open_window(conn, renewal_id)
    stopguard.report_incident(conn, "Test Operator", "Sample incident.")
    messages = [
        text_message(),
        OutboundMessage(kind="template", category="template", text="A sample template.",
                        meta=MessageMeta(answered_by="system", template_name="payment_received")),
        cards.with_a_person(),
        OutboundMessage(kind="text", category="session", text="From the assistant.", meta=MessageMeta(answered_by="simulated")),
        OutboundMessage(kind="text", category="session", text="From a person.", meta=MessageMeta(answered_by="operator")),
    ]
    for message in messages:
        outcome = outbound.send(conn, renewal_id, message)
        assert outcome.ok is False and "stop condition data_incident" in outcome.reason
    assert conn.execute("SELECT COUNT(*) FROM messages WHERE renewal_id = ?", (renewal_id,)).fetchone()[0] == 0
    rows = refusals(conn, renewal_id)
    assert len(rows) == len(messages)
    assert all(row["detail"]["stop_conditions"] == [pause.DATA_INCIDENT] for row in rows)


def test_a_purpose_alone_does_not_get_a_message_past_the_pause(conn, make_renewal) -> None:
    renewal_id = make_renewal()["id"]  # not opted out: an "opt-out confirmation" for it is not the real thing
    open_window(conn, renewal_id)
    stopguard.report_incident(conn, "Test Operator", "Sample incident.")
    outcome = outbound.send(conn, renewal_id, text_message("Done."), purpose=outbound.OPT_OUT_CONFIRMATION)
    assert outcome.ok is False and "data_incident" in outcome.reason


def test_the_assistant_stating_a_wrong_figure_pauses_right_after_that_message(conn, make_renewal) -> None:
    renewal_id = make_renewal()["id"]
    open_window(conn, renewal_id)
    wrong = OutboundMessage(
        kind="text", category="session", text="That comes to Rs 2,345.",
        meta=MessageMeta(answered_by="simulated", tool_calls=[QUOTE_CALL]),
    )
    first = outbound.send(conn, renewal_id, wrong)
    assert first.ok is True  # it was already past every check of the assistant: it is found after the fact
    assert pause.evidence(pause.current(conn)) == [f"message:{first.message_id}"]
    second = outbound.send(conn, renewal_id, text_message())
    assert second.ok is False and "figure_mismatch" in second.reason


def test_the_scheduler_tick_finds_a_violation_and_uses_the_clock_it_is_given(conn, make_renewal) -> None:
    renewal_id = make_renewal()["id"]
    plant_policy_without_payment(conn, renewal_id)
    moment = datetime(2026, 11, 26, 9, 15, tzinfo=clock.IST)
    assert stopguard.tick(conn, now=moment) is True
    current = pause.current(conn)
    assert current["since"] == clock.iso(moment) and current["triggers"][0]["at"] == clock.iso(moment)
    assert stopguard.tick(conn, now=moment + timedelta(minutes=1)) is True
    assert len(pauses(conn)) == 1  # the same evidence is not written twice


def test_the_scheduler_finds_a_violation_and_then_sends_nothing(conn, make_renewal) -> None:
    from app.scheduler import tick

    expiry = clock.today() + timedelta(days=30)
    due = make_renewal(policy={"expiry_date": expiry.isoformat(), "start_date": (expiry - timedelta(days=364)).isoformat()})
    plant_policy_without_payment(conn, make_renewal()["id"])
    result = tick()
    assert result.sent == [] and result.queued == [] and result.dropped == []
    assert result.paused is True
    assert pause.conditions(pause.current(conn)) == [pause.POLICY_WITHOUT_PAYMENT]
    assert refusals(conn, due["id"]) == []  # skipped, not refused
    assert conn.execute("SELECT COUNT(*) FROM reminder_queue").fetchone()[0] == 0  # and not written off


def test_the_scheduler_sends_after_the_review_and_drops_nothing_meanwhile(conn, make_renewal) -> None:
    from app.scheduler import tick

    expiry = clock.today() + timedelta(days=30)
    due = make_renewal(policy={"expiry_date": expiry.isoformat(), "start_date": (expiry - timedelta(days=364)).isoformat()})
    stopguard.report_incident(conn, "Test Operator", "Sample incident.")
    for _ in range(3):
        assert tick().sent == []
        clock.advance(minutes=5)
    pause.resume(conn, "Test Reviewer", "Checked the sample incident; nothing was exposed.")
    assert tick().sent == [(due["id"], 1)]


def test_a_queued_reminder_waits_while_paused(conn, make_renewal, monkeypatch) -> None:
    from app.scheduler import queue, tick

    monkeypatch.setenv("RENEWALS_SCHEDULER", "on")
    expiry = clock.today() + timedelta(days=30)
    due = make_renewal(policy={"expiry_date": expiry.isoformat(), "start_date": (expiry - timedelta(days=364)).isoformat()})
    renewal = outbound.get_renewal(conn, due["id"])
    queue.hold(conn, renewal, 1, by="operator", reason="Quiet hours (test)", now=clock.now() - timedelta(hours=1))
    stopguard.report_incident(conn, "Test Operator", "Sample incident.")
    assert tick().sent == []
    (held,) = queue.waiting(conn)
    assert held["renewal_id"] == due["id"]  # still queued: not sent, not dropped
    pause.resume(conn, "Test Reviewer", "Reviewed.")
    assert tick().sent == [(due["id"], 1)]


# --------------------------------------------------------------------------
# 3. What a pause never blocks or undoes
# --------------------------------------------------------------------------


def test_the_opt_out_confirmation_and_the_stopped_line_go_out_while_paused(conn, make_renewal) -> None:
    renewal_id = make_renewal()["id"]
    open_window(conn, renewal_id)
    stopguard.report_incident(conn, "Test Operator", "Sample incident.")

    (confirmation,) = inbound(renewal_id, "STOP")
    assert confirmation["body"]["text"] == cards.opt_out_confirmation(outbound.get_renewal(conn, renewal_id)).text
    clock.advance(minutes=1)
    (stopped,) = inbound(renewal_id, "are you there?")
    assert stopped["body"]["text"] == cards.messages_stopped(outbound.get_renewal(conn, renewal_id)).text
    purposes = [row["detail"].get("purpose") for row in audit.list(conn, renewal_id, action="message_out")]
    assert purposes == [outbound.OPT_OUT_CONFIRMATION, outbound.MESSAGES_STOPPED]
    assert refusals(conn, renewal_id) == []
    assert pause.is_paused(conn)  # and they paused nothing more
    assert pause.conditions(pause.current(conn)) == [pause.DATA_INCIDENT]


def test_an_unclear_stop_while_paused_still_ends_in_an_opt_out_and_its_confirmation(conn, make_renewal) -> None:
    renewal_id = make_renewal()["id"]
    open_window(conn, renewal_id)
    stopguard.report_incident(conn, "Test Operator", "Sample incident.")
    inbound(renewal_id, "stop")  # clear
    assert outbound.get_renewal(conn, renewal_id)["opted_out_at"]


def test_a_message_from_the_owner_is_kept_while_paused(conn, make_renewal) -> None:
    renewal_id = make_renewal()["id"]
    open_window(conn, renewal_id)
    stopguard.report_incident(conn, "Test Operator", "Sample incident.")
    assert inbound(renewal_id, "What is my renewal date?") == []
    (row,) = conn.execute("SELECT * FROM messages WHERE renewal_id = ?", (renewal_id,)).fetchall()
    assert row["direction"] == "in" and json.loads(row["body"])["text"] == "What is my renewal date?"
    assert "message_in" in [item["action"] for item in audit.list(conn, renewal_id)]
    assert len(refusals(conn, renewal_id)) == 1  # the reply, refused and audited


def test_a_payment_confirmed_while_paused_stays_confirmed(client, conn, make_renewal) -> None:
    from tests.test_rr23_opt_out import Phone

    renewal_id = make_renewal()["id"]
    phone = Phone(client)
    phone.drive_to(renewal_id, "payment_pending")
    link = next(item for item in phone.messages(renewal_id) if item["kind"] == "link_button")
    assert report(client).status_code == 200

    from urllib.parse import urlparse

    response = client.post(urlparse(link["body"]["link_url"]).path + "/submit", data={"outcome": "paid"})
    assert response.status_code in (200, 303), response.text
    payment = conn.execute("SELECT * FROM payments WHERE renewal_id = ?", (renewal_id,)).fetchone()
    assert payment["status"] == "paid"
    actions = [item["action"] for item in audit.list(conn, renewal_id)]
    assert "payment_confirmed" in actions
    assert any("data_incident" in row["detail"]["reason"] for row in refusals(conn, renewal_id))  # the receipt waits
    # a confirmed payment and its policy are not a stop condition, so nothing new is paused
    assert pause.conditions(pause.current(conn)) == [pause.DATA_INCIDENT]
    assert client.post("/api/pause/resume", json={"reviewer": "Test Reviewer", "note": "Reviewed."}).status_code == 200
    assert conn.execute("SELECT status FROM payments WHERE id = ?", (payment["id"],)).fetchone()[0] == "paid"


# --------------------------------------------------------------------------
# 4. The pause is stored, survives a restart, and only a review lifts it
# --------------------------------------------------------------------------


def test_the_pause_survives_a_restart(conn, make_renewal) -> None:
    from app.main import create_app

    renewal_id = make_renewal()["id"]
    with TestClient(create_app(seed_on_start=False)) as first:
        assert report(first).status_code == 200
    with TestClient(create_app(seed_on_start=False)) as second:  # a new process on the same file
        body = second.get("/api/pause").json()
        assert body["paused"] is True and body["conditions"] == [pause.DATA_INCIDENT]
        assert second.post(f"/api/console/renewals/{renewal_id}/remind").json()["sent"] is False
    fresh = db.connect()
    try:
        assert pause.is_paused(fresh)
    finally:
        fresh.close()


def test_a_check_that_finds_the_tables_clean_does_not_lift_the_pause(conn, make_renewal) -> None:
    renewal_id = make_renewal()["id"]
    policy_id = plant_policy_without_payment(conn, renewal_id)
    assert stopguard.check(conn).paused is True
    conn.execute("DELETE FROM policies WHERE id = ?", (policy_id,))  # "fixed"
    assert stopguard.scan(conn) == ([], [])
    assert stopguard.check(conn).paused is True  # fixed is not reviewed


def test_a_pause_value_that_cannot_be_read_is_a_pause(conn) -> None:
    runtime.set(conn, pause.PAUSE_KEY, "{not json")
    assert pause.is_paused(conn)
    assert "stop condition" in pause.refusal_reason(pause.current(conn))


@pytest.mark.parametrize("body", [
    {}, {"reviewer": "Test Reviewer"}, {"note": "Reviewed."}, {"reviewer": "   ", "note": "Reviewed."},
    {"reviewer": "Test Reviewer", "note": "  "},
])
def test_a_resume_needs_a_reviewer_and_a_note(client, conn, body) -> None:
    assert report(client).status_code == 200
    response = client.post("/api/pause/resume", json=body)
    assert response.status_code == 400, response.text
    assert pause.is_paused(conn)
    assert audit.list(conn, action=pause.ACTION_RESUMED) == []


def test_a_resume_when_nothing_is_paused_is_refused(client) -> None:
    response = client.post("/api/pause/resume", json={"reviewer": "Test Reviewer", "note": "Reviewed."})
    assert response.status_code == 409


def test_a_reviewed_resume_lifts_the_pause_is_audited_and_new_evidence_pauses_again(client, conn, make_renewal) -> None:
    bad = make_renewal()["id"]
    other = make_renewal()["id"]
    ref = f"policy:{plant_policy_without_payment(conn, bad)}"
    assert send_reminder(other).sent is False

    response = client.post("/api/pause/resume", json={"reviewer": "Test Reviewer", "note": "Policy row was a test plant."})
    assert response.status_code == 200, response.text
    assert client.get("/api/pause").json()["paused"] is False
    (row,) = audit.list(conn, action=pause.ACTION_RESUMED)
    assert row["actor"] == "operator"
    assert row["detail"]["reviewer"] == "Test Reviewer" and row["detail"]["note"] == "Policy row was a test plant."
    assert row["detail"]["conditions"] == [pause.POLICY_WITHOUT_PAYMENT] and row["detail"]["evidence"] == [ref]
    assert pause.reviews(conn)[0]["reviewer"] == "Test Reviewer"

    assert send_reminder(other).sent is True  # the reviewed evidence does not pause again
    plant_wrong_figure(conn, bad)
    clock.advance(minutes=1)
    third = make_renewal()["id"]
    assert send_reminder(third).sent is False  # new evidence does
    assert pause.conditions(pause.current(conn)) == [pause.FIGURE_MISMATCH]


# --------------------------------------------------------------------------
# 5. The console API and the banner
# --------------------------------------------------------------------------


def test_the_console_reports_a_data_incident_and_shows_the_pause(client, conn) -> None:
    assert client.get("/api/pause").json() == {
        "paused": False, "since": None, "triggers": [], "conditions": [], "evidence": [], "reason": None,
        "reviews": [],
    }
    response = report(client, "Sample incident: a sample export was shared too widely.")
    assert response.status_code == 200, response.text
    body = client.get("/api/pause").json()
    assert body["paused"] is True and body["conditions"] == [pause.DATA_INCIDENT]
    (incident,) = audit.list(conn, action=stopguard.ACTION_INCIDENT)
    assert body["evidence"] == [f"audit:{incident['id']}"]
    assert incident["detail"] == {"reported_by": "Test Operator", "note": "Sample incident: a sample export was shared too widely."}
    (trigger,) = body["triggers"]
    assert trigger["by"] == "operator" and trigger["label"] == pause.CONDITIONS[pause.DATA_INCIDENT]
    assert "stop condition data_incident" in body["reason"]


@pytest.mark.parametrize("body", [{}, {"reported_by": "Test Operator"}, {"note": "Something."}])
def test_a_data_incident_needs_a_name_and_a_note(client, conn, body) -> None:
    assert client.post("/api/pause/incident", json=body).status_code == 400
    assert not pause.is_paused(conn)


def test_the_check_route_runs_the_detectors(client, conn, make_renewal) -> None:
    plant_message_to_opted_out(conn, make_renewal()["id"])
    body = client.post("/api/pause/check").json()
    assert body["paused"] is True and body["conditions"] == [pause.OPTED_OUT_MESSAGE]


def test_the_pause_routes_are_behind_the_access_code(monkeypatch, client, conn) -> None:
    monkeypatch.setenv("RENEWALS_ACCESS_CODE", "test-access-code")
    for method, path in (("get", "/api/pause"), ("post", "/api/pause/incident"), ("post", "/api/pause/resume"),
                         ("post", "/api/pause/check")):
        assert getattr(client, method)(path).status_code == 401
    assert not pause.is_paused(conn)


def test_the_console_has_the_pause_banner_and_its_script(client) -> None:
    page = (ROOT / "web" / "console.html").read_text(encoding="utf-8")
    assert 'id="pause-banner"' in page and 'src="/js/pause.js"' in page
    assert page.count("pause-banner") == 1
    script = client.get("/js/pause.js")
    assert script.status_code == 200 and script.headers["content-type"].split(";")[0] == "text/javascript"
    assert "innerHTML" not in script.text  # text only, never markup
    assert "/api/pause" in script.text


def test_the_new_audit_actions_are_listed() -> None:
    for action in (pause.ACTION_PAUSED, pause.ACTION_RESUMED, stopguard.ACTION_INCIDENT, stopguard.ACTION_CHECK_FAILED):
        assert action in audit.ACTIONS


# --------------------------------------------------------------------------
# 6. The demo journey triggers nothing
# --------------------------------------------------------------------------


def test_the_whole_demo_journey_triggers_no_stop_condition(client, conn, fixed_now) -> None:
    from tests import test_e2e_journey as journey

    demo = journey.Demo(client)
    for run in (
        lambda: journey.test_rohan_mehta_renews_from_reminder_to_policy(demo, conn, client),
        lambda: journey.test_ananya_deshpande_gets_hinglish_then_a_person(demo),
        lambda: journey.test_dev_placeholder_fails_then_pays_with_the_window_closed(demo, conn),
        lambda: journey.test_arjun_demo_gets_a_reply_from_the_console(demo),
    ):
        clock.set_fixed(fixed_now)
        demo.reset()
        run()
        assert stopguard.scan(conn) == ([], [])
        assert not pause.is_paused(conn)
        assert pauses(conn) == []
        assert not [row for row in refusals(conn) if "stop condition" in row["detail"]["reason"]]
