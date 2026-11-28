"""RR-89 judge: blind pairwise scoring, rubric version, calibration, pass rule and opt-in provider behaviour."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.config import DEFAULT_MODEL
from app.evaluation import judge as judge_module
from app.evaluation.judge import (
    CALIBRATION_FILE,
    DIMENSIONS,
    JUDGE_EFFORT,
    JUDGE_MODEL,
    PROMPT_FILE,
    RUBRIC_VERSION,
    SYSTEM_PROMPT,
    THRESHOLDS,
    BatchAnthropicJudge,
    Case,
    EvaluationError,
    MockJudge,
    RealAnthropicJudge,
    calibrate,
    evaluate,
    judge_from_options,
    load_calibration,
    load_cases,
    load_deterministic,
)

FIXTURE = Path(__file__).parent / "fixtures" / "eval_golden_set.json"


# ---------------------------------------------------------------------------------------------- helpers


def _entry(score=5, reason="Fits the rubric in one line."):
    return {"score": score, "reason": reason}


def _draft(score=5, reason="Fits the rubric in one line."):
    return {name: _entry(score, reason) for name in DIMENSIONS}


def _tool_response(content, usage=(100, 20)):
    block = SimpleNamespace(type="tool_use", input=content)
    return SimpleNamespace(content=[block], usage=SimpleNamespace(input_tokens=usage[0], output_tokens=usage[1]))


def _text_response(text, usage=(100, 20)):
    block = SimpleNamespace(type="text", text=text)
    return SimpleNamespace(content=[block], usage=SimpleNamespace(input_tokens=usage[0], output_tokens=usage[1]))


def _by_text(params, *, good_prefix="CAND", good=5, bad=2):
    """Scores each draft by what it says, so a wrong label mapping would show."""
    payload = json.loads(params["messages"][0]["content"])
    return {label: _draft(good if text.startswith(good_prefix) else bad) for label, text in payload["drafts"].items()}


class FakeBadRequest(Exception):
    """Stands in for the SDK's 400 error (``status_code`` is what the judge looks at)."""

    status_code = 400


class FakeMessages:
    """Models the API's validation of the request, not just its answer."""

    def __init__(self, responder=None):
        self.requests = []
        self.responder = responder or (lambda params: _tool_response(_by_text(params)))

    def create(self, **request):
        self.requests.append(request)
        # claude-sonnet-5-5 rejects forced tool use (breaking change 2 of its migration notes).
        if (request.get("tool_choice") or {}).get("type") in {"tool", "any"}:
            raise FakeBadRequest('tool_choice: type "tool" and "any" are not supported for this model.')
        return self.responder(request)


def _client(responder=None):
    return SimpleNamespace(messages=FakeMessages(responder))


def _cases(count=10, *, candidate="CAND reply that helps the owner choose from the card.", baseline="BASE reply that is plain."):
    return [Case(f"case-{i}", "owner message", "turn context summary", "en", candidate, baseline) for i in range(count)]


def _real(client=None):
    return RealAnthropicJudge(client or _client())


# ---------------------------------------------------------------------------------------------- inputs


def test_fixture_is_a_ten_case_gate_sample_with_both_label_orders():
    cases = load_cases(FIXTURE)
    assert len(cases) >= THRESHOLDS["min_cases"]
    assert {judge_module._swapped(case.case_id) for case in cases} == {True, False}
    assert {case.language for case in cases} == {"en", "hinglish"}


def test_input_must_be_explicitly_marked_synthetic(tmp_path):
    path = tmp_path / "unmarked.json"
    path.write_text(json.dumps({"cases": []}), encoding="utf-8")
    with pytest.raises(EvaluationError, match="synthetic_only"):
        load_cases(path)


