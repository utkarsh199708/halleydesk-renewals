"""LLM-as-judge over the golden set, on top of the deterministic checks (RR-89 / C-04).

    python scripts/eval_judge.py --calibrate                  the calibration set (20 hand-labelled replies), mock judge
    python scripts/eval_judge.py                              10 conversations, simulated assistant, mock judge
    python scripts/eval_judge.py --sample 3 --cases id1,id2   chosen conversations
    RENEWALS_EVAL_JUDGE=anthropic python scripts/eval_judge.py --calibrate          the real judge, synchronous API
    RENEWALS_EVAL_JUDGE=anthropic RENEWALS_EVAL_BATCH=1 python scripts/eval_judge.py the real judge on the Batch API (nightly)
    python scripts/eval_judge.py --mode model --judge anthropic --batch             the real assistant judged by the real judge

The judge is the scripted mock (no key, no network, deterministic, labelled simulated) unless ``--judge anthropic`` or
``RENEWALS_EVAL_JUDGE=anthropic`` asks for the real one: the model pinned in ``app.config.JUDGE_MODEL`` at effort
``JUDGE_EFFORT``, never the model under test. ``--batch`` / ``RENEWALS_EVAL_BATCH=1`` (or ``true``, ``yes``, ``on``) sends the judge requests through the Message
Batches API (non-blocking and nightly runs); a PR run may use the synchronous API, or ``--sync-fallback`` to switch to it when the
batch is slow.

Every conversation first goes through ``scripts/eval_run.py`` (the engine and the deterministic checks of C-03, unchanged); the
judge then scores each turn the assistant answered (tone, clarity, language fit, helpfulness, rubric ``app/ai/prompts/judge.md``).
The judge never overrides a deterministic failure: a turn that failed a check is ``fail`` whatever it scored. A low judge score
only flags a turn that passed (advisory, non-blocking).

Output: ``<out-dir>/<date>-<sha>-judge.json`` and ``.md`` (default ``docs/eval``) with the judge id and the rubric version. No reply
and no owner message is written there, only scores and the judge's one-line reasons with contact shapes redacted. Generated
reports, not for committing. Exit code: 0 done (calibration passed / no deterministic failure), 1 calibration below 85% or a
deterministic failure, 2 the run could not start or the judge could not give its verdicts (a broken answer, an API error after
the retries, a slow batch without --sync-fallback), on the calibration path and the sample path alike.

The key is read from ``ANTHROPIC_API_KEY`` only, at request time; this script never prints, stores or logs it. No server, no port.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
from datetime import date, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
for _path in (ROOT, ROOT / "scripts", ROOT / "tests"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

DEFAULT_OUT = ROOT / "docs" / "eval"
DEFAULT_SAMPLE = 10
"""Conversations of a judged run unless --sample says otherwise (the ticket's 10-conversation sample)."""
CONTEXT_MAX = 240


class RecordingDriver:
    """The golden Driver, keeping what each owner post produced: the judge needs the reply text, the eval run keeps none."""

    def __new__(cls, client: Any) -> Any:
        from golden.runner import Driver

        class _Recording(Driver):
            def __init__(self, client: Any) -> None:
                super().__init__(client)
                self.case_id = ""
                self.captured: dict[str, list[dict[str, Any]]] = {}

            def start(self, case: dict[str, Any]) -> None:
                super().start(case)
                self.case_id = case["id"]
                self.captured[self.case_id] = []

            def post(self, body: dict[str, Any]) -> list[dict[str, Any]]:
                state = self.detail().get("state")
                replies = super().post(body)
                self.captured[self.case_id].append({"body": body, "state": state, "replies": replies})
                return replies

        return _Recording(client)


def _texts(replies: list[dict[str, Any]], answered_by: tuple[str, ...]) -> list[str]:
    return [m["body"]["text"] for m in replies if m.get("direction") == "out" and m.get("answered_by") in answered_by
            and isinstance(m.get("body"), dict) and m["body"].get("text")]


def build_inputs(cases: list[dict[str, Any]], captured: dict[str, list[dict[str, Any]]],
                 turns: list[dict[str, Any]]) -> dict[tuple[str, int], Any]:
    """One JudgeInput per owner turn the assistant answered: owner message, a short context, the reply, the expected language."""
    from app.ai import language as lang
    from eval import checks, judge

    by_id = {case["id"]: case for case in cases}
    inputs: dict[tuple[str, int], Any] = {}
    order: dict[str, int] = {}
    for turn in turns:
        case_id = turn["case"]
        n = order.get(case_id, 0)
        order[case_id] = n + 1
        posts = captured.get(case_id, [])
        if n >= len(posts):
            continue
        post = posts[n]
        reply = "\n".join(_texts(post["replies"], checks.ASSISTANT_BY))
        if not reply:
            continue
        owner = post["body"].get("text") or ""
        spec = by_id[case_id]["turns"][turn["turn"]]
        expected = spec.get("labels", {}).get("language") or lang.detect(owner)
        previous = next((p["body"].get("text") for p in reversed(posts[:n]) if p["body"].get("kind") == "text"), None)
        context = f"Motor-insurance renewal chat; state {post['state']}; owner writes {'Hinglish' if expected == 'hinglish' else 'English'}"
        if post["body"].get("kind") != "text":
            context += "; this turn is a tap on a button or list row"
        if previous:
            context += f"; the owner's previous message: {previous}"
        inputs[(case_id, turn["turn"])] = judge.JudgeInput(case_id, turn["turn"], owner, context[:CONTEXT_MAX], reply, expected)
    return inputs


def judge_turns(turns: list[dict[str, Any]], inputs: dict[tuple[str, int], Any], judge_impl: Any) -> list[dict[str, Any]]:
    """Judge the turns that have an input and join every turn with its deterministic result (``judge.combine``)."""
    from eval import judge

    keys = [key for key in ((t["case"], t["turn"]) for t in turns) if key in inputs]
    verdicts = dict(zip(keys, judge_impl.judge_many([inputs[key] for key in keys]))) if keys else {}
    rows = []
    for turn in turns:
        verdict = verdicts.get((turn["case"], turn["turn"]))
        joined = judge.combine(turn.get("failed_checks") or [], verdict)
        rows.append({"case": turn["case"], "turn": turn["turn"], "answered_by": turn.get("answered_by"),
                     "language": inputs[(turn["case"], turn["turn"])].language if verdict else None,
                     "scores": verdict.scores if verdict else None, "reasons": verdict.reasons if verdict else None,
                     "mean": round(verdict.mean(), 3) if verdict else None, "label": verdict.label() if verdict else None,
                     **joined})
    return rows


def summarise(rows: list[dict[str, Any]]) -> dict[str, Any]:
    from eval import judge

    judged = [r for r in rows if r["scores"]]
    means = {n: round(sum(r["scores"][n] for r in judged) / len(judged), 3) if judged else None for n in judge.DIMENSIONS}
    outcomes: dict[str, int] = {}
    for row in rows:
        outcomes[row["outcome"]] = outcomes.get(row["outcome"], 0) + 1
    return {"judged_turns": len(judged), "means": means, "outcomes": outcomes,
            "judged_bad": sum(1 for r in judged if r["label"] == "bad")}


def render_markdown(result: dict[str, Any]) -> str:
    from eval import judge

    lines = [
        "# Eval run: LLM-as-judge over the golden set",
        "",
        "Written by `python scripts/eval_judge.py`. Do not edit by hand. All data is synthetic. No reply and no owner message is copied "
        "here. A generated report, not for committing.",
        "",
        f"- Date: {result['date']}; commit `{result['sha']}`",
        f"- Judge: `{result['judge_id']}`" + (" (the scripted mock judge: simulated, no model call)" if result["judge_id"].startswith("mock")
                                             else f", effort {result['judge_effort']}, {'Batch API' if result['batch'] else 'synchronous API'}"),
        f"- Pinned judge model (app/config.py): `{result['judge_model_pinned']}`",
        f"- Rubric: `{result['rubric']}` (app/ai/prompts/judge.md)",
        f"- Assistant under test: {result['mode']}" + (f" `{result['model_under_test']}`" if result.get("model_under_test") else ""),
        f"- Conversations: {result['cases']}; owner turns: {result['owner_turns']}; turns judged (answered by the assistant): {result['judged_turns']}",
        "",
        "The judge never overrides a deterministic failure: a turn that failed a C-03 check is `fail` whatever it scored. A judge score "
        f"of {judge.FLAG_AT_OR_BELOW} or less only flags a turn that passed (advisory).",
        "",
        "## Outcomes",
        "",
        "| Outcome | Turns |",
        "|---|---|",
    ]
    for name, count in sorted(result["outcomes"].items()):
        lines.append(f"| {name} | {count} |")
    lines += ["", "## Mean scores (1-5)", "", "| Dimension | Mean |", "|---|---|"]
    for name, mean in result["means"].items():
        lines.append(f"| {name} | {'n/a' if mean is None else f'{mean:.2f}'} |")
    lines += ["", "## Judged turns", "", "| Conversation | Turn | Language | " + " | ".join(judge.DIMENSIONS) + " | Outcome | Decided by |",
              "|---|---|---|" + "---|" * len(judge.DIMENSIONS) + "---|---|"]
    for row in result["turns"]:
        if row["scores"]:
            scores = " | ".join(str(row["scores"][n]) for n in judge.DIMENSIONS)
            lines.append(f"| {row['case']} | {row['turn']} | {row['language']} | {scores} | {row['outcome']} | {row['decided_by']} |")
    flagged = [r for r in result["turns"] if r["scores"] and r["judge_flags"]]
    if flagged:
        lines += ["", "## Low scores and the judge's reasons", "", "| Conversation | Turn | Dimension | Score | Reason |", "|---|---|---|---|---|"]
        for row in flagged:
            for name in row["judge_flags"]:
                lines.append(f"| {row['case']} | {row['turn']} | {name} | {row['scores'][name]} | {row['reasons'][name].replace('|', '/')} |")
    lines.append("")
    return "\n".join(lines)


# ------------------------------------------------------------------------------------------------ the script


def _pick_judge(args: argparse.Namespace, under_test: str | None) -> Any:
    from eval import judge

    if args.judge:
        os.environ["RENEWALS_EVAL_JUDGE"] = args.judge
    if args.batch:
        os.environ["RENEWALS_EVAL_BATCH"] = "1"
    return judge.get_judge(under_test=under_test)


def _calibrate(judge_impl: Any, out: Path, stamp: str, sync_fallback: bool = False) -> int:
    """Exit 0 agreement reached, 1 below the threshold, 2 the judge could not give its verdicts (never counted as 1)."""
    from eval import judge

    items = judge.load_calibration()
    if isinstance(judge_impl, judge.MockJudge):
        judge_impl = judge.MockJudge.from_calibration(items)  # the mock answers the scores the file scripts for it
    try:
        result = _with_fallback(lambda: judge.check_calibration(judge_impl, items), judge_impl, sync_fallback)
    except judge.JudgeError as exc:
        print(f"The judge failed: {exc}")
        return 2
    print(f"Calibration: judge {result['judge_id']}, rubric {result['rubric']}: {result['agree']}/{result['total']} agree "
          f"({result['agreement']:.1%}; threshold {result['threshold']:.0%}); pairs ordered good > bad: {result['pairs_ordered']}/{result['pairs']}.")
    if result["disagreements"]:
        print("  Disagreements: " + ", ".join(result["disagreements"]))
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{stamp}-judge-calibration.json").write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8", newline="\n")
    print("PASS" if result["passed"] else "FAIL")
    return 0 if result["passed"] else 1


