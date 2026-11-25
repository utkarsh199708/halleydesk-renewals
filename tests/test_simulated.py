"""The simulated assistant, the assistant factory and the truthful status (app/ai; PRD 4.6, 4.7, 11.6, FR-19 to FR-24, FR-60)."""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any

import pytest

import app.ai as ai
from app import clock
from app.ai import figures, render
from app.ai.language import detect
from app.ai.simulated import SimulatedAssistant
from app.models import AssistantReply, TurnContext

FEED = Path(__file__).resolve().parent.parent / "app" / "data" / "v2_renewals_due.json"
BANNED = re.compile(r"\b(best|recommended|top pick|should buy|guaranteed|last chance|hurry|only today)\b", re.I)


@pytest.fixture(autouse=True)
def _fresh_status():
    ai.reset_status()
    yield
    ai.reset_status()


@pytest.fixture
def rohan(make_renewal) -> dict[str, Any]:
    return make_renewal(state="engaged")


@pytest.fixture
def ananya(make_renewal) -> dict[str, Any]:
    """Ananya Deshpande's record from the demo feed: Tata Harrier, MH12AB1234, one claim in March 2026."""
    item = next(i for i in json.loads(FEED.read_text(encoding="utf-8"))["items"]
                if i["customer"]["full_name"] == "Ananya Deshpande")
    sections = {key: item[key] for key in ("renewal_id", "policy", "vehicle", "customer", "dealer", "kyc")}
    return make_renewal(record=sections, state="engaged")


def ask(conn: Any, renewal: dict[str, Any], text: str, language: str = "en",
        assistant: SimulatedAssistant | None = None) -> AssistantReply:
    ctx = TurnContext(renewal_id=renewal["id"], text=text, language=language, state=renewal["state"], now=clock.now(),
                      conn=conn)
    return asyncio.run((assistant or SimulatedAssistant()).reply(ctx))


def unsupported(reply: AssistantReply) -> list[str]:
    return figures.match(reply.text, figures.Ledger(reply.tool_calls)).unsupported


def snapshot(conn: Any) -> dict[str, list[dict[str, Any]]]:
    return {table: [dict(row) for row in conn.execute(f"SELECT * FROM {table} ORDER BY id")]
            for table in ("renewals", "payments", "policies")}


def premiums(conn: Any, renewal_id: int) -> list[Any]:
    rows = conn.execute("SELECT quotes FROM quote_sets WHERE renewal_id = ? ORDER BY id", (renewal_id,)).fetchall()
    return [[(q["insurer_code"], q["premium"]["total"]) for q in json.loads(row["quotes"])] for row in rows]


def result_of(reply: AssistantReply, name: str) -> dict[str, Any]:
    return next(call["result"] for call in reply.tool_calls if call["name"] == name)


# ------------------------------------------------------------------------------------------------ English acceptance


ENGLISH = ["why is SBI General cheaper, what do I lose?", "which one should I take?", "what is zero dep?",
           "why is it costlier than last year?"]


@pytest.mark.parametrize("text", ENGLISH)
def test_english_answers_are_grounded_and_use_no_banned_words(conn, rohan, text) -> None:
    reply = ask(conn, rohan, text)
    assert reply.answered_by == "simulated"
    assert reply.language == "en"
    assert reply.tool_calls, "the reply must come from tool calls"
    assert unsupported(reply) == []
    assert not BANNED.search(reply.text), reply.text
    assert detect(reply.text) == "en"
    if figures.extract_figures(reply.text):
        assert reply.sources
        assert all(set(source) == {"figure", "tool", "field"} for source in reply.sources)


def test_why_is_sbi_cheaper_compares_it_with_the_current_insurer(conn, rohan) -> None:
    reply = ask(conn, rohan, ENGLISH[0])
    facts = result_of(reply, "compare_quotes")
    sbi = next(o for o in facts["options"] if o["insurer_code"] == "SBI_GENERAL")
    assert "HDFC ERGO" in reply.text and "SBI General" in reply.text
    assert render.inr(sbi["difference_vs_current"]) in reply.text
    assert "workshop" in reply.text
    assert reply.show_options is True  # the owner named an insurer: the standard card follows
    assert reply.handoff_reason is None


