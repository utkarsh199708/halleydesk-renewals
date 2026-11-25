"""Defects found in the final rehearsal, each pinned by a test (PRD 14, FR-22, FR-43, FR-60, FR-63).

* The first question of a demo was slow: the server now warms the Claude assistant up, and only the server does.
* The browser console showed a missing icon.
* A handoff nobody had picked up read as "with a person".
* An amount could be matched to a count with the same value in the console's figure table.
* The simulated assistant missed everyday questions (a better price, letting the policy expire,
  the price without zero depreciation, a payment made elsewhere) and answered an off-topic one
  as if it were about insurers.
* Times in the payloads sent to the mock platform carried fractions of a second.

No key and no network: the warm-up tests replace the model call with a fake.
"""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import app.ai as ai
from app import clock, metrics
from app.ai import figures, prompt
from app.ai.language import detect
from app.ai.simulated import SimulatedAssistant
from app.ai.tools import ToolBox
from app.engine import conversation
from app.models import AssistantReply, TurnContext

FEED = Path(__file__).resolve().parent.parent / "app" / "data" / "v2_renewals_due.json"
PLACEHOLDER_KEY = "not-a-real-key-for-tests"
BANNED = re.compile(r"\b(best|recommended|top pick|should buy|guaranteed|last chance|hurry|only today)\b", re.I)


@pytest.fixture(autouse=True)
def _warm_up_off():
    ai.disable_warm_up()
    yield
    ai.disable_warm_up()


@pytest.fixture
def rohan(make_renewal) -> dict[str, Any]:
    return make_renewal(state="quotes_shown")


@pytest.fixture
def ananya(make_renewal) -> dict[str, Any]:
    """Ananya Deshpande's record from the demo feed: one claim, a bank on the policy."""
    item = next(i for i in json.loads(FEED.read_text(encoding="utf-8"))["items"]
                if i["customer"]["full_name"] == "Ananya Deshpande")
    sections = {key: item[key] for key in ("renewal_id", "policy", "vehicle", "customer", "dealer", "kyc")}
    return make_renewal(record=sections, state="engaged")


def ask(conn: Any, renewal: dict[str, Any], text: str, language: str = "en") -> AssistantReply:
    ctx = TurnContext(renewal_id=renewal["id"], text=text, language=language, state=renewal["state"], now=clock.now(),
                      conn=conn)
    return asyncio.run(SimulatedAssistant().reply(ctx))


def tools_used(reply: AssistantReply) -> list[str]:
    return [call["name"] for call in reply.tool_calls]


def grounded(reply: AssistantReply) -> bool:
    return figures.match(reply.text, figures.Ledger(reply.tool_calls)).unsupported == []


# ------------------------------------------------------------------------------------------------ the warm-up


