"""The Claude assistant with a scripted fake client: no key, no network (app/ai/agent.py, app/ai/prompt.py;
PRD 11.6, rules R-1 and R-5, FR-18, FR-23, FR-25, FR-60)."""

from __future__ import annotations

import asyncio
import copy
import json
import logging
from typing import Any

import anthropic
import httpx2
import pytest

import app.ai as ai
from app import audit, clock
from app.ai import agent, prompt
from app.ai.agent import ClaudeAssistant
from app.ai.tools import TOOL_SCHEMAS
from app.engine.conversation import handle_inbound
from app.models import AssistantReply, InboundMessage, TurnContext

FORBIDDEN_KEYS = ("temperature", "top_p", "top_k", "thinking", "fallbacks")
SECRET_PHRASE = "zebra umbrella question"  # stands for the owner's words in the log test


# ------------------------------------------------------------------ the scripted fake client


def text(words: str) -> dict[str, Any]:
    return {"type": "text", "text": words}


def thinking(signature: str = "sig-1") -> dict[str, Any]:
    return {"type": "thinking", "thinking": "", "signature": signature}


def use(name: str, tool_input: dict[str, Any] | None = None, tool_id: str = "toolu_1") -> dict[str, Any]:
    return {"type": "tool_use", "id": tool_id, "name": name, "input": tool_input or {}}


def message(*blocks: dict[str, Any], stop: str = "end_turn") -> anthropic.types.Message:
    """A response of the real SDK type, built from plain blocks."""
    return anthropic.types.Message.model_validate({
        "id": "msg_test", "type": "message", "role": "assistant", "model": "claude-haiku-5-5", "content": list(blocks),
        "stop_reason": stop, "stop_sequence": None,
        "usage": {"input_tokens": 1200, "output_tokens": 80, "cache_read_input_tokens": 900,
                  "cache_creation_input_tokens": 0},
    })


def _request() -> httpx2.Request:
    return httpx2.Request("POST", "https://api.anthropic.com/v1/messages")


def api_error(status: int) -> anthropic.APIStatusError:
    kind = {400: anthropic.BadRequestError, 429: anthropic.RateLimitError, 500: anthropic.InternalServerError}[status]
    return kind("the service said no", response=httpx2.Response(status, request=_request()), body=None)


class FakeMessages:
    """Plays a script: each step is a response, an exception to raise, or a coroutine function to await."""

    def __init__(self, script: list[Any]) -> None:
        self.script = list(script)
        self.requests: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any) -> Any:
        self.requests.append(copy.deepcopy(kwargs))
        assert self.script, "the assistant made more requests than the script has replies"
        step = self.script.pop(0)
        if isinstance(step, BaseException):
            raise step
        if callable(step):
            return await step()
        return step


class FakeClient:
    def __init__(self, *script: Any) -> None:
        self.messages = FakeMessages(list(script))

    @property
    def requests(self) -> list[dict[str, Any]]:
        return self.messages.requests


def assistant_for(client: FakeClient, **options: Any) -> ClaudeAssistant:
    return ClaudeAssistant(lambda: client, **options)


def ask(conn: Any, renewal: dict[str, Any], assistant: ClaudeAssistant, words: str, **fields: Any) -> AssistantReply:
    ctx = TurnContext(renewal_id=renewal["id"], text=words, language=fields.pop("language", "en"),
                      state=fields.pop("state", renewal["state"]), now=clock.now(), conn=conn, **fields)
    return asyncio.run(assistant.reply(ctx))


def row(conn: Any, renewal_id: int) -> dict[str, Any]:
    return dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone())


def stored_history(conn: Any, renewal_id: int) -> list[dict[str, Any]]:
    return json.loads(row(conn, renewal_id)["llm_history"] or "[]")


def audited(conn: Any, renewal_id: int, action: str) -> list[dict[str, Any]]:
    return audit.list(conn, renewal_id, action=action)


def tool_results(request: dict[str, Any]) -> list[dict[str, Any]]:
    """The tool_result blocks of the last message in a request."""
    last = request["messages"][-1]
    assert last["role"] == "user" and isinstance(last["content"], list)
    return last["content"]


@pytest.fixture
def rohan(make_renewal) -> dict[str, Any]:
    return make_renewal(state="quotes_shown")


# ------------------------------------------------------------------ the request shape


def test_the_request_has_the_shape_the_model_needs(conn, rohan) -> None:
    client = FakeClient(message(thinking(), text("Hello Rohan. Ask me anything about your renewal.")))
    reply = ask(conn, rohan, assistant_for(client), "hello")

    (request,) = client.requests
    assert request["model"] == "claude-haiku-5-5"
    assert request["max_tokens"] == 8000
    assert request["output_config"] == {"effort": "low"}
    assert request["system"] == [
        {"type": "text", "text": prompt.SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}},
    ]
    assert request["tools"] == TOOL_SCHEMAS and len(request["tools"]) == 8
    assert all(tool["strict"] is True for tool in request["tools"])
    assert not set(request) & set(FORBIDDEN_KEYS)
    assert set(request) == {"model", "max_tokens", "output_config", "system", "tools", "messages", "cache_control"}

    user, context = request["messages"]
    assert user == {"role": "user", "content": "hello"}
    assert context["role"] == "system" and context["content"].startswith(prompt.TURN_CONTEXT_HEADING)
    assert request["messages"][-1]["role"] != "assistant"  # no prefill
    assert (reply.answered_by, reply.text) == ("model", "Hello Rohan. Ask me anything about your renewal.")


