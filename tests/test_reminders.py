"""The reminder gate and Send reminder (PRD 4.2 and 4.3, rule R-7, FR-1 to FR-4): app.engine.reminders."""

from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest

from app import audit, clock
from app.channel.limits import validate
from app.engine import reminders
from app.engine.reminders import can_send, send_reminder
from app.models import OutboundMessage


def _row(conn, renewal_id: int) -> dict:
    return dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone())


def _messages(conn, renewal_id: int) -> list[dict]:
    return [dict(row) for row in conn.execute("SELECT * FROM messages WHERE renewal_id = ? ORDER BY id", (renewal_id,))]


def _outbox(conn, renewal_id: int) -> list[dict]:
    rows = conn.execute("SELECT kind, payload FROM v2_outbox WHERE renewal_id = ? ORDER BY id", (renewal_id,))
    return [{"kind": row["kind"], **json.loads(row["payload"])} for row in rows]


def _assert_refused(conn, renewal: dict, expected_reason: str) -> None:
    """The check of FR-1: nothing is stored, the reason comes back, the refusal is audited."""
    before = _row(conn, renewal["id"])
    result = send_reminder(renewal["id"], "operator")
    assert result.sent is False and result.message_id is None and result.message is None
    assert result.reason == expected_reason
    assert _messages(conn, renewal["id"]) == []
    assert _row(conn, renewal["id"]) == before  # state, counters and window are untouched
    (refusal,) = audit.list(conn, renewal["id"], action="reminder_refused")
    assert refusal["detail"]["reason"] == expected_reason and refusal["actor"] == "operator"
    assert audit.list(conn, renewal["id"], action="reminder_sent") == []
    assert _outbox(conn, renewal["id"]) == []


# ------------------------------------------------------------------ a reminder that goes out


def test_the_first_reminder_is_sent_and_moves_due_to_reminded(conn, make_renewal) -> None:
    renewal = make_renewal()
    result = send_reminder(renewal["id"], "operator")

    assert result.sent is True and result.reason is None
    assert (result.step, result.template_name) == (1, "renewal_first")
    (message,) = _messages(conn, renewal["id"])
    assert message["id"] == result.message_id and result.message["id"] == result.message_id
    assert (message["direction"], message["kind"], message["category"]) == ("out", "template", "template")
    assert message["template_name"] == "renewal_first" and message["answered_by"] == "system"
    body = json.loads(message["body"])
    assert "Hi Rohan" in body["text"] and "in 30 days" in body["text"] and "STOP" in body["text"]
    assert [button["id"] for button in body["buttons"]] == ["see_options", "remind_later", "not_my_car"]
    validate(OutboundMessage(kind="template", category="template", **body))

    row = _row(conn, renewal["id"])
    assert row["state"] == "reminded" and row["reminders_sent"] == 1
    assert row["last_reminder_at"] == clock.iso()
    (sent,) = audit.list(conn, renewal["id"], action="reminder_sent")
    assert sent["actor"] == "operator" and sent["detail"] == {"step": 1, "template": "renewal_first"}
    (status,) = _outbox(conn, renewal["id"])
    assert status["kind"] == "status" and status["event"] == "reminded"
    assert status["detail"] == {"step": 1, "template": "renewal_first"}
    assert audit.list(conn, renewal["id"], action="reminder_refused") == []


def test_each_press_sends_exactly_the_next_step(conn, make_renewal) -> None:
    renewal = make_renewal()
    sent = []
    for _ in range(4):
        sent.append(send_reminder(renewal["id"], "operator"))
        clock.advance(minutes=2)  # a second press within a minute is a double click, and is refused
    assert [(item.step, item.template_name) for item in sent] == [
        (1, "renewal_first"), (2, "renewal_followup"), (3, "renewal_last_week"), (4, "renewal_last_week"),
    ]
    assert len(_messages(conn, renewal["id"])) == 4  # one press, one message
    assert _row(conn, renewal["id"])["state"] == "reminded" and _row(conn, renewal["id"])["reminders_sent"] == 4
    steps = [row["detail"]["step"] for row in audit.list(conn, renewal["id"], action="reminder_sent")]
    assert steps == [1, 2, 3, 4]
    assert [item["idempotency_key"] for item in _outbox(conn, renewal["id"])] == [
        f"V2-RNW-000001-reminded-{n}" for n in range(1, 5)
    ]


