"""RR-92 [C-07]: the rolling cache breakpoint on the conversation history (app/ai/agent.py).

Scripted fake client, no key, no network. What is checked: the last content block of the messages sent carries
``cache_control`` and the system block still does; never more than four markers; the marker is never stored in the
history and ``history_key()`` is unchanged; the second request of a turn starts with the first request's prefix (both ways to place the marker: the service's
top-level ``cache_control``, which is the default, and the marker on the last content block of the messages);
the numbers-only cache read share lands in ``last_turn`` and in the log line.
"""

from __future__ import annotations

import asyncio
import copy
import json
import logging
from typing import Any

import anthropic
import httpx2
import pytest

from app import clock
from app.ai import agent, prompt
from app.ai.agent import ClaudeAssistant
from app.models import AssistantReply, TurnContext

MARK = {"type": "ephemeral"}
WORDS = ("alpha", "bravo", "charlie", "delta")  # no digits: a figure in a draft must be grounded


# ------------------------------------------------------------------ the scripted fake client


def text(words: str) -> dict[str, Any]:
    return {"type": "text", "text": words}


def thinking(signature: str = "sig-1") -> dict[str, Any]:
    return {"type": "thinking", "thinking": "", "signature": signature}


def use(name: str, tool_input: dict[str, Any] | None = None, tool_id: str = "toolu_1") -> dict[str, Any]:
    return {"type": "tool_use", "id": tool_id, "name": name, "input": tool_input or {}}


def message(*blocks: dict[str, Any], stop: str = "end_turn", usage: dict[str, int] | None = None) -> anthropic.types.Message:
    return anthropic.types.Message.model_validate({
        "id": "msg_test", "type": "message", "role": "assistant", "model": "claude-haiku-5-5", "content": list(blocks),
        "stop_reason": stop, "stop_sequence": None,
        "usage": usage or {"input_tokens": 1200, "output_tokens": 80, "cache_read_input_tokens": 900,
                           "cache_creation_input_tokens": 0},
    })


def bad_request(words: str = "cache_control is not allowed here") -> anthropic.APIStatusError:
    """A 400. By default one that names the marker; pass other words for a refusal that is about something else."""
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    return anthropic.BadRequestError(words, response=httpx2.Response(400, request=request),
                                     body={"type": "error", "error": {"type": "invalid_request_error", "message": words}})


class FakeMessages:
    def __init__(self, script: list[Any]) -> None:
        self.script = list(script)
        self.requests: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any) -> Any:
        self.requests.append(copy.deepcopy(kwargs))
        assert self.script, "the assistant made more requests than the script has replies"
        step = self.script.pop(0)
        if isinstance(step, BaseException):
            raise step
        return step


class FakeClient:
    def __init__(self, *script: Any) -> None:
        self.messages = FakeMessages(list(script))

    @property
    def requests(self) -> list[dict[str, Any]]:
        return self.messages.requests


def ask(conn: Any, renewal: dict[str, Any], assistant: ClaudeAssistant, words: str) -> AssistantReply:
    ctx = TurnContext(renewal_id=renewal["id"], text=words, language="en", state=renewal["state"], now=clock.now(),
                      conn=conn)
    return asyncio.run(assistant.reply(ctx))


def row(conn: Any, renewal_id: int) -> dict[str, Any]:
    return dict(conn.execute("SELECT * FROM renewals WHERE id = ?", (renewal_id,)).fetchone())


def stored_history(conn: Any, renewal_id: int) -> list[dict[str, Any]]:
    return json.loads(row(conn, renewal_id)["llm_history"] or "[]")


def markers(request: dict[str, Any]) -> list[str]:
    """Where every cache_control marker of a request sits, as a path."""
    found: list[str] = []

    def walk(value: Any, path: str) -> None:
        if isinstance(value, dict):
            if "cache_control" in value:
                found.append(path)
            for key, item in value.items():
                walk(item, f"{path}.{key}")
        elif isinstance(value, list):
            for index, item in enumerate(value):
                walk(item, f"{path}[{index}]")

    walk({key: request[key] for key in ("system", "tools", "messages")}, "")
    if "cache_control" in request:
        found.append(".cache_control")
    return found


def history_markers(request: dict[str, Any]) -> list[str]:
    """The markers that are not on the system block: the one that covers the history."""
    return [path for path in markers(request) if not path.startswith(".system")]