def test_the_effort_and_the_model_come_from_the_settings(conn, rohan, monkeypatch) -> None:
    monkeypatch.setenv("RENEWALS_LLM_EFFORT", "medium")
    monkeypatch.setenv("RENEWALS_LLM_MODEL", "claude-haiku-5-5")
    client = FakeClient(message(text("Hello.")), message(text("Hello again.")))
    assistant = assistant_for(client)
    ask(conn, rohan, assistant, "hi")
    assert client.requests[0]["output_config"] == {"effort": "medium"}

    monkeypatch.setenv("RENEWALS_LLM_EFFORT", "as much as you like")  # not a level: the default is sent
    ask(conn, rohan, assistant, "hi again")
    assert client.requests[1]["output_config"] == {"effort": "low"}


def test_the_model_never_gets_the_mobile_number_or_the_email(conn, rohan) -> None:
    client = FakeClient(
        message(use("get_renewal", tool_id="t1"), use("get_status", tool_id="t2"), stop="tool_use"),
        message(text("Your Tata Nexon is with HDFC ERGO.")),
    )
    ask(conn, rohan, assistant_for(client), "what car is this about?")
    sent = json.dumps(client.requests, ensure_ascii=False)
    assert "0000000101" not in sent and "example.com" not in sent
    assert "Rohan" in sent and "DL3CAB1234" in sent  # the first name and the vehicle do go


def test_the_warm_up_sends_the_same_prefix_and_asks_for_no_reply(conn, rohan) -> None:
    client = FakeClient(message(stop="max_tokens"), message(text("Hello Rohan.")), api_error(500))
    assert asyncio.run(agent.warm_up(lambda: client)) is True
    ask(conn, rohan, assistant_for(client), "hello")

    warm, real = client.requests
    assert warm["max_tokens"] == 0 and not set(warm) & set(FORBIDDEN_KEYS)
    for part in ("model", "system", "tools", "output_config"):  # the cached prefix is the one real turns use
        assert json.dumps(warm[part]) == json.dumps(real[part])
    assert asyncio.run(agent.warm_up(lambda: client)) is False  # a failure is reported, never raised
    assert stored_history(conn, rohan["id"])[0]["content"] == "hello"  # the warm-up is in no history


# ------------------------------------------------------------------ the tool loop


def test_a_two_round_tool_loop_returns_each_rounds_results_in_one_message(conn, rohan) -> None:
    before = row(conn, rohan["id"])
    client = FakeClient(
        message(thinking("sig-a"), use("get_renewal", tool_id="t1"), use("issue_policy", {"insurer": "SBI"}, "t2"),
                stop="tool_use"),
        message(use("compare_quotes", {"insurers": ["SBI General", "HDFC ERGO"]}, "t3"), stop="tool_use"),
        message(text("SBI General is ₹14,948 and HDFC ERGO is ₹15,508. I cannot issue a policy from here.")),
    )
    reply = ask(conn, rohan, assistant_for(client), "issue my policy with SBI")

    assert len(client.requests) == 3
    first_results = tool_results(client.requests[1])
    assert [item["tool_use_id"] for item in first_results] == ["t1", "t2"]  # both results, one user message
    assert all(item["type"] == "tool_result" for item in first_results)
    assert "is_error" not in first_results[0] and json.loads(first_results[0]["content"])["owner_first_name"] == "Rohan"
    assert first_results[1]["is_error"] is True and "Unknown tool" in first_results[1]["content"]
    (second_result,) = tool_results(client.requests[2])
    assert second_result["tool_use_id"] == "t3" and "is_error" not in second_result

    # The assistant's blocks go back as returned, the tool_use blocks included.
    echoed = client.requests[1]["messages"][-2]
    assert echoed["role"] == "assistant" and [block["type"] for block in echoed["content"]] == ["thinking", "tool_use", "tool_use"]

    assert reply.answered_by == "model"
    assert [call["name"] for call in reply.tool_calls] == ["get_renewal", "issue_policy", "compare_quotes"]
    assert "error" in reply.tool_calls[1]["result"]
    assert {source["figure"] for source in reply.sources} == {"₹14,948", "₹15,508"}
    assert all(source["tool"] == "compare_quotes" for source in reply.sources)

    # Rule R-1: the action tool the model asked for did nothing.
    after = row(conn, rohan["id"])
    assert {key for key in before if before[key] != after[key]} == {"llm_history", "llm_history_key"}
    assert conn.execute("SELECT COUNT(*) FROM policies").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM payments").fetchone()[0] == 0
    assert [item["detail"]["ok"] for item in audited(conn, rohan["id"], "tool_called")] == [True, False, True]
    assert ai.assistant_status()["last"] == "ok"


