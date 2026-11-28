"""RR-89 / C-04: the real judge (AnthropicJudge), synchronous and Batch API, against a fake HTTP transport only.

No test here reaches the network: every request goes to ``httpx.MockTransport``. The key used is a placeholder.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from app import config
from eval import judge

KEY = "placeholder-not-a-key"


def _answer(scores: int = 4) -> str:
    return json.dumps({n: {"score": scores, "reason": f"{n} ok."} for n in judge.DIMENSIONS})


def _message(text: str) -> dict[str, Any]:
    return {"type": "message", "role": "assistant", "content": [{"type": "text", "text": text}], "model": config.JUDGE_MODEL}


ITEMS = [judge.JudgeInput("case-a", 1, "price kitna hai?", "state quotes_shown; Hinglish", "Card neeche hai.", "hinglish"),
         judge.JudgeInput("case-b", 0, "hello", "state reminded; English", "Hello, how can I help?", "en")]


@pytest.fixture(autouse=True)
def _key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)


def test_the_synchronous_path_sends_the_pinned_model_low_effort_and_the_key_only_in_its_header() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=_message(_answer(5)))

    real = judge.AnthropicJudge(client=httpx.Client(transport=httpx.MockTransport(handler), base_url=judge.API_BASE))
    verdicts = real.judge_many(ITEMS)
    assert [v.scores["tone"] for v in verdicts] == [5, 5]
    assert all(v.judge_id == config.JUDGE_MODEL and v.rubric == judge.rubric_version() for v in verdicts)
    body = json.loads(seen[0].content)
    assert seen[0].url.path == "/v1/messages"
    assert body["model"] == config.JUDGE_MODEL and body["output_config"] == {"effort": "low"}
    assert seen[0].headers["x-api-key"] == KEY
    assert KEY not in json.dumps(body) and KEY not in repr(real)


def test_the_batch_path_creates_polls_and_reads_the_results_in_order() -> None:
    calls: list[str] = []
    polls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(f"{request.method} {request.url.path}")
        if request.method == "POST" and request.url.path == "/v1/messages/batches":
            body = json.loads(request.content)
            assert [r["custom_id"] for r in body["requests"]] == [i.key for i in ITEMS]
            assert all(r["params"]["model"] == config.JUDGE_MODEL for r in body["requests"])
            return httpx.Response(200, json={"id": "batch_fake", "processing_status": "in_progress"})
        if request.url.path == "/v1/messages/batches/batch_fake":
            polls["n"] += 1
            status = "ended" if polls["n"] >= 2 else "in_progress"
            return httpx.Response(200, json={"id": "batch_fake", "processing_status": status,
                                             "results_url": f"{judge.API_BASE}/v1/messages/batches/batch_fake/results"})
        if request.url.path == "/v1/messages/batches/batch_fake/results":
            lines = [  # out of order on purpose: results come back in any order
                {"custom_id": ITEMS[1].key, "result": {"type": "succeeded", "message": _message(_answer(2))}},
                {"custom_id": ITEMS[0].key, "result": {"type": "succeeded", "message": _message(_answer(5))}},
            ]
            return httpx.Response(200, text="\n".join(json.dumps(line) for line in lines))
        return httpx.Response(404)

    real = judge.AnthropicJudge(batch=True, poll_seconds=0, sleep=lambda _s: None,
                                client=httpx.Client(transport=httpx.MockTransport(handler), base_url=judge.API_BASE))
    verdicts = real.judge_many(ITEMS)
    assert [v.scores["tone"] for v in verdicts] == [5, 2]
    assert calls[0] == "POST /v1/messages/batches" and polls["n"] == 2


def test_a_failed_batch_item_and_a_slow_batch_are_errors_not_guesses() -> None:
    def failing(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json={"id": "b", "processing_status": "ended", "results_url": f"{judge.API_BASE}/r"})
        if request.url.path == "/r":
            return httpx.Response(200, text=json.dumps({"custom_id": ITEMS[0].key, "result": {"type": "errored"}}))
        return httpx.Response(200, json={"id": "b", "processing_status": "ended", "results_url": f"{judge.API_BASE}/r"})

    real = judge.AnthropicJudge(batch=True, poll_seconds=0, sleep=lambda _s: None,
                                client=httpx.Client(transport=httpx.MockTransport(failing), base_url=judge.API_BASE))
    with pytest.raises(judge.JudgeError, match="no result"):
        real.judge_many(ITEMS[:1])

    def slow(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"id": "b", "processing_status": "in_progress"})

    real = judge.AnthropicJudge(batch=True, poll_seconds=0, max_polls=3, sleep=lambda _s: None,
                                client=httpx.Client(transport=httpx.MockTransport(slow), base_url=judge.API_BASE))
    with pytest.raises(judge.BatchTimeout):
        real.judge_many(ITEMS[:1])


def test_an_http_error_never_shows_the_key() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"type": "authentication_error", "message": "bad key"}})

    real = judge.AnthropicJudge(client=httpx.Client(transport=httpx.MockTransport(handler), base_url=judge.API_BASE))
    with pytest.raises(judge.JudgeError) as caught:
        real.judge_many(ITEMS[:1])
    assert KEY not in str(caught.value) and "401" in str(caught.value)


def test_no_key_means_no_real_judge(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    with pytest.raises(judge.JudgeError, match="ANTHROPIC_API_KEY"):
        judge.AnthropicJudge().judge_many(ITEMS[:1])


def _fake(handler: Any, **kwargs: Any) -> judge.AnthropicJudge:
    return judge.AnthropicJudge(client=httpx.Client(transport=httpx.MockTransport(handler), base_url=judge.API_BASE),
                                poll_seconds=0, sleep=lambda _s: None, **kwargs)


def test_a_malformed_200_answer_is_a_judge_error_not_a_crash() -> None:
    def html(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>gateway</html>")

    with pytest.raises(judge.JudgeError, match="not JSON"):
        _fake(html).judge_many(ITEMS[:1])
    with pytest.raises(judge.JudgeError, match="not JSON"):
        _fake(html, batch=True).judge_many(ITEMS[:1])

    def odd_shape(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"content": "not a list"})

    with pytest.raises(judge.JudgeError):
        _fake(odd_shape).judge_many(ITEMS[:1])

    def truncated(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json={"id": "b", "processing_status": "ended", "results_url": f"{judge.API_BASE}/r"})
        return httpx.Response(200, text="{truncated")

    with pytest.raises(judge.JudgeError, match="results"):
        _fake(truncated, batch=True).judge_many(ITEMS[:1])

    def no_id(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"processing_status": "in_progress"})

    with pytest.raises(judge.JudgeError):
        _fake(no_id, batch=True).judge_many(ITEMS[:1])


def test_a_transient_overload_is_retried_a_bounded_number_of_times() -> None:
    answers = iter([httpx.Response(529, json={"error": {"type": "overloaded_error"}}),
                    httpx.Response(503), httpx.Response(200, json=_message(_answer(4)))])
    assert _fake(lambda request: next(answers)).judge_many(ITEMS[:1])[0].scores["tone"] == 4

    calls = {"n": 0}

    def always_busy(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(429, json={"error": {"type": "rate_limit_error"}})

    with pytest.raises(judge.JudgeError, match="429"):
        _fake(always_busy).judge_many(ITEMS[:1])
    assert calls["n"] == 1 + judge.RETRIES

    def bad_request(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(400, json={"error": {"type": "invalid_request_error"}})

    calls["n"] = 0
    with pytest.raises(judge.JudgeError, match="400"):
        _fake(bad_request).judge_many(ITEMS[:1])
    assert calls["n"] == 1                                    # a client error is not retried

    def broken_transport(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    with pytest.raises(judge.JudgeError, match="ConnectError"):
        _fake(broken_transport).judge_many(ITEMS[:1])


def test_a_batch_create_is_not_resent_after_an_ambiguous_failure() -> None:
    """A 5xx or a lost connection may mean the batch was made: sending it again would bill a second batch. 429/529 were not made."""
    posts = {"n": 0}

    def server_error(request: httpx.Request) -> httpx.Response:
        posts["n"] += request.method == "POST"
        return httpx.Response(500)

    with pytest.raises(judge.JudgeError, match="500"):
        _fake(server_error, batch=True).judge_many(ITEMS[:1])
    assert posts["n"] == 1

    posts["n"] = 0

    def lost(request: httpx.Request) -> httpx.Response:
        posts["n"] += request.method == "POST"
        raise httpx.ReadTimeout("lost", request=request)

    with pytest.raises(judge.JudgeError, match="ReadTimeout"):
        _fake(lost, batch=True).judge_many(ITEMS[:1])
    assert posts["n"] == 1

    answers = iter([httpx.Response(529, json={"error": {"type": "overloaded_error"}}),
                    httpx.Response(200, json={"id": "b", "processing_status": "ended", "results_url": f"{judge.API_BASE}/r"})])

    def overloaded_once(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/r":
            return httpx.Response(200, text=json.dumps({"custom_id": ITEMS[0].key,
                                                        "result": {"type": "succeeded", "message": _message(_answer(4))}}))
        return next(answers)

    assert _fake(overloaded_once, batch=True).judge_many(ITEMS[:1])[0].scores["tone"] == 4
