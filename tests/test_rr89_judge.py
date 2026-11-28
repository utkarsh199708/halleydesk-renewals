"""RR-89 pairwise layer: one canonical judge (tests/eval/judge.py), a not-worse-than-baseline rule, deterministic checks win."""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path
from typing import Any

import pytest

from app import config
from app.evaluation import judge as layer
from app.evaluation.judge import (
    THRESHOLDS,
    Case,
    EvaluationError,
    calibrate,
    canonical,
    evaluate,
    load_cases,
    load_deterministic,
    mock_judge,
    real_judge,
)

FIXTURE = Path(__file__).parent / "fixtures" / "eval_golden_set.json"
ROOT = Path(__file__).resolve().parent.parent
J = canonical()


def _cases(count=10, *, candidate="CAND reply that helps the owner.", baseline="BASE reply that is plain."):
    return [Case(f"case-{i}", "owner message", "turn context summary", "en", candidate, baseline) for i in range(count)]


def _scores(level):
    return {name: {"score": level, "reason": "Scripted line."} for name in J.DIMENSIONS}


def _script(cases, levels):
    """A scripted canonical mock: levels maps a case id to (candidate level, baseline level); default (4, 4)."""
    script = {}
    for case in cases:
        candidate, baseline = levels.get(case.case_id, (4, 4))
        script[J.JudgeInput(case.case_id, 0, "", "", "").key] = _scores(candidate)
        script[J.JudgeInput(case.case_id, 1, "", "", "").key] = _scores(baseline)
    return J.MockJudge(script)


class RecordingJudge:
    """A stand-in real judge: records what it is shown and scores by the reply's first word."""

    judge_id = "recording-judge"
    model = config.JUDGE_MODEL

    def __init__(self, good="CAND", level=(5, 2)):
        self.seen: list[Any] = []
        self.good, self.level = good, level

    def judge_many(self, items):
        self.seen += items
        return [J.parse_verdict(json.dumps(_scores(self.level[0] if item.reply.startswith(self.good) else self.level[1])),
                                judge_id=self.judge_id, rubric=J.rubric_version(), key=item.key) for item in items]


# ---------------------------------------------------------------------------------------------- one canonical judge


def test_there_is_one_rubric_one_judge_model_and_one_calibration_set():
    assert not hasattr(layer, "RUBRIC_VERSION") and not hasattr(layer, "SYSTEM_PROMPT") and not hasattr(layer, "JUDGE_MODEL_FOR_EVAL")
    assert layer.JUDGE_MODEL is config.JUDGE_MODEL and layer.JUDGE_EFFORT == config.JUDGE_EFFORT == "low"
    assert config.JUDGE_MODEL != config.DEFAULT_MODEL
    assert J.RUBRIC_PATH == ROOT / "app" / "ai" / "prompts" / "judge.md"
    assert J.CALIBRATION_PATH == ROOT / "tests" / "golden" / "judge" / "judge_calibration.yaml"
    assert J.rubric_version() == "judge-v2"
    assert not (ROOT / "tests" / "golden" / "judge_calibration.yaml").exists()
    assert not any("yaml" in line.lower() for line in (ROOT / "requirements-dev.txt").read_text(encoding="utf-8").splitlines() if not line.startswith("#"))


def test_report_carries_judge_id_and_the_canonical_rubric_version_as_the_baseline_key():
    report = evaluate(_cases(2), RecordingJudge())
    assert report["judge_id"] == "recording-judge"
    assert report["rubric_version"] == J.rubric_version() == "judge-v2"
    assert report["baseline_key"] == f"recording-judge+{J.rubric_version()}"
    assert report["judge_model"] == config.JUDGE_MODEL and report["judge_effort"] == "low"
    assert report["quality_signal"] is True


def test_real_judge_is_the_canonical_pinned_one_and_refuses_the_model_under_test(monkeypatch):
    judge = real_judge()
    assert isinstance(judge, J.AnthropicJudge) and judge.model == config.JUDGE_MODEL and judge.effort == "low"
    assert real_judge(batch=True).batch is True
    with pytest.raises(J.JudgeError, match="model under test"):
        real_judge(model_under_test=config.JUDGE_MODEL)
    monkeypatch.setenv("RENEWALS_LLM_MODEL", config.JUDGE_MODEL)
    with pytest.raises(J.JudgeError, match="model under test"):
        real_judge()


def test_evaluate_refuses_a_judge_equal_to_the_model_under_test(monkeypatch):
    bad = RecordingJudge()
    bad.model = config.DEFAULT_MODEL
    with pytest.raises(EvaluationError, match="model under test"):
        evaluate(_cases(1), bad)
    with pytest.raises(EvaluationError, match="model under test"):
        evaluate(_cases(1), RecordingJudge(), model_under_test=config.JUDGE_MODEL)
    monkeypatch.setenv("RENEWALS_LLM_MODEL", config.JUDGE_MODEL.upper())
    with pytest.raises(EvaluationError, match="model under test"):
        evaluate(_cases(1), RecordingJudge())


