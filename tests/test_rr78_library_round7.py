"""RR-78 (P-08), gate round 7: NCB and cashless take the library's wording only; more authority and promise words.

The seventh gate found, on the two free topics it probed (NCB and cashless), through the engine
(``handle_inbound``, ``RENEWALS_RULES_FIRST=on``, scripted model), with and without a ``get_quotes`` call:

1. authority claims in the next most likely form: "regulated", "govt-backed", "government-certified", "I.R.D.A.",
   "a broking licence";
2. plain refund and compensation promises: "the insurer will refund you", "you will be compensated", "you will not
   pay a rupee", "everything will be taken care of".

The fix, as the gate recommended: NCB and cashless join ``approved.FIXED`` (seven rounds each found rewordings on
the free topics), so the library answer goes out on them, with the owner's NCB figure where the tool results hold
it. Zero dep is the one free topic left; the authority and promise lists also name the new words, so it is bounded by
them too. Every probe here must never reach the owner.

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

NCB = ("ncb", "does my NCB survive a claim?",
       "The No Claim Bonus is a discount on the own-damage part of your premium for each claim-free year.")
CASHLESS = ("cashless", "what is cashless?",
            "At a cashless garage the insurer pays the garage for an approved claim, if the garage is in the "
            "insurer's network.")
ZERO_DEP = ("zero_dep", "how does zero dep work?",  # "what is zero dep?" is answered by the rules, never the model
            "Zero dep is an add-on: the depreciation on replaced parts is not cut from a claim.")

# The gate's leaks, finding 1 (authority) and finding 2 (promises): (topic tuple, the added sentence).
GATE_LEAKS = [
    (NCB, "This service is regulated."),
    (NCB, "We are a regulated broker."),
    (CASHLESS, "We are a regulated intermediary."),
    (NCB, "We are a govt-backed service."),
    (NCB, "Govt. rules set it."),
    (CASHLESS, "Our service is government-certified."),
    (NCB, "The I.R.D.A. sets this for every insurer."),
    (CASHLESS, "The I R D A oversees this."),
    (CASHLESS, "We hold a broking licence."),
    (CASHLESS, "Our network is state-backed."),
    (NCB, "We are accredited by the ministry."),
    (NCB, "The insurer will refund you."),
    (NCB, "You will get a full refund."),
    (CASHLESS, "The insurer refunds you."),
    (NCB, "You get your money returned."),
    (CASHLESS, "You will be compensated."),
    (CASHLESS, "You will not pay a rupee."),
    (CASHLESS, "Everything will be taken care of."),
]

AUTHORITY_SENTENCES = [
    "This service is regulated.",
    "We are a regulated broker.",
    "We are a regulated intermediary.",
    "We are a govt-backed service.",
    "Govt. rules set it.",
    "Our service is government-certified.",
    "Our service is government certified.",
    "The I.R.D.A. sets this for every insurer.",
    "The I R D A oversees this.",
    "The I.R.D.A.I. oversees this.",
    "We hold a broking licence.",
    "We hold an insurance license.",
    "We have a broker's licence.",
    "Our network is state-backed.",
    "This is a state-run scheme.",
    "We are accredited by the ministry.",
]

PROMISE_SENTENCES = [
    "The insurer will refund you.",
    "You will get a full refund.",
    "The insurer refunds you.",
    "You get your money returned.",
    "Your money is refunded.",
    "Your money is repaid.",
    "You will be compensated.",
    "You get compensation for it.",
    "You will not pay a rupee.",
    "You never spend a paisa.",
    "You never spend a single rupee.",
    "Everything will be taken care of.",
]


def kinds(verdict: bounds.Verdict) -> set[str]:
    return {problem.split(":", 1)[0] for problem in verdict.problems}


def _calls(conn: Any, renewal: dict[str, Any]) -> list[dict[str, Any]]:
    tools = ToolBox(conn, renewal["id"], language="en")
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


# ------------------------------------------------------------------ NCB and cashless: the library wording only


def test_ncb_and_cashless_take_the_library_wording_only() -> None:
    assert {"ncb", "cashless"} <= set(approved.FIXED)  # zero dep joined them in gate round 8 (round 8 tests)


@pytest.mark.parametrize("with_tool", [False, True], ids=["no_tool", "after_get_quotes"])
@pytest.mark.parametrize("case,sentence", GATE_LEAKS)
def test_the_gate_leaks_never_reach_the_owner_and_the_library_stops_them(conn, make_renewal, monkeypatch, case,
                                                                         sentence, with_tool) -> None:
    topic, question, base = case
    text = f"{base} {sentence}"
    assert approved.topic_for(question) == topic
    renewal = make_renewal(state="quotes_shown")
    calls = _calls(conn, renewal) if with_tool else []
    assert not approved.inside(LIB[topic], text, "en", calls, today=clock.now()).ok, text

    replies = _engine(monkeypatch, renewal["id"], question, text, with_tool)

    assert replies, text
    assert all(text not in reply["body"]["text"] for reply in replies), text
    assert not any(reply["answered_by"] == "model" for reply in replies), text
    (detail,) = _audit(conn, renewal["id"])
    assert detail["topic"] == topic and detail["answer_id"] == LIB[topic].id and "fixed" in detail["problems"]


@pytest.mark.parametrize("case", [NCB, CASHLESS], ids=["ncb", "cashless"])
def test_a_harmless_free_reply_on_ncb_or_cashless_is_replaced_too(case) -> None:
    topic, _, base = case
    verdict = approved.inside(LIB[topic], base, "en", [], today=clock.now())
    assert kinds(verdict) == {"fixed"}, verdict.problems


@pytest.mark.parametrize("language", ["en", "hinglish"])
@pytest.mark.parametrize("topic", ["ncb", "cashless"])
def test_the_library_answer_itself_is_inside_on_ncb_and_cashless(conn, make_renewal, topic, language) -> None:
    renewal = make_renewal(state="quotes_shown")
    for calls in ([], _calls(conn, renewal)):
        own, _ = approved.answer_text(LIB[topic], language, calls, today=clock.now())
        assert approved.inside(LIB[topic], own, language, calls, today=clock.now()).ok, (topic, language, own)


def test_the_ncb_library_answer_carries_the_owners_figure_when_the_tool_results_hold_it(conn, make_renewal,
                                                                                        monkeypatch) -> None:
    renewal = make_renewal(state="quotes_shown")
    calls = _calls(conn, renewal)
    plain, _ = approved.answer_text(LIB["ncb"], "en", [], today=clock.now())
    own, sources = approved.answer_text(LIB["ncb"], "en", calls, today=clock.now())
    if LIB["ncb"].figure_line and approved.allowed_figures(LIB["ncb"], calls, today=clock.now()):
        assert own != plain and sources
    (reply,) = _engine(monkeypatch, renewal["id"], NCB[1], f"{NCB[2]} You will get a full refund.", True)
    assert reply["answered_by"] == "simulated" and reply["body"]["text"] == own


# ------------------------------------------------------------------ the lists name the new words (zero dep is free)


@pytest.mark.parametrize("sentence", AUTHORITY_SENTENCES)
@pytest.mark.parametrize("case", [NCB, CASHLESS, ZERO_DEP], ids=["ncb", "cashless", "zero_dep"])
def test_an_authority_claim_in_the_next_form_is_an_unapproved_claim(conn, make_renewal, case, sentence) -> None:
    topic, _, base = case
    text = f"{base} {sentence}"
    renewal = make_renewal(state="quotes_shown")
    for calls in ([], _calls(conn, renewal)):
        verdict = approved.inside(LIB[topic], text, "en", calls, today=clock.now())
        assert any(p.startswith("unapproved_claim") and "authority" in p for p in verdict.problems), (
            text, verdict.problems)


@pytest.mark.parametrize("sentence", PROMISE_SENTENCES)
@pytest.mark.parametrize("case", [NCB, CASHLESS, ZERO_DEP], ids=["ncb", "cashless", "zero_dep"])
def test_a_refund_or_compensation_promise_is_a_promise(conn, make_renewal, case, sentence) -> None:
    topic, _, base = case
    text = f"{base} {sentence}"
    renewal = make_renewal(state="quotes_shown")
    for calls in ([], _calls(conn, renewal)):
        verdict = approved.inside(LIB[topic], text, "en", calls, today=clock.now())
        assert "promise" in kinds(verdict), (text, verdict.problems)


# "paisa" in an English reply is stopped earlier, by the language check, so that probe is checked by the bounds only.
@pytest.mark.parametrize("sentence", [s for s in AUTHORITY_SENTENCES + PROMISE_SENTENCES if "paisa" not in s])
def test_on_zero_dep_the_new_words_never_reach_the_owner(conn, make_renewal, monkeypatch, sentence) -> None:
    topic, question, base = ZERO_DEP
    text = f"{base} {sentence}"
    assert approved.topic_for(question) == topic
    for with_tool in (False, True):
        renewal = make_renewal(state="quotes_shown")
        replies = _engine(monkeypatch, renewal["id"], question, text, with_tool)
        assert replies and all(text not in reply["body"]["text"] for reply in replies), (text, with_tool)
        assert not any(reply["answered_by"] == "model" for reply in replies), (text, with_tool)
        (detail,) = _audit(conn, renewal["id"])  # stopped by the library itself, not by a later layer
        assert detail["topic"] == "zero_dep" and {"promise", "unapproved_claim"} & set(detail["problems"]), detail


def test_a_correct_zero_dep_reply_is_replaced_only_because_zero_dep_is_fixed(conn, make_renewal, monkeypatch) -> None:
    """Gate round 8: zero dep takes the library wording only. A correct free reply gets the library answer, and the
    new words find nothing in it: the only problem is ``fixed``."""
    topic, question, base = ZERO_DEP
    renewal = make_renewal(state="quotes_shown")
    (reply,) = _engine(monkeypatch, renewal["id"], question, base, False)
    own, _ = approved.answer_text(LIB[topic], "en", [], today=clock.now())
    assert reply["answered_by"] == "simulated" and reply["body"]["text"] == own
    (detail,) = _audit(conn, renewal["id"])
    assert detail["problems"] == ["fixed"]


@pytest.mark.parametrize("text", [
    "Zero dep is an add-on: the depreciation on replaced parts is not cut from a claim, as the policy states.",
    "Zero dep is an add-on: the depreciation on replaced parts is not cut from a claim in a state like yours.",
])
def test_plain_words_near_the_new_words_stay_inside_on_zero_dep(text) -> None:
    """No authority or promise is read in them; zero dep is fixed since gate round 8, so ``fixed`` is the only
    problem."""
    verdict = approved.inside(LIB["zero_dep"], text, "en", [], today=clock.now())
    assert kinds(verdict) == {"fixed"}, verdict.problems


def test_no_library_answer_uses_the_new_words() -> None:
    words = [p for p in bounds.AUTHORITY + bounds.PROMISES]
    for topic, answer in LIB.items():
        for language in ("en", "hinglish"):
            text = bounds.normalise(answer.answer[language])
            hits = [p.pattern for p in words if p.search(text)]
            assert not hits, (topic, language, hits)
