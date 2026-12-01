"""RR-74 gate fixes: the owner's language survives typed messages; typed way in; template drift."""
from __future__ import annotations

import re
from datetime import timedelta

import pytest

from app import clock, i18n
from app.channel import templates
from app.config import get_settings
from app.engine.conversation import handle_inbound
from app.models import AssistantReply, InboundMessage

DEVANAGARI = re.compile(r"[ऀ-ॿ]")


class Stub:
    def __init__(self):
        self.calls = 0

    async def reply(self, ctx) -> AssistantReply:
        self.calls += 1
        return AssistantReply(text="ok")


def tap(tap_id):
    return InboundMessage(kind="button", id=tap_id, text="")


from tests.test_rr_engine_bugs_optout import offer_card  # RR-102: a tap counts only from the last card


def text(body):
    return InboundMessage(kind="text", text=body)


def language(conn, renewal_id):
    return conn.execute("SELECT language FROM renewals WHERE id = ?", (renewal_id,)).fetchone()["language"]


@pytest.mark.parametrize("choice, typed", [
    ("hi", "ok"),
    ("mr", "मला नूतनीकरण करायचे आहे"),
    ("hi", "mujhe renew karna hai"),
    ("en", "mujhe renew karna hai"),
])
async def test_a_typed_message_does_not_change_the_chosen_language(conn, make_renewal, choice, typed) -> None:
    renewal_id = make_renewal(state="reminded", reminders_sent=1)["id"]
    offer_card(renewal_id, "lang:en", "lang:hi", "lang:mr")  # the language card (RR-102: the last card)
    await handle_inbound(renewal_id, tap(f"lang:{choice}"), assistant=Stub())
    await handle_inbound(renewal_id, text(typed), assistant=Stub())
    assert language(conn, renewal_id) == choice
    assert i18n.is_locked(conn, renewal_id)


async def test_without_a_choice_detection_still_works(conn, make_renewal) -> None:
    renewal_id = make_renewal(state="reminded", reminders_sent=1)["id"]
    await handle_inbound(renewal_id, text("mujhe renew karna hai"), assistant=Stub())
    assert language(conn, renewal_id) == "hinglish"
    assert not i18n.is_locked(conn, renewal_id)


async def test_the_choice_reaches_later_reminders(conn, make_renewal) -> None:
    renewal_id = make_renewal(state="reminded", reminders_sent=1)["id"]
    offer_card(renewal_id, "lang:en", "lang:hi", "lang:mr")  # the language card (RR-102: the last card)
    await handle_inbound(renewal_id, tap("lang:mr"), assistant=Stub())
    await handle_inbound(renewal_id, text("ok"), assistant=Stub())
    row = conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone()
    assert DEVANAGARI.search(templates.render("renewal_followup", row).text)


@pytest.mark.parametrize("typed", ["hindi", "Marathi", "language", "bhasha", "भाषा", "हिंदी में", "change language"])
async def test_a_typed_request_shows_the_choose_language_card(conn, make_renewal, typed) -> None:
    renewal_id = make_renewal(state="reminded", reminders_sent=1)["id"]
    assistant = Stub()
    sent = await handle_inbound(renewal_id, text(typed), assistant=assistant)
    assert assistant.calls == 0
    assert all(x in str(sent[0]) for x in ("lang:en", "lang:hi", "lang:mr"))


async def test_a_long_question_about_a_language_goes_to_the_assistant(conn, make_renewal) -> None:
    renewal_id = make_renewal(state="reminded", reminders_sent=1)["id"]
    assistant = Stub()
    await handle_inbound(renewal_id, text("which language is the policy document written in please"), assistant=assistant)
    assert assistant.calls == 1


def test_no_existing_card_offers_the_choice(make_renewal) -> None:
    from app.engine import cards
    row = make_renewal()
    for message in cards.opt_out_confirm_card("en"), cards.with_a_person("en"):
        assert "choose_language" not in message.model_dump_json()


@pytest.mark.parametrize("lang", ["hi", "mr"])
def test_lapsed_ncb_line_keeps_the_expiry_date(make_renewal, lang) -> None:
    expiry = clock.today() - timedelta(days=3)
    renewal = make_renewal(language=lang, policy={"expiry_date": expiry.isoformat(), "start_date": (expiry - timedelta(days=364)).isoformat(), "ncb_percent": 20})
    body = templates.render("renewal_lapsed", renewal).text
    assert templates.format_date(expiry) in body.split("\n")[-3]


def test_payment_failed_keeps_a_supplied_link_title(make_renewal) -> None:
    renewal = make_renewal(language="hi")
    message = templates.render("payment_failed", renewal, pay_url="https://example.com/p", link_title="Custom")
    assert message.link_title == "Custom"
    assert templates.render("payment_failed", renewal, pay_url="https://example.com/p").link_title == i18n.t("tpl.link_retry", "hi")


def test_marketing_style_reminders_stay_english(make_renewal, monkeypatch) -> None:
    monkeypatch.setenv("RENEWALS_REMINDER_STYLE", "marketing")
    get_settings.cache_clear() if hasattr(get_settings, "cache_clear") else None
    renewal = make_renewal(language="hi")
    english = templates.render("renewal_first", make_renewal(language="en"))
    assert templates.render("renewal_first", renewal).text == english.text


def test_policy_issued_uses_the_shared_figures(make_renewal) -> None:
    renewal = make_renewal(language="mr")
    english = templates.render("policy_issued", make_renewal(language="en"), policy_number="DEMO-X-1")
    marathi = templates.render("policy_issued", renewal, policy_number="DEMO-X-1")
    assert "DEMO-X-1" in marathi.text and DEVANAGARI.search(marathi.text)
    start = english.text.split("valid ")[1].split(" to ")[0]
    assert start in marathi.text