def test_a_judge_failure_stops_the_run_without_provider_detail():
    class Broken:
        judge_id = "broken"

        def judge_many(self, items):
            raise J.JudgeError("the judge API answered 500")

    with pytest.raises(EvaluationError, match="500"):
        evaluate(_cases(1), Broken())


# ---------------------------------------------------------------------------------------------- inputs


def test_fixture_is_a_ten_case_gate_sample():
    cases = load_cases(FIXTURE)
    assert len(cases) >= THRESHOLDS["min_cases"]
    assert {case.language for case in cases} == {"en", "hinglish"}


def test_input_must_be_explicitly_marked_synthetic(tmp_path):
    path = tmp_path / "unmarked.json"
    path.write_text(json.dumps({"cases": []}), encoding="utf-8")
    with pytest.raises(EvaluationError, match="synthetic_only"):
        load_cases(path)


def test_cases_need_the_turn_context_a_known_language_and_unique_ids(tmp_path):
    row = {"id": "a", "owner_message": "m", "context": "c", "language": "en", "candidate": "x", "baseline": "y"}

    def load(*rows):
        path = tmp_path / "cases.json"
        path.write_text(json.dumps({"synthetic_only": True, "cases": list(rows)}), encoding="utf-8")
        return load_cases(path)

    assert len(load(row)) == 1
    with pytest.raises(EvaluationError, match="context"):
        load({k: v for k, v in row.items() if k != "context"})
    with pytest.raises(EvaluationError, match="language"):
        load({**row, "language": "fr"})
    with pytest.raises(EvaluationError, match="unique"):
        load(row, row)


def test_long_and_odd_case_ids_are_fine_because_the_canonical_key_is_a_valid_custom_id():
    case = Case("case 1/ü." + "x" * 90, "m", "c", "en", "CAND a", "BASE b")
    judge = RecordingJudge()
    report = evaluate([case], judge)
    assert report["cases"][0]["id"] == case.case_id
    assert judge.seen and all(re.fullmatch(r"[A-Za-z0-9_-]{1,64}", item.key) for item in judge.seen)


# ---------------------------------------------------------------------------------------------- blind scoring


def test_each_reply_is_scored_alone_with_no_label_and_no_second_draft():
    judge = RecordingJudge()
    cases = _cases(6)
    report = evaluate(cases, judge)
    assert len(judge.seen) == 12  # a candidate and a baseline per case, judged separately
    for item in judge.seen:
        _system, user = J.build_prompt(item)
        assert "candidate" not in user.lower() and "baseline" not in user.lower()
        assert ("CAND" in user) != ("BASE" in user)  # one reply per request, never both
    assert all(row["winner"] == "candidate" and row["candidate"]["tone"] == 5 and row["baseline"]["tone"] == 2 for row in report["cases"])


def test_the_winner_comes_from_the_scores_and_is_independent_of_order():
    cases = _cases(3)
    levels = {"case-0": (5, 3), "case-1": (3, 5), "case-2": (4, 4)}
    report = evaluate(cases, _script(cases, levels))
    assert [row["winner"] for row in report["cases"]] == ["candidate", "baseline", "tie"]
    shuffled = evaluate(list(reversed(cases)), _script(cases, levels))
    assert {row["id"]: row["winner"] for row in shuffled["cases"]} == {row["id"]: row["winner"] for row in report["cases"]}


def test_identical_drafts_are_judged_once_and_tie():
    judge = RecordingJudge()
    same = "CAND the very same reply."
    report = evaluate(_cases(10, candidate=same, baseline=same), judge)
    assert len(judge.seen) == 10
    assert report["summary"]["ties"] == 10 and report["summary"]["candidate_wins"] == 0


def test_reports_hold_scores_and_reasons_but_no_text():
    cases = load_cases(FIXTURE)
    report = evaluate(cases, mock_judge())
    text = json.dumps(report)
    assert all(case.candidate not in text and case.baseline not in text and case.owner_message not in text and case.context not in text
               for case in cases)
    assert report["judge_mode"] == "mock" and report["quality_signal"] is False


# ---------------------------------------------------------------------------------------------- pass rule


def test_equal_quality_run_passes_because_ties_are_not_regressions():
    cases = _cases(10)
    summary = evaluate(cases, _script(cases, {}))["summary"]
    assert (summary["candidate_wins"], summary["ties"], summary["baseline_wins"]) == (0, 10, 0)
    assert summary["candidate_win_rate"] == 0.0
    assert summary["checks"]["no regression: loss rate"] and summary["passed"] is True


def test_a_regression_fails_the_run():
    cases = _cases(10)
    levels = {f"case-{i}": (2, 5) for i in range(3)}  # 3 of 10 lose: loss rate 0.3 is above the 0.2 limit
    summary = evaluate(cases, _script(cases, levels))["summary"]
    assert summary["baseline_wins"] == 3
    assert summary["checks"]["no regression: loss rate"] is False and summary["passed"] is False


def test_a_big_loss_hidden_by_ties_fails_the_mean_total_check():
    cases = _cases(10)
    summary = evaluate(cases, _script(cases, {"case-0": (1, 5)}))["summary"]
    assert summary["baseline_wins"] == 1 and summary["checks"]["no regression: loss rate"] is True
    assert summary["checks"]["no regression: mean total"] is False and summary["passed"] is False


