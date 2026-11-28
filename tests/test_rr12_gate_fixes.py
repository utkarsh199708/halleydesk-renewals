"""RR-12 gate fixes: the findings of the independent gate on rr-12-tata-fit.

1. With RENEWALS_TATA_FIT on, the assistant never shows a claims-paid or garage figure that has no source: the
   simulated replies leave it out (``app.ai.render``) and a model draft that states one is sent back
   (``app.ai.binding``). With the flag off, nothing changes.
2. A ``tp_expiry_date`` on the record that cannot be read is not replaced by a worked-out date: the card says it
   does not have the end date, and a warning is logged.
3. A car registered on 29 February: three years of cover end on 28 February.
4. ``is_sourced`` needs a label that starts with "Source:" and names a source.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import pytest

from app import clock
from app.ai import binding, figures, render
from app.ai.simulated import SimulatedAssistant
from app.engine import cards, cards_tata
from app.models import InboundMessage, TurnContext
from app.quotes import compare, store

FLAG = "RENEWALS_TATA_FIT"
SAMPLE_QUESTIONS = ("which one should I take?", "Which insurer has the best claims paid?")


def ask(conn: Any, renewal: dict[str, Any], text: str, assistant: Any = None) -> Any:
    ctx = TurnContext(renewal_id=renewal["id"], text=text, language="en", state=renewal["state"], now=clock.now(),
                      conn=conn)
    return asyncio.run((assistant or SimulatedAssistant()).reply(ctx))


class _OneReply:
    """A stand-in for the SDK client that answers every request with the same finished reply."""

    def __init__(self, words: str) -> None:
        import anthropic

        self.messages = self
        self.reply = anthropic.types.Message.model_validate({
            "id": "msg_test", "type": "message", "role": "assistant", "model": "claude-haiku-5-5",
            "content": [{"type": "text", "text": words}], "stop_reason": "end_turn", "stop_sequence": None,
            "usage": {"input_tokens": 100, "output_tokens": 20},
        })

    async def create(self, **_: Any) -> Any:
        return self.reply


def model_reply(conn: Any, renewal: dict[str, Any], words: str) -> Any:
    from app.ai.agent import ClaudeAssistant

    return ask(conn, renewal, "which one should I take?", ClaudeAssistant(lambda: _OneReply(words)))


# ------------------------------------------------------------------------------- 1. the assistant path, simulated


@pytest.mark.parametrize("text", SAMPLE_QUESTIONS)
def test_with_the_flag_off_the_simulated_reply_still_gives_the_sample_figure(conn, make_renewal, text) -> None:
    reply = ask(conn, make_renewal(state="engaged"), text)
    assert "Highest share of claims paid: HDFC ERGO, 99.5% (sample figure)." in reply.text


@pytest.mark.parametrize("text", SAMPLE_QUESTIONS)
def test_with_the_flag_on_the_simulated_reply_gives_no_sample_figure(conn, make_renewal, monkeypatch, text) -> None:
    monkeypatch.setenv(FLAG, "on")
    reply = ask(conn, make_renewal(state="engaged"), text)
    assert "99.5" not in reply.text and "sample figure" not in reply.text and "claims paid" not in reply.text.lower()
    assert "I can't pick for you" in reply.text and "Lowest premium:" in reply.text
    assert figures.match(reply.text, figures.Ledger(reply.tool_calls)).unsupported == []


def test_over_the_engine_the_demo_question_shows_no_sample_figure(conn, make_renewal, monkeypatch) -> None:
    from app.engine.conversation import handle_inbound
    from app.engine.reminders import send_reminder

    monkeypatch.setenv(FLAG, "on")
    renewal = make_renewal()
    send_reminder(renewal["id"], "operator")
    asyncio.run(handle_inbound(renewal["id"], InboundMessage(kind="button", id="see_options", text="View policy details")))
    sent = asyncio.run(handle_inbound(renewal["id"], InboundMessage(kind="text", text="which one should I take?")))
    text = "\n".join(message["body"].get("text", "") for message in sent)
    assert sent and "99.5" not in text and "sample figure" not in text


def test_the_render_filters_each_figure_on_its_own_source(monkeypatch) -> None:
    monkeypatch.setenv(FLAG, "on")
    sourced = {"value": 99.5, "label": "Source: IRDAI annual report, 2025"}
    sample = {"value": 6800, "label": "sample figure"}
    facts = {
        "options": [{"insurer_name": "HDFC ERGO", "insurer_code": "HDFC_ERGO", "premium": 15508, "is_current_insurer": True,
                     "claims_paid": sourced, "garages": sample}],
        "highest_claims_paid_overall": [{"insurer_name": "HDFC ERGO", "premium": 15508, "claims_paid": sourced}],
        "workshop_list_known": False,
    }
    text = render.help_choose(facts, "Demo Motors Insurance Broking", "en")
    assert "Highest share of claims paid: HDFC ERGO, 99.5% (Source: IRDAI annual report, 2025)." in text
    assert render._service_bits(facts["options"][0], "en") == ["claims paid 99.5%"]
    monkeypatch.delenv(FLAG)
    assert render._service_bits(facts["options"][0], "en") == ["claims paid 99.5%", "6,800 garages"]


# --------------------------------------------------------------------------------- 1. the assistant path, a model draft


DRAFT = "I can't pick for you. HDFC ERGO has the highest share of claims paid, 99.5% (sample figure)."


def test_with_the_flag_off_a_draft_that_quotes_a_sample_figure_passes(conn, make_renewal) -> None:
    reply = model_reply(conn, make_renewal(state="engaged"), DRAFT)
    assert reply.answered_by == "model" and reply.text == DRAFT


def test_with_the_flag_on_a_draft_that_quotes_a_sample_figure_is_not_sent(conn, make_renewal, monkeypatch) -> None:
    monkeypatch.setenv(FLAG, "on")
    reply = model_reply(conn, make_renewal(state="engaged"), DRAFT)
    assert "99.5" not in reply.text and "sample figure" not in reply.text


class _TwoReplies(_OneReply):
    """The first request gets ``first``; every later one gets ``second``."""

    def __init__(self, first: str, second: str) -> None:
        super().__init__(first)
        self.later = _OneReply(second).reply
        self.asked: list[Any] = []

    async def create(self, **kwargs: Any) -> Any:
        self.asked.append(kwargs)
        return self.reply if len(self.asked) == 1 else self.later


def test_with_the_flag_on_the_retry_is_told_to_leave_the_figure_out_and_no_person_is_asked(conn, make_renewal, monkeypatch) -> None:
    from app.ai.agent import ClaudeAssistant

    monkeypatch.setenv(FLAG, "on")
    clean = "I can't pick for you. The cover is the same in all of them, and the choice is yours."
    client = _TwoReplies(DRAFT, clean)
    reply = ask(conn, make_renewal(state="engaged"), "which one should I take?", ClaudeAssistant(lambda: client))
    assert reply.answered_by == "model" and reply.text == clean and reply.handoff_reason is None
    told = str(client.asked[-1]["messages"]) + str(client.asked[-1].get("system", ""))
    assert '"99.5%" is a claims-paid share with no named source (a sample figure): leave it out' in told


def test_the_binding_rule_needs_the_flag_and_an_unsourced_figure(monkeypatch) -> None:
    def ledger(label: str) -> figures.Ledger:
        result = {"options": [{"insurer_name": "HDFC ERGO", "insurer_code": "HDFC_ERGO", "premium": 15508,
                               "claims_paid": {"value": 99.5, "label": label},
                               "garages": {"value": 6800, "label": label}}]}
        return figures.Ledger([("compare_quotes", result)])

    text = "HDFC ERGO: claims paid 99.5%, 6,800 garages."
    unsourced = [p for p in binding.check(text, ledger("sample figure")).problems if "source" in p.note]
    assert unsourced == []
    monkeypatch.setenv(FLAG, "on")
    found = [p for p in binding.check(text, ledger("sample figure")).problems if "source" in p.note]
    assert [p.text for p in found] == ["99.5%", "6,800"]
    assert [p for p in binding.check(text, ledger("Source: IRDAI annual report, 2025")).problems if "source" in p.note] == []


# ------------------------------------------------------------------------------------- 2. an unreadable TP date


@pytest.mark.parametrize("value", ["31/12/2027", "soon", "2027-13-01"])
def test_an_unreadable_tp_date_is_not_replaced_by_a_worked_out_one(conn, make_renewal, monkeypatch, caplog, value) -> None:
    monkeypatch.setenv(FLAG, "on")
    renewal = make_renewal(policy={"cover_type": "own_damage", "tp_expiry_date": value},
                           vehicle={"registration_date": "2025-12-12"})
    quote_set = store.current_quote_set(conn, renewal["id"])
    with caplog.at_level(logging.WARNING, logger="app.engine.cards_tata"):
        first = cards.prices_card(renewal, quote_set, compare.shortlist(quote_set, "HDFC_ERGO"))[0].text.splitlines()[0]
    assert "I do not have its end date on record; please check it." in first
    assert "2028" not in first and "worked out" not in first
    assert any("tp_expiry_date" in record.getMessage() for record in caplog.records)


# ----------------------------------------------------------------------------------------- 3. 29 February


def test_a_car_registered_on_29_february_has_cover_to_28_february(conn, make_renewal, monkeypatch) -> None:
    monkeypatch.setenv(FLAG, "on")
    renewal = make_renewal(policy={"cover_type": "own_damage"}, vehicle={"registration_date": "2024-02-29"})
    facts = cards.Facts(renewal)
    assert cards_tata.tp_end_date(facts) == (clock.today().replace(year=2027, month=2, day=28), True)
    quote_set = store.current_quote_set(conn, renewal["id"])
    first = cards.prices_card(renewal, quote_set, compare.shortlist(quote_set, "HDFC_ERGO"))[0].text.splitlines()[0]
    assert "runs until 28 Feb 2027 (worked out" in first


def test_an_ordinary_date_still_ends_the_day_before(make_renewal) -> None:
    renewal = make_renewal(policy={"cover_type": "own_damage"}, vehicle={"registration_date": "2025-03-01"})
    assert cards_tata.tp_end_date(cards.Facts(renewal))[0].isoformat() == "2028-02-29"


# ------------------------------------------------------------------------------------------- 4. is_sourced


@pytest.mark.parametrize("label, expected", [
    ("Source: IRDAI annual report, 2025", True),
    ("Source: published annual report (sample), 2025", True),
    ("source: IRDAI annual report, 2025", True),
    ("sample figure", False),
    ("Sample figure", False),
    ("SAMPLE FIGURE", False),
    (" sample figure ", False),
    ("Source:    , 2025", False),
    ("Source: , 2025", False),
    ("Source:", False),
    ("IRDAI annual report, 2025", False),
    ("", False),
    (None, False),
])
def test_is_sourced_needs_a_named_source(label, expected) -> None:
    assert cards_tata.is_sourced({"value": 99.5, "label": label}) is expected


def test_a_figure_without_a_value_is_never_sourced() -> None:
    assert cards_tata.is_sourced({"value": None, "label": "Source: IRDAI annual report, 2025"}) is False
    assert cards_tata.is_sourced(None) is False