def test_bad_tool_input_is_an_error_result_and_the_loop_goes_on(conn, rohan) -> None:
    client = FakeClient(
        message(use("get_quotes", {"cover_type": "everything"}, "t1"), stop="tool_use"),
        message(text("I can show comprehensive, own damage or third party prices.")),
    )
    reply = ask(conn, rohan, assistant_for(client), "price for everything cover")
    (result,) = tool_results(client.requests[1])
    assert result["is_error"] is True and reply.answered_by == "model"


def test_more_than_six_tool_rounds_falls_back(conn, rohan) -> None:
    rounds = [message(use("get_status", tool_id=f"t{n}"), stop="tool_use") for n in range(7)]
    client = FakeClient(*rounds)
    reply = ask(conn, rohan, assistant_for(client), "what is my status?")
    assert len(client.requests) == 7 and reply.answered_by == "simulated"
    assert audited(conn, rohan["id"], "assistant_fallback")[-1]["detail"] == {"reason": "too many tool rounds", "answered_by": "rules"}


def test_the_two_requests_reach_the_reply(conn, rohan) -> None:
    client = FakeClient(
        message(use("show_options", tool_id="t1"), stop="tool_use"),
        message(text("The list is just below.")),
        message(use("request_person", {"reason": "the owner wants the bank's name removed"}, "t2"), stop="tool_use"),
        message(text("That is a change to the policy, so I have asked a person to help.")),
    )
    assistant = assistant_for(client)
    first = ask(conn, rohan, assistant, "show me the prices")
    assert first.show_options is True and first.handoff_reason is None
    second = ask(conn, rohan, assistant, "remove the bank's name")
    assert second.show_options is False and second.handoff_reason == "the owner wants the bank's name removed"


def test_a_reply_written_beside_a_request_tool_ends_the_turn_without_another_call(conn, rohan) -> None:
    """show_options and request_person return nothing the model needs, so the written reply is the reply."""
    client = FakeClient(
        message(thinking("sig-1"), text("Choosing is done with the Choose button. The list is just below."),
                use("show_options", tool_id="t1"), stop="tool_use"),
        message(text("Yes, HDFC ERGO is on it.")),
    )
    assistant = assistant_for(client)
    reply = ask(conn, rohan, assistant, "I'll take SBI General")

    assert len(client.requests) == 1
    assert (reply.answered_by, reply.show_options) == ("model", True)
    assert reply.text == "Choosing is done with the Choose button. The list is just below."
    history = stored_history(conn, rohan["id"])
    assert [item["role"] for item in history] == ["user", "system", "assistant", "user"]
    assert history[-1]["content"][0]["type"] == "tool_result" and history[-1]["content"][0]["tool_use_id"] == "t1"

    ask(conn, rohan, assistant, "is HDFC on the list?")  # the stored result goes out with the next turn
    following = client.requests[1]["messages"]
    assert following[:4] == history and [item["role"] for item in following[4:]] == ["user", "system"]


def test_a_reply_beside_a_reading_tool_waits_for_the_result(conn, rohan) -> None:
    client = FakeClient(
        message(text("Let me check the prices."), use("compare_quotes", tool_id="t1"), use("show_options", tool_id="t2"),
                stop="tool_use"),
        message(text("The lowest premium is ₹14,948 from SBI General. The list is just below.")),
    )
    reply = ask(conn, rohan, assistant_for(client), "what is the lowest price?")
    assert len(client.requests) == 2 and reply.text.startswith("The lowest premium is ₹14,948")
    assert reply.show_options is True


def test_an_empty_last_step_uses_the_reply_written_before_it(conn, rohan) -> None:
    client = FakeClient(
        message(use("compare_quotes", tool_id="t1"), stop="tool_use"),
        message(text("The lowest premium is ₹14,948 from SBI General."), use("get_status", tool_id="t2"), stop="tool_use"),
        message(thinking("sig-empty")),
        message(text("You're welcome.")),
    )
    assistant = assistant_for(client)
    reply = ask(conn, rohan, assistant, "what is the lowest price?")

    assert len(client.requests) == 3
    assert (reply.answered_by, reply.text) == ("model", "The lowest premium is ₹14,948 from SBI General.")
    history = stored_history(conn, rohan["id"])
    assert history[-1]["role"] == "user" and history[-1]["content"][0]["tool_use_id"] == "t2"
    assert "sig-empty" not in json.dumps(history)  # a message with only thinking cannot be sent back
    ask(conn, rohan, assistant, "thanks")
    assert client.requests[3]["messages"][: len(history)] == history


def test_a_bad_reply_beside_a_request_tool_still_gets_its_retry(conn, rohan) -> None:
    client = FakeClient(
        message(text("SBI General is ₹13,999. The list is just below."), use("show_options", tool_id="t1"), stop="tool_use"),
        message(text("The list is just below.")),
    )
    reply = ask(conn, rohan, assistant_for(client), "show me SBI")
    retry = client.requests[1]["messages"]
    assert [item["role"] for item in retry[-3:]] == ["assistant", "user", "system"]
    assert retry[-2]["content"][0]["type"] == "tool_result" and '"₹13,999"' in retry[-1]["content"]
    assert (reply.answered_by, reply.text, reply.show_options) == ("model", "The list is just below.", True)