def test_which_one_should_i_take_never_names_a_pick_and_mentions_the_workshop(conn, rohan) -> None:
    reply = ask(conn, rohan, ENGLISH[1])
    assert "can't pick for you" in reply.text
    assert "workshop" in reply.text and "Demo Motors Dwarka" in reply.text
    assert "The choice is yours" in reply.text
    assert "the same" in reply.text  # the cover is the same
    assert not re.search(r"\b(go with|i suggest|i would|you should|pick)\b(?! for you)", reply.text, re.I)


def test_what_is_zero_dep_gives_the_note_and_the_owners_figure(conn, rohan) -> None:
    reply = ask(conn, rohan, ENGLISH[2])
    note = result_of(reply, "explain_term")
    assert note["term"] == "zero_dep"
    assert reply.text.startswith(note["text"])
    assert render.inr(note["your_figure"]["price_before_gst"]) in reply.text


def test_why_costlier_states_the_price_change_lines(conn, rohan) -> None:
    reply = ask(conn, rohan, ENGLISH[3])
    change = result_of(reply, "explain_price_change")
    assert change["available"] is True
    assert render.inr(change["difference"]) in reply.text
    for line in change["lines"]:
        if line["change"]:
            assert render.inr(line["change"]) in reply.text
    assert "estimated from the sample rate card" in reply.text  # D-13: last year was generated


def test_why_costlier_with_no_figures_on_record_states_none(conn, make_renewal) -> None:
    renewal = make_renewal(state="engaged", policy={"insurer_code": "NOT_ON_PANEL"})
    reply = ask(conn, renewal, "why is it costlier than last year?")
    assert "don't have last year's figures" in reply.text
    assert figures.extract_figures(reply.text) == []


# ------------------------------------------------------------------------------------------------ Hinglish acceptance


def test_hinglish_price_question_states_the_lost_bonus_effect(conn, ananya) -> None:
    reply = ask(conn, ananya, "premium itna zyada kyun hai is baar?", language="hinglish")
    assert reply.language == "hinglish"
    assert detect(reply.text) == "hinglish"
    change = result_of(reply, "explain_price_change")
    bonus = next(line for line in change["lines"] if line["key"] == "ncb_discount")
    assert bonus["change"] > 0
    assert "No Claim Bonus" in reply.text
    assert render.inr(bonus["change"]) in reply.text
    assert "20%" in reply.text and "0%" in reply.text
    assert "March 2026" in reply.text
    assert reply.text.startswith("Ananya ji")
    assert unsupported(reply) == []
    assert not BANNED.search(reply.text)


def test_hinglish_price_and_term_question_answers_both(conn, ananya) -> None:
    reply = ask(conn, ananya, "premium itna zyada kyun hai is baar? aur zero dep kya hota hai?", language="hinglish")
    names = [call["name"] for call in reply.tool_calls]
    assert "explain_price_change" in names and "explain_term" in names
    assert "ghisai" in reply.text  # the Hinglish knowledge note
    assert unsupported(reply) == []


def test_english_after_hinglish_is_english(conn, ananya) -> None:
    ask(conn, ananya, "premium itna zyada kyun hai?", language="hinglish")
    reply = ask(conn, ananya, "ok show me all insurers", language="en")
    assert reply.language == "en" and detect(reply.text) == "en"
    assert reply.show_options is True


# ------------------------------------------------------------------------------------------------ handoffs


@pytest.mark.parametrize("text", ["my loan is closed, remove the bank name", "I want a higher insured value",
                                  "I had a claim last month"])
def test_policy_changes_and_an_unrecorded_claim_hand_off_and_change_no_price(conn, rohan, text) -> None:
    before_prices = ask(conn, rohan, "show me the prices").tool_calls
    before = snapshot(conn)
    stored = premiums(conn, rohan["id"])
    reply = ask(conn, rohan, text)
    assert reply.handoff_reason
    assert [c["name"] for c in reply.tool_calls if c["name"] == "request_person"] == ["request_person"]
    assert snapshot(conn) == before
    assert premiums(conn, rohan["id"]) == stored
    again = ask(conn, rohan, "show me the prices")
    assert result_of(again, "get_quotes")["quotes"] == next(
        c["result"] for c in before_prices if c["name"] == "get_quotes")["quotes"]
    assert unsupported(reply) == []