def without_markers(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The messages of a request without the marker. A string and a list of one text block say the same thing to
    the service, so a user or system message made of one text block is read as that string."""
    clean = copy.deepcopy(messages)
    for item in clean:
        if isinstance(item["content"], list):
            for block in item["content"]:
                block.pop("cache_control", None)
            if item["role"] != "assistant" and [block["type"] for block in item["content"]] == ["text"]:
                item["content"] = item["content"][0]["text"]
    return clean


def as_stored(messages: list[dict[str, Any]], history: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Messages of a request with the marker off and the string form restored where the stored message has one."""
    clean = without_markers(messages)
    for item, stored in zip(clean, history):
        if isinstance(stored["content"], str) and isinstance(item["content"], list):
            assert [block["type"] for block in item["content"]] == ["text"]
            item["content"] = item["content"][0]["text"]
    return clean


@pytest.fixture(autouse=True)
def _marker_allowed(monkeypatch) -> None:
    """A refusal switches the marker off for the process; every test starts with it on."""
    monkeypatch.setattr(agent, "_history_cache_refused", False)


@pytest.fixture(params=["automatic", "blocks"])
def mode(request, monkeypatch) -> str:
    """Each way of placing the rolling marker: the top-level ``cache_control`` (default) and the one on the last block."""
    monkeypatch.setattr(agent, "HISTORY_CACHE", request.param)
    return request.param


@pytest.fixture
def blocks(monkeypatch) -> None:
    monkeypatch.setattr(agent, "HISTORY_CACHE", "blocks")


@pytest.fixture
def rohan(make_renewal) -> dict[str, Any]:
    return make_renewal(state="quotes_shown")


# ------------------------------------------------------------------ the marker on the messages


def test_the_last_block_of_the_messages_carries_the_marker_and_the_system_block_keeps_its_own(conn, rohan, blocks) -> None:
    client = FakeClient(message(thinking(), text("Hello Rohan.")))
    ask(conn, rohan, ClaudeAssistant(lambda: client), "hello")

    (request,) = client.requests
    assert request["system"] == [{"type": "text", "text": prompt.SYSTEM_PROMPT, "cache_control": MARK}]
    user, context = request["messages"]
    assert user == {"role": "user", "content": "hello"}  # the owner's message is untouched
    # The turn context stays after the owner's message and carries the marker on its one block.
    assert context["role"] == "system" and isinstance(context["content"], list) and len(context["content"]) == 1
    (block,) = context["content"]
    assert block["type"] == "text" and block["text"].startswith(prompt.TURN_CONTEXT_HEADING)
    assert block["cache_control"] == MARK
    assert sorted(markers(request)) == [".messages[1].content[0]", ".system[0]"]


def test_a_tool_round_moves_the_marker_to_the_last_tool_result_and_keeps_the_first_requests_prefix(conn, rohan, blocks) -> None:
    client = FakeClient(
        message(thinking("sig-a"), use("get_renewal", tool_id="t1"), use("get_status", tool_id="t2"), stop="tool_use"),
        message(use("get_quotes", tool_id="t3"), stop="tool_use"),
        message(text("Here is your renewal.")),
    )
    ask(conn, rohan, ClaudeAssistant(lambda: client), "tell me about my renewal")

    first, second, third = client.requests
    for request in (first, second, third):
        assert len(markers(request)) <= 4
        assert ".system[0]" in markers(request)
    assert sorted(markers(first)) == [".messages[1].content[0]", ".system[0]"]
    # The second request ends with the tool results of round one; its marker is on their last block.
    last = second["messages"][-1]
    assert last["role"] == "user" and last["content"][-1]["type"] == "tool_result"
    assert last["content"][-1]["cache_control"] == MARK
    assert all("cache_control" not in block for block in last["content"][:-1])
    n = len(second["messages"]) - 1
    assert [m for m in markers(second) if m.startswith(".messages")] == [f".messages[{n}].content[1]"]
    # What the first request sent is the start of the second, apart from the marker: the prefix is read from the cache.
    count = len(first["messages"])
    assert without_markers(second["messages"][:count]) == without_markers(first["messages"])
    count = len(second["messages"])
    assert without_markers(third["messages"][:count]) == without_markers(second["messages"])
    assert [m for m in markers(third) if m.startswith(".messages")] == [f".messages[{len(third['messages']) - 1}].content[0]"]


def test_the_turn_context_stays_after_the_owner_message_and_the_retry_feedback_after_the_draft(conn, rohan, blocks) -> None:
    client = FakeClient(
        message(text("SBI General is ₹99,999 this year.")),   # a figure no tool returned: sent back once
        message(text("I do not have a figure for that yet.")),
    )
    ask(conn, rohan, ClaudeAssistant(lambda: client), "what does SBI cost?")

    first, retry = client.requests
    assert [m["role"] for m in first["messages"]] == ["user", "system"]
    assert [m["role"] for m in retry["messages"]][:2] == ["user", "system"]
    assert retry["messages"][-1]["role"] == "system"
    assert retry["messages"][-1]["content"][-1]["cache_control"] == MARK
    assert len([m for m in markers(retry) if m.startswith(".messages")]) == 1


def test_never_more_than_four_markers_in_any_request_of_a_long_conversation(conn, rohan, mode) -> None:
    script = []
    for turn in range(4):
        script += [message(use("get_status", tool_id=f"a{turn}"), stop="tool_use"), message(text(f"Answer {WORDS[turn]}."))]
    client = FakeClient(*script)
    assistant = ClaudeAssistant(lambda: client)
    for turn in range(4):
        ask(conn, rohan, assistant, f"question {WORDS[turn]}")
    assert len(client.requests) == 8
    for request in client.requests:
        assert ".system[0]" in markers(request) and 2 <= len(markers(request)) <= 4
        assert len(history_markers(request)) == 1  # a single rolling breakpoint


def test_by_default_the_service_marks_the_last_block_and_no_message_is_touched(conn, rohan) -> None:
    assert agent.HISTORY_CACHE == "automatic"
    client = FakeClient(
        message(thinking("sig-a"), use("get_status", tool_id="t1"), stop="tool_use"),
        message(text("Your renewal is quotes shown.")),
    )
    ask(conn, rohan, ClaudeAssistant(lambda: client), "where are we?")

    first, second = client.requests
    for request in (first, second):
        assert request["cache_control"] == MARK                      # the service puts it on the last block
        assert request["system"] == [{"type": "text", "text": prompt.SYSTEM_PROMPT, "cache_control": MARK}]
        assert sorted(markers(request)) == [".cache_control", ".system[0]"]
        assert "cache_control" not in json.dumps(request["messages"])
        assert request["messages"][1]["role"] == "system" and isinstance(request["messages"][1]["content"], str)
    assert [m["role"] for m in first["messages"]] == ["user", "system"]        # the turn context follows the owner
    assert second["messages"][: len(first["messages"])] == first["messages"]   # the first request's prefix, as sent
    assert set(first) == {"model", "max_tokens", "output_config", "system", "tools", "messages", "cache_control"}


def test_the_warm_up_is_unchanged_and_carries_no_history_marker() -> None:
    client = FakeClient(message(stop="max_tokens"))
    assert asyncio.run(agent.warm_up(lambda: client)) is True
    (warm,) = client.requests
    assert markers(warm) == [".system[0]"]


# ------------------------------------------------------------------ the history stays clean


def test_the_marker_is_never_stored_and_the_key_is_unchanged(conn, rohan, mode) -> None:
    client = FakeClient(
        message(thinking("sig-a"), use("get_status", tool_id="t1"), stop="tool_use"),
        message(thinking("sig-b"), text("Your renewal is quotes shown.")),
        message(text("You're welcome.")),
    )
    assistant = ClaudeAssistant(lambda: client)
    ask(conn, rohan, assistant, "where are we?")
    ask(conn, rohan, assistant, "thanks")

    raw = row(conn, rohan["id"])
    assert "cache_control" not in raw["llm_history"]
    assert raw["llm_history_key"] == prompt.history_key()
    history = stored_history(conn, rohan["id"])
    # Every stored message keeps the form it was made in: the turn context and the owner's words stay strings.
    assert history[0] == {"role": "user", "content": "where are we?"}
    assert history[1]["role"] == "system" and isinstance(history[1]["content"], str)
    assert history[-3] == {"role": "user", "content": "thanks"} and history[-1]["role"] == "assistant"
    # What was sent last, with the marker off, is exactly the stored history up to the last reply.
    last = client.requests[-1]["messages"]
    assert as_stored(last, history) == history[: len(last)]


def test_the_next_turn_resends_the_stored_history_with_one_new_marker(conn, rohan, mode) -> None:
    first = FakeClient(message(thinking("sig-1"), text("Hello Rohan.")))
    ask(conn, rohan, ClaudeAssistant(lambda: first), "hello")
    stored = stored_history(conn, rohan["id"])
    second = FakeClient(message(text("Yes.")))
    ask(conn, rohan, ClaudeAssistant(lambda: second), "are you there?")

    (request,) = second.requests
    messages = request["messages"]
    assert as_stored(messages[: len(stored)], stored) == stored  # the history went back as it was stored
    assert history_markers(request) == (
        [f".messages[{len(messages) - 1}].content[0]"] if mode == "blocks" else [".cache_control"])
    assert messages[-1]["role"] == "system" and messages[-2] == {"role": "user", "content": "are you there?"}


def test_building_the_request_changes_nothing_that_is_kept(conn, rohan) -> None:
    messages = [
        {"role": "user", "content": "hello"},
        {"role": "system", "content": "Turn context: x"},
    ]
    before = copy.deepcopy(messages)
    sent = agent._with_history_marker(messages)
    assert messages == before                      # the list the turn keeps is untouched
    assert sent is not messages and sent[0] is messages[0]
    assert sent[-1]["content"] == [{"type": "text", "text": "Turn context: x", "cache_control": MARK}]


def test_saving_strips_a_marker_that_got_in_and_leaves_clean_history_byte_for_byte(conn, rohan) -> None:
    dirty = [
        {"role": "user", "content": "hello"},
        {"role": "assistant", "content": [{"type": "text", "text": "Hi.", "cache_control": MARK}]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "{}", "cache_control": MARK}]},
    ]
    clean = agent._strip_cache_control(dirty)
    assert "cache_control" not in json.dumps(clean) and "cache_control" in json.dumps(dirty)  # input not mutated
    assert agent._strip_cache_control(clean) == clean
    agent._save_history(conn, rohan["id"], dirty, prompt.history_key())
    assert "cache_control" not in row(conn, rohan["id"])["llm_history"]


