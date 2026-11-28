"""RR-91: the eval-gate workflow (lint by parsing the YAML) and scripts/ci_eval_gate.py (budget guard, skipped live steps,
a missing report is a failure, and the secret never reaches a log).

No network, no key. The "secret" in these tests is a dummy value that is not a key; it is grepped out of every log and file.
"""
from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / ".github" / "workflows" / "eval-gate.yml"
SCRIPT = ROOT / "scripts" / "ci_eval_gate.py"
DUMMY = "dummy-not-a-real-key-4f9a2c7e1b"

@pytest.fixture
def yaml_lint():
    """Only the workflow-lint tests need PyYAML (the eval-gate job installs it); the script tests run everywhere."""
    return pytest.importorskip("yaml", reason="PyYAML is installed by the eval-gate job itself (see test_job_installs_pyyaml)")


def load_workflow() -> dict:
    import yaml

    data = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    if True in data:  # YAML 1.1 reads the key `on` as the boolean True
        data["on"] = data.pop(True)
    return data


def load_gate():
    spec = importlib.util.spec_from_file_location("ci_eval_gate", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules["ci_eval_gate"] = module
    spec.loader.exec_module(module)
    return module


def glob_to_regex(glob: str) -> re.Pattern[str]:
    """GitHub path-filter semantics: ``*`` stays inside one folder, ``**`` crosses folders."""
    out, i = "", 0
    while i < len(glob):
        if glob.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
        elif glob.startswith("**", i):
            out += ".*"
            i += 2
        elif glob[i] == "*":
            out += "[^/]*"
            i += 1
        else:
            out += re.escape(glob[i])
            i += 1
    return re.compile(out + r"\Z")


def triggers(path: str) -> bool:
    globs = load_workflow()["on"]["pull_request"]["paths"]
    return any(glob_to_regex(g).match(path) for g in globs)


# ------------------------------------------------------------------------------------------------ workflow lint

def test_workflow_file_exists_and_parses(yaml_lint):
    assert WORKFLOW.is_file()
    data = load_workflow()
    assert data["name"] == "eval-gate"
    assert set(data["jobs"]) == {"eval-gate"}


def test_triggers_only_on_pull_requests_with_path_filters(yaml_lint):
    on = load_workflow()["on"]
    assert set(on) == {"pull_request"}  # no push, no pull_request_target, no schedule
    assert "paths-ignore" not in on["pull_request"]
    assert set(on["pull_request"]["paths"]) == {"app/ai/**", "app/ai/prompts/**", "app/config.py", "tests/golden/**",
                                                "scripts/ci_eval_gate.py", ".github/workflows/eval-gate.yml"}  # the gate checks itself


@pytest.mark.parametrize("path", ["app/ai/prompt.py", "app/ai/prompts/system.md", "app/ai/tools.py", "app/config.py",
                                  "tests/golden/demo.json", "tests/golden/README.md", "scripts/ci_eval_gate.py",
                                  ".github/workflows/eval-gate.yml"])
def test_prompt_tool_model_and_golden_changes_trigger(path, yaml_lint):
    assert triggers(path)


@pytest.mark.parametrize("path", ["docs/PRD.md", "docs/eval/README.md", "README.md", "app/main.py", "app/engine/send.py", "scripts/llm_smoke.py",
                                  "tests/test_hygiene.py", ".github/workflows/ci.yml", "web/js/console.js"])
def test_docs_and_other_changes_do_not_trigger(path, yaml_lint):
    assert not triggers(path)


def test_permissions_are_minimal(yaml_lint):
    data = load_workflow()
    assert data["permissions"] == {"contents": "read"}
    assert "permissions" not in data["jobs"]["eval-gate"] or data["jobs"]["eval-gate"]["permissions"] == {"contents": "read"}
    assert "pull_request_target" not in WORKFLOW.read_text(encoding="utf-8")


def test_secret_is_referenced_only_through_an_env_var_and_no_value_is_written(yaml_lint):
    text = WORKFLOW.read_text(encoding="utf-8")
    refs = re.findall(r"\$\{\{\s*secrets\.([A-Za-z0-9_]+)\s*\}\}", text)
    assert refs == ["ANTHROPIC_API_KEY"]  # one reference; no other secret, no GITHUB_TOKEN beyond the default
    for step in load_workflow()["jobs"]["eval-gate"]["steps"]:
        in_run = step.get("run", "")
        assert "secrets." not in in_run  # never inlined into a shell script
        assert not re.search(r"echo[^\n]*ANTHROPIC_API_KEY|printenv|\benv\s*$|set -x", in_run, re.M)
    assert not re.search(r"sk-ant-|sk-[A-Za-z0-9]{20,}", text)


def test_secret_env_is_on_the_live_step_only(yaml_lint):
    steps = load_workflow()["jobs"]["eval-gate"]["steps"]
    holders = [s for s in steps if "ANTHROPIC_API_KEY" in (s.get("env") or {})]
    assert len(holders) == 1
    assert holders[0]["env"]["ANTHROPIC_API_KEY"] == "${{ secrets.ANTHROPIC_API_KEY }}"
    assert "ci_eval_gate.py" in holders[0]["run"] and "--stage live" in holders[0]["run"]
    assert "env" not in load_workflow()["jobs"]["eval-gate"]
    assert "env" not in load_workflow()


def test_job_steps_are_the_gate_steps_in_order(yaml_lint):
    job = load_workflow()["jobs"]["eval-gate"]
    assert job["runs-on"] == "ubuntu-latest"
    assert job["timeout-minutes"] <= 60
    steps = job["steps"]
    uses = [s.get("uses", "") for s in steps]
    assert uses[0].startswith("actions/checkout@") and steps[0]["with"]["fetch-depth"] == 0  # the base branch is needed
    assert any(u.startswith("actions/setup-python@") for u in uses)
    runs = [s.get("run", "") for s in steps]
    joined = "\n".join(runs)
    assert "requirements-dev.txt" in joined and "pyyaml" in joined.lower()

    def index(needle: str) -> int:
        return next(i for i, r in enumerate(runs) if needle in r)

    hygiene, tests, demo, live = index("tests/test_hygiene.py"), index("--stage pytest"), index("--stage demo"), index("--stage live")
    assert hygiene < tests < demo < live
    assert "-m pytest" in runs[hygiene] and "-p no:cacheprovider" in runs[hygiene]
    for name in ("hygiene", "tests", "demo"):
        assert "ANTHROPIC_API_KEY" not in (steps[locals()[name]].get("env") or {})
    assert "if" not in steps[tests] and "if" not in steps[demo]  # never skipped; a failure stops the job before the live step
    assert "GITHUB_STEP_SUMMARY" in SCRIPT.read_text(encoding="utf-8")  # the report goes to the job summary, set by the runner
    assert "pull-requests" not in WORKFLOW.read_text(encoding="utf-8")  # no comment permission or token


def test_job_installs_pyyaml_so_the_lint_test_cannot_be_skipped_there(yaml_lint):
    runs = "\n".join(s.get("run", "") for s in load_workflow()["jobs"]["eval-gate"]["steps"]).lower()
    assert re.search(r"pip install[^\n]*pyyaml", runs)


def test_hygiene_and_main_ci_are_not_weakened_by_this_workflow():
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "--deselect" not in text and "-k " not in text and "--ignore" not in text and "continue-on-error" not in text
    assert "hygiene_hashes" not in text


def test_workflow_has_no_price_or_commercial_terms():
    text = WORKFLOW.read_text(encoding="utf-8").lower()
    for word in ("premium", "commission", "per month", "fee"):
        assert word not in text


# ------------------------------------------------------------------------------------------------ the script: budget guard

def test_default_budget_is_three_dollars(monkeypatch):
    gate = load_gate()
    monkeypatch.delenv("EVAL_GATE_BUDGET_USD", raising=False)
    assert gate.budget_limit({}) == 3.0
    assert gate.budget_limit({"EVAL_GATE_BUDGET_USD": "1.5"}) == 1.5
    for bad in ("", "abc", "-1", "0", "nan", "inf"):
        assert gate.budget_limit({"EVAL_GATE_BUDGET_USD": bad}) == 3.0


def test_estimate_comes_from_the_price_table_and_grows_with_the_model():
    gate = load_gate()
    cheap = gate.estimate_cost("claude-haiku-5-5", with_pairwise=False)
    dear = gate.estimate_cost("claude-opus-5-5", with_pairwise=False)
    assert 0 < cheap < dear
    assert gate.estimate_cost("claude-haiku-5-5", with_pairwise=True) > cheap
    assert gate.estimate_cost("no-such-model", with_pairwise=False) is None  # unknown price: never a guess


def make_root(tmp_path: Path, *, pairwise: bool, smoke_writes_report: bool = True, smoke_code: int = 0, echo_secret: bool = False) -> Path:
    scripts = tmp_path / "scripts"
    scripts.mkdir(parents=True)
    (tmp_path / "docs" / "eval").mkdir(parents=True)
    body = ["import os, pathlib, sys", "print('smoke ran', file=sys.stdout)"]
    if echo_secret:
        body.append("print('key=' + os.environ['ANTHROPIC_API_KEY']); print('again ' + os.environ['ANTHROPIC_API_KEY'], file=sys.stderr)")
    if smoke_writes_report:
        body.append("pathlib.Path(__file__).resolve().parent.parent.joinpath('docs', 'llm-smoke.md').write_text('# smoke report\\nPASS\\n')")
    body.append(f"sys.exit({smoke_code})")
    (scripts / "llm_smoke.py").write_text("\n".join(body) + "\n", encoding="utf-8")
    if pairwise:
        (scripts / "eval_pairwise.py").write_text(
            "import pathlib, sys\npathlib.Path(__file__).resolve().parent.parent.joinpath('docs', 'eval', 'pairwise-x.md')"
            ".write_text('# pairwise report\\n')\nprint('args', sys.argv[1:])\n", encoding="utf-8")
    return tmp_path


def run_live(gate, root: Path, tmp_path: Path, monkeypatch, *, key: str | None, extra=()):
    summary = tmp_path / "summary.md"
    for name in ("ANTHROPIC_API_KEY", "EVAL_GATE_BUDGET_USD", "GITHUB_ACTIONS", "RENEWALS_LLM_MODEL", "GITHUB_BASE_REF"):
        monkeypatch.delenv(name, raising=False)
    if key is not None:
        monkeypatch.setenv("ANTHROPIC_API_KEY", key)
    monkeypatch.setenv("RENEWALS_LLM_MODEL", "claude-haiku-5-5")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    code = gate.main(["--stage", "live", "--root", str(root), *extra])
    return code, summary.read_text(encoding="utf-8") if summary.exists() else ""


def test_over_budget_aborts_before_any_live_step(tmp_path, monkeypatch, capsys):
    gate = load_gate()
    root = make_root(tmp_path / "repo", pairwise=True)
    code, summary = run_live(gate, root, tmp_path, monkeypatch, key=DUMMY, extra=("--budget-usd", "0.01"))
    out = capsys.readouterr().out
    assert code == gate.EXIT_BUDGET == 3
    assert "smoke ran" not in out
    assert "budget" in summary.lower() and "aborted" in summary.lower()
    assert not (root / "docs" / "llm-smoke.md").exists()


def test_unknown_model_aborts_because_the_cost_cannot_be_estimated(tmp_path, monkeypatch, capsys):
    gate = load_gate()
    root = make_root(tmp_path / "repo", pairwise=False)
    monkeypatch.setenv("RENEWALS_LLM_MODEL", "no-such-model")
    summary = tmp_path / "s.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setenv("ANTHROPIC_API_KEY", DUMMY)
    assert gate.main(["--stage", "live", "--root", str(root)]) == 3
    assert "smoke ran" not in capsys.readouterr().out
    assert "not in the price table" in summary.read_text(encoding="utf-8")


# ------------------------------------------------------------------------------------------------ the script: live steps

def test_no_secret_skips_live_steps_with_a_clear_summary_line(tmp_path, monkeypatch, capsys):
    gate = load_gate()
    root = make_root(tmp_path / "repo", pairwise=True)
    code, summary = run_live(gate, root, tmp_path, monkeypatch, key=None)
    out = capsys.readouterr().out
    assert code == 0
    assert "smoke ran" not in out
    for text in (summary, out):
        assert "LIVE CHECKS NOT RUN" in text and "ANTHROPIC_API_KEY" in text and "fork" in text
    assert not (root / "docs" / "llm-smoke.md").exists()


def test_blank_secret_counts_as_absent(tmp_path, monkeypatch):
    gate = load_gate()
    root = make_root(tmp_path / "repo", pairwise=False)
    code, summary = run_live(gate, root, tmp_path, monkeypatch, key="   ")
    assert code == 0 and "LIVE CHECKS NOT RUN" in summary


def test_require_live_turns_a_skip_into_a_failure(tmp_path, monkeypatch):
    gate = load_gate()
    root = make_root(tmp_path / "repo", pairwise=False)
    code, summary = run_live(gate, root, tmp_path, monkeypatch, key=None, extra=("--require-live",))
    assert code == 4 and "LIVE CHECKS NOT RUN" in summary


def test_live_run_without_pairwise_script_prints_a_clear_line(tmp_path, monkeypatch, capsys):
    gate = load_gate()
    root = make_root(tmp_path / "repo", pairwise=False)
    code, summary = run_live(gate, root, tmp_path, monkeypatch, key=DUMMY)
    out = capsys.readouterr().out
    assert code == 0
    assert "smoke ran" in out
    assert "scripts/eval_pairwise.py is not on this branch" in summary and "scripts/eval_pairwise.py is not on this branch" in out
    assert "# smoke report" in summary  # the report is posted as the job summary


def test_live_run_with_pairwise_script_runs_it_against_the_base_branch(tmp_path, monkeypatch, capsys):
    gate = load_gate()
    root = make_root(tmp_path / "repo", pairwise=True)
    monkeypatch.setenv("GITHUB_BASE_REF", "main")
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setenv("ANTHROPIC_API_KEY", DUMMY)
    monkeypatch.setenv("RENEWALS_LLM_MODEL", "claude-haiku-5-5")
    assert gate.main(["--stage", "live", "--root", str(root)]) == 0
    out = capsys.readouterr().out
    assert "args" in out and "origin/main" in out
    text = summary.read_text(encoding="utf-8")
    assert "# pairwise report" in text and "# smoke report" in text


def test_missing_report_is_not_passed(tmp_path, monkeypatch):
    gate = load_gate()
    root = make_root(tmp_path / "repo", pairwise=False, smoke_writes_report=False)
    code, summary = run_live(gate, root, tmp_path, monkeypatch, key=DUMMY)
    assert code == 1
    assert "NOT PASSED" in summary and "no report" in summary.lower()


def test_stale_report_from_an_earlier_run_is_not_a_report(tmp_path, monkeypatch):
    import os

    gate = load_gate()
    root = make_root(tmp_path / "repo", pairwise=False, smoke_writes_report=False)
    stale = root / "docs" / "llm-smoke.md"
    stale.write_text("# old\n")
    os.utime(stale, (1_000_000, 1_000_000))
    code, summary = run_live(gate, root, tmp_path, monkeypatch, key=DUMMY)
    assert code == 1 and "NOT PASSED" in summary


def test_failing_check_fails_the_gate_even_with_a_report(tmp_path, monkeypatch):
    gate = load_gate()
    root = make_root(tmp_path / "repo", pairwise=False, smoke_code=1)
    code, summary = run_live(gate, root, tmp_path, monkeypatch, key=DUMMY)
    assert code == 1 and "NOT PASSED" in summary


def test_missing_pairwise_report_when_the_script_ran_is_not_passed(tmp_path, monkeypatch):
    gate = load_gate()
    root = make_root(tmp_path / "repo", pairwise=True)
    (root / "scripts" / "eval_pairwise.py").write_text("print('ran, wrote nothing')\n", encoding="utf-8")
    code, summary = run_live(gate, root, tmp_path, monkeypatch, key=DUMMY)
    assert code == 1 and "NOT PASSED" in summary


# ------------------------------------------------------------------------------------------------ the secret never reaches a log

def test_dummy_secret_never_appears_in_the_log_or_the_summary(tmp_path, monkeypatch, capsys):
    gate = load_gate()
    root = make_root(tmp_path / "repo", pairwise=True, echo_secret=True)
    code, summary = run_live(gate, root, tmp_path, monkeypatch, key=DUMMY)
    captured = capsys.readouterr()
    log = captured.out + captured.err
    assert code == 0
    assert "key=" in log  # the child output was kept ...
    assert DUMMY not in log  # ... with the value replaced
    assert DUMMY not in summary
    for path in root.rglob("*"):
        if path.is_file():
            assert DUMMY not in path.read_text(encoding="utf-8", errors="replace")


def test_add_mask_is_the_only_line_with_the_value_and_only_on_a_runner(tmp_path, monkeypatch, capsys):
    gate = load_gate()
    root = make_root(tmp_path / "repo", pairwise=False, echo_secret=True)
    code, _ = run_live(gate, root, tmp_path, monkeypatch, key=DUMMY)
    assert DUMMY not in capsys.readouterr().out  # locally: no mask line, no value
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("ANTHROPIC_API_KEY", DUMMY)
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "s2.md"))
    monkeypatch.setenv("RENEWALS_LLM_MODEL", "claude-haiku-5-5")
    assert gate.main(["--stage", "live", "--root", str(root)]) == 0
    lines = [ln for ln in capsys.readouterr().out.splitlines() if DUMMY in ln]
    assert lines == [f"::add-mask::{DUMMY}"]


