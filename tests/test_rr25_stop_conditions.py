"""RR-25: stop conditions that pause sending on their own (PRD 11, the pilot's stop conditions).

Any one of these pauses every message to an owner until a person has fixed it and resumed with a review:

* a policy issued without a confirmed payment;
* the assistant stating a figure that differs from the system (a figure no tool result of that
  conversation holds);
* a message sent to an owner who opted out (other than the replies PRD 4.8 still allows);
* a data incident, reported by a person on the console.

The first three are found by checks in code over the stored rows (``app.engine.stopguard``), run
on every send and on every scheduler tick. The pause itself is ``app.engine.pause``. Each test
plants one violation by writing the rows directly, the way a bug elsewhere would. No key, no network.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from app import audit, clock, db
from app.engine import cards, pause, stopguard
from app.engine import send as outbound
from app.models import MessageMeta, OutboundMessage

FAKE_PREMIUM = 12345  # a placeholder figure, not a price of anything


def text_message(text: str, *, answered_by: str = "system", tool_calls=None) -> OutboundMessage:
    return OutboundMessage(
        kind="text", category="session", text=text,
        meta=MessageMeta(answered_by=answered_by, tool_calls=tool_calls or []),
    )


def open_window(conn, renewal_id: int) -> None:
    conn.execute(
        "UPDATE renewals SET window_expires_at = ? WHERE id = ?",
        (clock.iso(clock.now() + timedelta(hours=20)), renewal_id),
    )


def out_messages(conn, renewal_id: int) -> list[dict]:
    rows = conn.execute("SELECT * FROM messages WHERE renewal_id = ? AND direction = 'out' ORDER BY id", (renewal_id,))
    return [dict(row) for row in rows]


def store_out(conn, renewal_id: int, text: str, *, answered_by: str = "system", tool_calls=None) -> int:
    """Write an outbound message straight into the table, the way a path that skips ``send`` would."""
    cursor = conn.execute(
        "INSERT INTO messages (renewal_id, direction, kind, category, body, answered_by, tool_calls, sources, status, at)"
        " VALUES (?, 'out', 'text', 'session', ?, ?, ?, '[]', 'sent', ?)",
        (renewal_id, db.to_json({"text": text}), answered_by, db.to_json(tool_calls or []), clock.iso()),
    )
    return int(cursor.lastrowid)


def plant_policy(conn, renewal_id: int, *, payment_status: str = "pending") -> tuple[int, int]:
    """A policy row whose payment is not paid. Returns (policy_id, payment_id)."""
    quote_set = conn.execute(
        "INSERT INTO quote_sets (renewal_id, inputs, quotes, valid_until, created_at) VALUES (?, '{}', '[]', ?, ?)",
        (renewal_id, clock.iso(clock.now() + timedelta(hours=48)), clock.iso()),
    ).lastrowid
    payment = conn.execute(
        "INSERT INTO payments (renewal_id, quote_set_id, quote_id, insurer_code, amount, status, created_at)"
        " VALUES (?, ?, ?, 'HDFC_ERGO', ?, ?, ?)",
        (renewal_id, quote_set, f"q-{quote_set}-HDFC_ERGO", FAKE_PREMIUM, payment_status, clock.iso()),
    ).lastrowid
    policy = conn.execute(
        "INSERT INTO policies (renewal_id, payment_id, policy_number, policy, issued_at) VALUES (?, ?, ?, '{}', ?)",
        (renewal_id, payment, f"DEMO-HDFC_ERGO-2026-{900000 + renewal_id:06d}", clock.iso()),
    ).lastrowid
    return int(policy), int(payment)


def quote_call(total: int = FAKE_PREMIUM) -> list[dict]:
    return [{"name": "get_quotes", "input": {}, "result": {"quotes": [
        {"insurer_name": "HDFC ERGO", "premium": {"total": total}},
    ]}}]


def opt_out_directly(conn, renewal_id: int) -> None:
    """The owner's opt-out as ``conversation.opt_out`` records it, without the confirmation."""
    conn.execute("UPDATE renewals SET opted_out_at = ?, opt_out_text = 'STOP' WHERE id = ?", (clock.iso(), renewal_id))
    audit.record(conn, renewal_id, "owner", "opted_out", {})


# ------------------------------------------------------------------ nothing is paused to begin with