def test_the_fifth_step_says_lapsed_only_when_the_policy_has_lapsed(conn, make_renewal) -> None:
    """No urgency that is not a fact: a policy that is still running never gets the lapsed template."""
    running = make_renewal(state="reminded", reminders_sent=4)
    result = send_reminder(running["id"], "operator")
    assert (result.sent, result.step, result.template_name) == (True, 5, "renewal_last_week")
    assert "ended on" not in result.message["body"]["text"] and "in 30 days" in result.message["body"]["text"]

    clock.set_fixed(clock.now() + timedelta(days=33))  # three days after the end date
    lapsed = make_renewal(
        state="reminded", reminders_sent=4, policy=json.loads(running["record"])["policy"],
    )
    result = send_reminder(lapsed["id"], "operator")
    assert (result.sent, result.step, result.template_name) == (True, 5, "renewal_lapsed")
    assert "ended on 25 Dec 2026" in result.message["body"]["text"]


def test_a_reminder_after_the_owner_engaged_does_not_move_the_state(conn, make_renewal) -> None:
    """The one reminder that goes to an owner who has replied: the one they asked for with "Remind me in 3 days"."""
    asked = clock.iso(clock.now() - timedelta(hours=1))
    renewal = make_renewal(state="quotes_shown", reminders_sent=1, snooze_until=asked)
    result = send_reminder(renewal["id"], "operator")
    assert result.sent is True and result.step == 2
    assert _row(conn, renewal["id"])["state"] == "quotes_shown"
    assert len(audit.list(conn, renewal["id"], action="reminder_sent")) == 1

    # That reminder uses the request up: the next press is refused, because the owner has replied.
    clock.advance(minutes=5)
    assert _row(conn, renewal["id"])["snooze_until"] is None
    again = send_reminder(renewal["id"], "operator")
    assert again.sent is False and again.reason == reminders.OWNER_REPLIED
    assert len(_messages(conn, renewal["id"])) == 1


def test_the_schedule_is_data(conn, make_renewal, tmp_path, monkeypatch) -> None:
    """FR-3: editing the JSON changes the next step, with no restart."""
    renewal = make_renewal()
    edited = tmp_path / "schedule.json"
    edited.write_text(
        json.dumps({"steps": [
            {"step": 1, "days_from_expiry": -30, "template": "renewal_followup"},
            {"step": 2, "days_from_expiry": -10, "template": "renewal_first"},
        ]}),
        encoding="utf-8",
    )
    monkeypatch.setattr(reminders, "SCHEDULE_PATH", edited)
    assert send_reminder(renewal["id"], "operator").template_name == "renewal_followup"
    clock.advance(minutes=2)
    assert send_reminder(renewal["id"], "operator").template_name == "renewal_first"

    clock.advance(minutes=2)
    refused = send_reminder(renewal["id"], "operator")  # the schedule is used up before the cap
    assert refused.sent is False and "schedule" in refused.reason
    assert len(_messages(conn, renewal["id"])) == 2


def test_the_schedule_file_has_the_five_steps() -> None:
    steps = reminders.load_schedule()
    assert [(step["step"], step["days_from_expiry"], step["template"]) for step in steps] == [
        (1, -30, "renewal_first"), (2, -15, "renewal_followup"), (3, -7, "renewal_last_week"),
        (4, -1, "renewal_last_week"), (5, 3, "renewal_lapsed"),
    ]


def test_a_lapsed_policy_gets_the_lapsed_template(conn, make_renewal, renewal_record) -> None:
    expiry = clock.today() - timedelta(days=12)
    record = renewal_record(policy={"expiry_date": expiry.isoformat(), "start_date": (expiry - timedelta(days=364)).isoformat()})
    renewal = make_renewal(policy=record["policy"])
    result = send_reminder(renewal["id"], "operator")
    assert result.sent is True and result.template_name == "renewal_lapsed" and result.step == 1
    text = result.message["body"]["text"]
    # RR-169: countdown of days left to keep the bonus, with the expiry date.
    assert "not insured now" in text and "78 days left to keep your 25% No Claim Bonus" in text
    assert audit.list(conn, renewal["id"], action="reminder_sent")[0]["detail"]["template"] == "renewal_lapsed"


