"""RR-12 gate fixes: the findings of the independent gate on rr-12-tata-fit.

1. With RENEWALS_TATA_FIT on, the assistant is never given a claims-paid or garage figure that has no source, nor the
   ranking read from one: ``cards_tata.for_the_assistant`` filters every tool result (one hook in
   ``app.ai.tools.ToolBox.call``). A model draft that ranks insurers on claims paid or garages with no sourced figure
   is sent back (one hook in ``app.ai.binding._rankings``). A claims question gets a line that says no published
   figure is on hand (one hook in ``app.ai.render.help_choose``). With the flag off, nothing changes.
2. A ``tp_expiry_date`` on the record that cannot be read is not replaced by a worked-out date: the card says it
   does not have the end date, and a warning is logged.
3. A car registered on 29 February: three years of cover end on 28 February.
4. ``is_sourced`` needs a label that starts with "Source:" and names a source that is not a placeholder.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import pytest

from app import clock
from app.ai import binding, figures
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


def _walk(value: Any):
    if isinstance(value, dict):
        for key, item in value.items():
            yield key, item
            yield from _walk(item)
    elif isinstance(value, list):
        for item in value:
            yield from _walk(item)


@pytest.mark.parametrize("tool", ["get_quotes", "compare_quotes"])
def test_with_the_flag_on_the_tools_give_the_assistant_no_sample_figure(conn, make_renewal, monkeypatch, tool) -> None:
    from app.ai.tools import ToolBox

    renewal = make_renewal(state="quotes_shown")
    before = ToolBox(conn, renewal["id"]).call(tool)
    keys = {key for key, _ in _walk(before)}
    assert "claims_paid" in keys and "garages" in keys

    monkeypatch.setenv(FLAG, "on")
    box = ToolBox(conn, renewal["id"])
    after = box.call(tool)
    pairs = list(_walk(after))
    assert not {"claims_paid", "garages", "highest_claims_paid_overall", "largest_network_overall"} & {k for k, _ in pairs}
    assert not [v for k, v in pairs if k == "labels" and set(v) & {compare.LABEL_CLAIMS, compare.LABEL_GARAGES}]
    assert "sample figure" not in str(after) and "99.5" not in str(after)
    assert after["service_figures_hidden"] is True and after["service_figures_note"] == cards_tata.NO_SOURCED_FIGURE["en"]
    assert box.calls[-1]["result"] == after  # what the checks read is what the assistant was given
    assert before["quotes" if tool == "get_quotes" else "options"][0]["premium"] == (
        after["quotes" if tool == "get_quotes" else "options"][0]["premium"])


def test_the_tool_filter_keeps_sourced_figures_and_their_ranking_only_when_none_was_taken_out(monkeypatch) -> None:
    sourced = {"value": 99.5, "label": "Source: IRDAI annual report, 2025"}
    sample = {"value": 97.1, "label": "sample figure"}
    result = {
        "options": [{"insurer_name": "HDFC ERGO", "labels": [compare.LABEL_CLAIMS], "claims_paid": sourced},
                    {"insurer_name": "SBI General", "labels": [compare.LABEL_LOWEST], "claims_paid": sample}],
        "highest_claims_paid_overall": [{"insurer_name": "HDFC ERGO", "claims_paid": sourced}],
    }
    assert cards_tata.for_the_assistant(result) is result  # flag off: untouched
    monkeypatch.setenv(FLAG, "on")
    mixed = cards_tata.for_the_assistant(result)
    assert mixed["options"][0]["claims_paid"] == sourced and "claims_paid" not in mixed["options"][1]
    assert "highest_claims_paid_overall" not in mixed and mixed["options"][0]["labels"] == []
    assert mixed["options"][1]["labels"] == [compare.LABEL_LOWEST]
    assert result["options"][1]["claims_paid"] == sample  # the stored result is not changed in place

    all_sourced = {"options": [result["options"][0]], "highest_claims_paid_overall": result["highest_claims_paid_overall"]}
    kept = cards_tata.for_the_assistant(all_sourced)
    assert kept == all_sourced and "service_figures_hidden" not in kept


# --------------------------------------------------------------------------------- 1. the assistant path, a model draft


DRAFT = "I can't pick for you. HDFC ERGO has the highest share of claims paid, 99.5% (sample figure)."
RANKING = "I can't pick for you. HDFC ERGO pays the highest share of claims of all the insurers."


@pytest.mark.parametrize("words", [DRAFT, RANKING])
def test_with_the_flag_off_a_draft_that_quotes_a_sample_figure_or_its_ranking_passes(conn, make_renewal, words) -> None:
    reply = model_reply(conn, make_renewal(state="engaged"), words)
    assert reply.answered_by == "model" and reply.text == words


@pytest.mark.parametrize("words", [DRAFT, RANKING])
def test_with_the_flag_on_a_draft_that_quotes_a_sample_figure_or_its_ranking_is_not_sent(conn, make_renewal, monkeypatch, words) -> None:
    monkeypatch.setenv(FLAG, "on")
    reply = model_reply(conn, make_renewal(state="engaged"), words)
    assert reply.text != words
    assert "99.5" not in reply.text and "sample figure" not in reply.text and "highest share" not in reply.text


class _TwoReplies(_OneReply):
    """The first request gets ``first``; every later one gets ``second``."""

    def __init__(self, first: str, second: str) -> None:
        super().__init__(first)
        self.later = _OneReply(second).reply
        self.asked: list[Any] = []

    async def create(self, **kwargs: Any) -> Any:
        self.asked.append(kwargs)
        return self.reply if len(self.asked) == 1 else self.later


@pytest.mark.parametrize("first, told_text", [
    (DRAFT, '"99.5%"'),
    (RANKING, "the tool results hold no claims-paid share or garage count with a named source"),
])
def test_with_the_flag_on_the_retry_says_what_to_leave_out_and_no_person_is_asked(conn, make_renewal, monkeypatch, first, told_text) -> None:
    from app.ai.agent import ClaudeAssistant

    monkeypatch.setenv(FLAG, "on")
    clean = "I can't pick for you. The cover is the same in all of them, and the choice is yours."
    client = _TwoReplies(first, clean)
    reply = ask(conn, make_renewal(state="engaged"), "which one should I take?", ClaudeAssistant(lambda: client))
    assert reply.answered_by == "model" and reply.text == clean and reply.handoff_reason is None
    told = str(client.asked[-1]["messages"]) + str(client.asked[-1].get("system", ""))
    assert told_text in told


def test_the_ranking_hook_needs_the_flag_and_no_sourced_figure(monkeypatch) -> None:
    result = {"options": [{"insurer_name": "HDFC ERGO", "insurer_code": "HDFC_ERGO", "premium": 15508}]}
    ledger = figures.Ledger([("compare_quotes", result)])
    assert binding.check(RANKING, ledger).problems == []  # nothing to read the ranking from: not checked
    monkeypatch.setenv(FLAG, "on")
    assert [p.text for p in binding.check(RANKING, ledger).problems] == ["highest share"]
    assert binding.check("HDFC ERGO has the lowest premium.", ledger).problems == []


# ------------------------------------------------------------------- 4 (nit). the simulated claims question


def test_with_the_flag_on_the_claims_question_says_no_published_figure_is_on_hand(conn, make_renewal, monkeypatch) -> None:
    line = cards_tata.NO_SOURCED_FIGURE["en"]
    assert line not in ask(conn, make_renewal(state="engaged"), "Which insurer has the best claims paid?").text
    monkeypatch.setenv(FLAG, "on")
    for text in SAMPLE_QUESTIONS:
        reply = ask(conn, make_renewal(state="engaged"), text)
        assert line in reply.text
        assert figures.match(reply.text, figures.Ledger(reply.tool_calls)).unsupported == []
    hinglish = ask(conn, make_renewal(state="engaged"), "kaunsa lena chahiye?")
    assert hinglish.text and "99.5" not in hinglish.text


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
    ("Source: published annual report (sample), 2025", False),
    ("Source: sample figures, 2025", False),
    ("Source: unknown source, 2025", False),
    ("Source: placeholder data, 2025", False),
    ("Source: not available yet, 2025", False),
    ("Source: n/a 2025", False),
    ("Source: TBD 2025", False),
    ("Source: test data, 2025", False),
    ("Source: demo panel, 2025", False),
    ("Source: GI Council, 2025", True),
    ("Source: Tata AIG public disclosure, 2025", True),
    ("Source: Contest Insurance Review, 2025", False),  # not a publisher on the allowlist
    ("Source: to be confirmed, 2025", False),
    ("Source: pending, 2025", False),
    ("Source: mock data, 2025", False),
    ("Source: illustrative, 2025", False),
    ("Source: hypothetical, 2025", False),
    ("Source: made up, 2025", False),
    ("Source: our guess, 2025", False),
    ("Source: lorem ipsum, 2025", False),
    ("Source: T.B.D., 2025", False),
    ("Source: source, 2025", False),
    ("Source: data, 2025", False),
    ("Source: figure, 2025", False),
    ("Source: x, 2025", False),
    ("Source: FY2025, 2025", False),
    ("Source: Q3, 2025", False),
    ("Source: mock IRDAI annual report, 2025", False),
    ("Source: IRDAI annual report (illustrative), 2025", False),
    ("Source: I.R.D.A.I., 2025", True),
    ("Source: General Insurance Council, 2025", True),
    ("Source: HDFC ERGO annual report, 2025", True),
    ("source: IRDAI annual report, 2025", True),
    ("sample figure", False),
    ("Sample figure", False),
    ("SAMPLE FIGURE", False),
    (" sample figure ", False),
    ("Source:    , 2025", False),
    ("Source: , 2025", False),
    ("Source:", False),
    ("Source: n/a, 2025", False),
    ("Source: N/A, 2025", False),
    ("Source: -, 2025", False),
    ("Source: —, 2025", False),
    ("Source: none, 2025", False),
    ("Source: sample, 2025", False),
    ("Source: sample figure, 2025", False),
    ("Source: Unknown, 2025", False),
    ("Source: TBD, 2025", False),
    ("Source: ?, 2025", False),
    ("Source: null, 2025", False),
    ("Source: not applicable, 2025", False),
    ("Source: dummy, 2025", False),
    ("Source: test, 2025", False),
    ("Source: estimate, 2025", False),
    ("Source: example, 2025", False),
    ("Source: 2025", False),
    ("Source: 2025, 2025", False),
    ("Source: 12345", False),
    ("Source: IRDAI, 2025", True),
    ("Source: insurer public disclosure 2025", True),
    ("IRDAI annual report, 2025", False),
    ("", False),
    (None, False),
])
def test_is_sourced_needs_a_named_source(label, expected) -> None:
    assert cards_tata.is_sourced({"value": 99.5, "label": label}) is expected


def test_a_non_source_on_the_panel_is_not_printed_through_the_engine(conn, make_renewal, monkeypatch) -> None:
    renewal = make_renewal()
    quote_set = store.current_quote_set(conn, renewal["id"])
    for quote in quote_set.quotes:
        quote.garages.label = "Source: mock data, 2025"
        quote.claims_paid.label = "Source: to be confirmed, 2025"
    shown = compare.shortlist(quote_set, "HDFC_ERGO", also="TATA_AIG")
    monkeypatch.setenv(FLAG, "on")
    text = "\n".join(m.text for m in cards.comparison_card(renewal, quote_set, shown))
    text += "\n".join(m.text for m in cards.prices_card(renewal, quote_set, shown, also="TATA_AIG"))
    assert "mock data" not in text and "to be confirmed" not in text and "garages" not in text


def test_a_figure_without_a_value_is_never_sourced() -> None:
    assert cards_tata.is_sourced({"value": None, "label": "Source: IRDAI annual report, 2025"}) is False
    assert cards_tata.is_sourced(None) is False


# ------------------------------------------------------- review of PR #37: the taps after the card, and the tool sort


def _tap(renewal_id: int, tap_id: str, title: str = "") -> list[dict]:
    from app.engine.conversation import handle_inbound

    kind = "list" if tap_id.startswith(("sort:", "help_me_choose")) else "button"
    return asyncio.run(handle_inbound(renewal_id, InboundMessage(kind=kind, id=tap_id, text=title or tap_id)))


def _shown_text(sent: list[dict]) -> str:
    return "\n".join(message["body"].get("text", "") for message in sent)


def _reminded(make_renewal) -> dict:
    from app.engine.reminders import send_reminder

    renewal = make_renewal()
    send_reminder(renewal["id"], "operator")
    _tap(renewal["id"], "see_options", "View policy details")
    return renewal


def test_with_the_flag_off_help_me_choose_still_shows_the_sample_figure(conn, make_renewal) -> None:
    text = _shown_text(_tap(_reminded(make_renewal)["id"], "help_me_choose", "Help me choose"))
    assert "99.5" in text and "(Demo: claims-paid figures are samples, not published data.)" in text


def test_with_the_flag_on_help_me_choose_shows_no_sample_figure(conn, make_renewal, monkeypatch) -> None:
    monkeypatch.setenv(FLAG, "on")
    renewal = _reminded(make_renewal)
    text = _shown_text(_tap(renewal["id"], "help_me_choose", "Help me choose"))
    assert text and "99.5" not in text and "claims paid" not in text.lower()
    assert "sample figure" not in text and "samples, not published" not in text
    assert "SBI General" in text  # the card is still there: lowest premium, workshop, current insurer


@pytest.mark.parametrize("sort, sample", [("claims", "91.8"), ("garages", "16,000")])
def test_with_the_flag_off_the_sorted_card_still_sorts_on_sample_figures(conn, make_renewal, monkeypatch, sort, sample) -> None:
    monkeypatch.setenv("RENEWALS_HELP_ME_CHOOSE_ROW", "on")
    renewal = _reminded(make_renewal)
    _tap(renewal["id"], "choose_for")  # RR-102: the sort buttons are on the question card this row opens
    assert sample in _shown_text(_tap(renewal["id"], f"sort:{sort}"))


@pytest.mark.parametrize("sort, sample", [("claims", "91.8"), ("garages", "16,000")])
def test_with_the_flag_on_the_sorted_card_is_in_price_order_with_no_sample_figure(conn, make_renewal, monkeypatch, sort, sample) -> None:
    monkeypatch.setenv("RENEWALS_HELP_ME_CHOOSE_ROW", "on")
    monkeypatch.setenv(FLAG, "on")
    renewal = _reminded(make_renewal)
    _tap(renewal["id"], "choose_for")  # RR-102: the sort buttons are on the question card this row opens
    sent = _tap(renewal["id"], f"sort:{sort}")
    text = _shown_text(sent)
    assert sample not in text and "sample figure" not in text and "samples, not published" not in text
    assert "Claims and garage figures are not shown here, so this list is in price order." in text
    quote_set = store.current_quote_set(conn, renewal["id"])
    by_price = [q.insurer_name for q in sorted(quote_set.quotes, key=lambda q: (q.premium.total, q.insurer_code))]
    listed = [line.split(". ", 1)[1].split(":", 1)[0] for line in text.splitlines() if line[:1].isdigit() and ". " in line]
    assert listed == by_price


def test_the_tap_hook_swaps_only_the_two_original_handlers(monkeypatch) -> None:
    from app.engine import cards_choose, handlers_more, registry

    assert registry.dispatch("help_me_choose") is handlers_more.help_me_choose
    assert registry.dispatch("sort:claims") is cards_choose.answer
    monkeypatch.setenv(FLAG, "on")
    assert registry.dispatch("help_me_choose") is not handlers_more.help_me_choose
    assert registry.dispatch("sort:claims") is not cards_choose.answer
    assert registry.dispatch("see_options") is registry._exact["see_options"]
    stub = lambda conn, renewal_id, tap_id: None  # noqa: E731
    monkeypatch.setitem(registry._exact, "help_me_choose", stub)
    assert registry.dispatch("help_me_choose") is stub


def test_the_sourced_quote_set_keeps_sourced_figures_and_leaves_the_original_alone(conn, make_renewal, monkeypatch) -> None:
    quote_set = store.current_quote_set(conn, make_renewal()["id"])
    quote_set.quotes[0].claims_paid.label = "Source: IRDAI annual report, 2025"
    cleaned = cards_tata.sourced_quote_set(quote_set)
    assert cleaned.quotes[0].claims_paid.value == quote_set.quotes[0].claims_paid.value
    assert all(q.garages is None for q in cleaned.quotes)
    assert all(q.claims_paid is None for q in cleaned.quotes[1:])
    assert all(q.claims_paid is not None and q.garages is not None for q in quote_set.quotes)


@pytest.mark.parametrize("sort", ["claims", "garages"])
def test_with_the_flag_on_the_tool_sort_on_sample_figures_falls_back_to_price(conn, make_renewal, monkeypatch, sort) -> None:
    from app.ai.tools import ToolBox

    renewal = make_renewal(state="quotes_shown")
    before = ToolBox(conn, renewal["id"]).call("compare_quotes", {"insurers": [], "sort": sort})
    assert before["sorted_by"] == sort
    monkeypatch.setenv(FLAG, "on")
    after = ToolBox(conn, renewal["id"]).call("compare_quotes", {"insurers": [], "sort": sort})
    assert after["sorted_by"] == "price"
    premiums = [(option["premium"], option["insurer_code"]) for option in after["options"]]
    assert premiums == sorted(premiums)
    assert {o["insurer_code"] for o in after["options"]} == {o["insurer_code"] for o in before["options"]}


def test_the_tool_filter_keeps_a_sort_whose_figures_are_all_sourced(monkeypatch) -> None:
    sourced = {"value": 99.5, "label": "Source: IRDAI annual report, 2025"}
    result = {"sorted_by": "claims", "options": [
        {"insurer_code": "B", "premium": 200, "claims_paid": sourced}, {"insurer_code": "A", "premium": 100}]}
    monkeypatch.setenv(FLAG, "on")
    assert cards_tata.for_the_assistant(result) == result
    result["options"][1]["garages"] = {"value": 10, "label": "sample figure"}
    kept = cards_tata.for_the_assistant(result)  # a garage figure went, the claims sort stays
    assert kept["sorted_by"] == "claims" and [o["insurer_code"] for o in kept["options"]] == ["B", "A"]
    result["sorted_by"] = "garages"
    resorted = cards_tata.for_the_assistant(result)
    assert resorted["sorted_by"] == "price" and [o["insurer_code"] for o in resorted["options"]] == ["A", "B"]