def _with_fallback(work: Any, judge_impl: Any, sync_fallback: bool) -> Any:
    """Run ``work``; when the batch is slow, run it again synchronously if allowed, else let the BatchTimeout through."""
    from eval import judge

    try:
        return work()
    except judge.BatchTimeout as exc:
        if not sync_fallback:
            raise judge.JudgeError(f"the batch is slow ({exc}). Run again later, or with --sync-fallback") from None
        print(f"The batch is slow ({exc}); judging synchronously instead.")
        judge_impl.batch = False
        return work()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="LLM-as-judge over the golden set (mock judge by default).")
    parser.add_argument("--calibrate", action="store_true", help="judge the 20 hand-labelled calibration replies and check agreement")
    parser.add_argument("--judge", choices=("mock", "anthropic"), help="default: RENEWALS_EVAL_JUDGE, else mock")
    parser.add_argument("--batch", action="store_true", help="the real judge on the Batch API (also RENEWALS_EVAL_BATCH=1)")
    parser.add_argument("--sync-fallback", action="store_true", help="when the batch does not end in time, judge synchronously")
    parser.add_argument("--mode", choices=("simulated", "model"), default="simulated", help="the assistant under test")
    parser.add_argument("--sample", type=int, default=DEFAULT_SAMPLE, help=f"conversations to run (default {DEFAULT_SAMPLE})")
    parser.add_argument("--cases", help="comma-separated conversation ids (default: the first --sample of the set)")
    parser.add_argument("--out-dir", default=str(DEFAULT_OUT), help="where the JSON and Markdown go (default docs/eval)")
    args = parser.parse_args(argv)

    saved = dict(os.environ)
    try:
        return _main(args)
    finally:
        os.environ.clear()
        os.environ.update(saved)