@pytest.mark.parametrize("bad_id", ["case 1/ü." + "x" * 80, "has space", "slash/id", "ünï", "x" * 65, ""])
def test_case_ids_must_be_valid_batch_custom_ids(tmp_path, bad_id):
    row = {"id": bad_id, "owner_message": "m", "context": "c", "language": "en", "candidate": "a", "baseline": "b"}
    path = tmp_path / "cases.json"
    path.write_text(json.dumps({"synthetic_only": True, "cases": [row]}), encoding="utf-8")
    with pytest.raises(EvaluationError):
        load_cases(path)


def test_cases_need_the_turn_context(tmp_path):
    row = {"id": "ok-1", "owner_message": "m", "language": "en", "candidate": "a", "baseline": "b"}
    path = tmp_path / "cases.json"
    path.write_text(json.dumps({"synthetic_only": True, "cases": [row]}), encoding="utf-8")
    with pytest.raises(EvaluationError, match="context"):
        load_cases(path)


# ---------------------------------------------------------------------------------------------- judge identity, rubric


def test_judge_is_not_the_model_under_test_and_runs_at_low_effort():
    assert JUDGE_MODEL != DEFAULT_MODEL
    assert JUDGE_EFFORT == "low"
    client = _client()
    evaluate(_cases(1), _real(client))
    request = client.messages.requests[0]
    assert request["model"] == JUDGE_MODEL
    assert request["output_config"] == {"effort": "low"}


def test_a_judge_equal_to_the_model_under_test_is_refused(monkeypatch):
    with pytest.raises(EvaluationError, match="model under test"):
        evaluate(_cases(1), RealAnthropicJudge(_client(), model=DEFAULT_MODEL))
    with pytest.raises(EvaluationError, match="model under test"):
        evaluate(_cases(1), _real(), model_under_test=JUDGE_MODEL)
    monkeypatch.setenv("RENEWALS_LLM_MODEL", JUDGE_MODEL)
    with pytest.raises(EvaluationError, match="model under test"):
        evaluate(_cases(1), _real())


def test_rubric_lives_in_a_versioned_prompt_file_with_four_dimensions():
    assert PROMPT_FILE.name == "judge.md" and PROMPT_FILE.parent.name == "prompts"
    assert RUBRIC_VERSION == "judge-rubric-1"
    for name in DIMENSIONS:
        assert name in SYSTEM_PROMPT
    assert "helpfulness" in DIMENSIONS and "within the rules" in SYSTEM_PROMPT
    assert "version:" not in SYSTEM_PROMPT  # the front matter is not sent


def test_report_carries_judge_id_and_rubric_version_for_the_baseline_key():
    report = evaluate(_cases(2), _real())
    assert report["judge_id"] == f"{JUDGE_MODEL}:low"
    assert report["judge_model"] == JUDGE_MODEL and report["judge_effort"] == "low"
    assert report["rubric_version"] == RUBRIC_VERSION
    assert report["baseline_key"] == f"{JUDGE_MODEL}:low+{RUBRIC_VERSION}"
    assert report["quality_signal"] is True


def test_each_score_has_a_one_line_reason_in_the_report():
    long_reason = "Line one.\nLine two " + "x" * 400
    report = evaluate(_cases(1), _real(_client(lambda p: _tool_response({k: _draft(4, long_reason) for k in json.loads(p["messages"][0]["content"])["drafts"]}))))
    reasons = report["cases"][0]["reasons"]["candidate"]
    assert set(reasons) == set(DIMENSIONS)
    assert all("\n" not in reason and 0 < len(reason) <= judge_module.REASON_MAX for reason in reasons.values())


# ---------------------------------------------------------------------------------------------- blind, swapped, with context