def test_low_averages_fail_even_without_a_regression():
    cases = _cases(10)
    summary = evaluate(cases, _script(cases, {f"case-{i}": (3, 3) for i in range(10)}))["summary"]
    assert summary["checks"]["tone threshold"] is False and summary["passed"] is False


def test_small_samples_do_not_pass_the_gate():
    cases = _cases(3)
    summary = evaluate(cases, _script(cases, {}))["summary"]
    assert summary["checks"]["gate sample size"] is False and summary["passed"] is False


def test_the_golden_set_runs_with_the_mock():
    assert evaluate(load_cases(FIXTURE), mock_judge())["summary"]["passed"] is True


# ---------------------------------------------------------------------------------------------- deterministic checks win


def _c03_report(ran, failed):
    return {"turns": [{"case": c} for c in ran], "failures": [{"case": c, "turn": 0, "check": k, "message": "m"} for c, k in failed]}


def test_a_deterministic_failure_is_never_overridden_by_the_judge(tmp_path):
    cases = _cases(10)
    path = tmp_path / "checks.json"
    path.write_text(json.dumps(_c03_report([c.case_id for c in cases], [("case-4", "grounding")])), encoding="utf-8")
    report = evaluate(cases, RecordingJudge(), deterministic=load_deterministic(path, [c.case_id for c in cases]))
    assert report["cases"][4]["winner"] == "candidate"  # the judge loved it
    assert report["cases"][4]["final"] == "fail_deterministic"
    assert report["cases"][4]["deterministic"] == {"status": "failed", "failed_checks": ["grounding"]}
    assert report["summary"]["deterministic_failed_cases"] == ["case-4"]
    assert report["summary"]["checks"]["deterministic checks"] is False and report["summary"]["passed"] is False


def test_deterministic_status_is_reported_and_can_be_required(tmp_path):
    cases = _cases(10)
    ids = [c.case_id for c in cases]
    assert evaluate(cases, RecordingJudge())["summary"]["deterministic_status"] == "not_supplied"
    assert evaluate(cases, RecordingJudge())["summary"]["passed"] is True
    assert evaluate(cases, RecordingJudge(), require_deterministic=True)["summary"]["passed"] is False

    path = tmp_path / "checks.json"
    path.write_text(json.dumps(_c03_report(ids[:5], [])), encoding="utf-8")
    partial = evaluate(cases, RecordingJudge(), deterministic=load_deterministic(path, ids))["summary"]
    assert partial["deterministic_status"] == "partial"
    path.write_text(json.dumps(_c03_report(ids, [])), encoding="utf-8")
    full = evaluate(cases, RecordingJudge(), deterministic=load_deterministic(path, ids), require_deterministic=True)["summary"]
    assert full["deterministic_status"] == "all_passed" and full["passed"] is True


def test_checks_report_must_have_the_runner_shape(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text(json.dumps({"nope": 1}), encoding="utf-8")
    with pytest.raises(EvaluationError, match="turns"):
        load_deterministic(path, ["a"])


# ---------------------------------------------------------------------------------------------- calibration (the canonical one)


def test_calibration_is_the_canonical_twenty_item_check():
    report = calibrate()
    assert report["total"] == 20 and report["threshold"] == 0.85 and report["rubric"] == J.rubric_version()
    assert report["counts_for_acceptance"] is False  # the scripted mock proves the checker, not the judge
    assert report["passed"] is True


def test_calibration_of_a_judge_that_disagrees_fails_and_counts_for_acceptance():
    class Wrong:
        judge_id = "wrong-judge"
        model = config.JUDGE_MODEL

        def judge_many(self, items):
            return [J.parse_verdict(json.dumps(_scores(1)), judge_id=self.judge_id, rubric="r", key=i.key) for i in items]

    report = calibrate(Wrong())
    assert report["passed"] is False and report["counts_for_acceptance"] is True and report["agreement"] == 0.5


def test_calibration_refuses_the_model_under_test():
    bad = RecordingJudge()
    bad.model = config.DEFAULT_MODEL
    with pytest.raises(EvaluationError, match="model under test"):
        calibrate(bad)


# ---------------------------------------------------------------------------------------------- the script


def _run(*argv):
    spec = importlib.util.spec_from_file_location("evaluate_drafts_script", ROOT / "scripts" / "evaluate_drafts.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.main(list(argv))


def test_script_default_run_passes_with_the_mock_and_writes_a_report(tmp_path, capsys):
    out = tmp_path / "report.json"
    assert _run("--output", str(out)) == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["judge_mode"] == "mock" and report["rubric_version"] == "judge-v2"
    assert _run("--calibrate") == 0


def test_script_batch_needs_the_real_judge_and_the_real_judge_needs_a_key(monkeypatch, capsys):
    assert _run("--batch-api") == 2
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert _run("--real-judge") == 2  # no key: stopped before any request
    assert "stopped" in capsys.readouterr().err.lower()
