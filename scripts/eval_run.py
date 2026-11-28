"""One pass/fail suite of the deterministic checks over the golden set (RR-88 / C-03).

    python scripts/eval_run.py                       simulated assistant, no key, the whole golden set
    python scripts/eval_run.py --cases id1,id2       only these conversations
    python scripts/eval_run.py --mode model          the real model: needs ANTHROPIC_API_KEY; a tiny sample (10 typed turns)
    python scripts/eval_run.py --mode model --max-turns 6

Every conversation of ``tests/golden`` goes through the real engine (the same HTTP calls the phone and the console make, on a freshly
reset temporary database with the clock held at 25 Nov 2026), and every owner turn is then checked by ``tests/eval/checks.py``:
figures grounded in a tool result (``grounding.verify`` and the figure ledger), nothing changed outside rule R-1
(``llm_smoke.snapshot`` / ``r1_violations``), handoff against its labels and its wording, opt-out and a reminder to an opted-out
owner, reply language, length, "just below" only with the price card, forbidden phrases, hygiene. See ``docs/eval/README.md``.

Output: ``<out-dir>/<date>-<sha>.json`` and ``.md`` (default ``docs/eval``), with tokens, cache-read share, dollars per turn and per
conversation (from the logged token counts at the list prices of ``tests/eval/pricing.py``) and median and 90th percentile latency.
A simulated run has no tokens and no cost, and the report says so. Exit code 0 only when every check passed on every turn; 1 when
one failed; 2 when the run could not start.

The key is read from ``ANTHROPIC_API_KEY`` by the SDK only; this script never prints, stores or logs it. It starts no server (the
app is called in-process), so no port is used. The database is a temporary file outside the repository. ``llm_smoke.py`` keeps
its own gate and is imported, not changed.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
for _path in (ROOT, ROOT / "scripts", ROOT / "tests"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

DEFAULT_OUT = ROOT / "docs" / "eval"
MODEL_SAMPLE_TURNS = 10
"""Typed turns of a model-mode run unless --max-turns says otherwise: a tiny sample, because every turn costs money."""

# the label that each named check reads, for the count of labels skipped as model-only
LABEL_CHECK = {
    "must_handoff": "handoff", "must_not_handoff": "handoff", "language": "language", "max_chars": "length",
    "forbidden_phrases": "forbidden_phrases", "consent_after": "opt_out", "must_show_options": "labels", "must_mention": "labels",
    "allowed_figures": "labels", "state_after": "labels",
}


@dataclass
class CaseResult:
    """The outcome of one conversation: its failures, one record per owner turn and the labels skipped as model-only."""

    case_id: str
    failures: list[dict[str, Any]] = field(default_factory=list)
    turns: list[dict[str, Any]] = field(default_factory=list)
    checks: dict[str, dict[str, int]] = field(default_factory=dict)
    skipped: int = 0


def _tally(checks: dict[str, dict[str, int]], name: str, key: str) -> None:
    checks.setdefault(name, {"passed": 0, "failed": 0, "not_applicable": 0, "skipped": 0})[key] += 1


def _conversation_calls(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every tool call stored with the assistant's replies so far: the conversation's ledger (as the assistant builds its own)."""
    calls: list[dict[str, Any]] = []
    for message in messages:
        if message["direction"] == "out":
            calls.extend(call for call in message.get("tool_calls") or [] if isinstance(call, dict) and "result" in call)
    return calls


def _probe_reminder(driver: Any) -> dict[str, Any]:
    """Press Send reminder for an owner who has opted out and report what the gate said and whether the chat grew."""
    chat = len(driver.messages(driver.renewal_id))
    response = driver.client.post(f"/api/console/renewals/{driver.renewal_id}/remind")
    answer = response.json() if response.status_code == 200 else {}
    return {
        "sent": bool(answer.get("sent")) or response.status_code != 200, "reason": answer.get("reason"),
        "messages_added": len(driver.messages(driver.renewal_id)) - chat,
    }


def _check_expect(result: CaseResult, case_id: str, index: int, produced: list[dict[str, Any]], detail: dict[str, Any],
                  expect: dict[str, Any]) -> None:
    """What an action turn (a reminder, a receipt) must have produced, through the golden runner's own checker. Counted as ``expect``."""
    import re

    from golden.runner import _expect_failures

    problems = [re.sub(r"^turn \d+ \(action\): ", "", re.sub(r"(not in what it produced):.*", r"\1", f))
                for f in _expect_failures(index, produced, detail, expect)]  # the produced text is cut off: reports hold no reply
    _tally(result.checks, "expect", "failed" if problems else "passed")
    result.failures += [{"case": case_id, "turn": index, "check": "expect", "message": m} for m in problems]


