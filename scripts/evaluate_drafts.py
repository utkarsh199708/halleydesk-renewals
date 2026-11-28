"""Compare candidate and baseline assistant drafts with the canonical RR-89 judge (tests/eval/judge.py).

Examples:
    python scripts/evaluate_drafts.py
    python scripts/evaluate_drafts.py --real-judge
    python scripts/evaluate_drafts.py --real-judge --batch-api
    python scripts/evaluate_drafts.py --calibrate [--real-judge]
    python scripts/evaluate_drafts.py --checks-report docs/eval/<run>.json --require-checks

The judge is the scripted mock (no key, no network, no quality signal) unless --real-judge is given: then it is the model
pinned in app/config.py (JUDGE_MODEL) at JUDGE_EFFORT, never the model under test, reading ANTHROPIC_API_KEY from the
environment only. Batch submission needs both flags. Reports hold scores, redacted one-line reasons, the judge id and the rubric
version; never prompt or draft text. The deterministic checks always win: see docs/eval-judge.md.
Exit code: 0 passed, 1 did not pass, 2 stopped.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_INPUT = ROOT / "tests" / "fixtures" / "eval_golden_set.json"

sys.path.insert(0, str(ROOT))

from app.evaluation.judge import (  # noqa: E402
    EvaluationError,
    calibrate,
    evaluate,
    load_cases,
    load_deterministic,
    mock_judge,
    real_judge,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Score synthetic drafts and compare a candidate to a baseline.")
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT, help="marked-synthetic evaluation JSON")
    parser.add_argument("--output", type=Path, help="optional JSON report path")
    parser.add_argument("--real-judge", action="store_true", help="explicitly send synthetic case text to the pinned judge model")
    parser.add_argument("--batch-api", action="store_true", help="submit through the Batch API (requires --real-judge)")
    parser.add_argument("--calibrate", action="store_true", help="measure agreement with the hand-labelled calibration set instead of evaluating drafts")
    parser.add_argument("--checks-report", type=Path, help="deterministic-checks report JSON (scripts/eval_run.py); its failures fail the run whatever the judge says")
    parser.add_argument("--require-checks", action="store_true", help="fail unless every case has a passing deterministic result")
    parser.add_argument("--model-under-test", help="model that writes the replies (default: RENEWALS_LLM_MODEL or the default model); the judge must differ")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):  # a report may hold Devanagari or Hinglish reasons; Windows defaults to cp1252
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    try:
        if args.batch_api and not args.real_judge:
            raise EvaluationError("Batch API requires the explicit real-judge flag")
        judge = real_judge(batch=args.batch_api, model_under_test=args.model_under_test) if args.real_judge else None
        if args.calibrate:
            report = calibrate(judge, model_under_test=args.model_under_test)
            passed = report["passed"]
        else:
            cases = load_cases(args.input)
            deterministic = load_deterministic(args.checks_report, [case.case_id for case in cases]) if args.checks_report else None
            report = evaluate(cases, judge or mock_judge(), model_under_test=args.model_under_test, deterministic=deterministic,
                              require_deterministic=args.require_checks)
            passed = report["summary"]["passed"]
    except EvaluationError as exc:
        print(f"Evaluation stopped: {exc}", file=sys.stderr)
        return 2
    except Exception:
        # Provider exceptions can contain request metadata; keep them out of output.
        print("Evaluation stopped: judge request failed (provider details redacted).", file=sys.stderr)
        return 2

    rendered = json.dumps(report, indent=2, ensure_ascii=False)
    if args.output:
        args.output.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
