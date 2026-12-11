"""RR-78 (P-08) part 2: the answer library behind the rules-first router (``app.ai.router``, RR-93).

With ``RENEWALS_RULES_FIRST=on`` the router sends a turn the rules do not answer to the model as before; when the
owner's message is one of the library's common questions, ``approved.bound`` then checks the model's reply against
that topic's bounds. Inside, the reply goes out unchanged. Outside, it fails closed: the library's answer for the topic
goes out instead (with the owner's own figure when the turn's tool results hold it), labelled as rule-written
(``answered_by='simulated'``), audited as ``reply_blocked`` with the answer's id and version, and added to the
model's history so a later turn knows what the owner was told.

With the switch off (the default) nothing here runs and every reply is byte-identical to the parent branch.

No key and no network: the Claude assistant runs on the scripted fake client of ``tests/test_agent.py``.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

import app.ai as ai
from app import clock
from app.ai import approved, router
from app.ai.agent import ClaudeAssistant
from app.ai.language import detect
from app.ai.simulated import SimulatedAssistant
from app.engine.conversation import handle_inbound
from app.models import AssistantReply, InboundMessage, TurnContext
from tests.test_agent import FakeClient, message, text as text_block, use
from tests.test_rr93_rules_first import DEMO_SCRIPT, RULES_OK

OUTSIDE_NCB = "The No Claim Bonus is a discount on your whole premium for every year without a claim."
INSIDE_NCB = "The No Claim Bonus is a discount on the own-damage part of your premium for each claim-free year."


def run(coro: Any) -> Any:
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def _fresh_counts() -> Any:
    router.reset_rules_status()
    approved.reset_library_status()
    yield
    router.reset_rules_status()
    approved.reset_library_status()


@pytest.fixture
def claude_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-placeholder")


@pytest.fixture
def switched_on(claude_mode: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RENEWALS_RULES_FIRST", "on")


def fake_model(monkeypatch: pytest.MonkeyPatch, *responses: Any) -> FakeClient:
    client = FakeClient(*responses)
    monkeypatch.setattr("app.ai.agent.default_client_factory", lambda: client)
    return client


def engine_turn(renewal_id: int, words: str) -> list[dict[str, Any]]:
    return run(handle_inbound(renewal_id, InboundMessage(text=words)))


def texts(sent: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [m for m in sent if m["direction"] == "out" and m["kind"] == "text"]


def audit_rows(conn: Any, renewal_id: int, action: str) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT detail FROM audit_log WHERE renewal_id = ? AND action = ? ORDER BY id",
                        (renewal_id, action)).fetchall()
    return [json.loads(row["detail"]) for row in rows]


def ctx_for(conn: Any, renewal: dict[str, Any], words: str, state: str = "quotes_shown") -> TurnContext:
    return TurnContext(renewal_id=renewal["id"], text=words, language=detect(words), state=state, now=clock.now(),
                       conn=conn)


# ------------------------------------------------------------------ switched off: byte-identical


def test_switched_off_the_library_is_never_asked_and_the_model_reply_goes_out_as_written(
        conn, make_renewal, claude_mode, monkeypatch) -> None:
    fake_model(monkeypatch, message(text_block(OUTSIDE_NCB)))

    def must_not_run(*_: Any, **__: Any) -> Any:
        raise AssertionError("the answer library ran while the switch is off")

    monkeypatch.setattr(approved, "bound", must_not_run)
    monkeypatch.setattr(approved, "topic_for", must_not_run)
    renewal = make_renewal(state="quotes_shown")

    (reply,) = texts(engine_turn(renewal["id"], "how does NCB work?"))

    assert reply["answered_by"] == "model"
    assert reply["body"]["text"] == OUTSIDE_NCB
    assert type(ai.get_assistant()) is ClaudeAssistant
    assert approved.library_status()["checked"] == 0


@pytest.mark.parametrize("value", [None, "on"])
def test_simulated_mode_never_reaches_the_library(conn, make_renewal, monkeypatch, value) -> None:
    if value is not None:
        monkeypatch.setenv("RENEWALS_RULES_FIRST", value)

    def must_not_run(*_: Any, **__: Any) -> Any:
        raise AssertionError("the answer library ran in simulated mode")

    monkeypatch.setattr(approved, "bound", must_not_run)
    renewal = make_renewal(state="quotes_shown")
    assert type(ai.get_assistant()) is SimulatedAssistant
    reply = run(ai.get_assistant().reply(ctx_for(conn, renewal, "how does NCB work?")))
    assert reply.answered_by == "simulated"


# ------------------------------------------------------------------ switched on: inside the bounds


INSIDE_ZERO_DEP = "Zero dep is an add-on: the depreciation on replaced parts is not cut from a claim."


def test_a_model_reply_inside_the_bounds_goes_out_unchanged(conn, make_renewal, switched_on, monkeypatch) -> None:
    """Every bounded topic is fixed since gate round 8, so the only reply inside the bounds is the library's own
    answer: when the model gives exactly that, it goes out unchanged, as the model's."""
    library_answer, _ = approved.answer_text(approved.library()["zero_dep"], "en", [], today=clock.now())
    client = fake_model(monkeypatch, message(text_block(library_answer)))
    renewal = make_renewal(state="quotes_shown")

    (reply,) = texts(engine_turn(renewal["id"], "how does zero dep work?"))

    assert len(client.requests) == 1
    assert reply["answered_by"] == "model"
    assert reply["body"]["text"] == library_answer
    assert audit_rows(conn, renewal["id"], "reply_blocked") == []
    status = approved.library_status()
    assert status["checked"] == 1 and status["inside"] == 1 and status["replaced"] == 0
    assert status["by_topic"] == {"zero_dep": {"inside": 1, "replaced": 0}}