def test_script_never_prints_the_environment_or_the_key_itself():
    text = SCRIPT.read_text(encoding="utf-8")
    assert "os.environ)" not in text.replace("dict(os.environ)", "")  # no dump of the whole environment
    assert not re.search(r"sk-ant-|sk-[A-Za-z0-9]{20,}", text)
    assert "set -x" not in WORKFLOW.read_text(encoding="utf-8")


# ------------------------------------------------------------------------------------------------ the script: no-key stages

def test_demo_port_is_never_the_founders_and_stays_in_the_test_range():
    gate = load_gate()
    assert gate.demo_port({}) == 4601
    assert gate.demo_port({"EVAL_GATE_PORT": "4633"}) == 4633
    for bad in ("4300", "80", "4700", "abc"):
        with pytest.raises(SystemExit):
            gate.demo_port({"EVAL_GATE_PORT": bad})


def test_no_key_stage_commands_drop_the_key_and_run_simulated(tmp_path):
    gate = load_gate()
    calls = []

    def fake(cmd, env, cwd, secret):
        calls.append((cmd, dict(env)))
        return 0

    env = {"ANTHROPIC_API_KEY": DUMMY, "PATH": "/usr/bin", "RENEWALS_LLM": "claude", "RENEWALS_LLM_MODEL": "claude-opus-5-5"}
    assert gate.run_pytest_stage(tmp_path, env, fake) == 0
    cmd, seen = calls[0]
    assert cmd[1:4] == ["-m", "pytest", "-q"] and "-p" in cmd and "no:cacheprovider" in cmd
    assert "ANTHROPIC_API_KEY" not in seen and not any(k.startswith("RENEWALS_") for k in seen)


