"""RR-74: Hindi and Marathi tables, the remembered choice, the choose-language card, English unchanged."""
from __future__ import annotations

import re

import pytest

from app.channel import templates
from app.channel.limits import MAX_BUTTON_TITLE, MAX_ROW_TITLE, validate
from app.engine import cards, cards_more, registry
from app.engine.conversation import handle_inbound
from app.models import AssistantReply, InboundMessage
from app import i18n

DEVANAGARI = re.compile(r"[ऀ-ॿ]")


class Stub:
    async def reply(self, ctx) -> AssistantReply:
        return AssistantReply(text="ok")


def tap(tap_id: str) -> InboundMessage:
    return InboundMessage(kind="button", id=tap_id, text="")


def row(conn, renewal_id):
    return dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone())


def test_every_table_is_marked_pending_review_and_listed() -> None:
    for lang in ("hi", "mr"):
        assert i18n.table_status(lang)["review"] == "pending native-speaker review"
        assert i18n.table_status(lang)["keys"]
    assert i18n.pending_review_keys("hi") and i18n.pending_review_keys("mr")


@pytest.mark.parametrize("lang", ["hi", "mr"])
def test_placeholders_match_english_and_text_is_devanagari(lang) -> None:
    english = {**cards.STRINGS["en"], **i18n.template_keys("en")}
    for key, text in i18n.table(lang).items():
        assert key in english, key
        assert set(re.findall(r"{(\w+)}", text)) == set(re.findall(r"{(\w+)}", english[key])), key
        assert DEVANAGARI.search(text) or key == "row.lang_en", key


@pytest.mark.parametrize("lang", ["hi", "mr"])
def test_buttons_and_rows_fit_the_limits(lang) -> None:
    for key, text in i18n.table(lang).items():
        if key.startswith(("button.", "list.")):
            assert len(text) <= MAX_BUTTON_TITLE, key
        if key.startswith("row.") and "{" not in text:
            assert len(text) <= MAX_ROW_TITLE, key


def test_fallback_to_english_for_unknown_language_and_key() -> None:
    assert i18n.t("button.talk_to_person", "xx") == "Talk to a person"
    assert i18n.t("button.talk_to_person", "hi") != "Talk to a person"
    assert i18n.t("line.expired", "mr") != cards.text_for("line.expired", "en")
    assert i18n.normalise("HI") == "hi" and i18n.normalise("fr") == "en" and i18n.normalise(None) == "en"


def test_cards_render_in_hindi_and_marathi_and_english_is_untouched(conn, make_renewal) -> None:
    base = make_renewal()
    english = cards.text_for("line.expired", "en")
    assert english == "That price is no longer held. Tap View policy details for today's prices."
    for lang in ("hi", "mr"):
        assert DEVANAGARI.search(cards.text_for("line.expired", lang))
        (card,) = cards.expired_price(lang) if isinstance(cards.expired_price(lang), list) else [cards.expired_price(lang)]
        validate(card)
    assert cards.language_of(base) == "en"
    assert "hinglish" in cards.languages()


def test_the_extra_cards_validate_in_hindi_and_marathi() -> None:
    for lang in ("hi", "mr"):
        (full,) = cards_more.remind_later_card(lang)
        validate(full)


def test_template_bodies_in_hindi(make_renewal) -> None:
    for lang in ("hi", "mr"):
        renewal = make_renewal(language=lang)
        for name in ("renewal_first", "renewal_followup", "renewal_last_week", "renewal_lapsed", "payment_received",
                     "policy_issued", "payment_failed", "person_followup"):
            message = templates.render(name, renewal)
            assert DEVANAGARI.search(message.text), (lang, name)
            assert "{" not in message.text
            validate(message)
        first = templates.render("renewal_first", renewal)
        assert "Rohan" in first.text and "DL3CAB1234" not in first.text   # the registration stays masked
        assert [b.id for b in first.buttons] == ["see_options", "remind_later", "not_my_car"]


def test_english_templates_are_byte_identical_without_a_choice(make_renewal) -> None:
    plain = make_renewal()
    explicit = make_renewal(language="en")
    for name in templates.TEMPLATE_NAMES:
        a, b = templates.render(name, plain), templates.render(name, explicit)
        assert a.model_dump() == b.model_dump()
    assert templates.render("renewal_first", plain).text.startswith("Hi Rohan, this is Ria")


def test_language_is_remembered(conn, make_renewal) -> None:
    renewal_id = make_renewal()["id"]
    assert i18n.get_language(conn, renewal_id) == "en"
    i18n.set_language(conn, renewal_id, "mr")
    assert i18n.get_language(conn, renewal_id) == "mr"
    assert row(conn, renewal_id)["language"] == "mr"
    with pytest.raises(ValueError):
        i18n.set_language(conn, renewal_id, "fr")


async def test_choose_language_card_and_tap(conn, make_renewal) -> None:
    renewal_id = make_renewal(state="reminded", reminders_sent=1)["id"]
    assert registry.is_registered("choose_language") and registry.is_registered("lang:hi")
    from tests.test_rr_engine_bugs_optout import offer_card

    offer_card(renewal_id, "choose_language", kind="buttons")  # RR-102: the button must be on the last card
    sent = await handle_inbound(renewal_id, tap("choose_language"), assistant=Stub())
    assert all(x in str(sent[0]) for x in ("lang:en", "lang:hi", "lang:mr"))
    sent = await handle_inbound(renewal_id, tap("lang:hi"), assistant=Stub())
    assert row(conn, renewal_id)["language"] == "hi"
    assert DEVANAGARI.search(sent[0]["body"]["text"])
    sent = await handle_inbound(renewal_id, tap("lang:en"), assistant=Stub())
    assert row(conn, renewal_id)["language"] == "en"
    assert "English" in sent[0]["body"]["text"]


def test_choose_language_card_validates() -> None:
    from app.engine import cards_lang
    for lang in ("en", "hi", "mr"):
        for message in cards_lang.choose_language_card(lang):
            validate(message)


def test_cis_hook_returns_none_without_an_insurer_file() -> None:
    assert i18n.cis_path("hi", "ANY_INSURER") is None
    i18n.register_cis("hi", "ANY_INSURER", "/files/placeholder.pdf")
    try:
        assert i18n.cis_path("hi", "ANY_INSURER") == "/files/placeholder.pdf"
        assert i18n.cis_path("mr", "ANY_INSURER") is None
    finally:
        i18n.unregister_cis("hi", "ANY_INSURER")


def test_devanagari_language_guess() -> None:
    from app.ai import language
    assert language.devanagari_language("मला नूतनीकरण करायचे आहे") == "mr"
    assert language.devanagari_language("मुझे नवीनीकरण करना है") == "hi"
    assert language.devanagari_language("hello") is None
    assert language.requested_language("please reply in Hindi") == "hi"
    assert language.requested_language("मराठी मध्ये बोला") == "mr"
    assert language.requested_language("what is zero dep") is None
    assert language.detect("मुझे नवीनीकरण करना है") == "hinglish"   # unchanged