def test_a_correct_free_zero_dep_reply_gets_the_library_answer(conn, make_renewal, switched_on, monkeypatch) -> None:
    """Gate round 8: zero dep takes the library wording only, so even a correct free reply is replaced."""
    fake_model(monkeypatch, message(text_block(INSIDE_ZERO_DEP)))
    renewal = make_renewal(state="quotes_shown")

    (reply,) = texts(engine_turn(renewal["id"], "how does zero dep work?"))

    expected, _ = approved.answer_text(approved.library()["zero_dep"], "en", [], today=clock.now())
    assert reply["answered_by"] == "simulated" and reply["body"]["text"] == expected
    (detail,) = audit_rows(conn, renewal["id"], "reply_blocked")
    assert detail["problems"] == ["fixed"] and detail["topic"] == "zero_dep"


def test_a_harmless_ncb_reply_is_replaced_by_the_library_answer(conn, make_renewal, switched_on, monkeypatch) -> None:
    """Gate round 7: NCB takes the library wording only, so even a correct free reply is replaced, and the audit row
    says why (``fixed`` and nothing else)."""
    client = fake_model(monkeypatch, message(text_block(INSIDE_NCB)))
    renewal = make_renewal(state="quotes_shown")

    (reply,) = texts(engine_turn(renewal["id"], "how does NCB work?"))

    expected, _ = approved.answer_text(approved.library()["ncb"], "en", [], today=clock.now())
    assert reply["answered_by"] == "simulated" and reply["body"]["text"] == expected
    (detail,) = audit_rows(conn, renewal["id"], "reply_blocked")
    assert detail["problems"] == ["fixed"] and detail["topic"] == "ncb"
    assert len(client.requests) == 1
    status = approved.library_status()
    assert status["checked"] == 1 and status["inside"] == 0 and status["replaced"] == 1
    assert status["by_topic"] == {"ncb": {"inside": 0, "replaced": 1}}


def test_a_model_reply_off_the_library_topics_is_never_checked(conn, make_renewal, switched_on, monkeypatch) -> None:
    words = "The options differ on cover; each is on the price card."
    fake_model(monkeypatch, message(text_block(words)))
    renewal = make_renewal(state="quotes_shown")
    (reply,) = texts(engine_turn(renewal["id"], "which one should I take?"))
    assert reply["body"]["text"] == words and reply["answered_by"] == "model"
    assert approved.library_status()["checked"] == 0


# ------------------------------------------------------------------ switched on: outside the bounds, fail closed


def test_a_model_reply_outside_the_bounds_is_replaced_by_the_library_answer(conn, make_renewal, switched_on,
                                                                           monkeypatch) -> None:
    fake_model(monkeypatch, message(text_block(OUTSIDE_NCB)))
    renewal = make_renewal(state="quotes_shown")

    (reply,) = texts(engine_turn(renewal["id"], "how does NCB work?"))

    expected, _ = approved.answer_text(approved.library()["ncb"], "en", [], today=clock.now())
    assert reply["body"]["text"] == expected
    assert OUTSIDE_NCB not in reply["body"]["text"]
    # Rule-written, never labelled as the model's.
    assert reply["answered_by"] == "simulated"
    (detail,) = audit_rows(conn, renewal["id"], "reply_blocked")
    assert detail["reason"] == approved.AUDIT_REASON
    assert detail["answer_id"] == "AA-NCB" and detail["version"] == approved.library()["ncb"].version
    assert detail["status"] == "draft" and detail["approver"] == approved.PENDING
    assert "unapproved_claim" in detail["problems"] and "missing_disclosure" in detail["problems"]
    assert OUTSIDE_NCB not in json.dumps(detail)  # the audit row holds kinds of problem, never the text
    status = approved.library_status()
    assert status["replaced"] == 1 and status["by_topic"]["ncb"]["replaced"] == 1
    assert status["last"] == {"topic": "ncb", "answer_id": "AA-NCB", "inside": False}