def test_warm_up_does_nothing_until_the_server_turns_it_on(client, monkeypatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", PLACEHOLDER_KEY)
    assert ai.assistant_status()["mode"] == "claude"
    assert ai.request_warm_up() is False  # the test app was built without warm_assistant
    assert client.post("/api/demo/reset").status_code == 200  # the reset asks for a warm-up: still nothing
    assert ai.request_warm_up() is False


def test_warm_up_needs_the_claude_assistant() -> None:
    async def scenario() -> bool:
        ai.enable_warm_up()
        return ai.request_warm_up()

    assert asyncio.run(scenario()) is False  # no key: the simulated assistant has nothing to warm


def test_warm_up_runs_in_the_background_and_at_most_once_a_minute(monkeypatch) -> None:
    import app.ai.agent as agent

    monkeypatch.setenv("ANTHROPIC_API_KEY", PLACEHOLDER_KEY)
    calls: list[int] = []

    async def fake_warm_up() -> bool:
        calls.append(1)
        return True

    monkeypatch.setattr(agent, "warm_up", fake_warm_up)

    async def scenario() -> tuple[bool, bool]:
        ai.enable_warm_up()
        first, second = ai.request_warm_up(), ai.request_warm_up()
        for _ in range(100):
            if calls:
                break
            await asyncio.sleep(0.02)
        return first, second

    assert asyncio.run(scenario()) == (True, False)
    assert calls == [1]


def test_a_failed_warm_up_is_swallowed(monkeypatch) -> None:
    import app.ai.agent as agent

    monkeypatch.setenv("ANTHROPIC_API_KEY", PLACEHOLDER_KEY)

    async def broken() -> bool:
        raise RuntimeError("no network")

    monkeypatch.setattr(agent, "warm_up", broken)

    async def scenario() -> bool:
        ai.enable_warm_up()
        started = ai.request_warm_up()
        await asyncio.sleep(0.2)
        return started

    assert asyncio.run(scenario()) is True  # nothing raised; the first real turn simply does the work itself


def test_the_server_app_enables_the_warm_up_and_turns_it_off_again() -> None:
    from app.main import create_app

    with TestClient(create_app(seed_on_start=False, warm_assistant=True)) as test_client:
        assert test_client.get("/healthz").status_code == 200
        assert ai.request_warm_up() is False  # enabled, but there is no key in the tests
        assert ai._warm_loop is not None
    assert ai._warm_loop is None


# ------------------------------------------------------------------------------------------------ pages and console


def test_the_missing_icon_is_an_empty_answer_not_an_error(client) -> None:
    response = client.get("/favicon.ico")
    assert response.status_code == 204 and response.content == b""


def test_a_handoff_waits_for_a_person_until_someone_takes_over(conn, make_renewal) -> None:
    renewal = make_renewal(state="quotes_shown")
    assert conversation.raise_handoff(conn, renewal["id"], "the owner asked for a person.")
    row = metrics.needs_person(conn)[0]
    assert row["handled_by"] == "operator" and row["taken_over"] is False
    assert row["summary"].endswith("Why a person is needed: the owner asked for a person.")  # one full stop, not two
    conversation.takeover(renewal["id"], "operator")
    assert metrics.needs_person(conn)[0]["taken_over"] is True


def test_the_console_shows_waiting_and_offers_the_takeover_only_then() -> None:
    script = (Path(__file__).resolve().parent.parent / "web" / "js" / "console.js").read_text(encoding="utf-8")
    assert "Waiting for a person" in script and "row.taken_over" in script
    assert "Refused: " in script  # a refused reminder says so, with its reason


def test_the_book_fits_the_split_view() -> None:
    web = Path(__file__).resolve().parent.parent / "web"
    assert "<th>Mobile</th>" not in (web / "console.html").read_text(encoding="utf-8")
    assert "book-mobile" in (web / "js" / "console.js").read_text(encoding="utf-8")  # the masked mobile sits under the name


# ------------------------------------------------------------------------------------------------ figures and tools


def test_an_amount_is_matched_to_a_money_field_before_a_count() -> None:
    ledger = figures.Ledger([{"name": "get_quotes", "input": {}, "result": {
        "quotes": [{"garages": {"value": 3000}, "claims_paid": {"value": 35.0},
                    "breakdown": {"addon_lines": {"zero_dep": 3000}}, "ncb_percent": 35}],
    }}])
    amount = figures.match("Zero dep costs ₹3,000 before GST.", ledger)
    count = figures.match("It has 3,000 garages.", ledger)
    share = figures.match("Your bonus is 35%.", ledger)
    assert amount.unsupported == [] and amount.sources[0]["field"].endswith("addon_lines.zero_dep")
    assert count.unsupported == [] and count.sources[0]["field"].endswith("garages.value")
    assert share.unsupported == [] and "claims_paid" in share.sources[0]["field"] or "percent" in share.sources[0]["field"]


def test_the_lapse_note_carries_the_end_date_and_the_bonus_window(conn, rohan) -> None:
    note = ToolBox(conn, rohan["id"]).call("explain_term", {"term": "what happens if my policy expires"})
    assert note["found"] and note["term"] == "lapse"
    figure = note["your_figure"]
    assert figure["policy_end_date"] == rohan["expiry_date"] and figure["days_left"] == 30 and figure["lapsed"] is False
    assert figure["bonus_kept_if_renewed_within_days_of_the_end_date"] == 90


def test_platform_payload_times_are_whole_seconds(conn, rohan) -> None:
    from app.v2 import builders, get_adapter

    clock.set_fixed(clock.now().replace(microsecond=123456))
    status = builders.build_status(rohan, "replied", {}, conn=conn)
    assert status.occurred_at.microsecond == 0
    ack = get_adapter().push_status(conn, status)
    assert ack.accepted and ack.received_at.microsecond == 0


# ------------------------------------------------------------------------------------------------ simulated assistant


def test_a_better_price_request_gets_the_no_discount_answer(conn, rohan) -> None:
    reply = ask(conn, rohan, "any chance of a better price if I renew today itself?")
    assert reply.text.startswith("I can't give a discount") and "without zero depreciation" in reply.text
    assert grounded(reply) and not BANNED.search(reply.text) and reply.handoff_reason is None


def test_letting_the_policy_expire_is_answered_from_the_lapse_note(conn, rohan) -> None:
    reply = ask(conn, rohan, "what happens if I just let the policy expire?")
    assert "explain_term" in tools_used(reply)
    assert "not insured" in reply.text and "within 90 days" in reply.text
    assert grounded(reply) and not BANNED.search(reply.text)


def test_an_off_topic_question_is_not_read_as_which_insurer(conn, rohan) -> None:
    reply = ask(conn, rohan, "can you suggest a good restaurant near Dwarka for tonight?")
    assert reply.text.startswith("That's outside what I can help with here")
    assert "compare_quotes" not in tools_used(reply) and not reply.show_options


@pytest.mark.parametrize("text", ["what do you suggest?", "which insurer do you recommend?", "which one should I take?"])
def test_asking_for_a_pick_still_gets_the_short_version(conn, rohan, text) -> None:
    reply = ask(conn, rohan, text)
    assert reply.text.startswith("I can't pick for you") and grounded(reply) and not BANNED.search(reply.text)


def test_a_payment_claimed_before_any_choice_is_checked_and_changes_nothing(conn, ananya) -> None:
    before = dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (ananya["id"],)).fetchone())
    reply = ask(conn, ananya, "I already paid yesterday through my bank app")
    assert "get_status" in tools_used(reply) and "I don't see a payment" in reply.text
    after = dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (ananya["id"],)).fetchone())
    assert after == before
    assert conn.execute("SELECT COUNT(*) FROM payments").fetchone()[0] == 0