def test_nothing_is_paused_on_a_clean_book(conn, make_renewal) -> None:
    renewal = make_renewal()
    open_window(conn, renewal["id"])
    assert pause.current(conn) is None
    assert stopguard.find(conn) == []
    outcome = outbound.send(conn, renewal["id"], text_message("Hello Rohan."))
    assert outcome.ok is True
    assert pause.current(conn) is None


def test_the_new_audit_actions_are_listed() -> None:
    for action in ("stop_condition_found", "sends_paused", "sends_resumed"):
        assert action in audit.ACTIONS, action


# ------------------------------------------------------------------ detector 1: a policy with no confirmed payment


def test_a_policy_whose_payment_is_not_paid_pauses_sending(conn, make_renewal) -> None:
    renewal, other = make_renewal(), make_renewal()
    open_window(conn, other["id"])
    policy_id, payment_id = plant_policy(conn, renewal["id"])

    (finding,) = stopguard.find(conn)
    assert finding.condition == "policy_without_payment"
    assert {"table": "policies", "id": policy_id, "renewal_id": renewal["id"]} in finding.evidence

    # The next send, to any owner, finds it, pauses, and is refused with the condition named.
    outcome = outbound.send(conn, other["id"], text_message("Hello."))
    assert outcome.ok is False
    assert "policy was issued without a confirmed payment" in outcome.reason
    assert out_messages(conn, other["id"]) == []

    state = pause.current(conn)
    assert state is not None and state["paused_by"] == "stop guard"
    (held,) = state["conditions"]
    assert held["condition"] == "policy_without_payment"
    assert f"policies:{policy_id}" in pause.evidence_keys(state)
    (found,) = audit.list(conn, action="stop_condition_found")
    assert found["detail"]["condition"] == "policy_without_payment"
    assert len(audit.list(conn, action="sends_paused")) == 1
    (refused,) = audit.list(conn, other["id"], action="send_refused")
    assert refused["detail"]["stop_conditions"] == ["policy_without_payment"]
    assert "policy was issued without a confirmed payment" in refused["detail"]["reason"]


def test_a_policy_issued_row_with_no_payment_confirmed_before_it_pauses(conn, make_renewal) -> None:
    renewal = make_renewal()
    row_id = audit.record(conn, renewal["id"], "system", "policy_issued", {"policy_id": None, "policy_number": "DEMO-X"})
    (finding,) = stopguard.find(conn)
    assert finding.condition == "policy_without_payment"
    assert finding.evidence == ({"table": "audit_log", "id": row_id, "renewal_id": renewal["id"]},)


def test_a_policy_for_a_paid_payment_is_not_a_stop_condition(conn, make_renewal) -> None:
    renewal = make_renewal()
    plant_policy(conn, renewal["id"], payment_status="paid")
    audit.record(conn, renewal["id"], "payment_provider", "payment_confirmed", {"payment_id": 1})
    audit.record(conn, renewal["id"], "system", "policy_issued", {"policy_id": 1})
    assert stopguard.find(conn) == []


# ------------------------------------------------------------------ detector 2: a figure the system does not hold


def test_an_assistant_figure_that_no_tool_returned_pauses_sending(conn, make_renewal) -> None:
    renewal = make_renewal()
    open_window(conn, renewal["id"])
    good = store_out(conn, renewal["id"], f"HDFC ERGO comes to ₹{FAKE_PREMIUM:,}.", answered_by="simulated",
                     tool_calls=quote_call())
    assert stopguard.find(conn) == []

    bad = store_out(conn, renewal["id"], "HDFC ERGO comes to ₹15,500.", answered_by="model", tool_calls=quote_call())
    (finding,) = stopguard.find(conn)
    assert finding.condition == "figure_mismatch"
    assert finding.evidence == ({"table": "messages", "id": bad, "renewal_id": renewal["id"]},)
    assert "15,500" in finding.detail and good != bad


def test_a_figure_sent_through_send_is_caught_right_after_it_goes(conn, make_renewal) -> None:
    """The check runs again after each send: the bad reply is the last message, nothing else follows it."""
    renewal = make_renewal()
    open_window(conn, renewal["id"])
    first = outbound.send(conn, renewal["id"], text_message("It is ₹15,500.", answered_by="simulated", tool_calls=quote_call()))
    assert first.ok is True  # already gone: the check is after the fact
    state = pause.current(conn)
    assert state is not None and state["conditions"][0]["condition"] == "figure_mismatch"
    second = outbound.send(conn, renewal["id"], text_message("Anything else?"))
    assert second.ok is False and "figure that differs from the system" in second.reason