def test_the_lapsed_template_drops_the_bonus_line_when_the_bonus_is_lost(conn, make_renewal, renewal_record) -> None:
    expiry = clock.today() - timedelta(days=120)  # past the 90 days in which the bonus is kept
    record = renewal_record(policy={"expiry_date": expiry.isoformat(), "start_date": (expiry - timedelta(days=364)).isoformat()})
    renewal = make_renewal(policy=record["policy"])
    result = send_reminder(renewal["id"], "operator")
    text = result.message["body"]["text"]
    assert result.sent is True
    # RR-142 / RR-169: never say the bonus is kept; say the window has ended.
    assert "is kept" not in text
    assert "No Claim Bonus window for this policy has ended" in text


def test_on_the_last_day_of_the_grace_period_the_lapsed_template_says_today(conn, make_renewal, renewal_record) -> None:
    expiry = clock.today() - timedelta(days=90)  # the 90th day: the bonus is still kept today
    record = renewal_record(policy={"expiry_date": expiry.isoformat(), "start_date": (expiry - timedelta(days=364)).isoformat()})
    renewal = make_renewal(policy=record["policy"])
    text = send_reminder(renewal["id"], "operator").message["body"]["text"]
    # RR-169: utility countdown says 0 days left (still keepable today).
    assert "If you renew" not in text and "0 days left to keep your 25% No Claim Bonus" in text


def test_the_seeder_may_send_as_system_and_nobody_else_may(conn, make_renewal) -> None:
    renewal = make_renewal()
    assert send_reminder(renewal["id"], "system").sent is True
    assert audit.list(conn, renewal["id"], action="reminder_sent")[0]["actor"] == "system"
    with pytest.raises(ValueError):
        send_reminder(renewal["id"], "assistant")


def test_an_unknown_renewal_is_refused(conn) -> None:
    result = send_reminder(424242, "operator")
    assert result.sent is False and "no such renewal" in result.reason.lower()


def test_preview_shows_the_next_reminder_and_sends_nothing(conn, make_renewal) -> None:
    renewal = make_renewal()
    preview = reminders.preview(_row(conn, renewal["id"]))
    assert preview["step"] == 1 and preview["template_name"] == "renewal_first" and "Hi Rohan" in preview["text"]
    assert _messages(conn, renewal["id"]) == []
    assert reminders.preview({**_row(conn, renewal["id"]), "reminders_sent": 5}) is None


# ------------------------------------------------------------------ the gate, one test per failed condition


def test_gate_no_consent(conn, make_renewal) -> None:
    renewal = make_renewal(customer={"whatsapp_opt_in": False, "opt_in_at": None, "opt_in_source": None})
    assert can_send(renewal, clock.now()) == (False, "No consent, not contacted")
    _assert_refused(conn, renewal, "No consent, not contacted")


def test_gate_consent_flag_without_a_record_of_it(conn, make_renewal) -> None:
    renewal = make_renewal(consent_at=None)
    assert can_send(renewal, clock.now()) == (False, "No consent, not contacted")
    renewal = make_renewal(mobile="")
    _assert_refused(conn, renewal, "No consent, not contacted")


def test_gate_opted_out(conn, make_renewal) -> None:
    renewal = make_renewal(state="reminded", opted_out_at=clock.iso(), opt_out_text="STOP")
    assert can_send(renewal, clock.now()) == (False, "Opted out")
    _assert_refused(conn, renewal, "Opted out")


def test_gate_issued(conn, make_renewal) -> None:
    renewal = make_renewal(state="issued")
    _assert_refused(conn, renewal, "Policy already issued")


def test_gate_paid(conn, make_renewal) -> None:
    renewal = make_renewal(state="paid")
    assert can_send(renewal, clock.now())[0] is False
    _assert_refused(conn, renewal, "Payment confirmed, the policy is being issued")


@pytest.mark.parametrize(
    "reason, words",
    [("sold", "sold the car"), ("renewed_elsewhere", "already renewed"), ("not_my_car", "not their car")],
)
def test_gate_closed(conn, make_renewal, reason, words) -> None:
    renewal = make_renewal(state="closed", closed_reason=reason)
    ok, why = can_send(renewal, clock.now())
    assert ok is False and why.startswith("Closed") and words in why
    _assert_refused(conn, renewal, why)


def test_gate_cap_reached(conn, make_renewal) -> None:
    renewal = make_renewal(state="reminded", reminders_sent=5)
    _assert_refused(conn, renewal, "Reminder cap reached (5 of 5 sent)")