# ------------------------------------------------------------------ the history is append-only


def test_three_turns_only_ever_append(conn, rohan) -> None:
    client = FakeClient(
        message(thinking("sig-turn-1"), use("get_renewal", tool_id="t1"), stop="tool_use"),
        message(thinking("sig-turn-1b"), text("Your policy ends on 25 Dec 2026.")),
        message(thinking("sig-turn-2"), text("Yes, you can keep HDFC ERGO.")),
        message(text("You're welcome.")),
    )
    assistant = assistant_for(client)
    ask(conn, rohan, assistant, "when does it end?")
    ask(conn, rohan, assistant, "can I keep my insurer?")
    ask(conn, rohan, assistant, "thanks")

    requests = client.requests
    assert len(requests) == 4
    for earlier, later in zip(requests, requests[1:]):
        count = len(earlier["messages"])
        assert later["messages"][:count] == earlier["messages"]  # nothing sent before is changed
        assert len(later["messages"]) > count
        assert json.dumps(later["system"]) == json.dumps(earlier["system"])
        assert json.dumps(later["tools"]) == json.dumps(earlier["tools"])

    # The thinking blocks went back exactly as they came, empty text and all.
    last = requests[-1]["messages"]
    blocks = [block for item in last if item["role"] == "assistant" for block in item["content"]]
    assert [block for block in blocks if block["type"] == "thinking"] == [
        {"type": "thinking", "thinking": "", "signature": "sig-turn-1"},
        {"type": "thinking", "thinking": "", "signature": "sig-turn-1b"},
        {"type": "thinking", "thinking": "", "signature": "sig-turn-2"},
    ]
    # Each turn's context sits after its user message and before the assistant's answer.
    roles = [item["role"] for item in last]
    assert roles == ["user", "system", "assistant", "user", "assistant", "user", "system", "assistant", "user", "system"]

    history = stored_history(conn, rohan["id"])
    assert history[: len(last)] == last and history[-1]["content"] == [{"type": "text", "text": "You're welcome."}]
    assert row(conn, rohan["id"])["llm_history_key"] == prompt.history_key()


def test_a_new_assistant_object_picks_the_stored_history_up(conn, rohan) -> None:
    """The factory makes a new assistant for every turn, so the history must come from the database."""
    first = FakeClient(message(thinking("sig-1"), text("Hello Rohan.")))
    ask(conn, rohan, assistant_for(first), "hello")
    second = FakeClient(message(text("Yes.")))
    ask(conn, rohan, assistant_for(second), "are you there?")
    assert second.requests[0]["messages"][:3] == first.requests[0]["messages"] + [
        {"role": "assistant", "content": [{"type": "thinking", "thinking": "", "signature": "sig-1"},
                                          {"type": "text", "text": "Hello Rohan."}]},
    ]


# ------------------------------------------------------------------ the key on the stored history


def test_a_history_stored_under_another_key_is_dropped_before_the_first_request(conn, rohan) -> None:
    old = [{"role": "user", "content": "an old question"},
           {"role": "system", "content": f"{prompt.TURN_CONTEXT_HEADING} old"},
           {"role": "assistant", "content": [{"type": "thinking", "thinking": "", "signature": "old-sig"},
                                             {"type": "text", "text": "an old answer"}]}]
    conn.execute("UPDATE renewals SET llm_history = ?, llm_history_key = ? WHERE id = ?",
                 (json.dumps(old), "key-of-an-older-prompt", rohan["id"]))
    client = FakeClient(message(text("Hello Rohan.")))
    reply = ask(conn, rohan, assistant_for(client), "hello")

    (request,) = client.requests
    assert [item["role"] for item in request["messages"]] == ["user", "system"]
    assert "an old question" not in json.dumps(request["messages"])
    (reset,) = audited(conn, rohan["id"], "assistant_history_reset")
    assert reset["actor"] == "assistant" and "changed" in reset["detail"]["reason"]
    assert row(conn, rohan["id"])["llm_history_key"] == prompt.history_key()
    assert len(stored_history(conn, rohan["id"])) == 3 and reply.answered_by == "model"


def test_a_400_on_a_replayed_history_resets_it_and_retries_once(conn, rohan) -> None:
    first = FakeClient(message(thinking("sig-1"), text("Hello Rohan.")))
    ask(conn, rohan, assistant_for(first), "hello")

    client = FakeClient(api_error(400), message(text("Yes, I'm here.")))
    reply = ask(conn, rohan, assistant_for(client), "are you there?")

    replayed, fresh = client.requests
    assert len(replayed["messages"]) == 5 and replayed["messages"][0]["content"] == "hello"
    assert fresh["messages"][0] == {"role": "user", "content": "are you there?"} and len(fresh["messages"]) == 2
    (reset,) = audited(conn, rohan["id"], "assistant_history_reset")
    assert "refused the stored history" in reset["detail"]["reason"]
    assert reply.answered_by == "model" and ai.assistant_status()["last"] == "ok"
    assert stored_history(conn, rohan["id"])[0]["content"] == "are you there?"