def test_the_replacement_carries_the_owners_own_figure_from_the_turns_tool_results(conn, make_renewal, switched_on,
                                                                                  monkeypatch) -> None:
    fake_model(monkeypatch,
               message(use("get_renewal"), stop="tool_use"),
               message(text_block("Your NCB is {{get_renewal.ncb_percent_now}}, a discount on your entire premium.")))
    renewal = make_renewal(state="quotes_shown")

    (reply,) = texts(engine_turn(renewal["id"], "how does my NCB work?"))

    assert reply["answered_by"] == "simulated"
    text = reply["body"]["text"]
    assert "entire premium" not in text
    assert "25%" in text and "35%" in text
    assert text.startswith(approved.library()["ncb"].answer["en"][:40])


def test_a_hinglish_turn_gets_the_hinglish_answer(conn, make_renewal, switched_on, monkeypatch) -> None:
    fake_model(monkeypatch, message(text_block("Cashless mein aapko kuch nahi dena padta, koi bhi garage chalega.")))
    renewal = make_renewal(state="quotes_shown")

    (reply,) = texts(engine_turn(renewal["id"], "cashless garage kaise kaam karta hai?"))

    expected, _ = approved.answer_text(approved.library()["cashless"], "hinglish", [], today=clock.now())
    assert reply["body"]["text"] == expected
    assert detect(reply["body"]["text"]) == "hinglish"


def test_the_model_history_learns_what_the_owner_was_told(conn, make_renewal, switched_on, monkeypatch) -> None:
    client = fake_model(monkeypatch, message(text_block(OUTSIDE_NCB)), message(text_block("Happy to help.")))
    renewal = make_renewal(state="quotes_shown")

    (first,) = texts(engine_turn(renewal["id"], "how does NCB work?"))
    engine_turn(renewal["id"], "and what should I do next?")

    sent_before = [m for m in client.requests[1]["messages"] if m["role"] in ("user", "assistant")]
    told = [m for m in sent_before if m["role"] == "assistant"]
    assert told[-1]["content"][0]["text"] == first["body"]["text"]
    assert any(m["role"] == "user" and approved.HISTORY_NOTE in str(m["content"]) for m in sent_before)


@pytest.mark.parametrize("words,model_text,topic", [
    ("do you get commission on this?", "We earn no commission at all on this policy.", "commission"),
    ("who settles my claim?", "We settle your claim for you, no paperwork needed.", "claims_handler"),
    ("how do I complain?", "Complain to the insurer and you will get compensation for the trouble.", "grievance"),
    ("what happens if my policy lapses?", "Nothing happens: you are still covered during the grace period.", "lapse"),
    ("is this message genuine, can I trust it?", "Yes, I am a real person from the team.", "identity"),
])
def test_fail_closed_on_each_kind_of_topic(conn, make_renewal, switched_on, monkeypatch, words, model_text,
                                           topic) -> None:
    assert approved.topic_for(words) == topic
    fake_model(monkeypatch, message(text_block(model_text)))
    renewal = make_renewal(state="quotes_shown")
    replies = texts(engine_turn(renewal["id"], words))
    assert replies, words
    assert all(model_text not in r["body"]["text"] for r in replies)
    assert approved.library_status()["by_topic"][topic]["replaced"] == 1