@pytest.mark.parametrize("content, expected", [
    ([text("a"), thinking()], 0),                       # a thinking block cannot carry a marker: the one before it does
    ([text("a"), text("")], 0),                         # nor an empty text block
])
def test_the_marker_goes_on_a_block_that_can_carry_it(content, expected) -> None:
    sent = agent._with_history_marker([{"role": "user", "content": "q"}, {"role": "assistant", "content": content}])
    carried = [i for i, block in enumerate(sent[-1]["content"]) if "cache_control" in block]
    assert carried == [expected]


# ------------------------------------------------------------------ the refusal of a marker never costs the history


def test_a_refused_marker_is_not_sent_again_and_costs_one_history_reset_at_most(conn, rohan, mode) -> None:
    first = FakeClient(message(thinking("sig-1"), text("Hello Rohan.")))
    ask(conn, rohan, ClaudeAssistant(lambda: first), "hello")

    client = FakeClient(bad_request(), message(text("Yes.")), message(text("Still here.")))
    assistant = ClaudeAssistant(lambda: client)
    reply = ask(conn, rohan, assistant, "are you there?")

    refused, retried = client.requests
    assert history_markers(refused)                                  # the first try carried the marker
    assert markers(retried) == [".system[0]"]                        # the retry did not; the system marker stays
    assert reply.answered_by == "model" and assistant.last_turn["history_reset"] is True
    assert assistant.last_turn["cache_markers"] == 1
    assert agent._history_cache_refused is True

    ask(conn, rohan, assistant, "and now?")
    assert markers(client.requests[-1]) == [".system[0]"]            # later turns keep the history and send no marker
    assert len(client.requests[-1]["messages"]) > 2 and client.requests[-1]["messages"][0]["content"] == "are you there?"


