"""What the ``eval-gate`` job runs (RR-91 / C-06). The same script is the local fallback while Actions billing is off.

    python scripts/ci_eval_gate.py --stage pytest        the no-key test suite (hygiene included)
    python scripts/ci_eval_gate.py --stage demo          the simulated demo_check against a throwaway server
    python scripts/ci_eval_gate.py --stage live          budget guard, then llm_smoke (full) and the pairwise run
    python scripts/ci_eval_gate.py --stage all           the three, in that order (the local fallback)

Rules of the live stage:

* The key comes from the environment variable ``ANTHROPIC_API_KEY`` only (the workflow maps the repository secret into it for this
  one step). No key (a fork PR) means the live checks are NOT RUN, said in one clear line in the log and the job summary; the exit
  code is 0 unless ``--require-live`` (or EVAL_GATE_REQUIRE_LIVE=1, which the workflow sets for same-repository PRs) is given, which makes it 4. Nothing here is a pass for the live
  checks when they did not run.
* A budget guard runs before any call: the cost is estimated from the price table (``tests/eval/pricing.py``) and the run is
  aborted (exit 3) when it would exceed the limit (default 3 USD, ``EVAL_GATE_BUDGET_USD`` or ``--budget-usd``). A model that is
  not in the table cannot be priced, so it aborts too.
* A check that exits 0 but wrote no fresh report is NOT PASSED. The reports are posted as the job summary
  (``$GITHUB_STEP_SUMMARY``); no comment token is used.
* The pairwise comparison (``scripts/eval_pairwise.py``) runs only when that file exists; otherwise one line says it is absent.
* The key is never printed. Output of the child scripts is filtered: every occurrence of the value becomes ``***``. On a GitHub
  runner (``GITHUB_ACTIONS=true``) the value is also registered with ``::add-mask::``, the one line that carries it, which the
  runner consumes and never shows.

Exit codes: 0 passed (or live skipped), 1 a check failed or a report is missing, 2 could not start, 3 budget abort, 4 live checks
required but not run. Synthetic data only; the demo server binds 127.0.0.1 on a port in 4600-4699, never the founder's.
"""

from __future__ import annotations

import argparse
import importlib.util
import math
import os
import shlex
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Callable, Mapping

ROOT = Path(__file__).resolve().parent.parent

EXIT_OK, EXIT_FAILED, EXIT_START, EXIT_BUDGET, EXIT_LIVE_REQUIRED = 0, 1, 2, 3, 4

DEFAULT_BUDGET_USD = 3.0
DEFAULT_PORT = 4601
PORT_RANGE = range(4600, 4700)

# Upper-bound token assumptions per call, ASSUMPTIONS and not measurements: every input token is priced at the full input rate (no
# cache credit) so the estimate errs high. Change them here, not at the call sites.
SMOKE_PROMPTS = 22
SMOKE_INPUT_TOKENS_PER_PROMPT = 30_000
SMOKE_OUTPUT_TOKENS_PER_PROMPT = 1_500
PAIRWISE_COMPARISONS = 20
PAIRWISE_INPUT_TOKENS = 12_000
PAIRWISE_OUTPUT_TOKENS = 800

SMOKE_REPORT = Path("docs") / "llm-smoke.md"
PAIRWISE_SCRIPT = Path("scripts") / "eval_pairwise.py"
PAIRWISE_REPORT_GLOB = "docs/eval/*pairwise*.md"
PAIRWISE_DEFAULT_ARGS = "--base-ref origin/{base}"
"""The arguments of eval_pairwise.py are an assumption until RR-90 lands; ``EVAL_PAIRWISE_ARGS`` overrides them."""

SKIP_LINE = ("LIVE CHECKS NOT RUN: ANTHROPIC_API_KEY is not available to this job (a fork PR cannot read repository secrets). "
             "llm_smoke and the pairwise run were skipped, so the live gate is NOT PASSED for merge purposes; "
             "run `python scripts/ci_eval_gate.py --stage live --require-live` with the key in a separate session.")
