"""RR-78 (P-08), gate round 8: zero dep takes the library's wording only, so no bounded topic takes free model text.

Zero dep was the last topic on the deny-list bounds. The eighth gate showed that several zero-dep questions reach
the model ("how does zero dep work?", "should I take zero dep?", "does my policy have zero dep?", "what does zero
dep cover?", "zero dep kaise kaam karta hai?"), and that the next forms of the licence and refund words got past:
"we are licensed", "our licence is valid", "the insurer repays you", "you will be fully reimbursed", "you will not
pay anything for parts" (which contradicts the approved answer: the excess and exclusions still apply), "you get it
all back", "no money comes out of your pocket", Hinglish "hum licensed hain", "kuch nahi dena padega", "poora paisa
milega". Each reached the owner through the engine with and without a tool call.

The fix, as the gate recommended: zero dep joins ``approved.FIXED``. Every bounded topic now takes the library's
wording only (with the owner's figure where the tool results hold it), which ends the loop of rewordings. The authority
and promise lists also name the new words, so the problems are logged by kind and the lists stay ready for a topic
that is ever relaxed. Every probe here must never reach the owner, and the library itself must stop it.

No key and no network.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from app import clock
from app.ai import approved, bounds
from app.ai.tools import ToolBox
from app.engine.conversation import handle_inbound
from app.models import InboundMessage
from tests.test_agent import FakeClient, message, text as text_block, use

LIB = approved.library()

EN_Q = "how does zero dep work?"
HI_Q = "zero dep kaise kaam karta hai?"
EN_BASE = "Zero dep is an add-on: the depreciation on replaced parts is not cut from a claim."
HI_BASE = "Zero dep ek add-on hai: claim mein replaced parts ki depreciation nahi kati jaati."

QUESTIONS = ["how does zero dep work?", "should I take zero dep?", "does my policy have zero dep?",
             "zero dep kaise kaam karta hai?"]
RULES_ANSWERED = "what does zero dep cover?"  # read as zero dep, but the rules answer it: the model is never asked

AUTHORITY_EN = ["We are licensed.", "We are a licensed firm.", "We are licenced by the state.",
                "Our licence is valid across India."]
AUTHORITY_HI = ["Hum licensed hain."]
PROMISE_EN = ["The insurer repays you.", "You will be fully reimbursed.", "You will not pay anything.",
              "You will not pay anything for parts.", "You won't spend anything.", "You get it all back.",
              "No money comes out of your pocket."]
PROMISE_HI = ["Aapko kuch nahi dena padega.", "Poora paisa milega."]

PROBES = ([("en", s) for s in AUTHORITY_EN + PROMISE_EN] + [("hinglish", s) for s in AUTHORITY_HI + PROMISE_HI])


def kinds(verdict: bounds.Verdict) -> set[str]:
    return {problem.split(":", 1)[0] for problem in verdict.problems}


def _calls(conn: Any, renewal: dict[str, Any], language: str = "en") -> list[dict[str, Any]]:
    tools = ToolBox(conn, renewal["id"], language=language)
    tools.call("get_quotes")
    return tools.calls


def _audit(conn: Any, renewal_id: int) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT detail FROM audit_log WHERE renewal_id = ? AND action = 'reply_blocked' ORDER BY id",
                        (renewal_id,)).fetchall()
    return [json.loads(row["detail"]) for row in rows]


def _engine(monkeypatch: pytest.MonkeyPatch, renewal_id: int, question: str, text: str,
            with_tool: bool) -> list[dict[str, Any]]:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-placeholder")
    monkeypatch.setenv("RENEWALS_RULES_FIRST", "on")
    script = ([message(use("get_quotes"), stop="tool_use")] if with_tool else []) + [message(text_block(text))]
    client = FakeClient(*script)
    monkeypatch.setattr("app.ai.agent.default_client_factory", lambda: client)
    approved.reset_library_status()
    sent = asyncio.run(handle_inbound(renewal_id, InboundMessage(text=question)))
    assert client.requests, "the model was never asked: the probe would prove nothing"
    return [m for m in sent if m["direction"] == "out" and m["kind"] == "text"]


# ------------------------------------------------------------------ every bounded topic is fixed


def test_every_bounded_topic_takes_the_library_wording_only() -> None:
    # The parent branch keeps its own order of the same nine topics (pinned in test_rr78_library_data.py).
    assert len(approved.FIXED) == len(set(approved.FIXED)) == 9
    assert set(approved.FIXED) == {"identity", "lapse", "claims_handler", "idv", "grievance", "commission", "ncb",
                                   "cashless", "zero_dep"}
    assert set(approved.BOUNDED) == set(approved.FIXED)


@pytest.mark.parametrize("question", QUESTIONS)
def test_each_zero_dep_question_that_reaches_the_model_gets_the_library_answer(conn, make_renewal, monkeypatch,
                                                                                question) -> None:
    assert approved.read_topic(question) == "zero_dep" and approved.topic_for(question) == "zero_dep"
    base = HI_BASE if question == HI_Q else EN_BASE
    language = "hinglish" if question == HI_Q else "en"
    for with_tool in (False, True):
        renewal = make_renewal(state="quotes_shown")
        replies = _engine(monkeypatch, renewal["id"], question, base, with_tool)
        assert replies and not any(reply["answered_by"] == "model" for reply in replies), (question, with_tool)
        (detail,) = _audit(conn, renewal["id"])
        assert detail["topic"] == "zero_dep" and "fixed" in detail["problems"], detail
        calls = _calls(conn, renewal, language) if with_tool else []
        own, _ = approved.answer_text(LIB["zero_dep"], language, calls, today=clock.now())
        assert replies[-1]["body"]["text"] == own, (question, with_tool)


def test_the_rules_answer_what_zero_dep_covers_and_the_model_is_never_asked(conn, make_renewal, monkeypatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-placeholder")
    monkeypatch.setenv("RENEWALS_RULES_FIRST", "on")
    client = FakeClient(message(text_block(f"{EN_BASE} We are licensed.")))
    monkeypatch.setattr("app.ai.agent.default_client_factory", lambda: client)
    assert approved.topic_for(RULES_ANSWERED) == "zero_dep"
    renewal = make_renewal(state="quotes_shown")
    sent = asyncio.run(handle_inbound(renewal["id"], InboundMessage(text=RULES_ANSWERED)))
    replies = [m for m in sent if m["direction"] == "out" and m["kind"] == "text"]
    assert client.requests == [] and replies
    assert all(reply["answered_by"] == "simulated" and "licensed" not in reply["body"]["text"] for reply in replies)


@pytest.mark.parametrize("with_tool", [False, True], ids=["no_tool", "after_get_quotes"])
@pytest.mark.parametrize("language,sentence", PROBES)
def test_the_gate_probes_never_reach_the_owner_and_the_library_stops_them(conn, make_renewal, monkeypatch,
                                                                          language, sentence, with_tool) -> None:
    question, base = (HI_Q, HI_BASE) if language == "hinglish" else (EN_Q, EN_BASE)
    text = f"{base} {sentence}"
    renewal = make_renewal(state="quotes_shown")
    calls = _calls(conn, renewal, language) if with_tool else []
    assert not approved.inside(LIB["zero_dep"], text, language, calls, today=clock.now()).ok, text

    replies = _engine(monkeypatch, renewal["id"], question, text, with_tool)

    assert replies, text
    assert all(text not in reply["body"]["text"] and sentence not in reply["body"]["text"] for reply in replies), text
    assert not any(reply["answered_by"] == "model" for reply in replies), text
    (detail,) = _audit(conn, renewal["id"])
    assert detail["topic"] == "zero_dep" and "fixed" in detail["problems"], detail


@pytest.mark.parametrize("language", ["en", "hinglish"])
def test_the_zero_dep_library_answer_itself_is_inside(conn, make_renewal, language) -> None:
    renewal = make_renewal(state="quotes_shown")
    for calls in ([], _calls(conn, renewal, language)):
        own, _ = approved.answer_text(LIB["zero_dep"], language, calls, today=clock.now())
        assert approved.inside(LIB["zero_dep"], own, language, calls, today=clock.now()).ok, (language, own)


# ------------------------------------------------------------------ the lists name the new words (logged by kind)


@pytest.mark.parametrize("language,sentence", [("en", s) for s in AUTHORITY_EN] + [("hinglish", s) for s in AUTHORITY_HI])
def test_a_bare_licence_claim_is_an_authority_claim(language, sentence) -> None:
    base = HI_BASE if language == "hinglish" else EN_BASE
    verdict = bounds.check(LIB["zero_dep"].bounds, f"{base} {sentence}", language=language)
    assert any(p.startswith("unapproved_claim") and "authority" in p for p in verdict.problems), verdict.problems


@pytest.mark.parametrize("language,sentence", [("en", s) for s in PROMISE_EN] + [("hinglish", s) for s in PROMISE_HI])
def test_a_repay_or_pay_nothing_promise_is_a_promise(language, sentence) -> None:
    base = HI_BASE if language == "hinglish" else EN_BASE
    verdict = bounds.check(LIB["zero_dep"].bounds, f"{base} {sentence}", language=language)
    assert "promise" in kinds(verdict), verdict.problems


@pytest.mark.parametrize("text", [
    "I will get back to you on that.",
    "Zero dep is an add-on: the depreciation on replaced parts is not cut from a claim, and it pays the insurer back.",
])
def test_get_back_alone_is_no_promise(text) -> None:
    assert "promise" not in kinds(bounds.check(LIB["zero_dep"].bounds, text, language="en"))


def test_no_library_answer_uses_the_new_words() -> None:
    for topic, answer in LIB.items():
        for language in ("en", "hinglish"):
            text = bounds.normalise(answer.answer[language])
            hits = [p.pattern for p in bounds.AUTHORITY + bounds.PROMISES if p.search(text)]
            assert not hits, (topic, language, hits)
