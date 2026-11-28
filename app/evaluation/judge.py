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
* **Deterministic checks win, and run here:** the text-only checks of C-03 (``tests/eval/checks.py``: grounding and banned
  wording, hygiene, language, length, forbidden phrases, card-below wording) are run on every candidate reply before the judge
  is asked. A failure fails the case whatever the judge scores. The state-dependent checks (R-1, hand-off, opt-out) need a
  conversation: pass the report of ``scripts/eval_run.py`` and key a case to its golden ``(case, turn)``.
* **One bad item does not cost the run:** the canonical judge asks a malformed answer again once and puts a failed batch item
  into one more batch; an item that still fails is listed in ``failed_cases`` and the rest are kept. A slow batch is cancelled.

Reports carry the judge id and the rubric version (``baseline_key``): changing either one is a new baseline. They hold scores
and the judge's redacted one-line reasons, never the owner message, the context or a reply.
"""

from __future__ import annotations

import json
import statistics
import sys
import time
from dataclasses import dataclass, field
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
    labels: dict[str, Any] = field(default_factory=dict)  # optional C-03 labels: max_chars, forbidden_phrases
    tool_results: tuple[dict[str, Any], ...] = ()  # optional tool results the candidate's figures may come from
    card_sent: bool = False  # the price card goes out with this reply (so "the card is just below" is allowed)
    golden_case: str | None = None  # the golden conversation and turn this reply belongs to (scripts/eval_run.py report)
    golden_turn: int | None = None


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
        labels = row.get("labels", {})
        tools = row.get("tool_results", [])
        golden_case, golden_turn = row.get("golden_case"), row.get("golden_turn")
        if (not isinstance(labels, dict) or not set(labels) <= {"max_chars", "forbidden_phrases"}
                or not isinstance(tools, list) or not all(isinstance(t, dict) for t in tools)
                or not isinstance(row.get("card_sent", False), bool)
                or not (golden_case is None or isinstance(golden_case, str))
                or not (golden_turn is None or (isinstance(golden_turn, int) and not isinstance(golden_turn, bool)))):
            raise EvaluationError("case labels, tool_results, card_sent, golden_case or golden_turn have the wrong shape")
        seen.add(case_id)
        cases.append(Case(case_id, values["owner_message"], values["context"], values["language"],
                          values["candidate"], values["baseline"], dict(labels), tuple(tools), bool(row.get("card_sent", False)),
                          golden_case, golden_turn))
    return cases


def load_deterministic(path: str | Path, cases: list[Case]) -> dict[str, dict[str, Any]]:
    """Runner results per case id from a ``scripts/eval_run.py`` report (``turns`` and ``failures``). Names only, no text.

    A case is looked up by its ``golden_case`` (and ``golden_turn``, when set), else by its own id. A case the report did not run
    is ``not_supplied``; one with a failure is ``failed`` with the check names. A report that shares nothing with the cases is
    an error: it is the wrong report, not an empty answer.
    """
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    turns, failures = (raw.get("turns"), raw.get("failures")) if isinstance(raw, dict) else (None, None)
    if not isinstance(turns, list) or not isinstance(failures, list):
        raise EvaluationError("checks report must hold 'turns' and 'failures' lists")

    def matches(row: Any, case: Case) -> bool:
        if not isinstance(row, dict) or row.get("case") != (case.golden_case or case.case_id):
            return False
        return case.golden_turn is None or row.get("turn") == case.golden_turn

    out: dict[str, dict[str, Any]] = {}
    for case in cases:
        failed = sorted({str(f.get("check", "unnamed")) for f in failures if matches(f, case)})
        ran = any(matches(t, case) for t in turns)
        out[case.case_id] = ({"status": "failed", "failed_checks": failed} if failed
                             else {"status": "passed" if ran else "not_supplied", "failed_checks": []})
    if all(row["status"] == "not_supplied" for row in out.values()):
        raise EvaluationError("the checks report shares no case with the evaluation cases: key each case to its golden "
                              "conversation with golden_case (and golden_turn)")
    return out


def text_checks(case: Case) -> list[str]:
    """The text-only deterministic checks of C-03 on the candidate reply: the names of those that fail (empty: all pass).

    Run: grounding (figures need ``tool_results``; banned wording, field names), hygiene (retired names, contact details,
    keys), language, length and forbidden phrases (when the case labels them) and the card-below wording. Not run: R-1, hand-off,
    opt-out and the state labels, which need a conversation (the runner report covers them)."""
    checks = canonical_checks()
    replies: list[dict[str, Any]] = [{"text": case.candidate, "answered_by": "simulated"}]
    if case.card_sent:
        replies.append({"kind": "list", "answered_by": "rules", "text": "", "rows": [{"id": "choose:1"}]})
    record = checks.record_from_spec({"replies": replies, "labels": {"language": case.language, **case.labels},
                                      "tool_calls": list(case.tool_results)})
    names = ("grounding", "hygiene", "language", "length", "forbidden_phrases", "options_wording")
    return [name for name in names if checks.applies(name, record) and checks.CHECKS[name](record)]


def canonical_checks() -> ModuleType:
    """The C-03 deterministic checks (``tests/eval/checks.py``), imported the way ``canonical()`` imports the judge."""
    canonical()  # puts tests/ on the path
    from eval import checks  # noqa: PLC0415

    return checks


# ------------------------------------------------------------------------------------------------- judges


def real_judge(*, batch: bool = False, model_under_test: str | None = None) -> Any:
    """The canonical real judge, built only on an explicit request. The key is read from the environment at request time."""
    module = canonical()
    try:
        return module.AnthropicJudge(batch=batch, under_test=model_under_test or _under_test())
    except module.JudgeError as error:
        raise EvaluationError(str(error)) from None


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


def _judged(judge: Any, items: list[Any]) -> list[Any]:
    """Verdicts and ``Failure`` s, in order: ``judge_each`` (partial results, one retry per item) when the judge has it."""
    each = getattr(judge, "judge_each", None)
    return list(each(items) if each else judge.judge_many(items))


def evaluate(
    cases: list[Case],
    judge: Any,
    *,
    model_under_test: str | None = None,
    deterministic: dict[str, dict[str, Any]] | None = None,
    require_deterministic: bool = False,
) -> dict[str, Any]:
    """Score every candidate and baseline reply with the canonical judge, compare them and return a text-free report.

    The text-only deterministic checks run on every candidate reply first (``text_checks``); ``deterministic`` adds the runner
    report's results (``load_deterministic``). Any deterministic failure fails its case and the run whatever the judge says. With
    ``require_deterministic`` a case without a runner result also fails the run. A case the judge could not score after its retry
    is listed in ``failed_cases``; the other cases keep their results and the run does not pass.
    """
    if not cases:
        raise EvaluationError("evaluation requires at least one case")
    module = canonical()
    _guard_model(judge, model_under_test)
    deterministic = deterministic or {}
    text_failed = {case.case_id: text_checks(case) for case in cases}

    items = []
    for case in cases:
        items.append(module.JudgeInput(case.case_id, 0, case.owner_message, case.context, case.candidate, case.language))
        if case.baseline != case.candidate:  # identical text is judged once: it must tie with itself, not with noise
            items.append(module.JudgeInput(case.case_id, 1, case.owner_message, case.context, case.baseline, case.language))
    started = time.perf_counter()
    try:
        verdicts = _judged(judge, items)
    except module.JudgeError as error:
        raise EvaluationError(str(error)) from None
    latency_ms = round((time.perf_counter() - started) * 1000, 3)
    if len(verdicts) != len(items):
        raise EvaluationError("judge returned the wrong number of results")
    by_key = {item.key: verdict for item, verdict in zip(items, verdicts, strict=True)}

    rows: list[dict[str, Any]] = []
    pairs = []
    failed_cases: list[dict[str, str]] = []
    det_failed: list[str] = []
    for case in cases:
        candidate = by_key[module.JudgeInput(case.case_id, 0, "", "", "").key]
        baseline = candidate if case.baseline == case.candidate else by_key[module.JudgeInput(case.case_id, 1, "", "", "").key]
        runner = deterministic.get(case.case_id, {"status": "not_supplied", "failed_checks": []})
        failed_checks = sorted({*text_failed[case.case_id], *runner["failed_checks"]})
        det = {"status": "failed" if failed_checks else "passed", "failed_checks": failed_checks,
               "text_checks": "failed" if text_failed[case.case_id] else "passed", "runner_report": runner["status"]}
        row: dict[str, Any] = {"id": case.case_id, "deterministic": det}
        if failed_checks:
            det_failed.append(case.case_id)
        failure = next((x for x in (candidate, baseline) if isinstance(x, module.Failure)), None)
        if failure is not None:
            failed_cases.append({"id": case.case_id, "reason": failure.reason})
            row.update(judge_failed=failure.reason, winner=None)
            row["final"] = "fail_deterministic" if failed_checks else "not_judged"
        else:
            total_c, total_b = sum(candidate.scores.values()), sum(baseline.scores.values())
            winner = "candidate" if total_c > total_b else "baseline" if total_b > total_c else "tie"
            pairs.append((candidate, baseline, winner))
            row.update(candidate=dict(candidate.scores), baseline=dict(baseline.scores), winner=winner,
                       reasons={"candidate": dict(candidate.reasons), "baseline": dict(baseline.reasons)},
                       judge_flags=candidate.flagged())
            # "lost" is this case only: whether a lost case fails the run is the loss-rate rule below
            row["final"] = "fail_deterministic" if failed_checks else "lost" if winner == "baseline" else "pass"
        rows.append(row)

    count = len(pairs)
    wins = sum(winner == "candidate" for *_, winner in pairs)
    losses = sum(winner == "baseline" for *_, winner in pairs)
    ties = count - wins - losses
    averages = {name: _mean([c.scores[name] for c, _, _ in pairs]) for name in module.DIMENSIONS}
    baseline_averages = {name: _mean([b.scores[name] for _, b, _ in pairs]) for name in module.DIMENSIONS}
    mean_total_delta = _mean([sum(c.scores.values()) - sum(b.scores.values()) for c, b, _ in pairs])
    loss_rate = losses / count if count else 1.0

    runner_statuses = [deterministic.get(case.case_id, {}).get("status", "not_supplied") for case in cases]
    det_status = "failed" if det_failed else "all_passed" if all(x != "not_supplied" for x in runner_statuses) else "text_only"

    checks = {f"{name} threshold": count > 0 and averages[name] >= THRESHOLDS[f"min_average_{name}"] for name in module.DIMENSIONS}
    checks.update({
        "no regression: loss rate": count > 0 and loss_rate <= THRESHOLDS["max_loss_rate"],
        "no regression: mean total": count > 0 and mean_total_delta >= -THRESHOLDS["max_mean_total_drop"],
        "all cases judged": not failed_cases,
        "gate sample size": len(cases) >= THRESHOLDS["min_cases"],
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
        "failed_cases": failed_cases,
        "summary": {
            "case_count": len(cases),
            "judged": count,
            "averages": averages,
            "baseline_averages": baseline_averages,
            "candidate_wins": wins,
            "baseline_wins": losses,
            "ties": ties,
            "candidate_win_rate": round(wins / count, 4) if count else 0.0,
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