def test_a_claim_on_record_states_the_bonus_reset_without_a_handoff(conn, ananya) -> None:
    reply = ask(conn, ananya, "I had a claim in March")
    assert reply.handoff_reason is None
    assert "20%" in reply.text and "0%" in reply.text
    assert unsupported(reply) == []


def test_asking_for_a_person_hands_off(conn, rohan) -> None:
    reply = ask(conn, rohan, "can I talk to a person please")
    assert reply.handoff_reason == "owner asked for a person"
    assert reply.show_options is False


def test_a_second_failure_to_understand_hands_off(conn, rohan) -> None:
    assistant = SimulatedAssistant()
    first = ask(conn, rohan, "blah blah", assistant=assistant)
    assert first.handoff_reason is None
    assert first.text == render.NOT_UNDERSTOOD["en"]
    second = ask(conn, rohan, "qwerty zzz", assistant=assistant)
    assert second.handoff_reason == "the assistant did not understand twice in a row"


def test_an_understood_message_resets_the_failure_count(conn, rohan) -> None:
    assistant = SimulatedAssistant()
    ask(conn, rohan, "blah blah", assistant=assistant)
    ask(conn, rohan, "what is IDV?", assistant=assistant)
    assert ask(conn, rohan, "qwerty", assistant=assistant).handoff_reason is None


# ------------------------------------------------------------------------------------------------ the review of 26 Nov 2026


def at(make_renewal, state: str, **columns: Any) -> dict[str, Any]:
    return make_renewal(state=state, **columns)


@pytest.mark.parametrize("text", ["yes", "Yes!", "confirm", "Confirm please", "ok", "okay", "go ahead", "yes, proceed",
                                  "I confirm", "ok confirm", "haan", "theek hai, kar do"])
def test_a_go_ahead_on_the_summary_points_to_the_confirm_button(conn, make_renewal, text) -> None:
    """PRD 4.5: typing "confirm" does not create a link. It also must not look like confusion: the reply
    says which button confirms. It is understood, so it never counts towards "did not understand twice"."""
    renewal = at(make_renewal, "insurer_chosen")
    before = snapshot(conn)
    assistant = SimulatedAssistant()
    for _ in range(3):  # three in a row: still no handoff
        reply = ask(conn, renewal, text, assistant=assistant)
        assert "tap Confirm and pay on the summary above" in reply.text and "can't confirm from a typed message" in reply.text
        assert reply.handoff_reason is None and reply.show_options is False
        assert reply.text != render.NOT_UNDERSTOOD["en"]
    assert snapshot(conn) == before


def test_the_confirm_reply_names_the_chosen_insurer_and_its_premium(conn, make_renewal) -> None:
    from app.quotes import store

    renewal = at(make_renewal, "insurer_chosen")
    quote = next(q for q in store.current_quote_set(conn, renewal["id"]).quotes if q.insurer_code == "SBI_GENERAL")
    conn.execute("UPDATE renewals SET chosen_quote_id = ? WHERE id = ?", (quote.quote_id, renewal["id"]))
    reply = ask(conn, renewal, "confirm")
    assert f"for SBI General at {render.inr(quote.premium.total)}" in reply.text
    assert unsupported(reply) == []
    hinglish = ask(conn, renewal, "haan confirm kar do", language="hinglish")
    assert "Confirm aur pay" in hinglish.text and detect(hinglish.text) == "hinglish" and unsupported(hinglish) == []


@pytest.mark.parametrize(("state", "expect", "card"), [
    ("engaged", "The price card below shows your current insurer first", True),
    ("quotes_shown", "tap Choose next to the insurer you want", True),
    ("payment_pending", "Payment happens only on", False),
])
def test_a_go_ahead_is_answered_from_where_the_owner_is(conn, make_renewal, state, expect, card) -> None:
    renewal = at(make_renewal, state)
    before = snapshot(conn)
    reply = ask(conn, renewal, "yes")
    assert expect in reply.text and reply.show_options is card and reply.handoff_reason is None
    assert unsupported(reply) == [] and snapshot(conn) == before