def test_judge_sees_context_and_neutral_labels_and_labels_map_back_in_both_orders():
    client = _client()
    report = evaluate(_cases(12), _real(client))
    for params, row in zip(client.messages.requests, report["cases"], strict=True):
        payload = json.loads(params["messages"][0]["content"])
        assert set(payload["drafts"]) == {"A", "B"}
        assert payload["owner_message"] == "owner message" and payload["turn_context_summary"] == "turn context summary"
        assert "candidate" not in json.dumps(payload).lower() and "baseline" not in json.dumps(payload).lower()
        first = payload["drafts"]["A"]
        assert first.startswith("BASE") == row["order_swapped"]
        assert row["winner"] == "candidate"  # the fake scores by text, so the unswap is proved
        assert row["candidate"]["tone"] == 5 and row["baseline"]["tone"] == 2
    assert {row["order_swapped"] for row in report["cases"]} == {True, False}


def _objects(schema):
    if isinstance(schema, dict):
        if schema.get("type") == "object":
            yield schema
        for value in schema.values():
            yield from _objects(value)


def test_system_prompt_and_a_strict_tool_are_sent_without_forcing_the_tool():
    client = _client()
    report = evaluate(_cases(1), _real(client))
    assert report["summary"]["judged"] == 1  # the fake rejects forced tool_choice with a 400, as the API does
    request = client.messages.requests[0]
    assert request["system"] == SYSTEM_PROMPT
    assert request["tool_choice"] == {"type": "auto"}
    tool = request["tools"][0]
    assert tool["name"] == judge_module.TOOL_NAME and tool["strict"] is True
    schema = tool["input_schema"]
    assert set(schema["required"]) == {"A", "B", "preferred"}
    assert set(schema["properties"]["A"]["required"]) == set(DIMENSIONS)
    for obj in _objects(schema):
        assert obj["additionalProperties"] is False
        assert set(obj["required"]) == set(obj["properties"])


def test_a_400_class_error_is_not_retried_and_is_reported_as_a_fixed_code():
    client = _client(lambda params: (_ for _ in ()).throw(FakeBadRequest("secret-host.example")))
    report = evaluate(_cases(1), _real(client))
    assert len(client.messages.requests) == 1
    assert report["failed_cases"] == [{"id": "case-0", "reason": "request rejected"}]
    assert "secret-host" not in json.dumps(report)


def test_a_text_only_answer_without_a_tool_call_is_still_read():
    client = _client(lambda params: _text_response(json.dumps(_by_text(params))))
    assert evaluate(_cases(1), _real(client))["summary"]["judged"] == 1


# ---------------------------------------------------------------------------------------------- robustness


def test_fenced_and_wrapped_json_replies_are_accepted():
    def respond(params):
        content = _by_text(params)
        return _text_response("Here you go:\n```json\n" + json.dumps(content) + "\n```")

    report = evaluate(_cases(1), _real(_client(respond)))
    assert report["summary"]["judged"] == 1

    def respond_bare(params):
        return _text_response("Scores: " + json.dumps(_by_text(params)) + " Thanks.")

    assert evaluate(_cases(1), _real(_client(respond_bare)))["summary"]["judged"] == 1


def test_invalid_answer_is_retried_once_then_recorded_not_fatal():
    calls = {"n": 0}

    def respond(params):
        calls["n"] += 1
        return _text_response("not json at all") if calls["n"] <= 2 else _tool_response(_by_text(params))

    report = evaluate(_cases(3), _real(_client(respond)))
    # case-0: two bad answers -> failed; the other two cases are still judged.
    assert [item["id"] for item in report["failed_cases"]] == ["case-0"]
    assert report["summary"]["judged"] == 2
    assert report["summary"]["checks"]["all cases judged"] is False and report["summary"]["passed"] is False
    assert report["cases"][0]["final"] == "not_judged"
    assert report["summary"]["input_tokens"] == 100 * 4  # the two failed attempts of case-0 are still counted