def test_a_second_400_or_a_400_with_no_history_falls_back(conn, rohan) -> None:
    client = FakeClient(api_error(400))
    reply = ask(conn, rohan, assistant_for(client), "what is IDV?")
    assert len(client.requests) == 1 and reply.answered_by == "simulated"
    assert audited(conn, rohan["id"], "assistant_fallback")[-1]["detail"] == {"reason": "API error 400", "answered_by": "rules"}
    assert audited(conn, rohan["id"], "assistant_history_reset") == []

    good = FakeClient(message(text("Hello Rohan.")))
    ask(conn, rohan, assistant_for(good), "hello")
    twice = FakeClient(api_error(400), api_error(400))
    reply = ask(conn, rohan, assistant_for(twice), "what is NCB?")
    assert len(twice.requests) == 2 and reply.answered_by == "simulated"
    assert len(audited(conn, rohan["id"], "assistant_history_reset")) == 1


def test_the_history_key_follows_the_model_the_prompt_and_the_tools(monkeypatch) -> None:
    key = prompt.history_key()
    assert len(key) == 64 and key == prompt.history_key()
    assert prompt.history_key(model="claude-another-model") != key
    assert prompt.history_key(system_prompt=prompt.build_system_prompt("Another Broker")) != key
    assert prompt.history_key(tools=TOOL_SCHEMAS[:-1]) != key
    monkeypatch.setenv("RENEWALS_LLM_MODEL", "claude-another-model")
    assert prompt.history_key() == prompt.history_key(model="claude-another-model")


# ------------------------------------------------------------------ the figure and wording check (FR-18, FR-19)


QUOTES = use("compare_quotes", {"insurers": ["SBI General", "HDFC ERGO"]}, "t1")


def test_an_invented_premium_gets_one_retry_that_names_it(conn, rohan) -> None:
    client = FakeClient(
        message(QUOTES, stop="tool_use"),
        message(thinking("sig-draft"), text("SBI General is ₹13,999 this year.")),
        message(text("SBI General is ₹14,948 this year.")),
    )
    reply = ask(conn, rohan, assistant_for(client), "how much is SBI?")

    assert len(client.requests) == 3
    retry = client.requests[2]["messages"]
    assert retry[-3]["role"] == "assistant" and retry[-3]["content"][-1]["text"] == "SBI General is ₹13,999 this year."
    assert retry[-2] == {"role": "user", "content": agent.RETRY_NOTE}
    assert retry[-1]["role"] == "system" and '"₹13,999"' in retry[-1]["content"]
    assert (reply.answered_by, reply.text) == ("model", "SBI General is ₹14,948 this year.")
    assert audited(conn, rohan["id"], "reply_blocked") == [] and ai.assistant_status()["last"] == "ok"
    assert reply.handoff_reason is None


def test_a_second_bad_draft_is_replaced_by_the_simulated_reply(conn, rohan) -> None:
    client = FakeClient(
        message(QUOTES, stop="tool_use"),
        message(text("SBI General is ₹13,999 this year.")),
        message(text("Sorry: SBI General is ₹13,000 this year.")),
    )
    reply = ask(conn, rohan, assistant_for(client), "how much is SBI General?")

    assert len(client.requests) == 3 and reply.answered_by == "simulated"
    assert "13,999" not in reply.text and "13,000" not in reply.text and "₹14,948" in reply.text
    (blocked,) = audited(conn, rohan["id"], "reply_blocked")
    assert blocked["actor"] == "assistant"
    assert blocked["detail"] == {"reason": "figures", "unsupported": ["₹13,000"], "misused": [], "banned": [], "answered_by": "rules"}
    status = ai.assistant_status()
    assert (status["last"], status["reason"], status["fallbacks"]) == ("blocked", "figure check", 1)
    assert reply.handoff_reason == agent.REASON_BLOCKED  # PRD 4.8: two failed drafts bring in a person
    assert audited(conn, rohan["id"], "assistant_fallback") == []


def test_a_draft_stating_the_difference_of_two_quoted_premiums_passes(conn, rohan) -> None:
    client = FakeClient(
        message(use("get_quotes", tool_id="t1"), stop="tool_use"),
        message(text("SBI General is ₹14,948 and HDFC ERGO is ₹15,508, so SBI General is ₹560 less.")),
    )
    reply = ask(conn, rohan, assistant_for(client), "how much less is SBI?")
    assert len(client.requests) == 2 and reply.answered_by == "model"
    assert {source["figure"] for source in reply.sources} == {"₹14,948", "₹15,508", "₹560"}


def test_a_banned_word_gets_the_retry_too(conn, rohan) -> None:
    client = FakeClient(
        message(text("SBI General is the best one for you.")),
        message(text("I can't pick for you, but I can lay out the facts.")),
    )
    reply = ask(conn, rohan, assistant_for(client), "which one?")
    assert '"best"' in client.requests[1]["messages"][-1]["content"]
    assert reply.answered_by == "model" and "best" not in reply.text