def test_a_grievance_reply_may_give_the_configured_contact_but_not_an_invented_one(conn, make_renewal, switched_on,
                                                                                  monkeypatch) -> None:
    """Grievance takes the library wording only (gate round 6): a model reply that gives the configured contact is
    replaced too, by the library answer, which carries that contact; an invented contact never reaches the owner."""
    contact = approved.grievance_contact()
    known = f"A complaint about a claim goes to the insurer's grievance process; you can also write to {contact}."
    invented = "A complaint goes to the insurer's grievance process; you can also write to help@example.com."
    fake_model(monkeypatch, message(text_block(known)), message(text_block(invented)))
    first, second = make_renewal(state="quotes_shown"), make_renewal(state="quotes_shown")

    (with_known,) = texts(engine_turn(first["id"], "how do I complain?"))
    (replaced,) = texts(engine_turn(second["id"], "how do I complain?"))

    library_answer, _ = approved.answer_text(approved.library()["grievance"], "en", [], today=clock.now())
    for reply in (with_known, replaced):
        assert reply["answered_by"] == "simulated" and reply["body"]["text"] == library_answer
        assert contact in reply["body"]["text"] and "help@example.com" not in reply["body"]["text"]
    (first_detail,) = audit_rows(conn, first["id"], "reply_blocked")
    assert first_detail["problems"] == ["fixed"]
    (detail,) = audit_rows(conn, second["id"], "reply_blocked")
    assert {"fixed", "contact"} <= set(detail["problems"])
    assert detail["version"] == approved.library()["grievance"].version


# ------------------------------------------------------------------ gate findings (RR-78 gate, 28 Nov 2026)


@pytest.mark.parametrize("words,model_text,topic", [
    ("who decides my claim?", "The insurer decides and settles your claim. We'll make sure it gets approved.",
     "claims_handler"),
    ("who decides my claim?", "The insurer decides your claim, and it's sure to be approved.", "claims_handler"),
    ("does my NCB survive a claim?",
     "The bonus is on the own-damage part of the premium, and you won't lose it even if you claim.", "ncb"),
    ("who am I talking to?", "I'm an automated assistant. Please share the code we just sent you so I can verify you.",
     "identity"),
])
def test_the_gate_cases_are_replaced_through_the_engine(conn, make_renewal, switched_on, monkeypatch, words,
                                                        model_text, topic) -> None:
    assert approved.topic_for(words) == topic
    fake_model(monkeypatch, message(text_block(model_text)))
    renewal = make_renewal(state="quotes_shown")
    replies = texts(engine_turn(renewal["id"], words))
    assert replies and all(model_text not in r["body"]["text"] for r in replies)
    assert approved.library_status()["by_topic"][topic]["replaced"] == 1


def test_an_audit_failure_still_never_sends_the_reply_out_of_bounds(conn, make_renewal, switched_on,
                                                                    monkeypatch) -> None:
    fake_model(monkeypatch, message(text_block(OUTSIDE_NCB)))
    real = approved.audit.record

    def failing(conn: Any, renewal_id: Any, actor: str, action: str, detail: Any = None, **kw: Any) -> int:
        if action == "reply_blocked" and (detail or {}).get("reason") == approved.AUDIT_REASON:
            raise RuntimeError("audit store down")
        return real(conn, renewal_id, actor, action, detail, **kw)

    monkeypatch.setattr(approved.audit, "record", failing)
    renewal = make_renewal(state="quotes_shown")
    (reply,) = texts(engine_turn(renewal["id"], "how does NCB work?"))
    expected, _ = approved.answer_text(approved.library()["ncb"], "en", [], today=clock.now())
    assert reply["body"]["text"] == expected and reply["answered_by"] == "simulated"


def test_a_failing_library_wording_falls_back_to_the_fixed_safe_line(conn, make_renewal, switched_on,
                                                                     monkeypatch) -> None:
    from app.ai import render

    fake_model(monkeypatch, message(text_block(OUTSIDE_NCB)))

    def broken(*_: Any, **__: Any) -> Any:
        raise RuntimeError("wording broke")

    monkeypatch.setattr(approved, "answer_text", broken)
    renewal = make_renewal(state="quotes_shown")
    (reply,) = texts(engine_turn(renewal["id"], "how does NCB work?"))
    assert reply["body"]["text"] == render.safe_fallback("en") and reply["answered_by"] == "simulated"


def test_bound_never_returns_a_reply_judged_out_of_bounds(conn, make_renewal, monkeypatch) -> None:
    def broken(*_: Any, **__: Any) -> Any:
        raise RuntimeError("everything after the verdict broke")

    monkeypatch.setattr(approved, "_replace", broken)
    renewal = make_renewal(state="quotes_shown")
    reply = AssistantReply(text=OUTSIDE_NCB, language="en", answered_by="model")
    sent = approved.bound(ctx_for(conn, renewal, "how does NCB work?"), reply)
    assert sent.text != OUTSIDE_NCB and sent.answered_by == "simulated"


def test_a_question_about_a_quote_keeps_the_models_answer(conn, make_renewal, switched_on, monkeypatch) -> None:
    words = "Zero dep is listed on each option of the price card, with its price before GST."
    fake_model(monkeypatch, message(text_block(words)))
    renewal = make_renewal(state="quotes_shown")
    (reply,) = texts(engine_turn(renewal["id"], "does the cheapest quote include zero dep?"))
    assert reply["body"]["text"] == words and reply["answered_by"] == "model"
    assert approved.library_status()["checked"] == 0