@pytest.mark.parametrize("text", ["ok", "okay", "great"])
def test_a_bare_ok_before_the_summary_is_still_just_an_ok(conn, rohan, text) -> None:
    reply = ask(conn, rohan, text)
    assert reply.show_options is False and reply.handoff_reason is None and "welcome" in reply.text


def test_yes_then_confirm_no_longer_ends_with_a_person(conn, make_renewal) -> None:
    """The dead end of the review: "yes" was a miss, "confirm" the second miss, and the second miss hands off."""
    renewal = at(make_renewal, "insurer_chosen")
    assistant = SimulatedAssistant()
    replies = [ask(conn, renewal, text, assistant=assistant) for text in ("yes", "confirm")]
    assert [reply.handoff_reason for reply in replies] == [None, None]
    assert all("request_person" not in [call["name"] for call in reply.tool_calls] for reply in replies)


@pytest.mark.parametrize("text", ["ok show me all insurers", "show me all insurers", "can I see every insurer?",
                                  "send the full list of prices"])
def test_asking_for_all_insurers_points_to_the_see_all_row(conn, rohan, text) -> None:
    """The reply used to say "Here are the renewal prices from the 10 insurers" above a card with four rows."""
    reply = ask(conn, rohan, text)
    assert reply.show_options is True
    assert "from the 10 insurers" not in reply.text and "Here are the renewal prices from" not in reply.text
    assert "your current insurer first, then the three lowest premiums" in reply.text
    assert 'tap "See all 10 insurers"' in reply.text
    assert unsupported(reply) == []


def test_the_see_all_row_the_reply_names_is_the_one_on_the_card(conn, rohan) -> None:
    from app.engine import cards
    from app.quotes import compare, store

    quote_set = store.current_quote_set(conn, rohan["id"])
    shown = compare.shortlist(quote_set, "HDFC_ERGO")
    titles = {"en": [], "hinglish": []}
    for language in titles:
        titles[language] = [row.title for row in cards.option_rows(shown, quote_set, language)]
    assert "See all 10 insurers" in titles["en"] and "Sab 10 insurers dekhein" in titles["hinglish"]
    assert '"Sab 10 insurers dekhein"' in ask(conn, rohan, "saare insurers ke prices dikhao", language="hinglish").text


def test_the_options_reply_says_how_many_answered_when_some_did_not() -> None:
    text = render.options({"answered": 8, "panel_size": 10}, "en", asked_for_all=True)
    assert text.startswith("8 of 10 insurers returned a price") and "All of them" not in text


@pytest.mark.parametrize("text", ["Are you a real person?", "Am I talking to a bot or a real person?", "are you a robot",
                                  "is this a real person", "kya aap insaan ho?"])
def test_asked_whether_it_is_a_person_it_answers_and_does_not_hand_off(conn, rohan, text) -> None:
    """PRD 4.1 rule 4: it says it is an automated assistant when asked. It used to go silent instead."""
    language = "hinglish" if text.startswith("kya") else "en"
    reply = ask(conn, rohan, text, language=language)
    assert reply.handoff_reason is None
    assert ("automated assistant, not a person" in reply.text) or ("automated assistant, koi insaan nahi" in reply.text)


def test_not_wanting_a_person_is_not_a_request_for_one(conn, rohan) -> None:
    reply = ask(conn, rohan, "I do not want to talk to a person, just show prices")
    assert reply.handoff_reason is None and reply.show_options is True


