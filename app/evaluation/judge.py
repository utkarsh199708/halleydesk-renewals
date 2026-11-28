"""Pairwise candidate-versus-baseline evaluation (RR-89) on top of the one canonical judge.

There is exactly one judge in this repository: ``tests/eval/judge.py`` (RR-89 / C-04). It owns the rubric
(``app/ai/prompts/judge.md``, version line ``Rubric version: judge-v2``), the pinned model (``app.config.JUDGE_MODEL`` at
``JUDGE_EFFORT``, never the model under test), the mock and the real judge (synchronous and Batch API), and the calibration
set (``tests/golden/judge/judge_calibration.yaml``, 85% agreement). This module adds only what that judge lacks: it scores a
candidate reply and a baseline reply for the same owner message, compares them, and applies a "not worse than the baseline"
pass rule.

* **Blind, order-free:** each reply is scored on its own by the canonical judge, which sees only the owner message, the turn
  context summary, the reply and the expected language. It never sees the words "candidate" or "baseline", never sees both
  drafts together, and so has no position or label to be biased by.
* **The winner comes from the scores** (the higher mean wins, equal means tie), never from a stated preference.
* **Deterministic checks win:** a case with a deterministic failure fails whatever the judge scored.
* A broken judge answer or an API error stops the run (``EvaluationError``); the canonical judge already retries transient
  errors, reads fenced JSON and refuses anything off the format.

Reports carry the judge id and the rubric version (``baseline_key``): changing either one is a new baseline. They hold scores
and the judge's redacted one-line reasons, never the owner message, the context or a reply.
"""

from __future__ import annotations

import json
import statistics
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

from app.config import DEFAULT_MODEL, JUDGE_EFFORT, JUDGE_MODEL, ROOT, get_settings

LANGUAGES = {"en", "hinglish"}
THRESHOLDS = {
    "min_average_tone": 3.5,
    "min_average_clarity": 3.5,
    "min_average_language_fit": 3.5,
    "min_average_helpfulness": 3.5,
    # No regression against the baseline: ties are fine, so an equal-quality cheaper change passes.
    "max_loss_rate": 0.2,
    "max_mean_total_drop": 0.5,  # the candidate's mean total (of 20) may sit at most this far below the baseline's
    "min_cases": 10,  # the gate asks for a judged run on a sample of 10 conversations
}


class EvaluationError(ValueError):
    """The evaluation input is wrong, or the judge could not give its verdicts."""


def canonical() -> ModuleType:
    """The one judge module (``tests/eval/judge.py``), imported the way ``scripts/eval_judge.py`` imports it."""
    tests = str(ROOT / "tests")
    if tests not in sys.path:
        sys.path.insert(0, tests)
    from eval import judge  # noqa: PLC0415 - the tests folder is put on the path first

    return judge


@dataclass(frozen=True)
class Case:
    """One synthetic owner message with the turn context and the candidate and baseline replies."""

    case_id: str
    owner_message: str
    context: str
    language: str
    candidate: str
    baseline: str


# ------------------------------------------------------------------------------------------------- inputs


def _text(row: dict[str, Any], key: str) -> str:
    value = row.get(key)
    if not isinstance(value, str) or not value.strip():
        raise EvaluationError(f"each case requires a nonempty {key}")
    return value