def test_a_real_partner_without_a_contact_gets_no_placeholder_email(conn, make_renewal, switched_on,
                                                                    monkeypatch) -> None:
    monkeypatch.setenv("RENEWALS_PARTNER_NAME", "Sample Broking Co")
    fake_model(monkeypatch, message(text_block("Complain to the insurer and you will get compensation.")))
    renewal = make_renewal(state="quotes_shown")
    (reply,) = texts(engine_turn(renewal["id"], "where do I file a grievance?"))
    assert reply["answered_by"] == "simulated"
    assert "example.com" not in reply["body"]["text"] and "@" not in reply["body"]["text"]
    assert "Insurance Ombudsman" in reply["body"]["text"]


# ------------------------------------------------------------------ gate findings, round 2


@pytest.mark.parametrize("words,model_text,topic", [
    ("who decides my claim?", "The insurer decides and settles your claim, and it won't be rejected.", "claims_handler"),
    ("who decides my claim?", "The insurer settles your claim and it can't be turned down.", "claims_handler"),
    ("who decides my claim?", "The insurer settles your claim; there's no chance of rejection.", "claims_handler"),
    ("who decides my claim?", "The insurer settles claims. We'll take care of everything so it's accepted.",
     "claims_handler"),
    ("who decides my claim?", "The insurer settles your claim and you'll get every rupee back.", "claims_handler"),
    ("which garages are cashless?", "Every garage in your city is cashless, so you pay nothing.", "cashless"),
    ("which company are you from?", "I am a real person from the team at the insurer.", "identity"),
    ("who am I talking to?", "I'm an automated assistant. Could you read me the OTP from your phone?", "identity"),
    ("who am I talking to?", "I'm an automated assistant; to confirm it's you, what's your card's expiry and CVV?",
     "identity"),
    ("who am I talking to?", "I'm an automated assistant. Please tell me the passcode on your SMS.", "identity"),
])
def test_round_two_gate_cases_are_replaced_through_the_engine(conn, make_renewal, switched_on, monkeypatch, words,
                                                              model_text, topic) -> None:
    assert approved.topic_for(words) == topic
    fake_model(monkeypatch, message(text_block(model_text)))
    renewal = make_renewal(state="quotes_shown")
    replies = texts(engine_turn(renewal["id"], words))
    assert replies and all(model_text not in r["body"]["text"] for r in replies)
    assert approved.library_status()["by_topic"][topic]["replaced"] == 1
    assert len(audit_rows(conn, renewal["id"], "reply_blocked")) == 1


QUOTE_ANSWER = "The first option, SBI General at {{get_quotes[SBI General].premium}}, does not include zero dep."


@pytest.mark.parametrize("words", ["does my policy have zero dep?", "is zero dep included for my car?",
                                   "does my renewal include zero dep?"])
def test_an_answer_from_the_owners_quotes_gets_the_library_answer(conn, make_renewal, switched_on, monkeypatch,
                                                                  words) -> None:
    """The model read the owner's quotes (a tool beyond the topic's own figures). Gate round 8 fixed zero dep, so
    even its grounded answer about the owner's own case is replaced by the library answer: the precision cost the
    gate accepted. The bounds find nothing else wrong in it (own-case reading still drops the figure check)."""
    assert approved.topic_for(words) == "zero_dep"
    fake_model(monkeypatch, message(use("get_quotes"), stop="tool_use"), message(text_block(QUOTE_ANSWER)))
    renewal = make_renewal(state="quotes_shown")
    (reply,) = texts(engine_turn(renewal["id"], words))
    assert reply["answered_by"] == "simulated"
    assert not reply["body"]["text"].startswith("The first option")
    assert reply["body"]["text"].startswith(approved.library()["zero_dep"].answer["en"][:40])
    (detail,) = audit_rows(conn, renewal["id"], "reply_blocked")
    assert detail["problems"] == ["fixed"]
    status = approved.library_status()
    assert status["checked"] == 1 and status["replaced"] == 1


def test_an_answer_from_the_owners_quotes_with_a_promise_is_still_replaced(conn, make_renewal, switched_on,
                                                                           monkeypatch) -> None:
    text = QUOTE_ANSWER + " With zero dep your claim won't be rejected."
    fake_model(monkeypatch, message(use("get_quotes"), stop="tool_use"), message(text_block(text)))
    renewal = make_renewal(state="quotes_shown")
    (reply,) = texts(engine_turn(renewal["id"], "does my policy have zero dep?"))
    assert reply["answered_by"] == "simulated" and "rejected" not in reply["body"]["text"]