@pytest.mark.parametrize(("text", "language", "expect"), [
    ("Do I need an agent to renew?", "en", "No, you don't need an agent or a visit"),
    ("do I have to go to the dealer for this?", "en", "No, you don't need an agent or a visit"),
    ("Is the agent commission included in the price?", "en", "it plays no part in what I show"),
    ("kya dealer ko commission milta hai?", "hinglish", "commission nahi hota"),
])
def test_two_questions_that_used_to_silence_the_assistant_are_answered(conn, rohan, text, language, expect) -> None:
    """They mention an agent, so they used to raise a handoff. Commission is a fact the assistant may not use
    (PRD section 5): it says it holds none and that the order is a fixed rule."""
    before = snapshot(conn)
    reply = ask(conn, rohan, text, language=language)
    assert expect in reply.text and detect(reply.text) == language
    assert reply.handoff_reason is None and reply.show_options is False
    assert unsupported(reply) == [] and not BANNED.search(reply.text) and snapshot(conn) == before


def test_all_insurers_in_hinglish_brings_the_card(conn, rohan) -> None:
    reply = ask(conn, rohan, "saare insurers dikhao", language="hinglish")
    assert reply.show_options is True and '"Sab 10 insurers dekhein"' in reply.text and detect(reply.text) == "hinglish"


# ------------------------------------------------------------------------------------------------ the two requests


@pytest.mark.parametrize("text", ["show me the prices", "what about Tata AIG?", "I'll take SBI General",
                                  "compare hdfc and bajaj", "Can I keep my current insurer?"])
def test_asking_for_prices_or_naming_an_insurer_asks_for_the_card(conn, rohan, text) -> None:
    reply = ask(conn, rohan, text)
    assert reply.show_options is True
    assert reply.handoff_reason is None
    assert unsupported(reply) == []


def test_typed_choice_selects_nothing(conn, rohan) -> None:
    before = snapshot(conn)
    reply = ask(conn, rohan, "I choose SBI General")
    assert "tap" in reply.text.lower()
    assert snapshot(conn) == before


@pytest.mark.parametrize("text", ["what is zero dep?", "which one should I take?", "thanks", "hello"])
def test_questions_do_not_ask_for_the_card(conn, rohan, text) -> None:
    assert ask(conn, rohan, text).show_options is False


# ------------------------------------------------------------------------------------------------ every intent, both languages


PROMPTS = [
    "show me all insurers", "which is cheapest?", "Can I keep my current insurer?", "I only want third party",
    "can you give a discount?", "The dealer quoted less", "is this a scam? who are you?", "hello", "thanks",
    "what is IDV", "what is ncb?", "what is roadside assistance", "compare SBI and HDFC", "what is the weather today",
    "I have paid", "show me Tata AIG", "why is HDFC ERGO more expensive than Bajaj?",
]
HINGLISH = [
    "sabse sasta kaunsa hai?", "kaunsa lena chahiye?", "zero dep kya hota hai?", "mujhe sirf third party chahiye",
    "discount milega kya?", "aap kaun ho?", "namaste", "shukriya", "prices dikhao", "idv kya hai?",
]


@pytest.mark.parametrize("text", PROMPTS)
def test_every_english_intent_is_grounded(conn, rohan, text) -> None:
    before = snapshot(conn)
    reply = ask(conn, rohan, text)
    assert unsupported(reply) == [], reply.text
    assert not BANNED.search(reply.text), reply.text
    assert reply.text != render.NOT_UNDERSTOOD["en"], text
    assert snapshot(conn) == before  # rule R-1: no renewal, payment or policy changes


@pytest.mark.parametrize("text", HINGLISH)
def test_every_hinglish_intent_is_grounded_and_in_hinglish(conn, ananya, text) -> None:
    reply = ask(conn, ananya, text, language="hinglish")
    assert reply.language == "hinglish"
    assert unsupported(reply) == [], reply.text
    assert not BANNED.search(reply.text), reply.text
    assert reply.text != render.NOT_UNDERSTOOD["hinglish"], text


def test_third_party_states_what_is_no_longer_covered(conn, rohan) -> None:
    reply = ask(conn, rohan, "I only want third party")
    assert "own car" in reply.text and "theft" in reply.text
    tp = result_of(reply, "get_quotes")
    assert tp["cover_type"] == "third_party"


def test_discount_offers_the_real_levers(conn, rohan) -> None:
    reply = ask(conn, rohan, "can you give a discount?")
    assert reply.text.startswith("I can't give a discount")
    assert "without zero depreciation" in reply.text