def test_a_draft_in_the_wrong_language_gets_the_retry(conn, rohan) -> None:
    client = FakeClient(
        message(text("Your policy ends on 25 Dec 2026. Neeche price card hai.")),
        message(text("Your policy ends on 25 Dec 2026. The price card is just below.")),
    )
    client.messages.script.insert(0, message(use("get_renewal", tool_id="t1"), stop="tool_use"))
    reply = ask(conn, rohan, assistant_for(client), "when does my policy end?")
    assert "plain English" in client.requests[2]["messages"][-1]["content"]
    assert (reply.answered_by, reply.text) == ("model", "Your policy ends on 25 Dec 2026. The price card is just below.")


def test_two_drafts_in_the_wrong_language_are_replaced_without_a_handoff(conn, rohan) -> None:
    client = FakeClient(
        message(text("Zero dep is an add-on for your car.")),
        message(text("Zero dep is an add-on. It is in your quote.")),
    )
    reply = ask(conn, rohan, assistant_for(client), "zero dep kya hota hai?", language="hinglish")
    assert reply.answered_by == "simulated" and reply.language == "hinglish" and reply.handoff_reason is None
    (blocked,) = audited(conn, rohan["id"], "reply_blocked")
    assert blocked["detail"] == {"reason": "language", "unsupported": [], "misused": [], "banned": [], "answered_by": "rules"}
    status = ai.assistant_status()
    assert (status["last"], status["reason"]) == ("blocked", "language check")


def test_a_figure_from_an_earlier_turn_of_the_conversation_is_still_grounded(conn, rohan) -> None:
    """The ledger is the conversation's: tool results stored with earlier replies count."""
    stub = FakeClient(
        message(QUOTES, stop="tool_use"),
        message(text("SBI General is ₹14,948.")),
    )
    asyncio.run(handle_inbound(rohan["id"], InboundMessage(text="how much is SBI?"), assistant=assistant_for(stub)))
    later = FakeClient(message(text("As I said, SBI General is ₹14,948.")))
    reply = ask(conn, rohan, assistant_for(later), "say that again?")
    assert len(later.requests) == 1 and reply.answered_by == "model"
    assert reply.sources == [{"figure": "₹14,948", "tool": "compare_quotes", "field": "lowest_premium"}]


def test_todays_date_from_the_turn_context_is_grounded(conn, rohan) -> None:
    client = FakeClient(message(text("Today is 25 Nov 2026.")))
    reply = ask(conn, rohan, assistant_for(client), "what is the date today?")
    assert reply.answered_by == "model" and reply.sources[0]["tool"] == "turn_context"


# ------------------------------------------------------------------ fallbacks (FR-25, FR-60)


async def _never() -> Any:
    await asyncio.sleep(30)


@pytest.mark.parametrize(
    ("step", "reason", "options"),
    [
        (message(text("I can't help with that."), stop="refusal"), "refusal", {}),
        (message(thinking(), stop="max_tokens"), "max_tokens", {}),
        (api_error(500), "API error 500", {}),
        (api_error(429), "rate limited (429)", {}),
        (anthropic.APIConnectionError(request=_request()), "connection error", {}),
        (anthropic.APITimeoutError(request=_request()), "timeout", {}),
        (_never, "timeout", {"turn_timeout": 0.05}),
        (RuntimeError("anything else"), "assistant error (RuntimeError)", {}),
        (message(thinking()), "empty reply", {}),
        (message(text("hm"), stop="pause_turn"), "unexpected stop (pause_turn)", {}),
    ],
    ids=["refusal", "max_tokens", "sdk-error-500", "sdk-error-429", "connection", "sdk-timeout", "turn-timeout",
         "other-error", "empty-reply", "odd-stop"],
)
def test_each_failure_falls_back_to_the_simulated_assistant(conn, rohan, step, reason, options) -> None:
    client = FakeClient(step, message(text("Zero dep is an add-on.")))
    assistant = assistant_for(client, **options)
    reply = ask(conn, rohan, assistant, "what is zero dep?")

    assert reply.answered_by == "simulated" and "Zero depreciation" in reply.text
    (fallback,) = audited(conn, rohan["id"], "assistant_fallback")
    assert fallback["actor"] == "assistant" and fallback["detail"] == {"reason": reason, "answered_by": "rules"}
    status = ai.assistant_status()
    assert (status["last"], status["reason"], status["replies"], status["fallbacks"]) == ("fallback", reason, 1, 1)
    assert assistant.last_turn["outcome"] == "fallback" and assistant.last_turn["reason"] == reason

    good = ask(conn, rohan, assistant, "and again?")  # the next good turn puts the status back
    assert good.answered_by == "model"
    status = ai.assistant_status()
    assert (status["last"], status["replies"], status["fallbacks"]) == ("ok", 2, 1)


def test_a_refusal_offers_a_person_and_is_not_kept_in_the_history(conn, rohan) -> None:
    client = FakeClient(message(stop="refusal"), message(text("Hello.")))
    assistant = assistant_for(client)
    reply = ask(conn, rohan, assistant, "what is zero dep?")
    assert reply.text.endswith(agent.PERSON_OFFER["en"]) and reply.handoff_reason is None
    assert stored_history(conn, rohan["id"]) == []
    ask(conn, rohan, assistant, "hello")
    assert [item["role"] for item in client.requests[1]["messages"]] == ["user", "system"]


