"""RR-89: the judge keeps what worked. One retry per failed item, partial results, a slow batch cancelled. Fake transport only."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from app import config
from eval import judge

KEY = "placeholder-not-a-key"


def _answer(score: int = 4) -> str:
    return json.dumps({n: {"score": score, "reason": f"{n} ok."} for n in judge.DIMENSIONS})


def _message(text: str) -> dict[str, Any]:
    return {"type": "message", "role": "assistant", "content": [{"type": "text", "text": text}], "model": config.JUDGE_MODEL}


ITEMS = [judge.JudgeInput(f"case-{i}", 0, "owner", "context", f"reply {i}", "en") for i in range(20)]


@pytest.fixture(autouse=True)
def _key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)


def _judge(handler: Any, **kwargs: Any) -> judge.AnthropicJudge:
    return judge.AnthropicJudge(client=httpx.Client(transport=httpx.MockTransport(handler), base_url=judge.API_BASE),
                                poll_seconds=0, sleep=lambda _s: None, **kwargs)


# ------------------------------------------------------------------------------------------------ the synchronous path


def test_a_malformed_answer_is_asked_again_once_and_the_other_items_keep_their_verdicts() -> None:
    asked: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        user = json.loads(request.content)["messages"][0]["content"]
        asked.append(user)
        text = "Sure! I cannot say" if "reply 4" in user and sum("reply 4" in a for a in asked) == 1 else _answer(5)
        return httpx.Response(200, json=_message(text))

    verdicts = _judge(handler).judge_each(ITEMS)
    assert all(isinstance(v, judge.Verdict) for v in verdicts) and len(verdicts) == 20
    assert len(asked) == 21  # exactly one extra request, for the one item


def test_an_item_that_stays_malformed_is_a_failure_not_a_stop() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        user = json.loads(request.content)["messages"][0]["content"]
        return httpx.Response(200, json=_message("Sure! not json" if "reply 4" in user else _answer()))

    results = _judge(handler).judge_each(ITEMS)
    assert [type(r).__name__ for r in results].count("Verdict") == 19
    failure = results[4]
    assert isinstance(failure, judge.Failure) and failure.key == ITEMS[4].key and "not JSON" in failure.reason
    with pytest.raises(judge.JudgeError, match="not JSON"):  # judge_many keeps its strict contract
        _judge(handler).judge_many(ITEMS)


@pytest.mark.parametrize("wrapped", [
    "Sure! {json}",
    "Here you go:\n```json\n{json}\n```\nHope that helps.",
    "```\n{json}\n```",
])
def test_an_answer_with_prose_around_the_json_is_read(wrapped: str) -> None:
    text = wrapped.replace("{json}", _answer(3))
    verdict = judge.parse_verdict(text, judge_id="x", rubric="r")
    assert verdict.scores["tone"] == 3


def test_the_content_of_a_wrapped_answer_is_still_checked_strictly() -> None:
    bad = json.dumps({"tone": {"score": 9, "reason": "x"}})
    for text in ("Sure! " + bad, "no braces at all", "Sure! {not: json}"):
        with pytest.raises(judge.JudgeError):
            judge.parse_verdict(text, judge_id="x", rubric="r")


def test_a_transient_api_error_fails_that_item_but_a_client_error_stops_the_run() -> None:
    def overloaded(request: httpx.Request) -> httpx.Response:
        user = json.loads(request.content)["messages"][0]["content"]
        if "reply 2" in user:
            return httpx.Response(529, json={"error": {"type": "overloaded_error"}})
        return httpx.Response(200, json=_message(_answer()))

    results = _judge(overloaded).judge_each(ITEMS[:5])
    assert isinstance(results[2], judge.Failure) and "529" in results[2].reason
    assert [isinstance(r, judge.Verdict) for r in results] == [True, True, False, True, True]

    def unauthorised(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"type": "authentication_error"}})

    with pytest.raises(judge.JudgeAPIError) as caught:
        _judge(unauthorised).judge_each(ITEMS[:5])
    assert caught.value.status == 401 and KEY not in str(caught.value)


def test_the_mock_judge_has_the_same_partial_interface() -> None:
    assert [v.scores["tone"] for v in judge.MockJudge().judge_each(ITEMS[:2])] == [4, 4]


# ------------------------------------------------------------------------------------------------ the batch path


class FakeBatchApi:
    """A fake Batch API. ``plan[n]`` maps a custom_id to 'errored' or 'bad' for the n-th batch created; others succeed."""

    def __init__(self, plan: list[dict[str, str]] | None = None, *, never_ends: bool = False) -> None:
        self.plan = plan or [{}]
        self.never_ends = never_ends
        self.created: list[list[str]] = []
        self.calls: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(f"{request.method} {request.url.path}")
        path = request.url.path
        if request.method == "POST" and path == "/v1/messages/batches":
            self.created.append([r["custom_id"] for r in json.loads(request.content)["requests"]])
            return httpx.Response(200, json={"id": f"b{len(self.created)}", "processing_status": "in_progress"})
        if request.method == "POST" and path.endswith("/cancel"):
            return httpx.Response(200, json={"processing_status": "canceling"})
        if path.endswith("/results"):
            plan = self.plan[min(len(self.created), len(self.plan)) - 1]
            lines = []
            for key in self.created[-1]:
                kind = plan.get(key, "ok")
                if kind == "errored":
                    result: dict[str, Any] = {"type": "errored", "error": {"type": "overloaded_error"}}
                else:
                    result = {"type": "succeeded", "message": _message("Sure! nope" if kind == "bad" else _answer())}
                lines.append({"custom_id": key, "result": result})
            return httpx.Response(200, text="\n".join(json.dumps(line) for line in lines))
        status = "in_progress" if self.never_ends else "ended"
        return httpx.Response(200, json={"id": path.rsplit("/", 1)[-1], "processing_status": status,
                                         "results_url": f"{judge.API_BASE}{path}/results"})


def test_one_errored_item_of_twenty_is_retried_in_a_second_batch_of_only_that_item() -> None:
    api = FakeBatchApi([{ITEMS[7].key: "errored"}, {}])
    results = _judge(api, batch=True).judge_each(ITEMS)
    assert all(isinstance(r, judge.Verdict) for r in results)
    assert len(api.created) == 2 and api.created[1] == [ITEMS[7].key]  # only the failed item is paid for twice


def test_an_item_that_fails_both_rounds_is_a_failure_and_the_other_nineteen_are_kept() -> None:
    api = FakeBatchApi([{ITEMS[7].key: "errored", ITEMS[9].key: "bad"}, {ITEMS[7].key: "errored", ITEMS[9].key: "bad"}])
    results = _judge(api, batch=True).judge_each(ITEMS)
    assert [isinstance(r, judge.Verdict) for r in results].count(True) == 18
    assert isinstance(results[7], judge.Failure) and "errored" in results[7].reason
    assert isinstance(results[9], judge.Failure) and "not JSON" in results[9].reason
    with pytest.raises(judge.JudgeError, match="no result"):  # judge_many keeps its strict contract
        _judge(FakeBatchApi([{ITEMS[7].key: "errored"}]), batch=True).judge_many(ITEMS)


def test_a_batch_that_does_not_end_is_cancelled_before_the_timeout_is_raised() -> None:
    api = FakeBatchApi(never_ends=True)
    for method in ("judge_many", "judge_each"):
        api.calls.clear()
        real = _judge(api, batch=True, max_polls=2)
        with pytest.raises(judge.BatchTimeout, match="cancel"):
            getattr(real, method)(ITEMS[:3])
        assert api.calls[0] == "POST /v1/messages/batches"
        assert api.calls[-1].startswith("POST /v1/messages/batches/") and api.calls[-1].endswith("/cancel")


def test_a_failing_cancel_does_not_hide_the_timeout() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/cancel"):
            return httpx.Response(500, json={"error": {"type": "api_error"}})
        if request.method == "POST":
            return httpx.Response(200, json={"id": "b", "processing_status": "in_progress"})
        return httpx.Response(200, json={"id": "b", "processing_status": "in_progress"})

    with pytest.raises(judge.BatchTimeout):
        _judge(handler, batch=True, max_polls=1).judge_each(ITEMS[:1])