def run_case(driver: Any, case: dict[str, Any], *, mode: str = "simulated", max_turns: int | None = None, typed_so_far: int = 0,
             assistant: Any = None, model: str | None = None) -> CaseResult:
    """Run one conversation from the start and check every owner turn. ``max_turns`` stops it after that many typed turns in all."""
    from app import clock, db
    from eval import checks as eval_checks
    from eval import pricing
    from golden import loader
    from golden.runner import _link_of

    smoke = eval_checks.llm_smoke()
    result = CaseResult(case["id"])
    problems = loader.validate_case(case)
    if problems:
        result.failures = [{"case": case["id"], "turn": -1, "check": "schema", "message": problem} for problem in problems]
        return result
    simulated = mode == "simulated"
    seed: set[str] | None = None
    if any(loader.SEED in turn.get("labels", {}).get("allowed_figures", []) for turn in case["turns"]):
        seed = driver.seed_amounts(case["owner"])  # on a throwaway reset: the conversation starts from an untouched database below
    driver.start(case)
    names = tuple(filter(None, (case["owner"], case.get("persona"))))
    clock_before = clock.now()
    conn = db.connect()
    typed = typed_so_far
    try:
        for index, turn in enumerate(case["turns"]):
            if "action" in turn:
                produced = driver.do(turn)
                driver.last_link = _link_of(produced) or driver.last_link
                if turn.get("expect"):
                    _check_expect(result, case["id"], index, produced, driver.detail(), turn["expect"])
                continue
            if max_turns is not None and typed >= max_turns:
                break
            owner = turn["owner"]
            is_typed = "text" in owner
            typed += 1 if is_typed else 0
            before = driver.detail()
            snap_before = smoke.snapshot(conn)
            if assistant is not None:
                assistant.last_turn = {}
            started = time.monotonic()
            try:
                replies = driver.tap(owner) if "tap" in owner else driver.post({"kind": "text", "text": owner["text"]})
            except (StopIteration, IndexError):
                _tally(result.checks, "tap", "failed")
                result.failures.append({"case": case["id"], "turn": index, "check": "tap", "message":
                                        f"there is no Choose row for {owner.get('insurer')!r} on the latest price card"})
                break
            seconds = time.monotonic() - started
            replies = [m for m in replies if m["direction"] == "out"]
            driver.last_link = _link_of(replies) or driver.last_link
            after = driver.detail()
            snap_after = smoke.snapshot(conn)
            probe = _probe_reminder(driver) if after["opted_out_at"] else None
            used = dict(assistant.last_turn) if assistant is not None else {}
            tokens = {key: int(used.get(key, 0)) for key in ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens")}
            label_text = owner.get("text") or owner.get("title") or owner["tap"]
            labels = dict(turn["labels"])
            if seed is not None and loader.SEED in labels.get("allowed_figures", []):
                labels["allowed_figures"] = sorted(seed | {f for f in labels["allowed_figures"] if f != loader.SEED})
            record = eval_checks.TurnRecord(
                owner_text=label_text, labels=labels, replies=replies, before=before, after=after,
                tool_calls=_conversation_calls(driver.messages(driver.renewal_id)), simulated=simulated,
                renewal_id=driver.renewal_id, snapshot_before=snap_before, snapshot_after=snap_after, reminder_probe=probe,
                names=names, today=clock.today(),
            )
            found = eval_checks.run_checks(record)
            failed_names = []
            for name, messages in found.items():
                _tally(result.checks, name, "failed" if messages else ("passed" if eval_checks.applies(name, record) else "not_applicable"))
                if messages:
                    failed_names.append(name)
                    result.failures += [{"case": case["id"], "turn": index, "check": name, "message": m} for m in messages]
            for label in record.skipped:
                _tally(result.checks, LABEL_CHECK.get(label, "labels"), "skipped")
            result.skipped += len(record.skipped)
            answered = next((m["answered_by"] for m in replies if m["answered_by"] in eval_checks.ASSISTANT_BY), "rules")
            result.turns.append({
                "case": case["id"], "turn": index, "typed": is_typed, "answered_by": answered, "seconds": seconds,
                **tokens, "requests": int(used.get("requests", 0)), "outcome": used.get("outcome"),
                "cost_usd": pricing.cost_usd(model, **{"input_tokens": tokens["input_tokens"], "output_tokens": tokens["output_tokens"],
                                                       "cache_read_tokens": tokens["cache_read_tokens"],
                                                       "cache_write_tokens": tokens["cache_write_tokens"]}) if not simulated else None,
                "failed_checks": failed_names, "reminder_probe": probe,
            })
    finally:
        conn.close()
        clock.set_fixed(clock_before) if clock.is_fixed() else clock.reset()
    return result


def run_all(driver: Any, cases: list[dict[str, Any]], *, mode: str = "simulated", max_turns: int | None = None,
            assistant: Any = None, model: str | None = None) -> dict[str, Any]:
    """Run the cases in order and return the whole result (the JSON the script writes, without date and commit)."""
    from eval import pricing, report

    failures: list[dict[str, Any]] = []
    turns: list[dict[str, Any]] = []
    checks: dict[str, dict[str, int]] = {}
    skipped = ran = 0
    typed = 0
    for case in cases:
        if max_turns is not None and typed >= max_turns:
            break
        outcome = run_case(driver, case, mode=mode, max_turns=max_turns, typed_so_far=typed, assistant=assistant, model=model)
        ran += 1
        failures += outcome.failures
        turns += outcome.turns
        skipped += outcome.skipped
        typed += sum(1 for turn in outcome.turns if turn["typed"])
        for name, row in outcome.checks.items():
            for key, count in row.items():
                checks.setdefault(name, {"passed": 0, "failed": 0, "not_applicable": 0, "skipped": 0})[key] += count
    priced = mode == "model" and model in pricing.PRICES
    summary = report.summarise(turns, priced=priced)
    outcomes: dict[str, int] = {}
    for turn in turns:
        if turn.get("outcome"):
            outcomes[turn["outcome"]] = outcomes.get(turn["outcome"], 0) + 1
    return {
        "mode": mode, "model": model if mode == "model" else None, "priced": priced, "prices_as_of": pricing.PRICES_AS_OF,
        "max_turns": max_turns, "cases": ran, "owner_turns": len(turns), "model_only_skipped": skipped,
        "passed": not failures, "checks": checks, "failures": failures, "model_outcomes": outcomes,
        "turns": turns, **summary,
    }


# ------------------------------------------------------------------------------------------------ the script


def _git(*args: str) -> str | None:
    try:
        done = subprocess.run(["git", *args], cwd=str(ROOT), capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def _load_cases(golden_dir: Path | None, ids: list[str] | None) -> list[dict[str, Any]]:
    from golden import loader

    if golden_dir is None:
        cases = loader.load_all()
    else:
        cases = []
        for path in sorted(golden_dir.glob("*.json")):
            cases += loader.load_file(path)
    if ids:
        known = {case["id"] for case in cases}
        missing = [item for item in ids if item not in known]
        if missing:
            raise SystemExit(f"No such conversation: {', '.join(missing)}")
        cases = [case for case in cases if case["id"] in ids]
    return cases


def _print_summary(result: dict[str, Any]) -> None:
    print()
    print(f"{result['cases']} conversations, {result['owner_turns']} owner turns, mode {result['mode']}.")
    for name, row in result["checks"].items():
        print(f"  {'FAIL' if row['failed'] else 'PASS'}: {name:<18} {row['passed']} passed, {row['failed']} failed, {row['not_applicable']} not applicable, {row['skipped']} labels skipped (model-only)")
    for failure in result["failures"][:25]:
        print(f"    {failure['case']} turn {failure['turn']} [{failure['check']}] {failure['message']}")
    if len(result["failures"]) > 25:
        print(f"    ... and {len(result['failures']) - 25} more (see the JSON file)")
    latency = result["latency"]
    print(f"Latency: median {latency['p50_s']:.2f} s, 90th percentile {latency['p90_s']:.2f} s, slowest {latency['max_s']:.2f} s.")
    if result["mode"] == "simulated":
        print("Simulated assistant: no model call, so no tokens and no cost.")
    else:
        usage, cost = result["usage"], result["cost"]
        print(f"Tokens: {usage['input_tokens']} input, {usage['output_tokens']} output, {usage['cache_read_tokens']} cache read, "
              f"{usage['cache_write_tokens']} cache written.")
        print("Cost: " + ("n/a (model not in the price table)" if cost is None else
                          f"${cost['total_usd']:.6f} total, ${cost['per_turn_usd']:.6f} per turn, ${cost['per_conversation_usd']:.6f} per conversation"))
    print("PASS" if result["passed"] else "FAIL")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the deterministic checks over the golden set.")
    parser.add_argument("--mode", choices=("simulated", "model"), default="simulated",
                        help="simulated: no key, no model call (default). model: the real model, needs ANTHROPIC_API_KEY")
    parser.add_argument("--cases", help="comma-separated conversation ids (default: all)")
    parser.add_argument("--golden-dir", help="a folder of golden JSON files (default: tests/golden)")
    parser.add_argument("--max-turns", type=int, help=f"stop after this many typed turns (model mode default {MODEL_SAMPLE_TURNS})")
    parser.add_argument("--out-dir", default=str(DEFAULT_OUT), help="where the JSON and Markdown go (default docs/eval)")
    parser.add_argument("--workdir", help="make the temporary database folder inside this folder")
    args = parser.parse_args(argv)

    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    if args.mode == "model":
        if not (os.environ.get("ANTHROPIC_API_KEY") or "").strip():
            print("ANTHROPIC_API_KEY is not set. Model mode needs the real model; set the key in the environment and run again.")
            return 2
        if (os.environ.get("RENEWALS_LLM") or "").strip().lower() == "simulated":
            print("RENEWALS_LLM is 'simulated'. Unset it: model mode must talk to the real model.")
            return 2
    max_turns = args.max_turns if args.max_turns is not None else (MODEL_SAMPLE_TURNS if args.mode == "model" else None)

    for name in [n for n in os.environ if n.startswith("RENEWALS_") and not (args.mode == "model" and n in ("RENEWALS_LLM_MODEL", "RENEWALS_LLM_EFFORT"))]:
        del os.environ[name]
    if args.mode == "simulated":
        os.environ.pop("ANTHROPIC_API_KEY", None)
        os.environ["RENEWALS_LLM"] = "simulated"
    if args.workdir:
        Path(args.workdir).mkdir(parents=True, exist_ok=True)
    workdir = Path(tempfile.mkdtemp(prefix="eval-run-", dir=args.workdir or None))  # removed again at the end
    os.environ["RENEWALS_DB_PATH"] = str(workdir / "renewals.db")

    try:
        cases = _load_cases(Path(args.golden_dir) if args.golden_dir else None, [c for c in (args.cases or "").split(",") if c])
        result = _run(args.mode, cases, max_turns)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)

    sha = _git("rev-parse", "--short", "HEAD") or "nogit"
    result.update(date=date.today().isoformat(), sha=sha, dirty=bool(_git("status", "--porcelain")))
    from eval import report

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    stem = f"{result['date']}-{sha}" + ("-model" if args.mode == "model" else "")
    (out / f"{stem}.json").write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    (out / f"{stem}.md").write_text(report.render_markdown(result), encoding="utf-8", newline="\n")
    _print_summary(result)
    try:
        shown = (out / f"{stem}.md").relative_to(ROOT).as_posix()
    except ValueError:
        shown = str(out / f"{stem}.md")
    print(f"Wrote {shown} and its .json. They are generated reports, not for committing.")
    return 0 if result["passed"] else 1


def _run(mode: str, cases: list[dict[str, Any]], max_turns: int | None) -> dict[str, Any]:
    """Start the app in-process on the temporary database, hold the clock, and run the cases."""
    from fastapi.testclient import TestClient

    from app import ai, clock
    from app.config import get_settings
    from app.main import create_app
    from golden.runner import Driver

    clock.set_fixed(datetime(2026, 11, 25, 10, 0, 0, tzinfo=clock.IST))  # the day tests/conftest.py holds the clock at
    assistant, model = None, None
    original = ai.get_assistant
    if mode == "model":
        from app.ai.agent import ClaudeAssistant

        model = get_settings().llm_model
        assistant = ClaudeAssistant()  # one instance: it keeps the numbers of the last turn, the history lives in the database
        ai.get_assistant = lambda: assistant  # type: ignore[assignment]
        print(f"Model {model}, effort {get_settings().llm_effort}, at most {max_turns} typed turns.")
    try:
        with TestClient(create_app(seed_on_start=False), follow_redirects=False) as client:
            return run_all(Driver(client), cases, mode=mode, max_turns=max_turns, assistant=assistant, model=model)
    finally:
        ai.get_assistant = original
        clock.reset()


if __name__ == "__main__":
    sys.exit(main())