def test_gate_cap_is_a_setting(conn, make_renewal, monkeypatch) -> None:
    monkeypatch.setenv("RENEWALS_REMINDER_CAP", "2")
    renewal = make_renewal()
    assert send_reminder(renewal["id"], "operator").sent is True
    clock.advance(minutes=2)
    assert send_reminder(renewal["id"], "operator").sent is True
    clock.advance(minutes=2)
    third = send_reminder(renewal["id"], "operator")
    assert third.sent is False and third.reason == "Reminder cap reached (2 of 2 sent)"
    assert len(_messages(conn, renewal["id"])) == 2


def test_gate_snoozed(conn, make_renewal) -> None:
    until = clock.now() + timedelta(days=3)
    renewal = make_renewal(state="engaged", snooze_until=clock.iso(until))
    ok, why = can_send(renewal, clock.now())
    assert ok is False and "reminded later" in why and "28 Nov 2026" in why
    _assert_refused(conn, renewal, why)

    clock.set_fixed(until + timedelta(minutes=1))  # once the date has passed the reminder goes out
    assert send_reminder(renewal["id"], "operator").sent is True


def test_gate_snooze_stored_as_a_plain_date(conn, make_renewal) -> None:
    renewal = make_renewal(snooze_until=(clock.today() + timedelta(days=3)).isoformat())
    assert can_send(renewal, clock.now())[0] is False
    assert can_send(renewal, clock.now() + timedelta(days=3))[0] is True


def test_gate_quiet_hours_when_the_setting_is_on(conn, make_renewal, monkeypatch) -> None:
    monkeypatch.setenv("RENEWALS_QUIET_HOURS", "21:00-09:00")
    renewal = make_renewal()
    clock.set_fixed(datetime(2026, 11, 25, 22, 0, tzinfo=clock.IST))
    ok, why = can_send(renewal, clock.now())
    assert ok is False and "RENEWALS_QUIET_HOURS" in why and "21:00-09:00" in why
    _assert_refused(conn, renewal, why)

    clock.set_fixed(datetime(2026, 11, 26, 7, 30, tzinfo=clock.IST))  # still inside, after midnight
    assert can_send(renewal, clock.now())[0] is False
    clock.set_fixed(datetime(2026, 11, 26, 9, 0, tzinfo=clock.IST))  # the window has ended
    assert can_send(renewal, clock.now()) == (True, None)
    assert send_reminder(renewal["id"], "operator").sent is True


def test_with_the_default_settings_a_reminder_at_22_00_is_sent(conn, make_renewal) -> None:
    """FR-4 and D-11: quiet hours are off by default, so a rehearsal at night works."""
    clock.set_fixed(datetime(2026, 11, 25, 22, 0, tzinfo=clock.IST))
    renewal = make_renewal()
    assert can_send(renewal, clock.now()) == (True, None)
    result = send_reminder(renewal["id"], "operator")
    assert result.sent is True and len(_messages(conn, renewal["id"])) == 1


def test_the_gate_checks_in_the_order_of_the_prd(make_renewal) -> None:
    """With several reasons at once, the first in the list of PRD 4.2 is the one reported."""
    renewal = make_renewal(
        customer={"whatsapp_opt_in": False, "opt_in_at": None, "opt_in_source": None},
        opted_out_at=clock.iso(), state="issued", reminders_sent=9,
    )
    assert can_send(renewal, clock.now())[1] == "No consent, not contacted"
    renewal = make_renewal(opted_out_at=clock.iso(), state="issued", reminders_sent=9)
    assert can_send(renewal, clock.now())[1] == "Opted out"
    renewal = make_renewal(state="issued", reminders_sent=9)
    assert can_send(renewal, clock.now())[1] == "Policy already issued"


def test_can_send_takes_a_database_row_and_defaults_to_now(conn, make_renewal) -> None:
    renewal = make_renewal()
    row = conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal["id"],)).fetchone()
    assert can_send(row) == (True, None)