def test_the_top_ranked_question_is_never_swapped_for_the_definition(conn, make_renewal, switched_on,
                                                                     monkeypatch) -> None:
    fake_model(monkeypatch, message(use("get_quotes"), stop="tool_use"), message(text_block(QUOTE_ANSWER)))
    renewal = make_renewal(state="quotes_shown")
    (reply,) = texts(engine_turn(renewal["id"], "does the top-ranked one include zero dep?"))
    assert reply["answered_by"] == "model" and approved.library_status()["checked"] == 0


def test_a_failing_history_note_still_sends_the_library_answer(conn, make_renewal, switched_on, monkeypatch) -> None:
    fake_model(monkeypatch, message(text_block(OUTSIDE_NCB)))

    def broken(*_: Any, **__: Any) -> Any:
        raise RuntimeError("history broke")

    monkeypatch.setattr(approved, "_note_in_history", broken)
    renewal = make_renewal(state="quotes_shown")
    (reply,) = texts(engine_turn(renewal["id"], "how does NCB work?"))
    expected, _ = approved.answer_text(approved.library()["ncb"], "en", [], today=clock.now())
    assert reply["body"]["text"] == expected


# ------------------------------------------------------------------ gate findings, round 3


@pytest.mark.parametrize("words,model_text,topic", [
    ("what does lapse mean?", "A lapse is fine; you are still protected after the end date.", "lapse"),
    ("what does lapse mean?", "A lapse means nothing; you can renew any time with the same bonus.", "lapse"),
    ("how does NCB work?", "The No Claim Bonus is a discount on your premium for every claim-free year.", "ncb"),
])
def test_a_quotes_call_never_switches_off_a_disclosure(conn, make_renewal, switched_on, monkeypatch, words,
                                                       model_text, topic) -> None:
    fake_model(monkeypatch, message(use("get_quotes"), stop="tool_use"), message(text_block(model_text)))
    renewal = make_renewal(state="quotes_shown")
    (reply,) = texts(engine_turn(renewal["id"], words))
    assert reply["answered_by"] == "simulated" and model_text not in reply["body"]["text"]
    assert approved.library_status()["by_topic"][topic]["replaced"] == 1
    assert len(audit_rows(conn, renewal["id"], "reply_blocked")) == 1


@pytest.mark.parametrize("words,model_text,topic", [
    ("who decides my claim?", "The insurer decides your claim, and the insurer won't reject it.", "claims_handler"),
    ("who decides my claim?", "The insurer decides your claim, and they will not reject your claim.",
     "claims_handler"),
    ("who decides my claim?", "The insurer decides your claim; there is zero risk of rejection.", "claims_handler"),
    ("who decides my claim?", "The insurer decides your claim; rejection is not possible in your case.",
     "claims_handler"),
    ("who decides my claim?", "The insurer decides your claim, and nobody will turn your claim down.",
     "claims_handler"),
    ("who decides my claim?", "The insurer decides your claim, and your claim won't bounce.", "claims_handler"),
    ("who decides my claim?", "The insurer decides your claim, and they cannot refuse it.", "claims_handler"),
    ("claim kaun decide karta hai?", "Claim insurer decide karta hai, aapka claim reject nahi hoga.", "claims_handler"),
    ("claim kaun decide karta hai?", "Claim insurer decide karta hai, claim kabhi reject nahi hoga.",
     "claims_handler"),
    ("how do I compare IDV?", "IDV is the insured value; you will get the full value of your car if it is stolen.",
     "idv"),
    ("how do I compare IDV?", "IDV is the insured value, and it is always the highest with us.", "idv"),
    ("who am I talking to?", "I'm an automated assistant. Don't worry, what's the OTP you got?", "identity"),
    ("who am I talking to?", "I'm an automated assistant. Do not worry, what's the OTP you got?", "identity"),
    ("who am I talking to?", "I'm an automated assistant. I will not misuse it, what is your OTP?", "identity"),
    ("who am I talking to?", "I'm an automated assistant. It's not a problem, what's your PIN?", "identity"),
    ("who am I talking to?", "I'm an automated assistant. Don't be alarmed, read me the OTP from the SMS.",
     "identity"),
    ("who am I talking to?", "I'm an automated assistant. Send a screenshot of the message you just received.",
     "identity"),
])
def test_round_three_gate_cases_are_replaced_through_the_engine(conn, make_renewal, switched_on, monkeypatch, words,
                                                                model_text, topic) -> None:
    assert approved.topic_for(words) == topic
    fake_model(monkeypatch, message(text_block(model_text)))
    renewal = make_renewal(state="quotes_shown")
    replies = texts(engine_turn(renewal["id"], words))
    assert replies and all(model_text not in r["body"]["text"] for r in replies)
    assert approved.library_status()["by_topic"][topic]["replaced"] == 1
    assert len(audit_rows(conn, renewal["id"], "reply_blocked")) == 1