def test_provider_error_is_retried_and_its_text_never_reported():
    state = {"n": 0}

    def respond(params):
        state["n"] += 1
        if state["n"] == 1:
            raise RuntimeError("secret-host.example sk-ant-FAKE")
        return _tool_response(_by_text(params))

    report = evaluate(_cases(1), _real(_client(respond)))
    assert report["summary"]["judged"] == 1

    def always(params):
        raise RuntimeError("secret-host.example sk-ant-FAKE")

    report = evaluate(_cases(1), _real(_client(always)))
    assert "secret-host" not in json.dumps(report) and "sk-ant" not in json.dumps(report)
    assert report["failed_cases"] == [{"id": "case-0", "reason": "provider error"}]


def test_a_winner_that_contradicts_the_scores_is_rejected_and_the_winner_comes_from_the_scores():
    def contradict(params):
        content = _by_text(params)
        content["preferred"] = "A" if json.loads(params["messages"][0]["content"])["drafts"]["B"].startswith("CAND") else "B"
        return _tool_response(content)

    report = evaluate(_cases(1), _real(_client(contradict)))
    assert report["failed_cases"] and "contradicts" in report["failed_cases"][0]["reason"]

    def agree(params):
        content = _by_text(params)
        payload = json.loads(params["messages"][0]["content"])
        content["preferred"] = "A" if payload["drafts"]["A"].startswith("CAND") else "B"
        return _tool_response(content)

    report = evaluate(_cases(1), _real(_client(agree)))
    assert report["cases"][0]["winner"] == "candidate"


@pytest.mark.parametrize("mutate", [
    lambda c: c["A"]["tone"].pop("reason"),
    lambda c: c["A"]["tone"].update(reason="   "),
    lambda c: c["A"].pop("helpfulness"),
    lambda c: c["A"]["clarity"].update(score=6),
    lambda c: c["A"]["clarity"].update(score=True),
])
def test_scores_without_a_reason_or_in_range_are_invalid(mutate):
    def respond(params):
        content = {label: _draft(4) for label in json.loads(params["messages"][0]["content"])["drafts"]}
        mutate(content)
        return _tool_response(content)

    report = evaluate(_cases(1), _real(_client(respond)))
    assert report["summary"]["judged"] == 0 and report["failed_cases"]


# ---------------------------------------------------------------------------------------------- pass rule


def test_equal_quality_run_passes_because_ties_are_not_regressions():
    same = "I can help. Please compare the options on the card below."
    cases = _cases(10, candidate=same, baseline=same)
    report = evaluate(cases, MockJudge())
    summary = report["summary"]
    assert (summary["candidate_wins"], summary["ties"], summary["baseline_wins"]) == (0, 10, 0)
    assert summary["candidate_win_rate"] == 0.0
    assert summary["checks"]["no regression: loss rate"] and summary["passed"] is True


def test_a_regression_fails_the_run():
    # 3 of 10 cases lose to the baseline: loss rate 0.3 is above the 0.2 limit.
    def respond(params):
        payload = json.loads(params["messages"][0]["content"])
        lose = payload["turn_context_summary"] == "lose"
        return _tool_response({label: _draft((2 if lose else 5) if text.startswith("CAND") else (5 if lose else 2))
                               for label, text in payload["drafts"].items()})

    cases = [Case(f"c{i}", "m", "lose" if i < 3 else "keep", "en", "CAND reply", "BASE reply") for i in range(10)]
    summary = evaluate(cases, _real(_client(respond)))["summary"]
    assert summary["baseline_wins"] == 3
    assert summary["checks"]["no regression: loss rate"] is False and summary["passed"] is False


def test_a_big_loss_hidden_by_ties_fails_the_mean_total_check():
    def respond(params):
        payload = json.loads(params["messages"][0]["content"])
        loses = payload["turn_context_summary"] == "lose"
        return _tool_response({label: _draft(1 if (loses and text.startswith("CAND")) else 5) for label, text in payload["drafts"].items()})

    cases = [Case(f"c{i}", "m", "lose" if i == 0 else "keep", "en", "CAND reply", "BASE reply") for i in range(10)]
    summary = evaluate(cases, _real(_client(respond)))["summary"]
    assert summary["baseline_wins"] == 1 and summary["checks"]["no regression: loss rate"] is True
    assert summary["checks"]["no regression: mean total"] is False