PAIRWISE_ABSENT_LINE = "pairwise: not run, scripts/eval_pairwise.py is not on this branch (RR-90 has not landed here)."

Runner = Callable[[list, Mapping, Path, "str | None"], int]


# ------------------------------------------------------------------------------------------------ settings and the budget guard

def budget_limit(env: Mapping[str, str], override: float | None = None) -> float:
    """The cost limit in USD: the argument, else ``EVAL_GATE_BUDGET_USD``, else 3. A bad value falls back to the default."""
    if override is not None and override > 0 and math.isfinite(override):
        return override
    try:
        value = float((env.get("EVAL_GATE_BUDGET_USD") or "").strip())
    except ValueError:
        return DEFAULT_BUDGET_USD
    return value if value > 0 and math.isfinite(value) else DEFAULT_BUDGET_USD


def _pricing():
    spec = importlib.util.spec_from_file_location("eval_pricing", ROOT / "tests" / "eval" / "pricing.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def default_model(env: Mapping[str, str]) -> str:
    """The model the live run will use: ``RENEWALS_LLM_MODEL``, else the default in app/config.py."""
    named = (env.get("RENEWALS_LLM_MODEL") or "").strip()
    if named:
        return named
    sys.path.insert(0, str(ROOT))
    from app.config import DEFAULT_MODEL

    return DEFAULT_MODEL


def estimate_cost(model: str, *, with_pairwise: bool) -> float | None:
    """Estimated dollars of one live run at the list prices, or None when the model has no price (never a guess)."""
    pricing = _pricing()
    smoke = pricing.cost_usd(model, SMOKE_PROMPTS * SMOKE_INPUT_TOKENS_PER_PROMPT, SMOKE_PROMPTS * SMOKE_OUTPUT_TOKENS_PER_PROMPT, 0, 0)
    if smoke is None:
        return None
    total = smoke
    if with_pairwise:
        total += pricing.cost_usd(model, PAIRWISE_COMPARISONS * PAIRWISE_INPUT_TOKENS, PAIRWISE_COMPARISONS * PAIRWISE_OUTPUT_TOKENS, 0, 0)
    return total


def demo_port(env: Mapping[str, str]) -> int:
    raw = (env.get("EVAL_GATE_PORT") or str(DEFAULT_PORT)).strip()
    if not raw.isdigit() or int(raw) not in PORT_RANGE:
        raise SystemExit(f"EVAL_GATE_PORT must be a number in 4600-4699 (never the founder's demo port); got {raw!r}")
    return int(raw)


# ------------------------------------------------------------------------------------------------ running and logging

def redact(text: str, secret: str | None) -> str:
    return text.replace(secret, "***") if secret else text


def say(text: str, secret: str | None = None) -> None:
    print(redact(text, secret), flush=True)


def run_command(cmd: list, env: Mapping[str, str], cwd: Path, secret: str | None) -> int:
    """Run a child, streaming its output line by line with the secret value replaced. Returns its exit code."""
    process = subprocess.Popen(cmd, cwd=str(cwd), env=dict(env), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               text=True, encoding="utf-8", errors="replace")
    assert process.stdout is not None
    for line in process.stdout:
        print(redact(line.rstrip("\n"), secret), flush=True)
    return process.wait()


def clean_env(base: Mapping[str, str]) -> dict:
    """The environment of the no-key stages: no key and no RENEWALS_ setting, so nothing leaks in from the runner."""
    return {k: v for k, v in base.items() if k != "ANTHROPIC_API_KEY" and not k.startswith("RENEWALS_")}


class Summary:
    """Lines for the job summary: written to ``$GITHUB_STEP_SUMMARY`` (appended) and nowhere else."""

    def __init__(self, path: str | None, secret: str | None = None) -> None:
        self.path, self.secret = path, secret

    def add(self, text: str) -> None:
        if self.path:
            with open(self.path, "a", encoding="utf-8", newline="\n") as handle:
                handle.write(redact(text, self.secret) + "\n")


# ------------------------------------------------------------------------------------------------ stages without a key

def run_pytest_stage(root: Path, env: Mapping[str, str], runner: Runner = run_command) -> int:
    child = clean_env(env)
    return runner([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], child, root, None)


def _answers(url: str) -> bool:
    try:
        with urllib.request.urlopen(url + "/healthz", timeout=2) as response:  # 127.0.0.1 only
            return response.status == 200
    except OSError:
        return False


def _wait_healthy(url: str, seconds: float = 60.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if _answers(url):
            return True
        time.sleep(0.5)
    return False


def run_demo_stage(root: Path, env: Mapping[str, str], runner: Runner = run_command) -> int:
    """Start a simulated server on a throwaway database and run demo_check against it. The access code is a throwaway too.

    The server is ``python -m app`` started directly (not run.py, which starts it as a grandchild that survives terminate() and
    builds a .venv inside the checkout). It must not find the port already answering, and it is stopped before this returns.
    """
    port = demo_port(env)
    url = f"http://127.0.0.1:{port}"
    if _answers(url):
        say(f"demo_check: something already answers on {url}/healthz (an old server?). Stop it or set EVAL_GATE_PORT; not reusing it.")
        return EXIT_FAILED
    code = f"gate-{os.getpid()}-{int(time.time())}"
    with tempfile.TemporaryDirectory(prefix="eval-gate-") as work:
        child = clean_env(env)
        child.pop("PORT", None)  # app/config.py prefers PORT over RENEWALS_PORT
        child.update(RENEWALS_LLM="simulated", RENEWALS_PORT=str(port), RENEWALS_DB_PATH=str(Path(work) / "renewals.db"),
                     RENEWALS_ACCESS_CODE=code)
        server = subprocess.Popen([sys.executable, "-m", "app"], cwd=str(root), env=child, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            if not _wait_healthy(url):
                say(f"demo_check: the simulated server did not answer on {url}/healthz in 60 seconds.")
                return EXIT_FAILED
            return runner([sys.executable, "scripts/demo_check.py", url], child, root, None)
        finally:
            server.terminate()
            try:
                server.wait(timeout=15)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()


# ------------------------------------------------------------------------------------------------ the live stage

def _fresh_report(path: Path, since: float) -> bool:
    return path.is_file() and path.stat().st_mtime >= since - 1.0 and path.stat().st_size > 0


def run_live_stage(root: Path, env: Mapping[str, str], summary: Summary, *, budget_override: float | None = None,
                   require_live: bool = False, runner: Runner = run_command) -> int:
    key = (env.get("ANTHROPIC_API_KEY") or "").strip()
    if not key:
        say(SKIP_LINE)
        summary.add("## Live checks\n\n**" + SKIP_LINE + "**\n")
        return EXIT_LIVE_REQUIRED if require_live else EXIT_OK
    summary.secret = key
    if env.get("GITHUB_ACTIONS") == "true":
        print(f"::add-mask::{key}", flush=True)  # the runner consumes this line; it is never shown

    has_pairwise = (root / PAIRWISE_SCRIPT).is_file()
    model = default_model(env)
    limit = budget_limit(env, budget_override)
    estimate = estimate_cost(model, with_pairwise=has_pairwise)
    if estimate is None:
        line = f"Budget guard: ABORTED. Model {model!r} is not in the price table (tests/eval/pricing.py), so the cost cannot be estimated."
        say(line, key)
        summary.add("## Live checks\n\n**" + line + "**\n")
        return EXIT_BUDGET
    if estimate > limit:
        line = f"Budget guard: ABORTED. Estimated {estimate:.2f} USD for {model} is over the limit of {limit:.2f} USD. No call was made."
        say(line, key)
        summary.add("## Live checks\n\n**" + line + "**\n")
        return EXIT_BUDGET
    say(f"Budget guard: estimated {estimate:.2f} USD for {model}, limit {limit:.2f} USD (list-price assumption). Going ahead.", key)

    child = dict(env)
    child.pop("RENEWALS_LLM", None)  # the live gate must talk to the real model
    started = time.time()
    results: list[tuple[str, bool, str]] = []  # (name, passed, why)

    code = runner([sys.executable, "scripts/llm_smoke.py"], child, root, key)
    smoke_report = root / SMOKE_REPORT
    smoke_ok, why = _judge("llm_smoke", code, smoke_report, started)
    results.append(("llm_smoke (full)", smoke_ok, why))

    pairwise_report: Path | None = None
    if has_pairwise:
        base = (env.get("GITHUB_BASE_REF") or "main").strip() or "main"
        args = shlex.split((env.get("EVAL_PAIRWISE_ARGS") or PAIRWISE_DEFAULT_ARGS).format(base=base))
        code = runner([sys.executable, str(PAIRWISE_SCRIPT), *args], child, root, key)
        fresh = [p for p in sorted(root.glob(PAIRWISE_REPORT_GLOB)) if _fresh_report(p, started)]
        pairwise_report = fresh[-1] if fresh else None
        ok, why = _judge("pairwise", code, pairwise_report, started)
        results.append((f"pairwise against origin/{base}", ok, why))
    else:
        say(PAIRWISE_ABSENT_LINE)

    passed = all(ok for _, ok, _ in results)
    lines = ["## Live checks", "", f"Estimated cost {estimate:.2f} USD of {limit:.2f} USD allowed (list-price assumption, model {model}).", "",
             "| Check | Result | Note |", "|---|---|---|"]
    lines += [f"| {name} | {'PASSED' if ok else 'NOT PASSED'} | {why} |" for name, ok, why in results]
    if not has_pairwise:
        lines += ["", PAIRWISE_ABSENT_LINE]
    summary.add("\n".join(lines) + "\n")
    for title, path in (("llm_smoke report", smoke_report), ("pairwise report", pairwise_report)):
        if path is not None and path.is_file():
            summary.add(f"### {title}\n\n" + path.read_text(encoding="utf-8", errors="replace") + "\n")
    say("Live gate: " + ("PASSED" if passed else "NOT PASSED"))
    return EXIT_OK if passed else EXIT_FAILED


def _judge(name: str, code: int, report: Path | None, since: float) -> tuple[bool, str]:
    if code != 0:
        return False, f"{name} exited with code {code}"
    if report is None or not _fresh_report(report, since):
        return False, f"{name} exited 0 but wrote no report: a missing report is not a pass"
    return True, "exit 0 and a fresh report"


# ------------------------------------------------------------------------------------------------ main

def _positive(text: str) -> float:
    value = float(text)
    if not (value > 0 and math.isfinite(value)):
        raise argparse.ArgumentTypeError("must be a number above 0")
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The eval-gate job: no-key tests, simulated demo_check, then the live checks.")
    parser.add_argument("--stage", choices=("pytest", "demo", "live", "all"), default="all")
    parser.add_argument("--root", default=str(ROOT), help="the checkout to run in (default: this repository)")
    parser.add_argument("--budget-usd", type=_positive, help="cost limit for the live stage (default 3, or EVAL_GATE_BUDGET_USD)")
    parser.add_argument("--require-live", action="store_true", help="a skipped live stage (no key) is a failure")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    root, env = Path(args.root).resolve(), os.environ
    if (env.get("EVAL_GATE_REQUIRE_LIVE") or "").strip().lower() in ("1", "true", "yes"):
        args.require_live = True  # the workflow sets this for same-repository PRs: only a fork may skip the live steps
    summary = Summary(env.get("GITHUB_STEP_SUMMARY"))
    stages = ("pytest", "demo", "live") if args.stage == "all" else (args.stage,)
    for stage in stages:
        if stage == "pytest":
            code = run_pytest_stage(root, env)
            summary.add(f"- pytest without a key (hygiene included): {'passed' if code == 0 else 'FAILED'}")
        elif stage == "demo":
            code = run_demo_stage(root, env)
            summary.add(f"- simulated demo_check: {'passed' if code == 0 else 'FAILED'}")
        else:
            code = run_live_stage(root, env, summary, budget_override=args.budget_usd, require_live=args.require_live)
        if code != 0:
            return code
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