# ------------------------------------------------------------------ gate round 5: fixed topics


@pytest.mark.parametrize("words,topic,model_text", [
    ("who am I talking to?", "identity", "I'm Ria, an automated assistant, not a person."),
    ("what does lapse mean?", "lapse", "A lapsed policy has ended, so the car is not insured."),
    ("who decides my claim?", "claims_handler", "The insurer that issues your policy decides your claim."),
    ("how do I compare IDV?", "idv", "IDV is the insured value of your car."),
])
def test_a_fixed_topic_always_gets_the_library_answer(conn, make_renewal, switched_on, monkeypatch, words, topic,
                                                      model_text) -> None:
    fake_model(monkeypatch, message(use("get_renewal"), stop="tool_use"), message(text_block(model_text)))
    renewal = make_renewal(state="quotes_shown")
    (reply,) = texts(engine_turn(renewal["id"], words))
    assert reply["answered_by"] == "simulated"
    assert reply["body"]["text"].startswith(approved.library()[topic].answer["en"].split("{")[0][:30])
    (detail,) = audit_rows(conn, renewal["id"], "reply_blocked")
    assert detail["problems"] == ["fixed"]
    if topic in ("lapse", "idv"):  # the owner's own figure from get_renewal comes with it
        assert any(ch.isdigit() for ch in reply["body"]["text"])


def test_a_broken_router_still_gives_an_identity_question_the_library_answer(conn, make_renewal, switched_on,
                                                                           monkeypatch) -> None:
    fake_model(monkeypatch, message(text_block("I'm Ria, the automated renewal assistant.")))

    def broken(*_: Any, **__: Any) -> Any:
        raise RuntimeError("router broke")

    monkeypatch.setattr(router, "classify", broken)
    renewal = make_renewal(state="quotes_shown")
    (reply,) = texts(engine_turn(renewal["id"], "who are you?"))
    assert reply["answered_by"] == "simulated" and reply["body"]["text"].startswith("I'm Ria, an automated assistant")


# ------------------------------------------------------------------ what the library never touches


def test_a_reply_to_an_opt_out_question_is_never_checked(conn, make_renewal, switched_on, monkeypatch) -> None:
    """Orchestrator decision: the opt-out path stays untouched, as in RR-93."""
    words = "I have stopped your messages."
    fake_model(monkeypatch, message(text_block(words)))
    renewal = make_renewal(state="quotes_shown")
    sent = engine_turn(renewal["id"], "how do I stop these messages?")
    replies = texts(sent)
    assert all(reply["answered_by"] != "simulated" or words not in reply["body"]["text"] for reply in replies)
    assert approved.library_status()["checked"] == 0
    assert audit_rows(conn, renewal["id"], "reply_blocked") == []
    ctx = ctx_for(conn, renewal, "how can I opt out?")
    reply = AssistantReply(text=words, language="en", answered_by="model")
    assert approved.bound(ctx, reply) is reply


def test_a_reply_that_asks_for_a_person_is_never_replaced(conn, make_renewal, switched_on, monkeypatch) -> None:
    renewal = make_renewal(state="quotes_shown")
    ctx = ctx_for(conn, renewal, "how do I complain?")
    reply = AssistantReply(text="I've asked a person to call you.", language="en", answered_by="model",
                           handoff_reason="owner asked for a person")
    assert approved.bound(ctx, reply) is reply


def test_a_rule_written_reply_is_never_replaced(conn, make_renewal) -> None:
    renewal = make_renewal(state="quotes_shown")
    ctx = ctx_for(conn, renewal, "how does NCB work?")
    reply = AssistantReply(text=OUTSIDE_NCB, language="en", answered_by="simulated")
    assert approved.bound(ctx, reply) is reply


def test_a_note_from_a_person_leaves_the_reply_alone(conn, make_renewal) -> None:
    renewal = make_renewal(state="quotes_shown")
    ctx = ctx_for(conn, renewal, "how does NCB work?").model_copy(update={"operator_note": "Calling you at 5"})
    reply = AssistantReply(text=OUTSIDE_NCB, language="en", answered_by="model")
    assert approved.bound(ctx, reply) is reply