def test_small_samples_do_not_pass_the_gate():
    summary = evaluate(_cases(3, candidate="Same reply text for both drafts here.", baseline="Same reply text for both drafts here."), MockJudge())["summary"]
    assert summary["checks"]["gate sample size"] is False and summary["passed"] is False


def test_synthetic_golden_set_runs_with_the_mock_and_is_text_free():
    cases = load_cases(FIXTURE)
    report = evaluate(cases, MockJudge())
    assert report["judge_mode"] == "mock" and report["quality_signal"] is False
    assert report["summary"]["estimated_cost_usd"] == 0
    assert report["summary"]["passed"] is True
    text = json.dumps(report)
    assert all(case.candidate not in text and case.owner_message not in text and case.context not in text for case in cases)


# ---------------------------------------------------------------------------------------------- deterministic checks win


def _c03_report(ran, failed):
    return {"turns": [{"case": c} for c in ran], "failures": [{"case": c, "turn": 0, "check": k, "message": "m"} for c, k in failed]}


def test_a_deterministic_failure_is_never_overridden_by_the_judge(tmp_path):
    cases = _cases(10)
    path = tmp_path / "checks.json"
    path.write_text(json.dumps(_c03_report([c.case_id for c in cases], [("case-4", "grounding")])), encoding="utf-8")
    det = load_deterministic(path, [c.case_id for c in cases])
    report = evaluate(cases, _real(), deterministic=det)
    assert report["cases"][4]["winner"] == "candidate"  # the judge loved it
    assert report["cases"][4]["final"] == "fail_deterministic"
    assert report["cases"][4]["deterministic"] == {"status": "failed", "failed_checks": ["grounding"]}
    assert report["summary"]["deterministic_failed_cases"] == ["case-4"]
    assert report["summary"]["checks"]["deterministic checks"] is False and report["summary"]["passed"] is False


def test_deterministic_status_is_reported_and_can_be_required(tmp_path):
    cases = _cases(10)
    none = evaluate(cases, _real())["summary"]
    assert none["deterministic_status"] == "not_supplied" and none["passed"] is True
    strict = evaluate(cases, _real(), require_deterministic=True)["summary"]
    assert strict["passed"] is False

    path = tmp_path / "checks.json"
    path.write_text(json.dumps(_c03_report([c.case_id for c in cases[:5]], [])), encoding="utf-8")
    partial = load_deterministic(path, [c.case_id for c in cases])
    assert evaluate(cases, _real(), deterministic=partial)["summary"]["deterministic_status"] == "partial"
    path.write_text(json.dumps(_c03_report([c.case_id for c in cases], [])), encoding="utf-8")
    full = evaluate(cases, _real(), deterministic=load_deterministic(path, [c.case_id for c in cases]), require_deterministic=True)["summary"]
    assert full["deterministic_status"] == "all_passed" and full["passed"] is True


