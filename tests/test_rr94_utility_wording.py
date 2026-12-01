"""RR-94: the four reminders read as utility notices; a marketing variant sits behind a flag; stop rules hold."""

from __future__ import annotations

import json
import re
from datetime import timedelta

import pytest

from app import clock
from app.channel import templates
from app.config import ConfigError, get_settings
from app.engine.reminders import can_send, send_reminder

REMINDERS = ("renewal_first", "renewal_followup", "renewal_last_week", "renewal_lapsed")
BANNED = (
    "compare", "insurers", "offer", "discount", "cheapest", "save", "renew now", "hurry",
    "last chance", "limited", "urgent", "immediately", "act now", "don't miss", "too late", "best price",
    "if you renew", "renewal options", "would not be paid",
)
NEUTRAL_BUTTONS = [("see_options", "View policy details"), ("remind_later", "Remind me later"), ("not_my_car", "Not my car")]

MARKETING_BUTTONS = [("see_options", "See renewal options")] + NEUTRAL_BUTTONS[1:]


def _render(make_renewal, name, **overrides):
    renewal = make_renewal(**overrides)
    params = {"days_left": 30}
    if name == "renewal_lapsed":
        params = {"days_left_for_bonus": 60}
    return templates.render(name, renewal, **params)


@pytest.fixture(autouse=True)
def _utility_by_default(monkeypatch):
    monkeypatch.delenv("RENEWALS_REMINDER_STYLE", raising=False)


@pytest.mark.parametrize("name", REMINDERS)
def test_every_reminder_has_the_stop_line_and_the_facts(make_renewal, name) -> None:
    message = _render(make_renewal, name)
    assert templates.STOP_LINE in message.text
    assert "DL3C••1234" in message.text  # the registration is masked
    assert "Hi Rohan" in message.text


@pytest.mark.parametrize("name", REMINDERS)
def test_no_reminder_uses_promotional_words(make_renewal, name) -> None:
    text = _render(make_renewal, name).text.lower()
    found = [word for word in BANNED if word in text]
    assert not found, f"{name} contains {found}: {text}"
    assert not re.search(r"\d+\s*%\s*(off|discount)", text)


@pytest.mark.parametrize("name", REMINDERS)
def test_every_reminder_has_the_three_neutral_buttons(make_renewal, name) -> None:
    message = _render(make_renewal, name)
    assert [(b.id, b.title) for b in message.buttons] == NEUTRAL_BUTTONS


def test_the_first_reminder_states_the_end_date_once_with_the_days_left(make_renewal) -> None:
    text = _render(make_renewal, "renewal_first").text
    assert "in 30 days" in text and len(re.findall(r"\d{1,2} [A-Z][a-z]{2} \d{4}", text)) == 1
    assert "cover ends on that date" not in text and "expires on" not in text  # RR-124: the end date is stated once
    assert "Demo Motors" in text  # the factual dealer line stays


def test_the_marketing_variant_only_appears_with_the_flag(make_renewal, monkeypatch) -> None:
    assert "compare" not in _render(make_renewal, "renewal_first").text
    monkeypatch.setenv("RENEWALS_REMINDER_STYLE", "marketing")
    marketing = _render(make_renewal, "renewal_first").text
    assert "help you compare" in marketing and "insurers" in marketing
    monkeypatch.setenv("RENEWALS_REMINDER_STYLE", "utility")
    assert "compare" not in _render(make_renewal, "renewal_first").text


def test_a_bad_style_is_refused(monkeypatch) -> None:
    monkeypatch.setenv("RENEWALS_REMINDER_STYLE", "shouty")
    with pytest.raises(ConfigError):
        get_settings()


def test_the_marketing_variant_keeps_the_stop_line_and_buttons(make_renewal, monkeypatch) -> None:
    monkeypatch.setenv("RENEWALS_REMINDER_STYLE", "marketing")
    for name in REMINDERS:
        message = _render(make_renewal, name)
        assert templates.STOP_LINE in message.text
        assert [(b.id, b.title) for b in message.buttons] == MARKETING_BUTTONS


# ------------------------------------------------------------------ metadata


def test_every_template_has_a_category_and_a_rate() -> None:
    assert set(templates.TEMPLATE_META) == set(templates.TEMPLATE_NAMES)
    for name in templates.TEMPLATE_NAMES:
        meta = templates.TEMPLATE_META[name]
        assert meta["category"] in ("utility", "marketing", "service")
        assert meta["rate_inr"] == templates.CATEGORY_RATE_INR[meta["category"]]
    assert templates.CATEGORY_RATE_INR["utility"] == 0.115
    assert templates.CATEGORY_RATE_INR["marketing"] == 0.8631


@pytest.mark.parametrize("name", REMINDERS)
def test_reminders_are_intended_utility_and_the_variant_is_marketing(name, monkeypatch) -> None:
    assert templates.category_for(name) == "utility"
    monkeypatch.setenv("RENEWALS_REMINDER_STYLE", "marketing")
    assert templates.category_for(name) == "marketing"
    assert templates.category_for("payment_received") == "utility"


# ------------------------------------------------------------------ stop rules


def _refused(make_renewal, conn, **overrides):
    renewal = make_renewal(**overrides)
    ok, reason = can_send(renewal, clock.now())
    assert ok is False, overrides
    result = send_reminder(renewal["id"], "operator")
    assert result.sent is False
    count = conn.execute("SELECT COUNT(*) FROM messages WHERE renewal_id = ?", (renewal["id"],)).fetchone()[0]
    assert count == 0
    return reason


def test_an_opted_out_owner_never_gets_a_reminder(conn, make_renewal) -> None:
    for sent in (0, 1, 3):
        assert _refused(make_renewal, conn, opted_out_at=clock.iso(clock.now()), reminders_sent=sent) == "Opted out"


@pytest.mark.parametrize(
    "overrides",
    [
        {"state": "engaged", "reminders_sent": 1},          # replied
        {"state": "quotes_shown", "reminders_sent": 1},     # looked at prices
        {"state": "insurer_chosen", "reminders_sent": 1},   # chose
        {"state": "payment_pending", "reminders_sent": 1},  # at the payment step
        {"state": "paid", "reminders_sent": 1},             # paid
        {"state": "issued", "reminders_sent": 1},           # policy issued
        {"state": "reminded", "reminders_sent": 1, "handled_by": "operator", "handoff_reason": "asked for a person"},
        {"state": "closed", "reminders_sent": 1, "closed_reason": "not_my_car"},
    ],
)
def test_no_follow_up_after_the_owner_acts_or_a_person_takes_over(conn, make_renewal, overrides) -> None:
    _refused(make_renewal, conn, **overrides)


def test_a_follow_up_stops_even_when_the_snooze_date_has_passed_after_a_choice(conn, make_renewal) -> None:
    past = clock.iso(clock.now() - timedelta(days=1))
    _refused(make_renewal, conn, state="insurer_chosen", reminders_sent=1, snooze_until=past)


def test_a_reply_in_the_database_stops_the_schedule_end_to_end(conn, make_renewal) -> None:
    from app.engine import state

    renewal = make_renewal()
    assert send_reminder(renewal["id"], "operator").sent is True
    state.transition(conn, renewal["id"], "inbound", "owner", {"kind": "text"})
    conn.commit()
    assert send_reminder(renewal["id"], "operator").sent is False
    body = [json.loads(r["body"]) for r in conn.execute("SELECT body FROM messages WHERE renewal_id = ?", (renewal["id"],))]
    assert len(body) == 1