def test_same_repo_pr_without_the_secret_fails_but_a_fork_may_skip(yaml_lint, tmp_path, monkeypatch):
    live = next(s for s in load_workflow()["jobs"]["eval-gate"]["steps"] if "ANTHROPIC_API_KEY" in (s.get("env") or {}))
    expr = live["env"]["EVAL_GATE_REQUIRE_LIVE"]
    assert "head.repo.full_name == github.repository" in expr and "'1'" in expr
    gate = load_gate()
    root = make_root(tmp_path / "repo", pairwise=False)
    monkeypatch.setenv("EVAL_GATE_REQUIRE_LIVE", "1")
    code, summary = run_live_via_main(gate, root, tmp_path, monkeypatch)
    assert code == 4 and "LIVE CHECKS NOT RUN" in summary
    monkeypatch.setenv("EVAL_GATE_REQUIRE_LIVE", "")
    code, summary = run_live_via_main(gate, root, tmp_path, monkeypatch)
    assert code == 0 and "LIVE CHECKS NOT RUN" in summary


def run_live_via_main(gate, root, tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    summary = tmp_path / "sum-main.md"
    summary.unlink(missing_ok=True)
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    return gate.main(["--stage", "live", "--root", str(root)]), summary.read_text(encoding="utf-8")


@pytest.mark.parametrize("bad", ["0", "-1", "nan", "inf", "abc"])
def test_budget_argument_is_rejected_when_not_a_positive_number(bad):
    gate = load_gate()
    with pytest.raises(SystemExit):
        gate.main(["--stage", "live", "--budget-usd", bad])


def _free_port() -> int:
    import socket

    for port in range(4650, 4700):
        with socket.socket() as sock:
            if sock.connect_ex(("127.0.0.1", port)) != 0:
                return port
    pytest.skip("no free port in 4650-4699")


def test_demo_stage_leaves_no_server_behind_and_ignores_PORT(tmp_path, monkeypatch):
    """The real simulated server and the real demo_check, on a free port; afterwards the port must be free again."""
    gate = load_gate()
    port = _free_port()
    monkeypatch.setenv("EVAL_GATE_PORT", str(port))
    monkeypatch.setenv("PORT", "4300")  # must not steer the server
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    for _ in range(2):  # twice: a leftover server from the first run would break the second
        assert gate.run_demo_stage(ROOT, dict(__import__("os").environ)) == 0
        assert not gate._answers(f"http://127.0.0.1:{port}")


def test_demo_stage_refuses_a_port_that_already_answers(monkeypatch):
    import http.server
    import threading

    gate = load_gate()
    port = _free_port()

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args):
            pass

    httpd = http.server.HTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        called = []
        monkeypatch.setenv("EVAL_GATE_PORT", str(port))
        code = gate.run_demo_stage(ROOT, {"EVAL_GATE_PORT": str(port)}, lambda *a: called.append(a) or 0)
        assert code == 1 and not called
    finally:
        httpd.shutdown()
        httpd.server_close()