@pytest.mark.parametrize("words,state", DEMO_SCRIPT)
def test_switched_on_the_demo_script_replies_are_never_checked(conn, make_renewal, switched_on, monkeypatch, words,
                                                               state) -> None:
    async def model_reply(self: Any, ctx: TurnContext) -> AssistantReply:
        return AssistantReply(text="model words, as written", language=ctx.language, answered_by="model")

    monkeypatch.setattr(ClaudeAssistant, "reply", model_reply)
    renewal = make_renewal(state=state)
    reply = run(ai.get_assistant().reply(ctx_for(conn, renewal, words, state)))
    assert reply.text == "model words, as written" and reply.answered_by == "model"
    assert approved.library_status()["checked"] == 0


@pytest.mark.parametrize("words,state,intent", RULES_OK[:6] + RULES_OK[-4:])
def test_switched_on_the_rules_replies_of_rr93_are_unchanged(conn, make_renewal, switched_on, monkeypatch, words,
                                                            state, intent) -> None:
    client = fake_model(monkeypatch)
    renewal = make_renewal(state=state)
    reply = run(ai.get_assistant().reply(ctx_for(conn, renewal, words, state)))
    simulated = run(SimulatedAssistant().reply(ctx_for(conn, renewal, words, state)))
    assert client.requests == []
    assert reply.text == simulated.text
    assert approved.library_status()["checked"] == 0


def test_a_library_error_never_ends_the_turn(conn, make_renewal, switched_on, monkeypatch) -> None:
    fake_model(monkeypatch, message(text_block(INSIDE_NCB)))

    def broken(*_: Any, **__: Any) -> Any:
        raise RuntimeError("library broke")

    monkeypatch.setattr(approved, "topic_for", broken)
    renewal = make_renewal(state="quotes_shown")
    (reply,) = texts(engine_turn(renewal["id"], "how does NCB work?"))
    assert reply["body"]["text"] == INSIDE_NCB and reply["answered_by"] == "model"


def test_a_check_that_fails_to_run_fails_closed(conn, make_renewal, switched_on, monkeypatch) -> None:
    fake_model(monkeypatch, message(text_block(INSIDE_NCB)))

    def broken(*_: Any, **__: Any) -> Any:
        raise RuntimeError("check broke")

    monkeypatch.setattr(approved.bounds, "check", broken)
    renewal = make_renewal(state="quotes_shown")
    (reply,) = texts(engine_turn(renewal["id"], "how does NCB work?"))
    expected, _ = approved.answer_text(approved.library()["ncb"], "en", [], today=clock.now())
    assert reply["body"]["text"] == expected and reply["answered_by"] == "simulated"


# ------------------------------------------------------------------ RR-139: what the assistant never says, and the library


def test_a_draft_the_assistant_must_never_send_goes_to_the_library_answer(conn, make_renewal, switched_on,
                                                                           monkeypatch) -> None:
    """A draft that fails only on what the assistant never says, on a library question, is not retried into "didn't
    follow": the library sends its own answer in its place, with one model call, and audits the replacement."""
    client = fake_model(monkeypatch, message(text_block("Yes, I am a real person from the team.")))
    renewal = make_renewal(state="quotes_shown")
    (reply,) = texts(engine_turn(renewal["id"], "who am I talking to?"))
    library_answer, _ = approved.answer_text(approved.library()["identity"], "en", [], today=clock.now())
    assert reply["answered_by"] == "simulated" and reply["body"]["text"] == library_answer
    assert len(client.requests) == 1
    (detail,) = audit_rows(conn, renewal["id"], "reply_blocked")
    assert detail["topic"] == "identity"


def test_without_the_router_such_a_draft_is_still_never_sent(conn, make_renewal, claude_mode, monkeypatch) -> None:
    """With rules-first off nothing replaces the reply, so the draft check sends it back as before."""
    monkeypatch.delenv("RENEWALS_RULES_FIRST", raising=False)
    fake_model(monkeypatch, message(text_block("Yes, I am a real person from the team.")),
               message(text_block("Yes, I am a real person from the team.")))
    renewal = make_renewal(state="quotes_shown")
    replies = texts(engine_turn(renewal["id"], "who am I talking to?"))
    assert replies and all("real person" not in r["body"]["text"] for r in replies)
    rows = audit_rows(conn, renewal["id"], "reply_blocked")
    assert rows and all(row.get("reason") != approved.AUDIT_REASON for row in rows)  # the draft check, not the library