def test_hinglish_why_is_my_bonus_zero_explains_the_bonus(conn, ananya) -> None:
    reply = ask(conn, ananya, "mera NCB zero kyun ho gaya?", "hinglish")
    assert "explain_term" in tools_used(reply) and "20%" in reply.text and "0%" in reply.text
    assert grounded(reply) and detect(reply.text) == "hinglish"


def test_hinglish_price_without_zero_dep_states_both_prices_and_the_gap(conn, ananya) -> None:
    reply = ask(conn, ananya, "zero dep hata dun toh kitna bachega?", "hinglish")
    quote_calls = [call for call in reply.tool_calls if call["name"] == "get_quotes"]
    assert len(quote_calls) == 2 and "zero_dep" not in quote_calls[1]["input"]["addons"]
    with_zero, without_zero = (next(q["premium"] for q in call["result"]["quotes"] if q["is_current_insurer"])
                               for call in quote_calls)
    assert with_zero > without_zero
    for amount in (with_zero, without_zero, with_zero - without_zero):
        assert any(figure.value == amount for figure in figures.extract_figures(reply.text)), reply.text
    assert "Change cover" in reply.text and grounded(reply) and detect(reply.text) == "hinglish"
    assert not reply.show_options and reply.handoff_reason is None


def test_without_zero_dep_when_the_cover_has_none(conn, make_renewal) -> None:
    renewal = make_renewal(policy={"addons": ["roadside_assistance"]}, state="quotes_shown")
    reply = ask(conn, renewal, "what if I remove zero dep?")
    assert "does not include zero depreciation" in reply.text


# ------------------------------------------------------------------------------------------------ the prompt


def test_the_prompt_carries_the_lines_the_rehearsal_asked_for() -> None:
    text = prompt.SYSTEM_PROMPT
    assert "only in a reply where you call show_options" in text
    assert "Do not rank or count insurers yourself" in text
    assert "A standard message follows yours" in text
    assert 'call explain_term with "lapse"' in text


# ------------------------------------------------------------------------------------------------ names from the code