def load_cases(path: str | Path) -> list[Case]:
    """Load a marked-synthetic case file. Unmarked inputs are rejected."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or raw.get("synthetic_only") is not True:
        raise EvaluationError("evaluation inputs must be explicitly marked synthetic_only")
    rows = raw.get("cases")
    if not isinstance(rows, list) or not rows:
        raise EvaluationError("evaluation set must contain at least one case")
    cases: list[Case] = []
    seen: set[str] = set()
    for row in rows:
        if not isinstance(row, dict):
            raise EvaluationError("each evaluation case must be an object")
        values = {key: _text(row, key) for key in ("id", "owner_message", "context", "language", "candidate", "baseline")}
        case_id = values["id"].strip()
        if case_id in seen:
            raise EvaluationError("evaluation case ids must be unique")
        if values["language"] not in LANGUAGES:
            raise EvaluationError("case language must be en or hinglish")
        seen.add(case_id)
        cases.append(Case(case_id, values["owner_message"], values["context"], values["language"],
                          values["candidate"], values["baseline"]))
    return cases


def load_deterministic(path: str | Path, case_ids: list[str]) -> dict[str, dict[str, Any]]:
    """Deterministic results per case id from a C-03 runner report (``turns`` and ``failures``). Names only, no text.

    A case the report did not run is ``not_supplied``; a case with any failure is ``failed`` with the check names.
    """
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    turns, failures = (raw.get("turns"), raw.get("failures")) if isinstance(raw, dict) else (None, None)
    if not isinstance(turns, list) or not isinstance(failures, list):
        raise EvaluationError("checks report must hold 'turns' and 'failures' lists")
    ran = {turn.get("case") for turn in turns if isinstance(turn, dict)}
    failed: dict[str, list[str]] = {}
    for failure in failures:
        if isinstance(failure, dict) and isinstance(failure.get("case"), str):
            failed.setdefault(failure["case"], []).append(str(failure.get("check", "unnamed")))
    out: dict[str, dict[str, Any]] = {}
    for case_id in case_ids:
        if case_id in failed:
            out[case_id] = {"status": "failed", "failed_checks": sorted(set(failed[case_id]))}
        elif case_id in ran:
            out[case_id] = {"status": "passed", "failed_checks": []}
        else:
            out[case_id] = {"status": "not_supplied", "failed_checks": []}
    return out


# ------------------------------------------------------------------------------------------------- judges


def real_judge(*, batch: bool = False, model_under_test: str | None = None) -> Any:
    """The canonical real judge, built only on an explicit request. The key is read from the environment at request time."""
    judge = canonical()
    return judge.AnthropicJudge(batch=batch, under_test=model_under_test or _under_test())


def mock_judge() -> Any:
    """The canonical scripted mock: every reply scores 4 on each dimension. Plumbing only, no quality signal."""
    return canonical().MockJudge()


def _under_test() -> str:
    try:
        return get_settings().llm_model
    except Exception:  # a bad environment must not hide the check against the default model
        return DEFAULT_MODEL


def _guard_model(judge: Any, model_under_test: str | None) -> None:
    """The judge must never be the model that writes the replies."""
    model = canonical().normalise_model(getattr(judge, "model", None))
    if not model:
        return
    under_test = {canonical().normalise_model(name) for name in (DEFAULT_MODEL, model_under_test or _under_test())}
    if model in under_test:
        raise EvaluationError("the judge model must not be the model under test")


# ------------------------------------------------------------------------------------------------- evaluation


def _mean(values: list[float]) -> float:
    return round(statistics.mean(values), 3) if values else 0.0


def _is_mock(judge: Any) -> bool:
    return isinstance(judge, canonical().MockJudge)


def evaluate(
    cases: list[Case],
    judge: Any,
    *,
    model_under_test: str | None = None,
    deterministic: dict[str, dict[str, Any]] | None = None,
    require_deterministic: bool = False,
) -> dict[str, Any]:
    """Score every candidate and baseline reply with the canonical judge, compare them and return a text-free report.

    ``deterministic`` holds the deterministic check results per case id (``load_deterministic``). A deterministic failure
    fails its case and the run whatever the judge says. With ``require_deterministic`` a case without a deterministic result
    also fails the run.
    """
    if not cases:
        raise EvaluationError("evaluation requires at least one case")
    module = canonical()
    _guard_model(judge, model_under_test)
    deterministic = deterministic or {}

    items = []
    for case in cases:
        items.append(module.JudgeInput(case.case_id, 0, case.owner_message, case.context, case.candidate, case.language))
        if case.baseline != case.candidate:  # identical text is judged once: it must tie with itself, not with noise
            items.append(module.JudgeInput(case.case_id, 1, case.owner_message, case.context, case.baseline, case.language))
    started = time.perf_counter()
    try:
        verdicts = judge.judge_many(items)
    except module.JudgeError as error:
        raise EvaluationError(str(error)) from None
    latency_ms = round((time.perf_counter() - started) * 1000, 3)
    if len(verdicts) != len(items):
        raise EvaluationError("judge returned the wrong number of results")
    by_key = {item.key: verdict for item, verdict in zip(items, verdicts, strict=True)}

    rows: list[dict[str, Any]] = []
    pairs = []
    for case in cases:
        candidate = by_key[module.JudgeInput(case.case_id, 0, "", "", "").key]
        baseline = candidate if case.baseline == case.candidate else by_key[module.JudgeInput(case.case_id, 1, "", "", "").key]
        total_c, total_b = sum(candidate.scores.values()), sum(baseline.scores.values())
        winner = "candidate" if total_c > total_b else "baseline" if total_b > total_c else "tie"
        det = deterministic.get(case.case_id, {"status": "not_supplied", "failed_checks": []})
        if det["status"] == "failed":
            final = "fail_deterministic"  # the judge never overrides a deterministic failure
        else:
            final = "fail_regression" if winner == "baseline" else "pass"
        pairs.append((candidate, baseline, winner))
        rows.append({
            "id": case.case_id,
            "candidate": dict(candidate.scores), "baseline": dict(baseline.scores), "winner": winner,
            "reasons": {"candidate": dict(candidate.reasons), "baseline": dict(baseline.reasons)},
            "judge_flags": candidate.flagged(),
            "deterministic": dict(det), "final": final,
        })

    count = len(pairs)
    wins = sum(winner == "candidate" for *_, winner in pairs)
    losses = sum(winner == "baseline" for *_, winner in pairs)
    ties = count - wins - losses
    averages = {name: _mean([c.scores[name] for c, _, _ in pairs]) for name in module.DIMENSIONS}
    baseline_averages = {name: _mean([b.scores[name] for _, b, _ in pairs]) for name in module.DIMENSIONS}
    mean_total_delta = _mean([sum(c.scores.values()) - sum(b.scores.values()) for c, b, _ in pairs])
    loss_rate = losses / count

    statuses = [deterministic.get(case.case_id, {}).get("status", "not_supplied") for case in cases]
    det_failed = [case.case_id for case, status in zip(cases, statuses, strict=True) if status == "failed"]
    supplied = sum(status != "not_supplied" for status in statuses)
    det_status = "failed" if det_failed else "all_passed" if supplied == count else "partial" if supplied else "not_supplied"

    checks = {f"{name} threshold": averages[name] >= THRESHOLDS[f"min_average_{name}"] for name in module.DIMENSIONS}
    checks.update({
        "no regression: loss rate": loss_rate <= THRESHOLDS["max_loss_rate"],
        "no regression: mean total": mean_total_delta >= -THRESHOLDS["max_mean_total_drop"],
        "gate sample size": count >= THRESHOLDS["min_cases"],
        "deterministic checks": not det_failed and (det_status == "all_passed" or not require_deterministic),
    })
    mock = _is_mock(judge)
    return {
        "judge_id": judge.judge_id,
        "judge_model": None if mock else JUDGE_MODEL,
        "judge_effort": None if mock else JUDGE_EFFORT,
        "judge_mode": "mock" if mock else "batch" if getattr(judge, "batch", False) else "single",
        "rubric_version": module.rubric_version(),
        "baseline_key": f"{judge.judge_id}+{module.rubric_version()}",  # changing the judge or the rubric starts a new baseline
        "quality_signal": not mock,
        "cases": rows,
        "summary": {
            "case_count": count,
            "averages": averages,
            "baseline_averages": baseline_averages,
            "candidate_wins": wins,
            "baseline_wins": losses,
            "ties": ties,
            "candidate_win_rate": round(wins / count, 4),
            "loss_rate": round(loss_rate, 4),
            "mean_total_delta": mean_total_delta,
            "deterministic_status": det_status,
            "deterministic_failed_cases": det_failed,
            "latency_ms": latency_ms,
            "thresholds": dict(THRESHOLDS),
            "checks": checks,
            "passed": all(checks.values()),
        },
    }


# ------------------------------------------------------------------------------------------------- calibration


def calibrate(judge: Any | None = None, *, model_under_test: str | None = None) -> dict[str, Any]:
    """The canonical calibration check (20 hand-labelled replies, 85% agreement) for this judge.

    Without a judge the scripted mock answers from the file's own scripts: that exercises the checker and counts for nothing.
    """
    module = canonical()
    items = module.load_calibration()
    mock = judge is None or _is_mock(judge)
    if judge is None:
        judge = module.MockJudge.from_calibration(items)
    _guard_model(judge, model_under_test)
    try:
        report = module.check_calibration(judge, items)
    except module.JudgeError as error:
        raise EvaluationError(str(error)) from None
    report["counts_for_acceptance"] = not mock  # a scripted fake's agreement says nothing about the real judge
    return report