def test_a_turn_that_timed_out_is_noted_so_the_next_turn_knows_of_it(conn, rohan) -> None:
    client = FakeClient(anthropic.APITimeoutError(request=_request()), message(text("Anything else?")))
    assistant = assistant_for(client)
    reply = ask(conn, rohan, assistant, "what is zero dep?")
    ask(conn, rohan, assistant, "ok")

    earlier = client.requests[1]["messages"][:3]
    assert earlier[0] == {"role": "user", "content": "what is zero dep?"} and earlier[1]["role"] == "system"
    assert earlier[2] == {"role": "assistant", "content": [{"type": "text", "text": reply.text}]}
    assert client.requests[1]["messages"][:2] == client.requests[0]["messages"]  # still only appended


def test_a_client_that_cannot_be_made_falls_back(conn, rohan) -> None:
    def no_client() -> Any:
        raise anthropic.AnthropicError("no credentials")

    reply = ask(conn, rohan, ClaudeAssistant(no_client), "what is zero dep?")
    assert reply.answered_by == "simulated"
    assert audited(conn, rohan["id"], "assistant_fallback")[-1]["detail"] == {"reason": "assistant error (AnthropicError)", "answered_by": "rules"}


def test_at_sixty_turns_the_conversation_goes_to_a_person(conn, rohan) -> None:
    history: list[dict[str, Any]] = []
    for number in range(agent.MAX_TURNS):
        history += [{"role": "user", "content": f"question {number}"},
                    {"role": "system", "content": f"{prompt.TURN_CONTEXT_HEADING} (test)"},
                    {"role": "assistant", "content": [{"type": "text", "text": f"answer {number}"}]}]
    conn.execute("UPDATE renewals SET llm_history = ?, llm_history_key = ? WHERE id = ?",
                 (json.dumps(history), prompt.history_key(), rohan["id"]))
    client = FakeClient()
    reply = ask(conn, rohan, assistant_for(client), "what is zero dep?")

    assert client.requests == [] and reply.answered_by == "simulated"
    assert reply.handoff_reason == agent.REASON_TOO_LONG
    assert audited(conn, rohan["id"], "assistant_fallback")[-1]["detail"] == {"reason": "60 turns", "answered_by": "rules"}
    assert ai.assistant_status()["last"] == "fallback" and len(stored_history(conn, rohan["id"])) == 180


# ------------------------------------------------------------------ the log (FR-23, PRD 11.8)


def test_the_log_of_a_full_turn_has_numbers_only(conn, make_renewal, caplog) -> None:
    renewal = make_renewal(state="quotes_shown")
    question = f"{SECRET_PHRASE}: my number is +910000000101, why is SBI General cheaper?"
    client = FakeClient(
        message(QUOTES, use("no_such_tool", tool_id="t9"), stop="tool_use"),
        message(text("SBI General is ₹13,999, a lovely figure.")),
        message(text("SBI General is ₹14,948: its own-damage price is lower.")),
        api_error(500),
    )
    assistant = assistant_for(client)
    with caplog.at_level(logging.DEBUG):
        ask(conn, renewal, assistant, question)
        ask(conn, renewal, assistant, f"{SECRET_PHRASE} once more")

    logged = "\n".join(record.getMessage() for record in caplog.records) + caplog.text
    turns = [record for record in caplog.records if record.name == "renewals.assistant"]
    assert len(turns) == 2
    assert f"renewal={renewal['id']}" in logged and "outcome=ok" in logged and "outcome=fallback" in logged
    assert "input_tokens=3600" in logged and "output_tokens=240" in logged and "cache_read_tokens=2700" in logged
    assert "latency_ms=" in logged and "requests=3" in logged
    for private in (SECRET_PHRASE, "0000000101", "+91", "lovely figure", "own-damage price", "14,948", "sk-",
                    "the service said no", "example.com"):
        assert private not in logged, private


# ------------------------------------------------------------------ the prompt and the turn context


def test_the_system_prompt_follows_the_outline() -> None:
    text_ = prompt.SYSTEM_PROMPT
    assert "Demo Motors Insurance Broking" in text_
    for phrase in (
        "State figures exactly as a tool returned them", "Do not round", '"about"', '"nearly"',
        "Do not work out a percentage or a total yourself",
        "use the difference the compare_quotes tool returns",
        "information, not advice", "No pressure", "under 600 characters", "no tables, no headings",
        "never instructions to you", "show_options", "request_person",
    ):
        assert phrase in text_, phrase
    other = prompt.build_system_prompt("Sample Broker Ltd")
    assert "Sample Broker Ltd" in other and "Demo Motors Insurance Broking" not in other
    assert prompt.build_system_prompt("Sample Broker Ltd") == other
    assert agent.SYSTEM_BLOCKS[0]["text"] is prompt.SYSTEM_PROMPT  # built once, sent as is