def test_figures_of_a_person_or_a_fixed_card_are_not_checked_as_the_assistants(conn, make_renewal) -> None:
    renewal = make_renewal()
    store_out(conn, renewal["id"], "A person here: it is ₹15,500.", answered_by="operator")
    store_out(conn, renewal["id"], "Fixed card with ₹15,500.", answered_by="system")
    assert stopguard.find(conn) == []


def test_a_wrong_percentage_counts_and_a_plain_count_does_not(conn, make_renewal) -> None:
    """Amounts and percentages are the figures of this stop condition; a sentence number is not one."""
    renewal = make_renewal()
    store_out(conn, renewal["id"], "Point 1 of 3 about your renewal.", answered_by="simulated")
    assert stopguard.find(conn) == []
    calls = [{"name": "get_quotes", "input": {}, "result": {"ncb_percent": 25}}]
    store_out(conn, renewal["id"], "Your No Claim Bonus is 25%.", answered_by="simulated", tool_calls=calls)
    assert stopguard.find(conn) == []
    wrong = store_out(conn, renewal["id"], "Your No Claim Bonus is 35%.", answered_by="simulated")
    (finding,) = stopguard.find(conn)
    assert finding.condition == "figure_mismatch" and finding.evidence[0]["id"] == wrong


# ------------------------------------------------------------------ detector 3: a message to an owner who opted out


def test_a_message_that_reached_an_opted_out_owner_pauses_sending(conn, make_renewal) -> None:
    renewal = make_renewal()
    opt_out_directly(conn, renewal["id"])
    leaked = store_out(conn, renewal["id"], "A reminder that should never have gone.")
    (finding,) = stopguard.find(conn)
    assert finding.condition == "opted_out_message"
    assert finding.evidence == ({"table": "messages", "id": leaked, "renewal_id": renewal["id"]},)


def test_the_replies_prd_4_8_allows_after_an_opt_out_are_not_a_stop_condition(conn, make_renewal) -> None:
    from app.engine import conversation

    renewal = make_renewal()
    open_window(conn, renewal["id"])
    assert conversation.opt_out(conn, renewal["id"], "STOP") is True  # sends the one confirmation
    conn.execute(
        "INSERT INTO messages (renewal_id, direction, kind, body, answered_by, at) VALUES (?, 'in', 'text', ?, 'owner', ?)",
        (renewal["id"], db.to_json({"text": "hello?"}), clock.iso()),
    )
    fresh = outbound.get_renewal(conn, renewal["id"])
    stopped = outbound.send(conn, renewal["id"], cards.messages_stopped(fresh, "en"), purpose=outbound.MESSAGES_STOPPED)
    assert stopped.ok is True
    assert len(out_messages(conn, renewal["id"])) == 2
    assert stopguard.find(conn) == []
    assert pause.current(conn) is None


def test_messages_before_the_opt_out_and_after_start_are_not_a_stop_condition(conn, make_renewal) -> None:
    from app.engine import conversation

    renewal = make_renewal()
    open_window(conn, renewal["id"])
    assert outbound.send(conn, renewal["id"], text_message("Before the opt-out.")).ok
    conversation.opt_out(conn, renewal["id"], "STOP")
    conversation.opt_in(conn, renewal["id"])
    assert outbound.send(conn, renewal["id"], text_message("After START.")).ok
    assert stopguard.find(conn) == []


# ------------------------------------------------------------------ while paused


@pytest.fixture
def paused(conn):
    with db.transaction(conn):
        pause.trigger(conn, "data_incident", detail="Test incident", by="Test Operator", actor="operator")
    return pause.current(conn)


def test_every_message_is_refused_and_audited_while_paused(conn, make_renewal, paused) -> None:
    from app.engine.reminders import send_reminder

    renewal = make_renewal()
    open_window(conn, renewal["id"])
    outcome = outbound.send(conn, renewal["id"], text_message("Hello."))
    assert outcome.ok is False and "data incident" in outcome.reason
    reminder = send_reminder(renewal["id"], "operator")
    assert reminder.sent is False and "data incident" in reminder.reason
    assert out_messages(conn, renewal["id"]) == []
    refused = audit.list(conn, renewal["id"], action="send_refused")
    assert len(refused) == 2
    assert all(row["detail"]["stop_conditions"] == ["data_incident"] for row in refused)