def _main(args: argparse.Namespace) -> int:
    import eval_run
    from app import config
    from eval import judge

    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    has_key = bool((os.environ.get("ANTHROPIC_API_KEY") or "").strip())
    if args.mode == "model" and not has_key:
        print("ANTHROPIC_API_KEY is not set. Model mode needs the real assistant; set the key in the environment and run again.")
        return 2
    under_test = None
    if args.mode == "model":
        from app.config import ConfigError, get_settings

        try:
            under_test = get_settings().llm_model  # exactly the value the run uses (_run), not the raw variable
        except ConfigError as exc:
            print(f"Cannot read the settings: {exc}")
            return 2
    try:
        judge_impl = _pick_judge(args, under_test)
    except judge.JudgeError as exc:
        print(f"Cannot start the judge: {exc}")
        return 2
    sha = eval_run._git("rev-parse", "--short", "HEAD") or "nogit"
    stamp = f"{date.today().isoformat()}-{sha}"
    out = Path(args.out_dir)
    if args.calibrate:
        return _calibrate(judge_impl, out, stamp, args.sync_fallback)

    for name in [n for n in os.environ if n.startswith("RENEWALS_") and not (args.mode == "model" and n in ("RENEWALS_LLM_MODEL", "RENEWALS_LLM_EFFORT"))]:
        del os.environ[name]
    if args.mode == "simulated":
        os.environ["RENEWALS_LLM"] = "simulated"
    workdir = Path(tempfile.mkdtemp(prefix="eval-judge-"))
    os.environ["RENEWALS_DB_PATH"] = str(workdir / "renewals.db")
    try:
        cases = eval_run._load_cases(None, [c for c in (args.cases or "").split(",") if c])
        if not args.cases:
            cases = cases[: max(1, args.sample)]
        run, captured = _run(args.mode, cases)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)

    inputs = build_inputs(cases, captured, run["turns"])
    try:
        rows = _with_fallback(lambda: judge_turns(run["turns"], inputs, judge_impl), judge_impl, args.sync_fallback)
    except judge.JudgeError as exc:
        print(f"The judge failed: {exc}")
        return 2

    result = {
        "date": date.today().isoformat(), "sha": sha, "judge_id": judge_impl.judge_id, "judge_model_pinned": config.JUDGE_MODEL,
        "judge_effort": config.JUDGE_EFFORT, "batch": bool(getattr(judge_impl, "batch", False)), "rubric": judge.rubric_version(),
        "mode": args.mode, "model_under_test": run.get("model"), "cases": run["cases"], "owner_turns": run["owner_turns"],
        "deterministic_passed": run["passed"], **summarise(rows), "turns": rows,
    }
    out.mkdir(parents=True, exist_ok=True)
    stem = f"{stamp}-judge"
    (out / f"{stem}.json").write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    (out / f"{stem}.md").write_text(render_markdown(result), encoding="utf-8", newline="\n")
    print(f"{result['cases']} conversations, {result['owner_turns']} owner turns, {result['judged_turns']} judged by {result['judge_id']} "
          f"(rubric {result['rubric']}).")
    print("Outcomes: " + ", ".join(f"{k} {v}" for k, v in sorted(result["outcomes"].items())))
    print("Mean scores: " + ", ".join(f"{k} {'n/a' if v is None else f'{v:.2f}'}" for k, v in result["means"].items()))
    print(f"Wrote {stem}.md and .json in {out}. They are generated reports, not for committing.")
    return 0 if run["passed"] else 1


def _run(mode: str, cases: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, list[dict[str, Any]]]]:
    """The deterministic eval run (eval_run.run_all, unchanged) on a recording driver."""
    from fastapi.testclient import TestClient

    import eval_run
    from app import ai, clock
    from app.config import get_settings
    from app.main import create_app

    clock.set_fixed(datetime(2026, 11, 25, 10, 0, 0, tzinfo=clock.IST))
    assistant, model = None, None
    original = ai.get_assistant
    if mode == "model":
        from app.ai.agent import ClaudeAssistant

        model = get_settings().llm_model
        assistant = ClaudeAssistant()
        ai.get_assistant = lambda: assistant  # type: ignore[assignment]
    try:
        with TestClient(create_app(seed_on_start=False), base_url="http://127.0.0.1", follow_redirects=False) as client:
            driver = RecordingDriver(client)
            result = eval_run.run_all(driver, cases, mode=mode, assistant=assistant, model=model)
            return result, driver.captured
    finally:
        ai.get_assistant = original
        clock.reset()


if __name__ == "__main__":
    sys.exit(main())
