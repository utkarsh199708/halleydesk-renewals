"""RR-89/RR-90 rubric, pairwise scoring, and opt-in provider behavior."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.evaluation.judge import (
    JUDGE_MODEL,
    BatchAnthropicJudge,
    EvaluationError,
    MockJudge,
    RealAnthropicJudge,
    evaluate,
    judge_from_options,
    load_cases,
)

FIXTURE = Path(__file__).parent / "fixtures" / "eval_golden_set.json"


def test_synthetic_golden_set_scores_candidate_against_baseline():
    cases = load_cases(FIXTURE)
    report = evaluate(cases, MockJudge())

    assert report["judge_model"] == JUDGE_MODEL
    assert report["judge_mode"] == "mock"
    assert report["summary"]["case_count"] == 3
    assert report["summary"]["candidate_wins"] == 3
    assert report["summary"]["passed"] is True
    assert report["summary"]["estimated_cost_usd"] == 0
    assert set(report["cases"][0]["candidate"]) == {"tone", "clarity", "language_match"}
    assert "prompt" not in report["cases"][0]
    assert "candidate text" not in json.dumps(report).lower()


def test_input_must_be_explicitly_marked_synthetic(tmp_path):
    path = tmp_path / "unmarked.json"
    path.write_text(json.dumps({"cases": []}), encoding="utf-8")
    with pytest.raises(EvaluationError, match="synthetic_only"):
        load_cases(path)


def test_mock_is_default_even_if_a_key_is_present(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    assert isinstance(judge_from_options(), MockJudge)


def test_batch_requires_explicit_real_judge_and_key(monkeypatch):
    with pytest.raises(EvaluationError, match="explicit real-judge"):
        judge_from_options(batch=True)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(EvaluationError, match="ANTHROPIC_API_KEY"):
        judge_from_options(real=True)


class FakeMessages:
    def __init__(self):
        self.requests = []

    def create(self, **request):
        self.requests.append(request)
        content = json.dumps({
            "candidate": {"tone": 5, "clarity": 4, "language_match": 5},
            "baseline": {"tone": 3, "clarity": 3, "language_match": 4},
            "winner": "candidate",
        })
        return SimpleNamespace(content=[SimpleNamespace(text=content)], usage=SimpleNamespace(input_tokens=100, output_tokens=20))


def test_real_judge_uses_pinned_model_and_tracks_usage_without_network(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    client = SimpleNamespace(messages=FakeMessages())
    judge = judge_from_options(real=True, client=client)
    report = evaluate(load_cases(FIXTURE)[:1], judge)

    request = client.messages.requests[0]
    assert request["model"] == JUDGE_MODEL
    assert "model" not in request["messages"][0]["content"]
    assert report["summary"]["input_tokens"] == 100
    assert report["summary"]["output_tokens"] == 20
    assert report["summary"]["estimated_cost_usd"] > 0
    assert report["summary"]["latency_ms"] >= 0


class FakeBatches:
    def __init__(self):
        self.submitted = None
        self.retrieved = []

    def create(self, **request):
        self.submitted = request
        return SimpleNamespace(id="synthetic-batch")

    def retrieve(self, batch_id):
        self.retrieved.append(batch_id)
        return SimpleNamespace(processing_status="ended")

    def results(self, batch_id):
        return [
            SimpleNamespace(
                custom_id=request["custom_id"],
                result=SimpleNamespace(type="succeeded", message=SimpleNamespace(
                    content=[SimpleNamespace(text=json.dumps({
                        "candidate": {"tone": 5, "clarity": 5, "language_match": 5},
                        "baseline": {"tone": 3, "clarity": 3, "language_match": 4},
                        "winner": "candidate",
                    }))],
                    usage=SimpleNamespace(input_tokens=100, output_tokens=20),
                )),
            )
            for request in self.owner.batches.submitted["requests"]
        ]


class FakeClient:
    def __init__(self):
        batches = FakeBatches()
        batches.owner = self
        self.batches = batches
        self.messages = SimpleNamespace(batches=batches)


def test_batch_path_submits_only_explicitly_selected_cases_and_applies_discount(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    cases = load_cases(FIXTURE)[:2]
    client = FakeClient()
    judge = judge_from_options(real=True, batch=True, client=client)
    assert isinstance(judge, BatchAnthropicJudge)
    report = evaluate(cases, judge, batch=True)

    assert report["judge_mode"] == "batch"
    assert len(client.batches.submitted["requests"]) == 2
    assert all(request["params"]["model"] == JUDGE_MODEL for request in client.batches.submitted["requests"])
    assert report["summary"]["input_tokens"] == 200
    assert report["summary"]["estimated_cost_usd"] == pytest.approx((200 * 0.10 + 40 * 0.50) / 1_000_000 * 0.5)