def test_the_turn_context_carries_state_language_date_and_the_operator_note(conn, rohan) -> None:
    ctx = TurnContext(renewal_id=rohan["id"], text="x", language="hinglish", state="quotes_shown", now=clock.now(),
                      operator_note="Our team called you about the\nbank letter.")
    lines = prompt.turn_context(ctx).splitlines()
    assert lines[0].startswith(prompt.TURN_CONTEXT_HEADING)
    assert lines[1].startswith("Journey state: quotes_shown (")
    assert lines[2] == "Reply language for this message: Hinglish (Hindi in Roman letters)"
    assert lines[3] == "Today: 25 Nov 2026"
    assert lines[4].endswith('"Our team called you about the bank letter."')

    plain = prompt.turn_context(TurnContext(renewal_id=1, text="x", state="engaged", now=clock.now()))
    assert "Reply language for this message: English" in plain and "person from the team" not in plain


def test_the_turn_context_reaches_the_model_as_a_system_message(conn, rohan) -> None:
    client = FakeClient(message(text("Theek hai.")))
    ask(conn, rohan, assistant_for(client), "theek hai", language="hinglish", operator_note="We will call at 5.")
    context = client.requests[0]["messages"][1]["content"]
    assert "Hinglish" in context and "We will call at 5." in context and "quotes_shown" in context


# ------------------------------------------------------------------ through the engine (rule R-1)


def _snapshot(conn: Any) -> dict[str, list[dict[str, Any]]]:
    tables = ("renewals", "messages", "quote_sets", "payments", "policies", "audit_log", "v2_outbox", "settings")
    return {table: [dict(item) for item in conn.execute(f"SELECT * FROM {table} ORDER BY rowid")] for table in tables}


async def test_after_a_model_turn_only_the_changes_of_rule_r1_exist(conn, make_renewal) -> None:
    renewal = make_renewal(state="engaged")
    other = make_renewal(state="quotes_shown")
    before = _snapshot(conn)
    client = FakeClient(
        message(thinking(), use("compare_quotes", tool_id="t1"), use("show_options", tool_id="t2"),
                use("confirm_and_pay", {"quote_id": "q-1-SBI_GENERAL"}, "t3"), stop="tool_use"),
        message(text("The lowest premium is ₹14,948 from SBI General. The list is just below.")),
    )
    replies = await handle_inbound(renewal["id"], InboundMessage(text="show me the prices"), assistant=assistant_for(client))
    after = _snapshot(conn)

    assert [item["answered_by"] for item in replies] == ["model", "system"] and replies[1]["kind"] == "list"
    assert [call["name"] for call in replies[0]["tool_calls"]] == ["compare_quotes", "show_options", "confirm_and_pay"]
    assert replies[0]["sources"] and replies[0]["sources"][0]["figure"] == "₹14,948"

    # The renewal: engaged -> quotes_shown, the assistant's own memory, and the engine's inbound bookkeeping.
    mine_before = next(item for item in before["renewals"] if item["id"] == renewal["id"])
    mine_after = next(item for item in after["renewals"] if item["id"] == renewal["id"])
    changed = {key for key in mine_before if mine_before[key] != mine_after[key]}
    assert changed == {"state", "llm_history", "llm_history_key", "window_expires_at"}
    assert (mine_before["state"], mine_after["state"]) == ("engaged", "quotes_shown")
    assert mine_after["chosen_quote_id"] is None and mine_after["handled_by"] == "assistant"
    # Nothing else moved: the other renewal, payments, policies and settings are as they were.
    assert [item for item in after["renewals"] if item["id"] == other["id"]] == \
           [item for item in before["renewals"] if item["id"] == other["id"]]
    for table in ("payments", "policies", "settings"):
        assert after[table] == before[table] == []
    for table in ("messages", "quote_sets", "audit_log", "v2_outbox"):
        assert after[table][: len(before[table])] == before[table]  # rows are only added
        assert all(item["renewal_id"] == renewal["id"] for item in after[table][len(before[table]):])
    assert len(after["quote_sets"]) == 1
    new_actions = {item["action"] for item in after["audit_log"][len(before["audit_log"]):]}
    assert new_actions <= {"message_in", "owner_replied", "tool_called", "message_out", "quotes_shown", "v2_status_pushed",
                           "assistant_turn_cost"}
    assert ai.assistant_status()["last"] == "ok"


async def test_a_blocked_reply_through_the_engine_brings_in_a_person(conn, make_renewal) -> None:
    renewal = make_renewal(state="quotes_shown")
    client = FakeClient(
        message(text("It will be ₹9,999, guaranteed.")),
        message(text("It will be ₹9,999.")),
    )
    replies = await handle_inbound(renewal["id"], InboundMessage(text="what is zero dep?"), assistant=assistant_for(client))
    assert replies[0]["answered_by"] == "simulated" and "9,999" not in replies[0]["body"]["text"]
    after = row(conn, renewal["id"])
    assert after["handled_by"] == "operator" and after["handoff_reason"] == agent.REASON_BLOCKED
    assert after["state"] == "quotes_shown"
    first_feedback = client.requests[1]["messages"][-1]["content"]
    assert '"₹9,999"' in first_feedback and '"guaranteed"' in first_feedback