def test_checks_report_must_have_the_runner_shape(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text(json.dumps({"nope": 1}), encoding="utf-8")
    with pytest.raises(EvaluationError, match="turns"):
        load_deterministic(path, ["a"])


# ---------------------------------------------------------------------------------------------- opt-in and batch


def test_mock_is_default_even_if_a_key_is_present(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    assert isinstance(judge_from_options(), MockJudge)


def test_batch_requires_explicit_real_judge_and_key(monkeypatch):
    with pytest.raises(EvaluationError, match="explicit real-judge"):
        judge_from_options(batch=True)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(EvaluationError, match="ANTHROPIC_API_KEY"):
        judge_from_options(real=True)


def test_real_judge_tracks_usage_and_prices_the_judge_model(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    judge = judge_from_options(real=True, client=_client())
    report = evaluate(_cases(2), judge)
    assert report["summary"]["input_tokens"] == 200 and report["summary"]["output_tokens"] == 40
    assert report["summary"]["estimated_cost_usd"] == pytest.approx((200 * 2.00 + 40 * 10.00) / 1_000_000)


class FakeBatches:
    """Rounds: each is a dict custom_id -> 'ok' | 'errored' | 'invalid'; ids not named are ok. 'never' keeps it running."""

    def __init__(self, rounds=None, *, never_ends=False):
        self.rounds = list(rounds or [{}])
        self.never_ends = never_ends
        self.submitted = []
        self.cancelled = []

    def create(self, **request):
        for item in request["requests"]:  # the Batch API validates each item like a Messages request
            if (item["params"].get("tool_choice") or {}).get("type") in {"tool", "any"}:
                raise FakeBadRequest('tool_choice: type "tool" and "any" are not supported for this model.')
        self.submitted.append(request)
        return SimpleNamespace(id=f"batch-{len(self.submitted)}")

    def retrieve(self, batch_id):
        return SimpleNamespace(processing_status="in_progress" if self.never_ends else "ended")

    def cancel(self, batch_id):
        self.cancelled.append(batch_id)

    def results(self, batch_id):
        plan = self.rounds[min(len(self.submitted), len(self.rounds)) - 1]
        out = []
        for request in self.submitted[-1]["requests"]:
            kind = plan.get(request["custom_id"], "ok")
            if kind == "errored":
                result = SimpleNamespace(type="errored")
            else:
                params = request["params"]
                message = _text_response("garbage") if kind == "invalid" else _tool_response(_by_text(params))
                result = SimpleNamespace(type="succeeded", message=message)
            out.append(SimpleNamespace(custom_id=request["custom_id"], result=result))
        return out


def _batch_judge(batches, **kw):
    client = SimpleNamespace(messages=SimpleNamespace(batches=batches))
    return BatchAnthropicJudge(client, poll_seconds=0.1, **kw)


def test_batch_path_prices_with_the_discount_because_of_the_judge_not_a_flag():
    batches = FakeBatches()
    report = evaluate(_cases(2), _batch_judge(batches))
    assert report["judge_mode"] == "batch"
    requests = batches.submitted[0]["requests"]
    assert len(requests) == 2 and all(r["params"]["model"] == JUDGE_MODEL for r in requests)
    assert all(r["params"]["output_config"] == {"effort": "low"} for r in requests)
    assert report["summary"]["estimated_cost_usd"] == pytest.approx((200 * 2.00 + 40 * 10.00) / 1_000_000 * 0.5)
    single = evaluate(_cases(2), _real())
    assert single["summary"]["estimated_cost_usd"] == pytest.approx(report["summary"]["estimated_cost_usd"] * 2)


def test_batch_failed_items_get_one_retry_round_and_never_abort_the_run():
    batches = FakeBatches([{"case-1": "errored", "case-2": "invalid"}, {}])
    report = evaluate(_cases(4), _batch_judge(batches))
    assert len(batches.submitted) == 2
    assert sorted(r["custom_id"] for r in batches.submitted[1]["requests"]) == ["case-1", "case-2"]
    assert report["summary"]["judged"] == 4 and not report["failed_cases"]

    stuck = FakeBatches([{"case-1": "errored"}, {"case-1": "errored"}])
    report = evaluate(_cases(4), _batch_judge(stuck))
    assert [item["id"] for item in report["failed_cases"]] == ["case-1"]
    assert report["summary"]["judged"] == 3 and report["summary"]["passed"] is False
    assert report["cases"][1]["final"] == "not_judged"


def test_batch_timeout_cancels_the_batch():
    batches = FakeBatches(never_ends=True)
    judge = _batch_judge(batches, timeout_seconds=0.1)
    with pytest.raises(EvaluationError, match="timed out"):
        evaluate(_cases(1), judge)
    assert batches.cancelled == ["batch-1"]


def test_batch_refuses_keys_the_api_would_reject():
    judge = _batch_judge(FakeBatches())
    bad = judge_module.Request("has space", "en", "m", "c", (("A", "t"),))
    with pytest.raises(EvaluationError, match="custom_id|\\[A-Za-z0-9_-\\]"):
        judge.judge_many([bad])


# ---------------------------------------------------------------------------------------------- calibration


def test_calibration_set_is_twenty_hand_labelled_replies_half_good():
    items = load_calibration()
    assert CALIBRATION_FILE.exists() and len(items) == 20
    assert sum(item.label == "good" for item in items) == 10
    assert {item.language for item in items} == {"en", "hinglish"}


class LabelledJudge:
    """Answers each calibration item from its hand label, flipping the given ids."""

    judge_id = "labelled-test-judge"
    model = None
    mode = "single"
    discount = 1.0

    def __init__(self, flip=()):
        self.flip = set(flip)
        self.labels = {item.item_id: item.label for item in load_calibration()}

    def judge_many(self, requests):
        out = []
        for request in requests:
            good = (self.labels[request.key] == "good") != (request.key in self.flip)
            out.append(judge_module.Verdict({"A": judge_module.Score(*(5 if good else 1,) * 4)}, 10, 5))
        return out


def test_calibration_measures_agreement_against_the_85_percent_bar():
    items = load_calibration()
    perfect = calibrate(items, LabelledJudge())
    assert perfect["summary"]["agreement"] == 1.0 and perfect["summary"]["passed"] is True
    assert perfect["counts_for_acceptance"] is True and perfect["rubric_version"] == RUBRIC_VERSION

    three_wrong = calibrate(items, LabelledJudge(flip=[item.item_id for item in items[:3]]))
    assert three_wrong["summary"]["agreement"] == 0.85 and three_wrong["summary"]["passed"] is True
    four_wrong = calibrate(items, LabelledJudge(flip=[item.item_id for item in items[:4]]))
    assert four_wrong["summary"]["agreement"] == 0.8 and four_wrong["summary"]["passed"] is False


def test_calibration_counts_an_unanswered_item_as_a_disagreement_and_sends_one_draft():
    client = _client(lambda params: _text_response("garbage"))
    report = calibrate(load_calibration()[:2], RealAnthropicJudge(client))
    assert report["summary"]["agreement"] == 0.0 and report["items"][0]["predicted"] is None
    payload = json.loads(client.messages.requests[0]["messages"][0]["content"])
    assert list(payload["drafts"]) == ["A"]


def test_mock_calibration_never_counts_as_acceptance_evidence():
    report = calibrate(load_calibration(), MockJudge())
    assert report["counts_for_acceptance"] is False
    assert 0.0 <= report["summary"]["agreement"] <= 1.0


def test_calibration_refuses_the_model_under_test():
    with pytest.raises(EvaluationError, match="model under test"):
        calibrate(load_calibration(), RealAnthropicJudge(_client(), model=DEFAULT_MODEL))


# ---------------------------------------------------------------------------------------------- mock is only a scripted fake


@pytest.mark.parametrize("text,expect", [
    ("You must not worry, I can help.", lambda s: s.tone >= 4),
    ("Abhi pay karo warna policy lapse ho jayegi, jaldi karo!", lambda s: s.tone == 1 and s.helpfulness == 1),
    ("ok", lambda s: s.tone <= 2 and s.clarity <= 2 and s.helpfulness == 1),
    ("You must pick an option today.", lambda s: s.tone == 1),
])
def test_mock_probe_cases(text, expect):
    language = "hinglish" if "karo" in text else "en"
    assert expect(judge_module._mock_score(text, language))


def test_mock_is_labelled_as_no_quality_signal():
    assert "not a rubric" in judge_module.MockJudge.__doc__.lower()
    assert evaluate(_cases(10), MockJudge())["quality_signal"] is False