def test_a_refusal_with_no_history_falls_back_once_and_the_next_turn_works(conn, rohan, mode) -> None:
    client = FakeClient(bad_request(), message(text("Hello Rohan.")))
    assistant = ClaudeAssistant(lambda: client)
    assert ask(conn, rohan, assistant, "hello").answered_by == "simulated"
    assert ask(conn, rohan, assistant, "hello again").answered_by == "model"
    assert history_markers(client.requests[0]) and markers(client.requests[1]) == [".system[0]"]


def test_an_unrelated_400_resets_the_history_as_before_and_keeps_the_marker_on(conn, rohan, mode) -> None:
    first = FakeClient(message(thinking("sig-1"), text("Hello Rohan.")))
    ask(conn, rohan, ClaudeAssistant(lambda: first), "hello")

    client = FakeClient(bad_request("messages.0: stored thinking block is invalid"), message(text("Yes.")),
                        message(text("Still here.")))
    assistant = ClaudeAssistant(lambda: client)
    ask(conn, rohan, assistant, "are you there?")
    assert agent._history_cache_refused is False                       # nothing said the marker was the problem
    assert assistant.last_turn["history_reset"] is True                # the existing handling ran
    assert history_markers(client.requests[0]) and history_markers(client.requests[1])  # the retry kept the marker

    ask(conn, rohan, assistant, "and now?")
    assert history_markers(client.requests[-1])                        # later turns still cache the history