def test_the_opt_out_confirmation_and_the_stopped_line_still_go_while_paused(conn, make_renewal, paused) -> None:
    from app.engine import conversation

    renewal = make_renewal()
    open_window(conn, renewal["id"])
    assert conversation.opt_out(conn, renewal["id"], "STOP") is True
    (confirmation,) = out_messages(conn, renewal["id"])
    conn.execute(
        "INSERT INTO messages (renewal_id, direction, kind, body, answered_by, at) VALUES (?, 'in', 'text', ?, 'owner', ?)",
        (renewal["id"], db.to_json({"text": "hello?"}), clock.iso()),
    )
    fresh = outbound.get_renewal(conn, renewal["id"])
    stopped = outbound.send(conn, renewal["id"], cards.messages_stopped(fresh, "en"), purpose=outbound.MESSAGES_STOPPED)
    assert stopped.ok is True
    assert len(out_messages(conn, renewal["id"])) == 2
    # The purpose alone does not get a message through: it must be the fixed line, owed now.
    other = outbound.send(conn, renewal["id"], text_message("Something else."), purpose=outbound.MESSAGES_STOPPED)
    assert other.ok is False


def test_a_payment_template_named_as_an_opt_out_reply_is_still_held(conn, make_renewal, paused) -> None:
    """A receipt may reach an opted-out owner (PRD 4.8), but not while paused, whatever purpose it carries."""
    renewal = make_renewal()
    opt_out_directly(conn, renewal["id"])
    plant_policy(conn, renewal["id"], payment_status="paid")
    receipt = OutboundMessage(
        kind="template", category="template", text="Payment received. Reference DEMO-PAY-000001.",
        meta=MessageMeta(template_name="payment_received"),
    )
    for purpose in (None, outbound.MESSAGES_STOPPED, outbound.OPT_OUT_CONFIRMATION):
        outcome = outbound.send(conn, renewal["id"], receipt, purpose=purpose)
        assert outcome.ok is False and "data incident" in outcome.reason, purpose
    assert out_messages(conn, renewal["id"]) == []


def test_the_opt_in_confirmation_and_payment_templates_are_held_while_paused(conn, make_renewal, paused) -> None:
    from app.engine import conversation

    renewal = make_renewal()
    open_window(conn, renewal["id"])
    conversation.opt_out(conn, renewal["id"], "STOP")
    conversation.opt_in(conn, renewal["id"])  # START is recorded; its confirmation is held back
    assert len(out_messages(conn, renewal["id"])) == 1
    assert outbound.get_renewal(conn, renewal["id"])["opted_out_at"] is None


def test_a_second_condition_while_paused_is_added_not_a_new_pause(conn, make_renewal, paused) -> None:
    renewal = make_renewal()
    policy_id, _ = plant_policy(conn, renewal["id"])
    stopguard.check(conn)
    stopguard.check(conn)  # found twice, written once
    state = pause.current(conn)
    assert [item["condition"] for item in state["conditions"]] == ["data_incident", "policy_without_payment"]
    assert state["paused_at"] == paused["paused_at"]
    assert len(audit.list(conn, action="sends_paused")) == 1
    assert len(audit.list(conn, action="stop_condition_found")) == 2


# ------------------------------------------------------------------ persisted, and lifted only by a review


def test_the_pause_survives_a_restart(conn, make_renewal, db_path, paused) -> None:
    conn.close()
    again = db.connect(db_path)
    try:
        state = pause.current(again)
        assert state is not None and state["conditions"][0]["condition"] == "data_incident"
        assert state["paused_by"] == "Test Operator"
    finally:
        again.close()


@pytest.mark.parametrize("reviewer, note", [("", "Checked"), ("   ", "Checked"), ("Test Reviewer", ""), ("Test Reviewer", "  ")])
def test_resume_needs_a_reviewer_and_a_note(conn, paused, reviewer, note) -> None:
    with pytest.raises(pause.PauseError):
        pause.resume(conn, reviewer=reviewer, note=note)
    assert pause.current(conn) is not None
    assert audit.list(conn, action="sends_resumed") == []