def test_a_draft_that_shows_a_field_name_fails_the_wording_check() -> None:
    from app.ai import grounding

    ledger = grounding.build_ledger([{"name": "compare_quotes", "input": {}, "result": {
        "options": [{"difference_vs_current": -560, "premium": 14948}]}}])
    leaked = 'SBI General is ₹560 cheaper ("difference_vs_current" from the comparison).'
    verdict = grounding.verify(leaked, ledger, language="en")
    assert not verdict.ok and verdict.banned == ["difference_vs_current"] and verdict.unsupported == []
    assert "Never show the name of a tool or a data field" in verdict.feedback()
    assert grounding.verify("SBI General is ₹560 cheaper.", ledger, language="en").ok


@pytest.mark.parametrize("text", [
    "Your policy number is DEMO-SBI_GENERAL-2026-000101.",          # upper case: a policy number, not a field
    "Zero dep costs ₹14,948 here. It is a well-known add-on.",       # hyphens and plain words
    "Reference DEMO-PAY-7F3A21 is confirmed.",
])
def test_ordinary_text_is_not_taken_for_a_field_name(text) -> None:
    from app.ai import grounding

    assert grounding.find_internal_names(text) == []


def test_no_captured_draft_shows_a_field_name() -> None:
    from app.ai import grounding

    fixture = Path(__file__).resolve().parent / "fixtures" / "model_drafts.json"
    drafts = json.loads(fixture.read_text(encoding="utf-8"))["drafts"]
    assert len(drafts) >= 20
    assert [d["id"] for d in drafts if grounding.find_internal_names(d["draft"])] == []


# ------------------------------------------------------------------------------------------------ "the card is just below"


class _OneReply:
    """A stand-in for the SDK client: it answers every request with the same finished reply."""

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


def _model_reply(conn: Any, renewal: dict[str, Any], words: str, language: str = "en") -> AssistantReply:
    from app.ai.agent import ClaudeAssistant

    ctx = TurnContext(renewal_id=renewal["id"], text="which one should I take?", language=language,
                      state=renewal["state"], now=clock.now(), conn=conn)
    return asyncio.run(ClaudeAssistant(lambda: _OneReply(words)).reply(ctx))


@pytest.mark.parametrize("words,language,expected", [
    ("I can't pick for you. To choose, use the Choose button on the price card just below.", "en", True),
    ("The card is just below, with the buttons.", "en", True),
    ("Price card neeche hai, wahan Choose button se chuniye.", "hinglish", True),
    ("I can't pick for you. The Choose button is on the price card above.", "en", False),
    ("The choice is yours.", "en", False),
])
def test_a_reply_that_says_the_card_is_below_gets_the_card(conn, rohan, words, language, expected) -> None:
    reply = _model_reply(conn, rohan, words, language)
    assert reply.answered_by == "model" and reply.text == words
    assert reply.show_options is expected and reply.handoff_reason is None


def test_the_promised_card_really_follows_the_reply(conn, rohan) -> None:
    from app.ai.agent import ClaudeAssistant
    from app.models import InboundMessage

    words = "I can't pick for you. To choose, use the Choose button on the price card just below."
    assistant = ClaudeAssistant(lambda: _OneReply(words))
    sent = asyncio.run(conversation.handle_inbound(
        rohan["id"], InboundMessage(kind="text", text="which one should I take?"), assistant=assistant))
    kinds = [m["kind"] for m in sent if m["direction"] == "out"]
    assert kinds == ["text", "list"]  # the answer, then the standard price card
    state = conn.execute("SELECT state, chosen_quote_id FROM renewals WHERE id = ?", (rohan["id"],)).fetchone()
    assert state["state"] == "quotes_shown" and state["chosen_quote_id"] is None  # nothing was chosen


# ------------------------------------------------------------------------------------------------ reset


def test_seeded_receipts_read_the_same_after_every_reset(client) -> None:
    """FR-47: the cast's payment references are fixed, so two resets give the same chats word for word."""

    def receipts() -> list[str]:
        found = []
        for conversation_row in client.get("/api/sim/conversations").json():
            for item in client.get(f"/api/sim/conversations/{conversation_row['id']}/messages").json():
                text = item["body"].get("text", "")
                if "DEMO-PAY-" in text:
                    found.append(text)
        return found

    assert client.post("/api/demo/reset").status_code == 200
    first = receipts()
    assert client.post("/api/demo/reset").status_code == 200
    assert first and receipts() == first