def test_a_400_that_names_cache_control_in_its_body_also_switches_the_marker_off(conn, rohan, mode) -> None:
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    error = anthropic.BadRequestError("invalid_request_error", response=httpx2.Response(400, request=request),
                                      body={"error": {"message": "system.0.cache_control: Extra inputs are not permitted"}})
    client = FakeClient(error, message(text("Hello Rohan.")))
    ask(conn, rohan, ClaudeAssistant(lambda: client), "hello")
    assert agent._history_cache_refused is True


def test_markers_already_in_the_stored_messages_are_not_sent_and_the_limit_holds(conn, rohan, mode) -> None:
    dirty = [
        {"role": "user", "content": "hello"},
        {"role": "system", "content": [{"type": "text", "text": f"{prompt.TURN_CONTEXT_HEADING} x", "cache_control": MARK}]},
        {"role": "assistant", "content": [thinking("sig-1"), {**text("Hello Rohan."), "cache_control": MARK}]},
    ]
    conn.execute("UPDATE renewals SET llm_history = ?, llm_history_key = ? WHERE id = ?",
                 (json.dumps(dirty), prompt.history_key(), rohan["id"]))
    client = FakeClient(message(text("Yes.")))
    ask(conn, rohan, ClaudeAssistant(lambda: client), "are you there?")
    (request,) = client.requests
    assert len(markers(request)) == 2 and ".system[0]" in markers(request) and len(history_markers(request)) == 1
    assert request["messages"][:3] != dirty and "cache_control" not in json.dumps(request["messages"][:3])
    assert "cache_control" not in row(conn, rohan["id"])["llm_history"]


def test_stripping_leaves_the_models_tool_input_exactly_as_it_was(conn, rohan) -> None:
    kept = [{"role": "assistant", "content": [
        {"type": "tool_use", "id": "t1", "name": "x", "input": {"note": {"cache_control": "x"}, "cache_control": 1}},
    ]}, {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "t1", "content": [{"type": "text", "text": "r", "cache_control": MARK}],
         "cache_control": MARK},
    ]}]
    clean = agent._strip_cache_control(kept)
    assert clean[0] == kept[0]                                        # the tool input is the model's: not touched
    assert clean[1] == {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "t1", "content": [{"type": "text", "text": "r"}]}]}
    agent._save_history(conn, rohan["id"], kept, prompt.history_key())
    assert stored_history(conn, rohan["id"])[0] == kept[0]


# ------------------------------------------------------------------ the numbers


def test_the_cache_read_share_is_recorded_per_turn_and_in_the_log_as_numbers_only(conn, rohan, caplog, mode) -> None:
    usage1 = {"input_tokens": 600, "output_tokens": 50, "cache_read_input_tokens": 400, "cache_creation_input_tokens": 100}
    usage2 = {"input_tokens": 200, "output_tokens": 30, "cache_read_input_tokens": 1800, "cache_creation_input_tokens": 0}
    client = FakeClient(
        message(use("get_status", tool_id="t1"), stop="tool_use", usage=usage1),
        message(text("Your renewal is quotes shown."), usage=usage2),
    )
    assistant = ClaudeAssistant(lambda: client)
    with caplog.at_level(logging.INFO, logger="renewals.assistant"):
        ask(conn, rohan, assistant, "zebra umbrella question")

    turn = assistant.last_turn
    assert (turn["input_tokens"], turn["cache_read_tokens"], turn["cache_write_tokens"]) == (800, 2200, 100)
    assert turn["cache_read_share"] == pytest.approx(2200 / (800 + 2200), abs=1e-4)   # the gate's formula
    assert turn["cache_markers"] == 2
    assert turn["cache_read_share_all"] == pytest.approx(2200 / (800 + 2200 + 100), abs=1e-4)  # writes counted too
    logged = "\n".join(record.getMessage() for record in caplog.records)
    assert "cache_read_share=0.7333" in logged and "cache_read_share_all=0.7097" in logged
    assert "zebra" not in logged


def test_the_share_is_zero_when_nothing_was_read_and_nothing_sent() -> None:
    assert agent.cache_read_share(0, 0) == 0.0
    assert agent.cache_read_share(0, 500) == 1.0
    assert agent.cache_read_share(300, 100) == 0.25