def test_who_are_you_says_it_is_automated_and_never_asks_for_card_details(conn, rohan) -> None:
    reply = ask(conn, rohan, "Is this a scam?")
    assert "automated" in reply.text and "not a person" in reply.text
    assert "OTP" in reply.text and "Demo Motors Dwarka" in reply.text


def test_the_assistant_opens_its_own_connection_when_none_is_given(conn, rohan) -> None:
    ctx = TurnContext(renewal_id=rohan["id"], text="what is IDV?", language="en", state="engaged", now=clock.now())
    reply = asyncio.run(SimulatedAssistant().reply(ctx))
    assert reply.tool_calls and unsupported(reply) == []


# ------------------------------------------------------------------------------------------------ the templates


def test_no_template_constant_uses_a_banned_word() -> None:
    source = Path(render.__file__).read_text(encoding="utf-8")
    body = source.split("BANNED_WORDS = ", 1)[1].split("\n", 1)[1]  # skip the line that lists them
    assert not BANNED.search(body)


def test_inr_uses_indian_grouping() -> None:
    assert render.inr(750000) == "₹7,50,000"
    assert render.inr(14210) == "₹14,210"
    assert render.inr(-560) == "₹560"
    assert render.inr(12000000) == "₹1,20,00,000"


# ------------------------------------------------------------------------------------------------ factory and status


def test_no_key_gives_the_simulated_assistant() -> None:
    assistant = ai.get_assistant()
    assert isinstance(assistant, SimulatedAssistant)
    assert ai.assistant_status()["mode"] == "simulated"
    assert ai.assistant_status()["reason"] == "no key"


def test_renewals_llm_simulated_wins_over_a_key(monkeypatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-placeholder")
    monkeypatch.setenv("RENEWALS_LLM", "simulated")
    assert isinstance(ai.get_assistant(), SimulatedAssistant)
    assert ai.assistant_status() == {"mode": "simulated", "last": None, "reason": "RENEWALS_LLM=simulated",
                                     "replies": 0, "fallbacks": 0}


def test_a_key_without_the_claude_module_still_gives_the_simulated_assistant(monkeypatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-placeholder")
    monkeypatch.setattr(ai, "_agent_available", lambda: False)
    assert isinstance(ai.get_assistant(), SimulatedAssistant)
    assert ai.assistant_status()["mode"] == "simulated"


def test_a_key_and_the_claude_module_give_the_claude_assistant(monkeypatch) -> None:
    import sys
    import types

    fake = types.ModuleType("app.ai.agent")

    class ClaudeAssistant:  # stands in for RR-12's class
        pass

    fake.ClaudeAssistant = ClaudeAssistant
    monkeypatch.setitem(sys.modules, "app.ai.agent", fake)
    monkeypatch.setattr(ai, "_agent_available", lambda: True)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-placeholder")
    assert isinstance(ai.get_assistant(), ClaudeAssistant)
    assert ai.assistant_status()["mode"] == "claude"
    assert ai.assistant_status()["reason"] is None


def test_record_outcome_is_reflected_in_the_status() -> None:
    ai.record_outcome("fallback", "timeout")
    status = ai.assistant_status()
    assert status["mode"] == "simulated"
    assert (status["last"], status["reason"], status["replies"], status["fallbacks"]) == ("fallback", "timeout", 1, 1)
    ai.record_outcome("ok")
    status = ai.assistant_status()
    assert (status["last"], status["replies"], status["fallbacks"]) == ("ok", 2, 1)
    assert status["reason"] != "timeout"
    ai.record_outcome("blocked")
    assert ai.assistant_status()["last"] == "blocked"
    assert ai.assistant_status()["fallbacks"] == 2
    with pytest.raises(ValueError):
        ai.record_outcome("great")


def test_healthz_shows_the_recorded_outcome(client) -> None:
    ai.record_outcome("fallback", "timeout")
    body = client.get("/healthz").json()
    assert body["assistant"]["last"] == "fallback"
    assert body["assistant"]["reason"] == "timeout"
