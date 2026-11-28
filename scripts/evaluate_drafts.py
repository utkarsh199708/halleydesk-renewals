"""Evaluate synthetic assistant drafts using a local mock by default.

Examples:
    python scripts/evaluate_drafts.py
    python scripts/evaluate_drafts.py --real-judge
    python scripts/evaluate_drafts.py --real-judge --batch-api

    python scripts/evaluate_drafts.py --calibrate --real-judge
    python scripts/evaluate_drafts.py --checks-report docs/eval/<run>.json --require-checks

Live use reads ANTHROPIC_API_KEY only from the environment. Batch submission is
off unless both explicit flags are provided. Reports contain scores, one-line
reasons and usage, not prompt or draft text. The deterministic checks always win:
see docs/eval-judge.md.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_INPUT = ROOT / "tests" / "fixtures" / "eval_golden_set.json"

sys.path.insert(0, str(ROOT))

from app.evaluation.judge import (
    CALIBRATION_FILE,
    EvaluationError,
    calibrate,
    evaluate,
    judge_from_options,
    load_calibration,
    load_cases,
    load_deterministic,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Score synthetic drafts and compare a candidate to a baseline.")
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT, help="marked-synthetic evaluation JSON")
    parser.add_argument("--output", type=Path, help="optional JSON report path")
    parser.add_argument("--real-judge", action="store_true", help="explicitly send synthetic case text to the pinned judge model")
    parser.add_argument("--calibrate", action="store_true", help="measure agreement with the hand-labelled calibration set instead of evaluating drafts")
    parser.add_argument("--calibration-file", type=Path, default=CALIBRATION_FILE, help="hand-labelled calibration YAML")
    parser.add_argument("--checks-report", type=Path, help="deterministic-checks report JSON (the C-03 runner); its failures fail the run whatever the judge says")
    parser.add_argument("--require-checks", action="store_true", help="fail unless every case has a passing deterministic result")
    parser.add_argument("--model-under-test", help="model that writes the replies (default: RENEWALS_LLM_MODEL or the default model); the judge must differ")
    parser.add_argument("--batch-api", action="store_true", help="submit through the Batch API (requires --real-judge)")
    args = parser.parse_args(argv)

    try:
        judge = judge_from_options(real=args.real_judge, batch=args.batch_api)
        if args.calibrate:
            report = calibrate(load_calibration(args.calibration_file), judge, model_under_test=args.model_under_test)
        else:
            cases = load_cases(args.input)
            deterministic = load_deterministic(args.checks_report, [case.case_id for case in cases]) if args.checks_report else None
            report = evaluate(cases, judge, model_under_test=args.model_under_test, deterministic=deterministic,
                              require_deterministic=args.require_checks)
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
    return 0 if report["summary"]["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