def test_a_refused_message_is_audited_and_counts_nothing(conn, make_renewal, monkeypatch) -> None:
    """If the channel will not take the template, the reminder is refused: no counter, no state change."""
    from app.engine import send as outbound
    from app.interfaces import ChannelRefused

    class Closed:
        def send(self, conn, renewal_id, message):
            raise ChannelRefused("The channel is not taking messages.")

    monkeypatch.setattr(outbound, "get_channel", lambda: Closed())
    renewal = make_renewal()
    result = send_reminder(renewal["id"], "operator")
    assert result.sent is False and result.reason == "The channel is not taking messages."
    row = _row(conn, renewal["id"])
    assert row["state"] == "due" and row["reminders_sent"] == 0
    assert len(audit.list(conn, renewal["id"], action="send_refused")) == 1
    assert len(audit.list(conn, renewal["id"], action="reminder_refused")) == 1


# ------------------------------------------------------------------ a reply stops the schedule (PRD 4.3)
#
# Found in the review of 26 Nov 2026: "Send reminder" went through for an owner who was comparing prices, who
# had a payment link open, or whose conversation a person held, and a double click sent two steps at once.


@pytest.mark.parametrize("state", ["engaged", "quotes_shown", "insurer_chosen", "payment_pending"])
def test_gate_the_owner_has_replied(conn, make_renewal, state) -> None:
    renewal = make_renewal(state=state, reminders_sent=1)
    assert can_send(renewal, clock.now()) == (False, "The owner has replied, so reminders have stopped")
    _assert_refused(conn, renewal, "The owner has replied, so reminders have stopped")


@pytest.mark.parametrize("state", ["reminded", "engaged", "quotes_shown"])
def test_gate_a_person_has_the_conversation(conn, make_renewal, state) -> None:
    renewal = make_renewal(state=state, reminders_sent=1, handled_by="operator", handoff_reason="asked for a person")
    assert can_send(renewal, clock.now()) == (False, "A person has this conversation, so no reminder is sent")
    _assert_refused(conn, renewal, "A person has this conversation, so no reminder is sent")


@pytest.mark.parametrize("state", ["insurer_chosen", "payment_pending"])
def test_a_remind_me_later_does_not_reach_an_owner_who_is_paying(conn, make_renewal, state) -> None:
    asked = clock.iso(clock.now() - timedelta(days=1))
    renewal = make_renewal(state=state, reminders_sent=1, snooze_until=asked)
    _assert_refused(conn, renewal, "The owner has replied, so reminders have stopped")


def test_an_owner_who_never_replied_still_gets_every_step(conn, make_renewal, renewal_record) -> None:
    """The schedule runs on for an owner who stays silent, also after the policy has lapsed."""
    expiry = clock.today() - timedelta(days=12)
    record = renewal_record(policy={"expiry_date": expiry.isoformat(), "start_date": (expiry - timedelta(days=364)).isoformat()})
    lapsed = make_renewal(state="reminded", reminders_sent=4, policy=record["policy"])
    assert can_send(lapsed, clock.now()) == (True, None)
    assert send_reminder(lapsed["id"], "operator").template_name == "renewal_lapsed"


def test_a_double_click_sends_one_reminder(conn, make_renewal) -> None:
    renewal = make_renewal()
    first, second = send_reminder(renewal["id"], "operator"), send_reminder(renewal["id"], "operator")
    assert first.sent is True and first.template_name == "renewal_first"
    assert second.sent is False and second.reason == "A reminder was sent less than a minute ago"
    assert len(_messages(conn, renewal["id"])) == 1 and _row(conn, renewal["id"])["reminders_sent"] == 1

    clock.advance(seconds=61)  # a follow-up later is still the next step
    assert send_reminder(renewal["id"], "operator").template_name == "renewal_followup"


async def test_a_reminder_is_refused_once_the_owner_taps(conn, make_renewal) -> None:
    """The live demo: the reminder goes out, Rohan taps, and a second press on his row is refused."""
    from app.engine.conversation import handle_inbound
    from app.models import InboundMessage

    renewal = make_renewal()
    assert send_reminder(renewal["id"], "operator").sent is True
    clock.advance(minutes=3)
    await handle_inbound(renewal["id"], InboundMessage(kind="button", id="see_options"))
    assert _row(conn, renewal["id"])["state"] == "quotes_shown"

    refused = send_reminder(renewal["id"], "operator")
    assert refused.sent is False and refused.reason == "The owner has replied, so reminders have stopped"
    templates_sent = [item for item in _messages(conn, renewal["id"]) if item["kind"] == "template"]
    assert len(templates_sent) == 1
    assert [item["event"] for item in _outbox(conn, renewal["id"])].count("reminded") == 1