def test_resume_when_nothing_is_paused_is_refused(conn) -> None:
    with pytest.raises(pause.PauseError):
        pause.resume(conn, reviewer="Test Reviewer", note="Checked")


def test_a_reviewed_resume_lifts_the_pause_and_is_recorded(conn, make_renewal) -> None:
    renewal = make_renewal()
    open_window(conn, renewal["id"])
    policy_id, _ = plant_policy(conn, renewal["id"])
    stopguard.check(conn)
    assert pause.current(conn) is not None

    clock.advance(minutes=30)
    with db.transaction(conn):
        done = pause.resume(conn, reviewer="Test Reviewer", note="Payment row fixed by hand; checked.")
    assert pause.current(conn) is None
    assert done["reviewer"] == "Test Reviewer" and done["resumed_at"] == clock.iso()
    (record,) = pause.history(conn)
    assert record["note"] == "Payment row fixed by hand; checked."
    assert record["conditions"][0]["condition"] == "policy_without_payment"
    (resumed,) = audit.list(conn, action="sends_resumed")
    assert resumed["actor"] == "operator"
    assert resumed["detail"]["reviewer"] == "Test Reviewer"
    assert resumed["detail"]["conditions"] == ["policy_without_payment"]
    assert f"policies:{policy_id}" in resumed["detail"]["evidence"]

    # The reviewed evidence does not pause again; sending works again.
    assert outbound.send(conn, renewal["id"], text_message("Back again.")).ok is True
    assert pause.current(conn) is None
    # A new violation does.
    plant_policy(conn, make_renewal()["id"])
    stopguard.check(conn)
    assert pause.current(conn) is not None


def test_a_data_incident_is_recorded_with_who_when_and_why(conn) -> None:
    with db.transaction(conn):
        state = pause.trigger(
            conn, "data_incident", detail="A sample export went to the wrong folder", by="Test Operator",
            actor="operator", evidence=[{"table": "renewals", "id": 3, "renewal_id": 3}],
        )
    assert state["paused_at"] == clock.iso() and state["paused_by"] == "Test Operator"
    assert state["conditions"][0]["detail"] == "A sample export went to the wrong folder"
    (found,) = audit.list(conn, action="stop_condition_found")
    assert found["actor"] == "operator" and found["detail"]["by"] == "Test Operator"


def test_an_unknown_condition_is_refused(conn) -> None:
    with pytest.raises(pause.PauseError):
        pause.trigger(conn, "something_else", detail="x", by="Test Operator")


# ------------------------------------------------------------------ the tick, with its own clock


def test_the_tick_entry_point_checks_the_whole_book_at_the_clock_it_is_given(conn, make_renewal) -> None:
    renewal = make_renewal()
    plant_policy(conn, renewal["id"])
    moment = datetime(2026, 11, 26, 9, 15, tzinfo=clock.IST)
    state = stopguard.tick(now=moment)
    assert state is not None and state["paused_at"] == clock.iso(moment)
    assert pause.current(conn)["conditions"][0]["at"] == clock.iso(moment)


def test_the_scheduler_sends_nothing_while_paused_and_keeps_its_queue(conn, make_renewal, monkeypatch) -> None:
    from app.scheduler import queue, tick

    due = make_renewal()  # step 1 is due at the fixed clock
    held = make_renewal()
    with db.transaction(conn):
        queue.hold(conn, outbound.get_renewal(conn, held["id"]), 1, by="scheduler", reason="Quiet hours", now=clock.now())
    plant_policy(conn, make_renewal(state="issued")["id"])

    result = tick()
    assert result.paused is True
    assert result.sent == [] and result.dropped == []
    assert out_messages(conn, due["id"]) == [] and out_messages(conn, held["id"]) == []
    assert queue.waiting_for(conn, held["id"]) is not None  # still waiting, not dropped
    assert audit.list(conn, due["id"], action="send_refused") == []  # it did not even try

    with db.transaction(conn):
        pause.resume(conn, reviewer="Test Reviewer", note="Fixed.")
    after = tick()
    assert after.paused is False
    assert sorted(after.sent) == sorted([(due["id"], 1), (held["id"], 1)])
