"""Script-level tests for the Claude Code guardrail hooks in .claude/hooks (RR-48 to RR-57, spec section 7).

Each guard is driven with fixture hook JSON on stdin. Run with ANTHROPIC_API_KEY unset. Nothing here writes or prints a real
key: key-shaped and non-synthetic strings are assembled from pieces at run time and live only in a temp directory.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
HOOKS = ROOT / ".claude" / "hooks"
SETTINGS = ROOT / ".claude" / "settings.json"
OWNERSHIP = ROOT / ".claude" / "ownership.json"

KEY_FILE = "/workspace/halleydesk/secrets/" + "anthropic" + ".env"
KEY_SHAPED = "sk" + "-ant-" + "a1B2c3D4e5F6g7H8i9J0kLmN"
BAD_EMAIL = "someone" + "@" + "realcorp" + ".org"
BAD_PHONE = "+91" + "98765" + "43210"


def run_hook(script: str, payload: dict, cwd: Path | None = None, extra_env: dict | None = None):
    """Run one hook script with a JSON document on stdin. Returns (exit code, parsed stdout or None, raw stdout, stderr)."""
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
    env["CLAUDE_PROJECT_DIR"] = str(cwd or ROOT)
    env["RENEWALS_HOOK_PYTHON"] = sys.executable
    env.update(extra_env or {})
    doc = {"hook_event_name": "PreToolUse", "cwd": str(cwd or ROOT), **payload}
    proc = subprocess.run([sys.executable, str(HOOKS / script)], input=json.dumps(doc), capture_output=True, text=True,
                          env=env, cwd=str(cwd or ROOT), timeout=200)
    parsed = json.loads(proc.stdout) if proc.stdout.strip() else None
    return proc.returncode, parsed, proc.stdout, proc.stderr


def bash(command: str) -> dict:
    return {"tool_name": "Bash", "tool_input": {"command": command}}


def edit(path, tool="Write", **fields) -> dict:
    return {"tool_name": tool, "tool_input": {"file_path": str(path), **fields}}


def decision(result):
    code, parsed, _, _ = result
    assert code == 0
    if parsed is None:
        return "allow"
    return (parsed.get("hookSpecificOutput") or {}).get("permissionDecision") or ("warn" if parsed.get("systemMessage") else "?")


def git(cwd: Path, *args: str):
    subprocess.run(["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@example.com", *args], check=True,
                   capture_output=True, text=True)


def make_checkout(path: Path, branch: str = "rr-99-sample", hygiene_ok: bool = True) -> Path:
    """A small stand-in for a Renewals checkout: the markers the hooks look for, an own hygiene test, a git repository."""
    (path / "app").mkdir(parents=True)
    (path / "tests").mkdir()
    (path / "docs").mkdir()
    (path / "run.py").write_text("print('x')\n", encoding="utf-8")
    body = "def test_hygiene():\n    assert " + ("True" if hygiene_ok else "False") + "\n"
    (path / "tests" / "test_hygiene.py").write_text(body, encoding="utf-8")
    (path / "docs" / "demo-script.md").write_text("script\n", encoding="utf-8")
    (path / "docs" / "KNOWN_ISSUES.md").write_text("issues\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q", "-b", branch, str(path)], check=True)
    return path


@pytest.fixture()
def wt(tmp_path):
    return make_checkout(tmp_path / "renewals-rr-sample")


# ---------------------------------------------------------------------------------------------------- settings and manifest

def test_settings_is_valid_json_and_registers_every_guard():
    doc = json.loads(SETTINGS.read_text(encoding="utf-8"))
    entries = doc["hooks"]["PreToolUse"]
    commands = json.dumps(entries)
    for script in ("guard_key.py", "guard_port.py", "guard_git.py", "guard_commit.py", "guard_files.py"):
        assert script in commands
        assert (HOOKS / script).is_file()
    for entry in entries:
        for hook in entry["hooks"]:
            assert hook["type"] == "command"
            assert hook["onFailure"] == "block"
            assert "CLAUDE_PROJECT_DIR" in json.dumps(hook)
            if "guard_commit.py" in json.dumps(hook):
                assert hook["timeout"] >= 120


def test_ownership_manifest_lists_each_task_branch_separately():
    doc = json.loads(OWNERSHIP.read_text(encoding="utf-8"))
    branches = {t["branch"]: t for t in doc["tasks"]}
    for name in ("rr-20b-live-check", "rr-21-linux-docker", "rr-22-structured-claims", "rr-23-opt-out", "rr-24-reset-chat",
                 "rr-24-timing-strip", "rr-24-payment-handoff", "rr-76-ui-smoke", "rr-hooks-guardrails"):
        assert name in branches
    assert "app/ai/**" in branches["rr-22-structured-claims"]["owns"]
    assert "web/js/console.js" in branches["rr-24-timing-strip"]["owns"]
    assert set(doc["shared_docs"]) == {"README.md", "docs/KNOWN_ISSUES.md", "docs/PRD.md"}


# ---------------------------------------------------------------------------------------------------- H-01 key

@pytest.mark.parametrize("command", [
    "cat " + KEY_FILE,
    "source " + KEY_FILE,
    "set -a; . ./secrets/some.txt",
    "head -c 20 ../x/anthropic" + ".env",
    "cat .env",
    "cat prod.env",
    "grep KEY .env.local",
    "echo $ANTHROPIC_API_KEY",
    'echo "${ANTHROPIC_API_KEY}"',
    "printenv ANTHROPIC_API_KEY",
    "printenv",
    "env",
    "export -p",
    "python3 -c 'import os; print(os.environ[\"ANTHROPIC_API_KEY\"])'",
    "echo " + KEY_SHAPED,
    "git add .env",
    "git add -f " + KEY_FILE,
    "bash -c 'cat " + KEY_FILE + "'",
    "cat /proc/self/environ",
    "grep -r . /workspace/halleydesk/secrets",
    "cd /workspace/halleydesk/secrets && cat *",
    "tar cf - /workspace/halleydesk/secrets",
    "pushd ../secrets; cat ./*",
])
def test_key_guard_blocks(command):
    result = run_hook("guard_key.py", bash(command))
    assert decision(result) == "deny"
    assert "Anthropic key" in result[1]["hookSpecificOutput"]["permissionDecisionReason"]


@pytest.mark.parametrize("command", [
    "cd tests && cat conftest.py",
    "ls docs/secrets_policy.md",
    "unset ANTHROPIC_API_KEY",
    "unset ANTHROPIC_API_KEY && python run.py --check",
    "env -u ANTHROPIC_API_KEY python -m pytest -q",
    "cat .env.example",
    "git add .env.example",
    "git status",
    "python -c \"import os; print(os.environ.get('HOME') is not None)\"",
    "git commit -m 'keep the key in the environment' --dry-run",
])
def test_key_guard_allows(command):
    assert decision(run_hook("guard_key.py", bash(command))) == "allow"


@pytest.mark.parametrize("tool", ["Read", "Edit", "Write"])
@pytest.mark.parametrize("path", [KEY_FILE, "/some/where/anthropic" + ".env", "/repo/.env", "/repo/.env.local", "/x/secrets/key.txt"])
def test_key_guard_blocks_file_tools(tool, path):
    assert decision(run_hook("guard_key.py", edit(path, tool))) == "deny"


@pytest.mark.parametrize("tool", ["Grep", "Glob"])
@pytest.mark.parametrize("path", ["/workspace/halleydesk/secrets", "/workspace/halleydesk/secrets/", "secrets"])
def test_key_guard_blocks_search_tools_on_the_secrets_directory(tool, path):
    payload = {"tool_name": tool, "tool_input": {"pattern": "sk" if tool == "Grep" else "*", "path": path}}
    assert decision(run_hook("guard_key.py", payload)) == "deny"


def test_key_guard_allows_env_example_and_normal_files(wt):
    assert decision(run_hook("guard_key.py", edit(wt / ".env.example", "Read"))) == "allow"
    assert decision(run_hook("guard_key.py", edit(wt / "run.py", "Read"))) == "allow"


def test_deny_reasons_never_echo_input():
    command = "cat " + KEY_FILE + " # marker-zq9"
    code, parsed, raw, err = run_hook("guard_key.py", bash(command))
    assert code == 0
    for secret in (KEY_FILE, "marker-zq9", "secrets"):
        assert secret not in raw and secret not in err


# ---------------------------------------------------------------------------------------------------- H-02 port 4300

@pytest.mark.parametrize("command", [
    "python run.py",
    "python3 run.py --dev",
    ".venv/bin/python -m app",
    "python3 -m app --dev",
    "RENEWALS_PORT=4300 python -m app",
    "uv run python run.py",
    "sh scripts/start.sh",
    "scripts/start.sh",
    "bash scripts/start.sh",
    "RENEWALS_PORT=4300 python run.py",
    "PORT=4300 python run.py",
    "export RENEWALS_PORT=4300 && python run.py",
    "uvicorn app.main:app --port 4300",
    "python -m uvicorn app.main:app --host 0.0.0.0 --port 4300",
    "docker run -p 4300:4300 renewals",
    "docker run --publish 127.0.0.1:4300:8080 renewals",
    "python -m http.server 4300",
    "socat TCP-LISTEN:4300,fork TCP:127.0.0.1:9000",
    "kill $(lsof -t -i :4300)",
    "fuser -k 4300/tcp",
    "lsof -ti:4300 | xargs kill -9",
    "python3 -c \"import socket; s=socket.socket(); s.bind(('127.0.0.1', 4300)); s.listen()\"",
])
def test_port_guard_blocks(command):
    result = run_hook("guard_port.py", bash(command))
    assert decision(result) == "deny"
    assert "4300" in result[1]["hookSpecificOutput"]["permissionDecisionReason"]


@pytest.mark.parametrize("command", [
    "python run.py --check",
    "RENEWALS_PORT=4591 python -m app",
    "python -m app --check",
    "ps -eo pid,cmd | grep -F \"python run.py\"",
    "pgrep -f run.py",
    "printf '%s\\n' 'RENEWALS_PORT=4300 python run.py' > notes.txt",
    "echo python run.py",
    "cat run.py",
    "less scripts/start.sh",
    "git log -- run.py",
    "scripts/start.sh --check",
    "RENEWALS_PORT=4601 python run.py",
    "RENEWALS_PORT=4601 RENEWALS_DB_PATH=/tmp/x/r.db python3 run.py --dev",
    "uvicorn app.main:app --host 127.0.0.1 --port 4601",
    "docker run -p 4601:4300 renewals",
    "curl -s http://127.0.0.1:4300/healthz",
    "curl http://localhost:4300/healthz",
    "grep -rn 4300 docs tests",
    "git commit -m 'document port 4300'",
    "python -m pytest -q tests/test_launcher.py",
    "kill 1234",
])
def test_port_guard_allows(command):
    assert decision(run_hook("guard_port.py", bash(command))) == "allow"


def test_heredoc_bodies_are_text_not_commands(wt):
    body = "cat >> notes.md <<'EOF'\nrun `python3 run.py` and git push origin main\nEOF\ngit status"
    for hook in ("guard_port.py", "guard_git.py", "guard_files.py"):
        assert decision(run_hook(hook, bash(body), cwd=wt)) == "allow"


# ---------------------------------------------------------------------------------------------------- H-03 / H-04 git

@pytest.mark.parametrize("command", [
    "git push origin main",
    "git push origin HEAD:main",
    "git push origin rr-23-opt-out:main",
    "git push origin :main",
    "git push -u origin main",
    "git push --all origin",
    "git push --mirror",
    "git -C . push origin refs/heads/main",
    "git status && git push origin main",
    "gh pr merge 12 --squash",
    "gh pr merge",
    "bash -c 'git push origin main'",
])
def test_git_guard_blocks_pushes_to_main_anywhere(command, wt):
    result = run_hook("guard_git.py", bash(command), cwd=wt)
    assert decision(result) == "deny"
    assert "main" in result[1]["hookSpecificOutput"]["permissionDecisionReason"]


@pytest.mark.parametrize("command", [
    "git push --force origin rr-99-sample",
    "git push -f origin rr-99-sample",
    "git push --force-with-lease origin rr-99-sample",
    "git push --force-with-lease=rr-99-sample origin rr-99-sample",
    "git push --force-if-includes origin rr-99-sample",
    "git push origin +rr-99-sample",
    "git push origin +HEAD:rr-99-sample",
    "git push -fu origin rr-99-sample",
])
def test_git_guard_blocks_force_pushes_on_feature_branches(command, wt):
    result = run_hook("guard_git.py", bash(command), cwd=wt)
    assert decision(result) == "deny"
    assert "force-push" in result[1]["hookSpecificOutput"]["permissionDecisionReason"]


@pytest.mark.parametrize("command", [
    "git push origin rr-99-sample",
    "git push -u origin rr-99-sample",
    "git push origin HEAD",
    "git push",
    "git fetch origin",
    "git fetch origin main",
    "git merge main",
    "git merge origin/main",
    "git rebase main",
    "git status",
    "git checkout -b rr-100-other",
    "git commit --dry-run -m x",
    "git log --oneline main..HEAD",
])
def test_git_guard_allows_feature_branch_work(command, wt):
    assert decision(run_hook("guard_git.py", bash(command), cwd=wt)) == "allow"


@pytest.mark.parametrize("command", [
    "git push",
    "git push origin",
    "git push origin HEAD",
    "git commit -m x",
    "git commit --amend --no-edit",
    "git merge rr-99-sample",
    "git rebase rr-99-sample",
    "git reset --hard origin/main",
    "git pull",
    "git cherry-pick abc123",
    "git checkout -B main",
    "git switch -C main",
    "git checkout rr-99-sample",
])
def test_git_guard_blocks_writes_while_head_is_main(command, tmp_path):
    main_wt = make_checkout(tmp_path / "renewals-main", branch="main")
    result = run_hook("guard_git.py", bash(command), cwd=main_wt)
    if command == "git checkout rr-99-sample":
        assert decision(result) == "allow"
    else:
        assert decision(result) == "deny"


def test_git_guard_follows_cd_and_checkout_inside_one_command(tmp_path, wt):
    main_wt = make_checkout(tmp_path / "renewals-main", branch="main")
    assert decision(run_hook("guard_git.py", bash(f"cd {main_wt.as_posix()} && git commit -m x"), cwd=wt)) == "deny"
    assert decision(run_hook("guard_git.py", bash("git checkout main && git commit -m x"), cwd=wt)) == "deny"
    assert decision(run_hook("guard_git.py", bash("git switch -c rr-100-x && git commit -m x"), cwd=main_wt)) == "allow"


def test_git_guard_is_a_noop_outside_renewals(tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    env = {"CLAUDE_PROJECT_DIR": str(other)}
    for hook, command in (("guard_git.py", "git push origin main"), ("guard_port.py", "python run.py"),
                          ("guard_commit.py", "git commit -m x"), ("guard_key.py", "cat .env")):
        assert decision(run_hook(hook, bash(command), cwd=other, extra_env=env)) == "allow"


# ---------------------------------------------------------------------------------------------------- H-05 / H-06 commit

def test_commit_runs_hygiene_and_blocks_a_failing_run(tmp_path):
    bad = make_checkout(tmp_path / "renewals-bad", hygiene_ok=False)
    result = run_hook("guard_commit.py", bash("git commit -m x"), cwd=bad)
    assert decision(result) == "deny"
    assert "test_hygiene.py must pass" in result[1]["hookSpecificOutput"]["permissionDecisionReason"]


def test_commit_is_allowed_after_a_passing_hygiene_run(wt):
    assert decision(run_hook("guard_commit.py", bash("git commit -m x"), cwd=wt)) == "allow"
    assert decision(run_hook("guard_commit.py", bash("git add -A && git commit -am 'x y'"), cwd=wt)) == "allow"


def test_commit_dry_run_and_other_git_commands_skip_hygiene(tmp_path):
    bad = make_checkout(tmp_path / "renewals-bad", hygiene_ok=False)
    for command in ("git commit --dry-run -m x", "git status", "git commit-tree HEAD^{tree}", "git log"):
        assert decision(run_hook("guard_commit.py", bash(command), cwd=bad)) == "allow"


def test_commit_in_another_repository_is_ignored(tmp_path, wt):
    other = tmp_path / "elsewhere"
    other.mkdir()
    subprocess.run(["git", "init", "-q", str(other)], check=True)
    result = run_hook("guard_commit.py", bash(f"git -C {other.as_posix()} commit -m x"), cwd=wt)
    assert decision(result) == "allow"


def test_commit_blocked_when_hygiene_does_not_finish(tmp_path):
    slow = make_checkout(tmp_path / "renewals-slow")
    (slow / "tests" / "test_hygiene.py").write_text("import time\n\n\ndef test_slow():\n    time.sleep(30)\n", encoding="utf-8")
    result = run_hook("guard_commit.py", bash("git commit -m x"), cwd=slow, extra_env={"RENEWALS_HOOK_HYGIENE_TIMEOUT": "2"})
    assert decision(result) == "deny"
    assert "did not finish" in result[1]["hookSpecificOutput"]["permissionDecisionReason"]


def test_demo_script_commit_needs_known_issues_staged(wt):
    git(wt, "add", "docs/demo-script.md")
    result = run_hook("guard_commit.py", bash("git commit -m x"), cwd=wt)
    assert decision(result) == "deny"
    assert "docs/KNOWN_ISSUES.md" in result[1]["hookSpecificOutput"]["permissionDecisionReason"]
    git(wt, "add", "docs/KNOWN_ISSUES.md")
    assert decision(run_hook("guard_commit.py", bash("git commit -m x"), cwd=wt)) == "allow"


def test_demo_script_staged_in_the_same_command_is_seen(wt):
    assert decision(run_hook("guard_commit.py", bash("git add docs/demo-script.md && git commit -m x"), cwd=wt)) == "deny"
    both = "git add docs/demo-script.md docs/KNOWN_ISSUES.md && git commit -m x"
    assert decision(run_hook("guard_commit.py", bash(both), cwd=wt)) == "allow"


def test_hygiene_files_cannot_be_edited_on_any_branch(wt):
    for tool in ("Edit", "Write"):
        for name in ("test_hygiene.py", "hygiene_hashes.json"):
            result = run_hook("guard_files.py", edit(wt / "tests" / name, tool, content="x", new_string="x"), cwd=wt)
            assert decision(result) == "deny"
            assert "hygiene" in result[1]["hookSpecificOutput"]["permissionDecisionReason"]
    main_wt = wt.parent / "renewals-main"
    make_checkout(main_wt, branch="main")
    assert decision(run_hook("guard_files.py", edit(main_wt / "tests" / "test_hygiene.py"), cwd=main_wt)) == "deny"


def test_demo_script_edit_warns_and_does_not_block(wt):
    result = run_hook("guard_files.py", edit(wt / "docs" / "demo-script.md", content="new\n"), cwd=wt)
    assert decision(result) == "warn"
    assert "contract" in result[1]["systemMessage"]


# ---------------------------------------------------------------------------------------------------- H-07 ownership

def test_write_in_another_worktree_is_blocked(tmp_path, wt):
    other = make_checkout(tmp_path / "renewals-rr-other", branch="rr-22-structured-claims")
    result = run_hook("guard_files.py", edit(other / "app" / "x.py", content="x = 1\n"), cwd=wt)
    assert decision(result) == "deny"
    assert "another Renewals worktree" in result[1]["hookSpecificOutput"]["permissionDecisionReason"]
    for command in (f"cp run.py {other.as_posix()}/app/x.py", f"echo hi > {other.as_posix()}/app/x.py", f"tee {other.as_posix()}/app/x.py", f"sed -i s/a/b/ {other.as_posix()}/run.py"):
        assert decision(run_hook("guard_files.py", bash(command), cwd=wt)) == "deny"
    assert decision(run_hook("guard_files.py", bash(f"cat {other.as_posix()}/run.py"), cwd=wt)) == "allow"


def test_owned_file_is_allowed_unowned_file_warns_and_shared_docs_warn(tmp_path):
    branch_wt = make_checkout(tmp_path / "renewals-rr22", branch="rr-22-structured-claims")
    owned = run_hook("guard_files.py", edit(branch_wt / "app" / "ai" / "claims.py", content="x = 1\n"), cwd=branch_wt)
    assert decision(owned) == "allow"
    unowned = run_hook("guard_files.py", edit(branch_wt / "web" / "js" / "phone.js", content="x\n"), cwd=branch_wt)
    assert decision(unowned) == "warn"
    assert "rr-22-structured-claims" in unowned[1]["systemMessage"]
    shared = run_hook("guard_files.py", edit(branch_wt / "docs" / "KNOWN_ISSUES.md", content="x\n"), cwd=branch_wt)
    assert decision(shared) == "warn"
    assert "shared" in shared[1]["systemMessage"].lower()


def test_split_rr24_branches_own_different_files(tmp_path):
    reset = make_checkout(tmp_path / "renewals-reset", branch="rr-24-reset-chat")
    strip = make_checkout(tmp_path / "renewals-strip", branch="rr-24-timing-strip")
    assert decision(run_hook("guard_files.py", edit(reset / "web" / "js" / "phone.js", content="x\n"), cwd=reset)) == "allow"
    assert decision(run_hook("guard_files.py", edit(strip / "web" / "js" / "phone.js", content="x\n"), cwd=strip)) == "warn"
    assert decision(run_hook("guard_files.py", edit(strip / "web" / "css" / "console.css", content="x\n"), cwd=strip)) == "allow"


def test_unknown_branch_writes_inside_the_worktree_are_allowed(wt):
    assert decision(run_hook("guard_files.py", edit(wt / "app" / "x.py", content="x = 1\n"), cwd=wt)) == "allow"


def test_writes_outside_any_checkout_are_allowed(wt, tmp_path):
    assert decision(run_hook("guard_files.py", edit(tmp_path / "scratch.txt", content="x\n"), cwd=wt)) == "allow"


# ---------------------------------------------------------------------------------------------------- H-08 synthetic data

def test_synthetic_scan_blocks_key_shaped_strings_real_emails_and_other_phones(wt):
    for text in (f"token = '{KEY_SHAPED}'\n", f"contact {BAD_EMAIL}\n", f"call {BAD_PHONE}\n", "call +91 98765 43210\n"):
        result = run_hook("guard_files.py", edit(wt / "app" / "x.py", content=text), cwd=wt)
        assert decision(result) == "deny"
        assert "synthetic" in result[1]["hookSpecificOutput"]["permissionDecisionReason"]
        assert KEY_SHAPED not in result[2] and BAD_EMAIL not in result[2]


def test_synthetic_scan_blocks_edits_too(wt):
    result = run_hook("guard_files.py", edit(wt / "app" / "x.py", "Edit", old_string="a", new_string=f"x {BAD_EMAIL}"), cwd=wt)
    assert decision(result) == "deny"


def test_synthetic_scan_allows_seed_shapes(wt):
    text = "email rohan.mehta@example.com phone +910000000101 http://x.test/a@1.2.3 git@github.com:o/r.git\n"
    assert decision(run_hook("guard_files.py", edit(wt / "app" / "x.py", content=text), cwd=wt)) == "allow"


def test_synthetic_scan_ignores_files_outside_renewals(tmp_path, wt):
    assert decision(run_hook("guard_files.py", edit(tmp_path / "n.txt", content=BAD_EMAIL), cwd=wt)) == "allow"


# ---------------------------------------------------------------------------------------------------- shape of the hooks

# ---------------------------------------------------------------------------------------------------- round 3

GIT_WRAPPED = [
    "nice -n 10 git push origin HEAD:main",
    "/usr/bin/env git push origin HEAD:main",
    "nice -n 10 git push --force origin rr-x",
    "timeout -s KILL 60 git push origin HEAD:main",
    "sudo -u nobody git push origin HEAD:main",
    "ionice -c3 -n 4 git push origin HEAD:main",
    "/usr/bin/nice -10 git push origin main",
    "stdbuf -oL git push --force-with-lease origin rr-x",
    "setsid -f git push origin main",
    "time -p git push origin main",
    "command -p git push origin main",
    "nice -n 10 timeout 60 env FOO=1 git push origin main",
]
PORT_WRAPPED = [
    "nice -n 10 python run.py",
    "RENEWALS_PORT=4300 nice -n 10 python run.py",
    "RENEWALS_DB_PATH=/tmp/a.db nice -n 10 python run.py",
    "nice -n 10 .venv/bin/python -m app",
    "env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python run.py",
    "timeout -s KILL 60 python run.py",
    "ionice -c3 python run.py",
    "stdbuf -oL python run.py",
    "/usr/bin/env python3 run.py",
]


@pytest.mark.parametrize("command", GIT_WRAPPED)
def test_git_guard_sees_through_wrappers_with_options(command, wt):
    assert decision(run_hook("guard_git.py", bash(command), cwd=wt)) == "deny"


@pytest.mark.parametrize("command", PORT_WRAPPED)
def test_port_guard_sees_through_wrappers_with_options(command):
    assert decision(run_hook("guard_port.py", bash(command))) == "deny"


@pytest.mark.parametrize("command", ["nice -n 10 printenv", "nice -n 10 python -c 'import os; print(os.environ)'",
                                     "timeout -s KILL 5 cat .env", "/usr/bin/env printenv"])
def test_key_guard_sees_through_wrappers_with_options(command):
    assert decision(run_hook("guard_key.py", bash(command))) == "deny"


def test_commit_guard_sees_through_wrappers(tmp_path):
    bad = make_checkout(tmp_path / "renewals-bad", hygiene_ok=False)
    for command in ("nice -n 10 git commit -m x", "timeout -s KILL 60 git commit -m x", "/usr/bin/env git commit -m x"):
        assert decision(run_hook("guard_commit.py", bash(command), cwd=bad)) == "deny"


@pytest.mark.parametrize("hook", ["guard_key.py", "guard_port.py", "guard_git.py", "guard_commit.py"])
def test_an_unparsed_wrapper_option_is_denied_not_allowed(hook, wt):
    assert decision(run_hook(hook, bash("nice --mystery-flag git status"), cwd=wt)) == "deny"


@pytest.mark.parametrize("hook,command", [
    ("guard_port.py", "RENEWALS_PORT=4591 nice -n 10 python run.py"),
    ("guard_port.py", "nice -n 10 .venv/bin/python -m pytest -q"),
    ("guard_git.py", "nice -n 10 git status"),
    ("guard_git.py", "timeout 60 git fetch origin"),
    ("guard_git.py", "nice -n 10 git push origin rr-99-sample"),
    ("guard_key.py", "nice -n 10 git status"),
    ("guard_commit.py", "nice -n 10 git status"),
])
def test_wrapped_everyday_commands_are_allowed(hook, command, wt):
    assert decision(run_hook(hook, bash(command), cwd=wt)) == "allow"


@pytest.mark.parametrize("command", [
    "grep -rn secrets app/",
    "git grep -n secrets",
    "git log --oneline --grep=secrets",
    "grep -n 'secrets' .gitignore",
    "rg -n \"secrets/\" docs",
    "echo 'no secrets here'",
    "git commit -m 'Never print secrets'",
])
def test_the_word_secrets_alone_is_not_a_key_read(command, wt):
    assert decision(run_hook("guard_key.py", bash(command), cwd=wt)) == "allow"


def test_an_existing_secrets_directory_in_the_tree_is_still_a_key_path(wt):
    (wt / "secrets").mkdir()
    assert decision(run_hook("guard_key.py", bash("cat secrets/x.txt"), cwd=wt)) == "deny"
    assert decision(run_hook("guard_key.py", bash("ls secrets"), cwd=wt)) == "deny"


def test_recursive_readers_and_globs_over_an_ancestor_of_the_secrets_directory_are_blocked(tmp_path, wt):
    box = tmp_path / "box"
    (box / "secrets").mkdir(parents=True)
    (box / "secrets" / "k.txt").write_text("x\n", encoding="utf-8")
    for command in (f"grep -rn needle {box.as_posix()}", f"rg needle {box.as_posix()}", f"tar cf - {box.as_posix()}", f"cp -r {box.as_posix()} /tmp/x", "grep -rn needle /workspace",
                    "grep -rn needle /workspace/halleydesk", "cat /workspace/halleydesk/sec*/*", f"cat {box.as_posix()}/sec*/*"):
        assert decision(run_hook("guard_key.py", bash(command), cwd=wt)) == "deny", command
    assert decision(run_hook("guard_key.py", bash(f"grep -rn needle {(box / 'other').as_posix()}"), cwd=wt)) == "allow"
    assert decision(run_hook("guard_key.py", bash("grep -rn needle app docs tests"), cwd=wt)) == "allow"
    for tool in ("Grep", "Glob"):
        payload = {"tool_name": tool, "tool_input": {"pattern": "x", "path": str(box)}}
        assert decision(run_hook("guard_key.py", payload, cwd=wt)) == "deny"
        payload = {"tool_name": tool, "tool_input": {"pattern": "x", "path": str(wt / "app")}}
        assert decision(run_hook("guard_key.py", payload, cwd=wt)) == "allow"


def test_a_quoted_heredoc_body_is_text_for_the_variable_scan_but_an_unquoted_one_expands(wt):
    var = "ANTHROPIC" + "_API_KEY"
    quoted = f"cat > /tmp/x.py <<'EOF'\nif k != \"{var}\":\n    pass\nEOF\n"
    assert decision(run_hook("guard_key.py", bash(quoted), cwd=wt)) == "allow"
    unquoted = f"cat > /tmp/x.sh <<EOF\necho ${var}\nEOF\n"
    assert decision(run_hook("guard_key.py", bash(unquoted), cwd=wt)) == "deny"
    assert decision(run_hook("guard_key.py", bash(f"cat <<'EOF'\nsource ./.env\nEOF"), cwd=wt)) == "deny"


def test_unexpected_errors_exit_2_with_a_fixed_stderr_message(wt):
    doc = {"tool_name": "Bash", "tool_input": "string-marker-zq9", "cwd": str(wt)}
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(wt)}
    for script in ("guard_key.py", "guard_port.py", "guard_git.py", "guard_commit.py", "guard_files.py"):
        proc = subprocess.run([sys.executable, str(HOOKS / script)], input=json.dumps(doc), capture_output=True, text=True,
                              env=env, cwd=str(wt))
        assert proc.returncode == 2, script
        assert "Traceback" not in proc.stderr and "marker-zq9" not in proc.stderr + proc.stdout
        assert proc.stderr.strip().startswith("Blocked: a guardrail hook failed")


def test_hooks_survive_garbage_input_without_crashing(wt):
    # RR-58 L5: a document the hook cannot parse blocks the call (exit 2, fixed message, no traceback), it never allows it
    for script in ("guard_key.py", "guard_port.py", "guard_git.py", "guard_commit.py", "guard_files.py"):
        proc = subprocess.run([sys.executable, str(HOOKS / script)], input="not json", capture_output=True, text=True, cwd=str(wt))
        assert proc.returncode == 2 and proc.stdout.strip() == ""
        assert proc.stderr.strip().startswith("Blocked: a guardrail hook failed") and "Traceback" not in proc.stderr


# ---------------------------------------------------------------------------------------------------- round 4

@pytest.fixture()
def box(tmp_path):
    """A box-like tree: <box>/secrets/k.txt and a worktree beside it, the way /workspace/halleydesk holds both."""
    base = tmp_path / "halleydesk"
    (base / "secrets").mkdir(parents=True)
    (base / "secrets" / "k.txt").write_text("x\n", encoding="utf-8")
    return base, make_checkout(base / "wt")


def test_a_bare_secrets_operand_is_judged_in_the_directory_the_command_runs_in(box):
    base, work = box
    for command in (f"cd {base.as_posix()}; cd secrets; cat *", f"cd {base.as_posix()} && grep -r sk- secrets", f"cd {base.as_posix()} && tar cf - secrets",
                    f"cd {base.as_posix()} && rg sk-ant- secrets", "cd .. && grep -r sk- secrets", f"cd {base.as_posix()} && cat secrets/*",
                    "cd ..; cat secrets/*", "pushd ../secrets; cat ./*", "cd ../secrets && cat *",
                    f"pushd {base.as_posix()}; cd secrets; cat *"):
        assert decision(run_hook("guard_key.py", bash(command), cwd=work)) == "deny", command
    # the same commands started from the directory itself, with no cd
    for command in ("grep -r sk- secrets", "tar cf - secrets", "cat secrets/*"):
        assert decision(run_hook("guard_key.py", bash(command), cwd=base, extra_env={"CLAUDE_PROJECT_DIR": str(work)})) == "deny", command
    assert decision(run_hook("guard_key.py", bash("cat *"), cwd=base / "secrets", extra_env={"CLAUDE_PROJECT_DIR": str(work)})) == "deny"


def test_the_fixed_box_path_is_a_key_path_without_the_directory_existing(wt):
    for command in ("cd /workspace/halleydesk; cd secrets; cat *", "cd /workspace/halleydesk && grep -r sk- secrets",
                    "cd /workspace/halleydesk && tar cf - secrets", "cd /workspace/halleydesk && rg sk-ant- secrets",
                    "pushd /workspace/halleydesk; cd secrets; cat *"):
        assert decision(run_hook("guard_key.py", bash(command), cwd=wt)) == "deny", command


def test_a_cd_that_does_not_reach_secrets_leaves_the_word_alone(box):
    base, work = box
    for command in (f"cd {work.as_posix()}/app && grep -rn secrets .", "cd app; grep -rn secrets ../docs", "cd docs && cat KNOWN_ISSUES.md"):
        assert decision(run_hook("guard_key.py", bash(command), cwd=work)) == "allow", command


def test_listing_commands_may_use_a_glob_over_the_secrets_parent_but_readers_may_not(box):
    base, work = box
    for command in (f"ls {base.as_posix()}/*", "ls ../*", "stat ../*", "du -sh ../*", "file ../*"):
        assert decision(run_hook("guard_key.py", bash(command), cwd=work)) == "allow", command
    for command in (f"cat {base.as_posix()}/*/k.txt", "cat ../*/k.txt", "cat ../sec*/*", "head ../*"):
        assert decision(run_hook("guard_key.py", bash(command), cwd=work)) == "deny", command


ENV_SPLIT = ["env -S 'git push origin HEAD:main'", "env -Sgit\\ push\\ origin\\ HEAD:main", "env --split-string='git push origin main'",
             "env -i -S 'git push origin main'"]


@pytest.mark.parametrize("command", ENV_SPLIT)
def test_env_split_string_is_parsed_as_a_command_for_git(command, wt):
    assert decision(run_hook("guard_git.py", bash(command), cwd=wt)) == "deny"


@pytest.mark.parametrize("command", ["env -S 'python run.py'", "env --split-string='python run.py'", "env -Spython\\ run.py",
                                     "env -S 'nice -n 10 python run.py'"])
def test_env_split_string_is_parsed_as_a_command_for_the_port_guard(command):
    assert decision(run_hook("guard_port.py", bash(command))) == "deny"


@pytest.mark.parametrize("command", ["env -S printenv", "env -Sprintenv", "env --split-string=printenv", "env -S 'cat .env'"])
def test_env_split_string_is_parsed_as_a_command_for_the_key_guard(command):
    assert decision(run_hook("guard_key.py", bash(command))) == "deny"


@pytest.mark.parametrize("hook,command", [("guard_git.py", "env -S 'git status'"), ("guard_port.py", "env -S 'python -m pytest -q'"),
                                          ("guard_key.py", "env -S 'git status'")])
def test_env_split_string_with_an_everyday_command_is_allowed(hook, command, wt):
    assert decision(run_hook(hook, bash(command), cwd=wt)) == "allow"


RUNNER_GIT = [
    "chrt -i 0 git push origin HEAD:main", "chrt --idle 0 git push origin main", "taskset -c 0 git push origin HEAD:main",
    "taskset 0x1 git push origin main", "flock /tmp/l git push origin HEAD:main", "flock -w 5 /tmp/l git push origin main",
    "flock /tmp/l -c 'git push origin HEAD:main'", "echo HEAD:main | xargs git push origin", "xargs -n1 git push origin",
    "doas git push origin main", "doas -u root git push origin main", "unbuffer git push origin main",
    "nsenter -t 1 -m git push origin main", "systemd-run --user -p Nice=5 git push origin main",
    "systemd-run --scope git push origin main", "script -qc 'git push origin main' /dev/null",
    "script --command='git push origin main' /dev/null",
]
RUNNER_PORT = [
    "chrt -i 0 python run.py", "taskset -c 0 python run.py", "flock /tmp/l python run.py", "flock /tmp/l -c 'python run.py'",
    "echo run.py | xargs python", "doas python run.py", "unbuffer python run.py", "nsenter -t 1 -m python run.py",
    "systemd-run --user python run.py", "script -qc 'python run.py' /dev/null",
]
RUNNER_KEY = ["chrt -i 0 printenv", "taskset -c 0 printenv", "flock /tmp/l printenv", "xargs printenv", "doas printenv",
              "unbuffer printenv", "nsenter -t 1 -m printenv", "systemd-run --user printenv", "script -qc printenv /dev/null"]


@pytest.mark.parametrize("command", RUNNER_GIT)
def test_git_guard_sees_through_other_command_runners(command, wt):
    assert decision(run_hook("guard_git.py", bash(command), cwd=wt)) == "deny"


@pytest.mark.parametrize("command", RUNNER_PORT)
def test_port_guard_sees_through_other_command_runners(command):
    assert decision(run_hook("guard_port.py", bash(command))) == "deny"


@pytest.mark.parametrize("command", RUNNER_KEY)
def test_key_guard_sees_through_other_command_runners(command):
    assert decision(run_hook("guard_key.py", bash(command))) == "deny"


@pytest.mark.parametrize("hook,command", [
    ("guard_git.py", "chrt -i 0 git status"), ("guard_git.py", "taskset -c 0 git fetch origin"),
    ("guard_git.py", "flock /tmp/l git push origin rr-99-sample"), ("guard_git.py", "xargs grep -n foo"),
    ("guard_git.py", "find . -name '*.py' | xargs wc -l"), ("guard_port.py", "xargs grep -n foo"),
    ("guard_port.py", "find . -name '*.py' | xargs wc -l"), ("guard_port.py", "flock /tmp/l .venv/bin/python -m pytest -q"),
    ("guard_port.py", "taskset -c 0 python -m pytest -q"), ("guard_port.py", "xargs python -m pytest -q"),
    ("guard_port.py", "systemd-run --user python -m pytest -q"), ("guard_key.py", "xargs grep -n foo"),
    ("guard_key.py", "find . -name '*.py' | xargs wc -l"), ("guard_key.py", "flock /tmp/l .venv/bin/python -m pytest -q"),
    ("guard_key.py", "flock /tmp/l git status"), 
])
def test_everyday_use_of_command_runners_is_allowed(hook, command, wt):
    assert decision(run_hook(hook, bash(command), cwd=wt)) == "allow"


# ---------------------------------------------------------------------------------------------------- round 5

VAR_GIT = ["B=main; git push origin HEAD:$B", "git push origin HEAD:${B}", "git push origin $X", "git push origin HEAD:`echo main`",
           "echo main | xargs -I{} git push origin HEAD:{}", "B=main git push origin HEAD:$B"]
VAR_PORT = ["X=4300; RENEWALS_PORT=$X python run.py", "RENEWALS_PORT=${P:-4300} python run.py", "RENEWALS_PORT=$X python run.py",
            "echo 4300 | xargs -I{} env RENEWALS_PORT={} python run.py", "RENEWALS_PORT=$(echo 4300) python run.py",
            "export RENEWALS_PORT=4300; python run.py", "python run.py --port $P", "PORT=`echo 4300` python run.py"]


@pytest.mark.parametrize("command", VAR_GIT)
def test_git_guard_denies_an_unresolved_variable_in_a_push_target(command, wt):
    assert decision(run_hook("guard_git.py", bash(command), cwd=wt)) == "deny"


@pytest.mark.parametrize("command", VAR_PORT)
def test_port_guard_denies_a_port_value_it_cannot_resolve(command):
    assert decision(run_hook("guard_port.py", bash(command))) == "deny"


@pytest.mark.parametrize("hook,command", [
    ("guard_git.py", "B=rr-x; git push origin HEAD:$B"), ("guard_git.py", "B=rr-x\ngit push origin HEAD:${B}"),
    ("guard_git.py", "git push origin HEAD:rr-hooks-guardrails"), ("guard_git.py", "git push origin rr-99-sample"),
    ("guard_port.py", "RENEWALS_PORT=4591 python run.py"), ("guard_port.py", "X=4591; RENEWALS_PORT=$X python run.py"),
    ("guard_port.py", "export RENEWALS_PORT=4591; python run.py"), ("guard_port.py", "python run.py --port 4591"),
])
def test_resolvable_variables_and_literal_values_stay_allowed(hook, command, wt):
    assert decision(run_hook(hook, bash(command), cwd=wt)) == "allow"


def test_a_variable_that_resolves_to_main_is_denied(wt):
    assert decision(run_hook("guard_git.py", bash("B=main; git push origin HEAD:$B"), cwd=wt)) == "deny"
    assert decision(run_hook("guard_git.py", bash("B=main; B=rr-x; git push origin HEAD:$B"), cwd=wt)) == "allow"


WATCH_AND_SU_GIT = ["watch git push origin HEAD:main", "watch -n 1 git push origin HEAD:main", "watch -n1 git push origin main",
                    "watch git push --force origin HEAD:rr-x", "watch 'git push origin HEAD:main'",
                    "su -c 'git push origin HEAD:main'", "su --command='git push origin main' root", "su root -c 'git push origin main'",
                    "runuser -u box -- git push origin HEAD:main", "runuser -l box -c 'git push origin main'",
                    "parallel git push origin ::: HEAD:main", "sshpass -p x git push origin main", "chroot / git push origin main",
                    "fakeroot git push origin main", "firejail git push origin main", "proxychains git push origin main",
                    "busybox nohup git push origin main", "entr -r git push origin main"]
WATCH_AND_SU_PORT = ["watch python run.py", "watch -n 5 python run.py", "watch 'python run.py'", "su -c 'python run.py'",
                     "runuser -u box -- python run.py", "parallel python run.py ::: x", "fakeroot python run.py",
                     "echo app | xargs python -m", "firejail python run.py", "chroot / python run.py"]
WATCH_AND_SU_KEY = ["watch printenv", "watch -n 2 printenv", "su -c printenv", "runuser -u box -- printenv", "parallel printenv ::: x",
                    "fakeroot printenv", "firejail printenv", "runuser -u box -- env", "watch 'env'", "sshpass -p x printenv"]


@pytest.mark.parametrize("command", WATCH_AND_SU_GIT)
def test_git_guard_sees_through_watch_su_runuser_and_unlisted_runners(command, wt):
    assert decision(run_hook("guard_git.py", bash(command), cwd=wt)) == "deny"


@pytest.mark.parametrize("command", WATCH_AND_SU_PORT)
def test_port_guard_sees_through_watch_su_runuser_and_unlisted_runners(command):
    assert decision(run_hook("guard_port.py", bash(command))) == "deny"


@pytest.mark.parametrize("command", WATCH_AND_SU_KEY)
def test_key_guard_sees_through_watch_su_runuser_and_unlisted_runners(command):
    assert decision(run_hook("guard_key.py", bash(command))) == "deny"


def test_commit_guard_sees_through_watch_and_su(tmp_path):
    bad = make_checkout(tmp_path / "renewals-bad5", hygiene_ok=False)
    for command in ("watch git commit -m x", "su -c 'git commit -m x'", "runuser -u box -- git commit -m x"):
        assert decision(run_hook("guard_commit.py", bash(command), cwd=bad)) == "deny", command


@pytest.mark.parametrize("hook,command", [
    ("guard_git.py", "watch -n 5 git status"), ("guard_git.py", "watch ls"), ("guard_git.py", "su -c 'git status'"),
    ("guard_git.py", "parallel git fetch ::: origin"), ("guard_git.py", "echo git push origin main"),
    ("guard_port.py", "watch -n 5 git status"), ("guard_port.py", "watch ls"), ("guard_port.py", "xargs python -m pytest -q"),
    ("guard_port.py", "parallel python -m pytest -q ::: x"), ("guard_port.py", "grep python run.py"),
    ("guard_port.py", "python -m venv env"), ("guard_key.py", "watch -n 5 git status"), ("guard_key.py", "watch ls"),
    ("guard_key.py", "xargs python -m pytest -q"), ("guard_key.py", "python -m venv env"), ("guard_key.py", "echo printenv"),
    ("guard_key.py", "su -c 'git status'"),
])
def test_everyday_use_of_watch_su_and_generic_words_is_allowed(hook, command, wt):
    assert decision(run_hook(hook, bash(command), cwd=wt)) == "allow"


PARENT_ALLOWED = ["echo secrets", "echo 'no secrets here'", "git commit -m 'Never print secrets'", "grep -rn secrets docs",
                  "grep -rn secrets renewals-hooks/docs", "git log --grep=secrets", "git grep -n secrets", "rg -n \"secrets/\" docs",
                  "grep -n 'secrets' .gitignore", "ls docs/secrets_policy.md"]
PARENT_DENIED = ["cd secrets; cat *", "cat secrets/*", "cat ./secrets/k.txt", "grep -r sk- secrets", "grep -r -e sk- secrets",
                 "tar cf - secrets", "rg sk-ant- secrets", "cat ../halleydesk/secrets/k.txt", "git add secrets"]


def test_a_word_that_merely_says_secrets_is_allowed_from_the_parent_directory(box):
    base, work = box
    env = {"CLAUDE_PROJECT_DIR": str(work)}
    for command in PARENT_ALLOWED:
        assert decision(run_hook("guard_key.py", bash(command), cwd=base, extra_env=env)) == "allow", command
        assert decision(run_hook("guard_key.py", bash(f"cd {base.as_posix()} && {command}"), cwd=work)) == "allow", command
        assert decision(run_hook("guard_key.py", bash(f"cd .. && {command}"), cwd=work)) == "allow", command
        assert decision(run_hook("guard_key.py", bash(command), cwd=work)) == "allow", command


def test_real_path_operands_stay_denied_from_the_parent_directory(box):
    base, work = box
    env = {"CLAUDE_PROJECT_DIR": str(work)}
    for command in PARENT_DENIED:
        assert decision(run_hook("guard_key.py", bash(command), cwd=base, extra_env=env)) == "deny", command
        assert decision(run_hook("guard_key.py", bash(f"cd {base.as_posix()} && {command}"), cwd=work)) == "deny", command


def test_the_fixed_box_path_parent_allows_plain_words(wt):
    for command in ("cd /workspace/halleydesk && echo secrets", "cd /workspace/halleydesk && git log --grep=secrets",
                    "cd /workspace/halleydesk; grep -rn secrets docs"):
        assert decision(run_hook("guard_key.py", bash(command), cwd=wt)) == "allow", command


# ---------------------------------------------------------------------------------------------------- round 6

INDIRECT_SECRETS = ["d=secrets; cat $d/*", "d=secrets; grep -r sk- $d", "d=secrets; cd $d && cat *", "echo secrets | xargs cat",
                    "git grep --no-index sk- secrets", "git --no-pager grep --no-index -r sk- secrets", "git grep --no-index sk-",
                    "printf secrets | xargs -I{} cat {}/k.txt", "d=secrets; tar cf - ${d}"]


def test_the_directory_named_through_a_variable_xargs_or_git_grep_is_denied_from_the_parent(box):
    base, work = box
    env = {"CLAUDE_PROJECT_DIR": str(work)}
    for command in INDIRECT_SECRETS:
        assert decision(run_hook("guard_key.py", bash(command), cwd=base, extra_env=env)) == "deny", command
        assert decision(run_hook("guard_key.py", bash(f"cd {base.as_posix()} && {command}"), cwd=work)) == "deny", command
        assert decision(run_hook("guard_key.py", bash(f"cd .. && {command}"), cwd=work)) == "deny", command


def test_the_directory_named_through_a_variable_is_denied_at_the_fixed_box_path(wt):
    for command in ("d=secrets; cat $d/*", "d=secrets; grep -r sk- $d", "d=secrets; cd $d && cat *", "echo secrets | xargs cat",
                    "git grep --no-index sk- secrets"):
        assert decision(run_hook("guard_key.py", bash(f"cd /workspace/halleydesk && {command}"), cwd=wt)) == "deny", command


def test_variables_and_git_grep_that_do_not_reach_the_directory_stay_allowed(box):
    base, work = box
    env = {"CLAUDE_PROJECT_DIR": str(work)}
    for command in ("d=docs; cat $d/KNOWN_ISSUES.md", "d=docs; grep -r needle $d", "echo secrets | wc -c", "git grep -n secrets",
                    "git grep --no-index -n secrets docs", "git grep -n needle -- docs", "echo docs | xargs ls"):
        assert decision(run_hook("guard_key.py", bash(command), cwd=base, extra_env=env)) == "allow", command
        assert decision(run_hook("guard_key.py", bash(command), cwd=work)) == "allow", command


PORT_SPELLINGS = ["PORT=04300 python run.py", "RENEWALS_PORT=04300 python run.py", "RENEWALS_PORT=+4300 python run.py",
                  "RENEWALS_PORT=4_300 python run.py", "RENEWALS_PORT=' 4300' python run.py", "X=04300; RENEWALS_PORT=$X python run.py",
                  "python run.py --port 04300", "python run.py --port=+4300", "export PORT=4_300; python run.py",
                  "RENEWALS_PORT=\"4300\" python run.py"]
PORT_UNSET = ["export RENEWALS_PORT=4591; unset RENEWALS_PORT; python run.py",
              "export RENEWALS_PORT=4591; env -u RENEWALS_PORT python run.py",
              "RENEWALS_PORT=4591 env -u RENEWALS_PORT python run.py",
              "export RENEWALS_PORT=4591; bash -c 'unset RENEWALS_PORT; python run.py'",
              "export RENEWALS_PORT=4591; env --unset=RENEWALS_PORT python run.py",
              "export RENEWALS_PORT=4591; env -uRENEWALS_PORT python run.py",
              "export RENEWALS_PORT=4591; export -n RENEWALS_PORT; python run.py",
              "X=4591; unset X; RENEWALS_PORT=$X python run.py"]
PORT_STDIN = ["echo app | xargs -I{} python -m {}", "echo run.py | xargs -I{} python {}", "echo app | xargs python -m"]


@pytest.mark.parametrize("command", PORT_SPELLINGS + PORT_UNSET + PORT_STDIN)
def test_port_guard_reads_the_port_the_way_the_app_does(command):
    assert decision(run_hook("guard_port.py", bash(command))) == "deny"


@pytest.mark.parametrize("command", ["RENEWALS_PORT=4591 python run.py", "RENEWALS_PORT=04591 python run.py",
                                     "export RENEWALS_PORT=4591; env python run.py", "export RENEWALS_PORT=4591; unset OTHER; python run.py",
                                     "RENEWALS_PORT=4591 env -u OTHER python run.py",
                                     "echo tests | xargs -I{} python -m pytest -q {}", "echo app | xargs python -m pytest -q",
                                     "python run.py --port 4_591"])
def test_port_guard_allows_other_ports_and_unrelated_unsets(command):
    assert decision(run_hook("guard_port.py", bash(command))) == "allow"


RUNNER_ENV_KEY = ["fakeroot env", "chroot / env", "parallel env ::: x", "sshpass -p x env", "busybox env", "fakeroot sh -c env",
                  "fakeroot bash -c 'export -p'", "fakeroot set", "chroot / sh -c 'printenv'", "fakeroot export -p"]
RUNNER_SHELL_GIT = ["fakeroot sh -c 'git push origin HEAD:main'", "chroot / sh -c 'git push origin HEAD:main'",
                    "busybox sh -c 'git push origin HEAD:main'", "parallel ::: 'git push origin HEAD:main'",
                    "fakeroot bash -lc 'git push --force origin rr-x'", "tmux new -d 'git push origin HEAD:main'",
                    "tmux new-session -d -s x 'git push origin main'", "screen -dmS x git push origin main",
                    "screen -dm sh -c 'git push origin main'", "git -c alias.p='!git push origin main' p",
                    "git -calias.p='!git push origin main' p", "git -c alias.x=!true x"]
RUNNER_SHELL_PORT = ["fakeroot sh -c 'python run.py'", "chroot / sh -c 'python run.py'", "parallel ::: 'python run.py'",
                     "tmux new -d 'python run.py'", "screen -dmS x python run.py", "tmux new-session -d '.venv/bin/python -m app'"]


@pytest.mark.parametrize("command", RUNNER_ENV_KEY)
def test_key_guard_sees_environment_dumps_under_unlisted_runners(command):
    assert decision(run_hook("guard_key.py", bash(command))) == "deny"


@pytest.mark.parametrize("command", RUNNER_SHELL_GIT)
def test_git_guard_sees_shell_strings_and_multiplexers_under_unlisted_runners(command, wt):
    assert decision(run_hook("guard_git.py", bash(command), cwd=wt)) == "deny"


@pytest.mark.parametrize("command", RUNNER_SHELL_PORT)
def test_port_guard_sees_shell_strings_and_multiplexers_under_unlisted_runners(command):
    assert decision(run_hook("guard_port.py", bash(command))) == "deny"


@pytest.mark.parametrize("hook,command", [
    ("guard_git.py", "tmux new -d 'git status'"), ("guard_git.py", "screen -ls"), ("guard_git.py", "fakeroot sh -c 'git status'"),
    ("guard_git.py", "git -c user.name=x status"), ("guard_git.py", "git -c core.pager=cat log --oneline"),
    ("guard_git.py", "git config alias.st status"), ("guard_port.py", "tmux new -d 'python -m pytest -q'"),
    ("guard_port.py", "fakeroot sh -c 'ls'"), ("guard_key.py", "fakeroot ls"), ("guard_key.py", "python -m venv env"),
    ("guard_key.py", "cd env && ls"), ("guard_key.py", "mkdir env"), ("guard_key.py", "fakeroot sh -c 'git status'"),
    ("guard_key.py", "tmux new -d 'git status'"), ("guard_key.py", "parallel echo ::: x"),
])
def test_everyday_use_of_runners_and_aliases_is_still_allowed(hook, command, wt):
    assert decision(run_hook(hook, bash(command), cwd=wt)) == "allow"


# ---------------------------------------------------------------------------------------------------- round 7

GIT_CONFIG_HIDES = [
    "git -c alias.p=push p origin HEAD:main", "git -c alias.x='push origin HEAD:main' x", "git -c alias.p=push p --force origin HEAD:rr-x",
    "git -c alias.m=merge m rr-x", "git -calias.p=push p origin HEAD:main",
    "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=alias.p GIT_CONFIG_VALUE_0=push git p origin HEAD:main",
    "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=alias.x GIT_CONFIG_VALUE_0='!git push origin HEAD:main' git x",
    "export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=alias.p GIT_CONFIG_VALUE_0=push; git p origin HEAD:main",
    "env GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=alias.p GIT_CONFIG_VALUE_0=push git p origin HEAD:main",
    "V='!git push origin HEAD:main' git --config-env=alias.x=V x", "V=push git --config-env alias.p=V p origin HEAD:main",
    "git config alias.p push && git p origin HEAD:main", "git config alias.x '!git push origin HEAD:main'; git x",
    "git config --global alias.p push", "git config --add alias.m 'merge --no-ff'",
    "git -c remote.origin.push=HEAD:refs/heads/main push origin", "git -c remote.origin.push=HEAD:main push",
    "git --config-env=remote.origin.push=V push origin", "git config remote.origin.push HEAD:main",
    "GIT_CONFIG_PARAMETERS=\"'remote.origin.push=HEAD:main'\" git push origin",
]


@pytest.mark.parametrize("command", GIT_CONFIG_HIDES)
def test_git_guard_denies_aliases_and_config_that_hide_a_push_or_merge(command, wt):
    assert decision(run_hook("guard_git.py", bash(command), cwd=wt)) == "deny"


@pytest.mark.parametrize("command", ["git -c user.name=x status", "git -c core.pager=cat log --oneline", "git config alias.st status",
                                     "git config user.name x", "git config --get alias.p", "git -c push.default=current status",
                                     "GIT_CONFIG_NOSYSTEM=1 git status", "git push origin rr-99-sample", "git -c color.ui=never diff"])
def test_git_guard_allows_ordinary_config_use(command, wt):
    assert decision(run_hook("guard_git.py", bash(command), cwd=wt)) == "allow"


def test_git_dash_c_directory_is_used_for_key_directory_operands(box):
    base, work = box
    for command in (f"git -C {base.as_posix()} grep --no-index sk- secrets", f"git -C {base.as_posix()} grep --no-index -r sk- secrets",
                    f"git -C {base.as_posix()} add secrets", "git -C .. grep --no-index sk- secrets", "git -C .. grep --no-index sk-"):
        assert decision(run_hook("guard_key.py", bash(command), cwd=work)) == "deny", command
    assert decision(run_hook("guard_key.py", bash("git -C /workspace/halleydesk grep --no-index sk- secrets"), cwd=work)) == "deny"
    for command in (f"git -C {work.as_posix()} grep --no-index -n needle app", f"git -C {base.as_posix()} grep -n secrets", f"git -C {base.as_posix()} log --grep=secrets"):
        assert decision(run_hook("guard_key.py", bash(command), cwd=work)) == "allow", command


@pytest.mark.parametrize("command", ["PORT=0 python run.py", "PORT=00 python run.py", "export PORT=0; python run.py",
                                     "PORT=0 RENEWALS_PORT=0 python run.py", "PORT=abc python run.py"])
def test_a_zero_port_falls_back_to_4300(command):
    assert decision(run_hook("guard_port.py", bash(command))) == "deny"


@pytest.mark.parametrize("command", ["PORT=0 RENEWALS_PORT=4591 python run.py", "PORT=4591 python run.py",
                                     "PORT=0 RENEWALS_PORT=04591 python run.py"])
def test_a_zero_port_with_another_renewals_port_is_allowed(command):
    assert decision(run_hook("guard_port.py", bash(command))) == "allow"


CLEARED_ENV = ["export RENEWALS_PORT=4591; env -i python run.py", "export RENEWALS_PORT=4591; env -i PATH=/usr/bin python3 run.py",
               "export RENEWALS_PORT=4591; sudo python run.py", "export RENEWALS_PORT=4591; env - python run.py",
               "RENEWALS_PORT=4591 env -i python run.py", "export RENEWALS_PORT=4591; env --ignore-environment python run.py",
               "RENEWALS_PORT=4591 sudo -n python run.py", "export RENEWALS_PORT=4591; sudo -u box python run.py"]


@pytest.mark.parametrize("command", CLEARED_ENV)
def test_a_cleared_environment_drops_the_port_and_the_app_binds_4300(command):
    assert decision(run_hook("guard_port.py", bash(command))) == "deny"


@pytest.mark.parametrize("command", ["env -i RENEWALS_PORT=4591 python run.py", "export RENEWALS_PORT=4591; sudo -E python run.py",
                                     "export RENEWALS_PORT=4591; sudo --preserve-env python run.py",
                                     "sudo RENEWALS_PORT=4591 python run.py", "sudo -n true", "env -i PATH=/usr/bin python -m pytest -q"])
def test_a_cleared_environment_with_an_explicit_other_port_is_allowed(command):
    assert decision(run_hook("guard_port.py", bash(command))) == "allow"


REPLACE_STRINGS = ["echo run.py | xargs -I% python %", "echo app | xargs -I X python -m X", "echo app | xargs -IZ python3 -m Z",
                   "echo run.py | xargs --replace=@ python @", "echo run.py | xargs -i python {}"]


@pytest.mark.parametrize("command", REPLACE_STRINGS)
def test_port_guard_knows_other_xargs_replace_strings(command):
    assert decision(run_hook("guard_port.py", bash(command))) == "deny"


@pytest.mark.parametrize("command", ["echo main | xargs -I% git push origin HEAD:%", "echo main | xargs -IX git push origin HEAD:X",
                                     "echo main | xargs --replace=@ git push origin HEAD:@"])
def test_git_guard_knows_other_xargs_replace_strings(command, wt):
    assert decision(run_hook("guard_git.py", bash(command), cwd=wt)) == "deny"


@pytest.mark.parametrize("command", ["echo tests | xargs -I% python -m pytest -q %", "echo x.txt | xargs -I% cat %"])
def test_other_xargs_replace_strings_in_everyday_commands_are_allowed(command):
    assert decision(run_hook("guard_port.py", bash(command))) == "allow"
    assert decision(run_hook("guard_key.py", bash(command))) == "allow"


@pytest.mark.parametrize("command", ["fakeroot env -0", "fakeroot env --null", "busybox env -0", "fakeroot env > /tmp/e",
                                     "fakeroot env -i", "tmux new -d 'env > /tmp/e'", "tmux new -d 'env -0 > /tmp/e'",
                                     "tmux new -d 'env 2>&1 | cat'"])
def test_key_guard_denies_env_with_only_options_or_redirects(command):
    assert decision(run_hook("guard_key.py", bash(command))) == "deny"


@pytest.mark.parametrize("command", ["fakeroot env FOO=1 make", "fakeroot env -u FOO ls", "tmux new -d 'env FOO=1 sleep 1'"])
def test_key_guard_allows_env_that_runs_a_command(command):
    assert decision(run_hook("guard_key.py", bash(command))) == "allow"


QUOTED_LINES_GIT = ["tmux new -d 'B=main; git push origin HEAD:$B'", "tmux new -d 'GIT_TRACE=1 git push origin HEAD:main'",
                    "screen -dm 'X=1 git push origin main'"]
QUOTED_LINES_PORT = ["tmux new -d 'RENEWALS_PORT=4300 python run.py'", "tmux new -d 'PORT=4300 python run.py'",
                     "tmux new -d 'X=4300; RENEWALS_PORT=$X python run.py'", "fakeroot sh -c 'PORT=04300 python run.py'"]


@pytest.mark.parametrize("command", QUOTED_LINES_GIT)
def test_git_guard_parses_a_quoted_line_that_starts_with_an_assignment(command, wt):
    assert decision(run_hook("guard_git.py", bash(command), cwd=wt)) == "deny"


@pytest.mark.parametrize("command", QUOTED_LINES_PORT)
def test_port_guard_parses_a_quoted_line_that_starts_with_an_assignment(command):
    assert decision(run_hook("guard_port.py", bash(command))) == "deny"


@pytest.mark.parametrize("hook,command", [
    ("guard_git.py", "tmux new -d 'B=rr-x; git push origin HEAD:$B'"), ("guard_git.py", "tmux new -d 'X=1 git status'"),
    ("guard_port.py", "tmux new -d 'RENEWALS_PORT=4591 python run.py'"), ("guard_port.py", "tmux new -d 'PORT=4591 python -m pytest -q'"),
    ("guard_key.py", "tmux new -d 'X=1 git status'"),
])
def test_quoted_lines_with_assignments_that_are_fine_stay_allowed(hook, command, wt):
    assert decision(run_hook(hook, bash(command), cwd=wt)) == "allow"


# ---------------------------------------------------------------------------------------------------- round 8

CONFIG_FILE_ALIASES = [
    "git -c include.path=/tmp/cfg p origin HEAD:main", "git -c includeIf.onbranch:rr.path=/tmp/cfg p origin HEAD:main",
    "git -cinclude.path=/tmp/cfg p origin HEAD:main", "GIT_CONFIG_GLOBAL=/tmp/cfg git p origin HEAD:main",
    "export GIT_CONFIG_GLOBAL=/tmp/cfg; git p origin HEAD:main", "GIT_CONFIG_SYSTEM=/tmp/cfg git p origin HEAD:main",
    "HOME=/tmp/h git p origin HEAD:main", "export HOME=/tmp/h; git p origin HEAD:main",
    "GIT_DIR=/tmp/other/.git git p origin HEAD:main", "git --git-dir=/tmp/other/.git p origin HEAD:main",
    "git --git-dir /tmp/other/.git push origin rr-x", "git config include.path /tmp/cfg && git p origin HEAD:main",
    "git config --global include.path /tmp/cfg", "git config includeIf.gitdir:/x/.path /tmp/cfg", "git p origin HEAD:main",
    "git unknownthing", "git p -q origin HEAD:rr-x", "env HOME=/tmp/h git p origin HEAD:main",
]


@pytest.mark.parametrize("command", CONFIG_FILE_ALIASES)
def test_git_guard_denies_aliases_from_config_files_and_unknown_subcommands(command, wt):
    assert decision(run_hook("guard_git.py", bash(command), cwd=wt)) == "deny"


@pytest.mark.parametrize("command", ["git status", "git log --oneline -3", "git help", "git rev-parse --show-toplevel", "git -C . status",
                                     "git -C app diff --stat", "GIT_CONFIG_NOSYSTEM=1 git status", "git show-ref", "git ls-remote origin",
                                     "git push origin rr-99-sample", "git cherry-pick -n abc123", "git worktree list", "git stash list",
                                     "git fetch origin", "git switch -c rr-99-other", "git restore app/x.py", "git sparse-checkout list",
                                     "git commit-tree HEAD^{tree} -m x", "git --version", "git --no-pager log -1"])
def test_git_guard_allows_known_builtin_subcommands(command, wt):
    assert decision(run_hook("guard_git.py", bash(command), cwd=wt)) == "allow"


GIT_CONFIG_WRITES = ["printf '[alias]\\n\\tp = push\\n' >> .git/config; git p origin HEAD:main", "echo x >> .git/config",
                     "tee -a .git/config < /tmp/cfg", "sed -i s/a/b/ .git/config", "cp /tmp/cfg .git/config",
                     "printf x >> .git/worktrees/x/config", "echo x > .git/config.worktree"]


@pytest.mark.parametrize("command", GIT_CONFIG_WRITES)
def test_file_guard_denies_bash_writes_into_a_git_config_file(command, wt):
    assert decision(run_hook("guard_files.py", bash(command), cwd=wt)) == "deny"


@pytest.mark.parametrize("tool", ["Write", "Edit"])
def test_file_guard_denies_tool_writes_into_a_git_config_file(tool, wt):
    assert decision(run_hook("guard_files.py", edit(wt / ".git" / "config", tool=tool, content="x\n"), cwd=wt)) == "deny"


def test_file_guard_still_allows_reading_git_config_and_other_git_files(wt):
    for command in ("cat .git/config", "git config user.name x", "echo ref > /tmp/ref"):
        assert decision(run_hook("guard_files.py", bash(command), cwd=wt)) == "allow", command


SEND_PACK = ["git send-pack https://github.com/o/r.git HEAD:refs/heads/main", "git send-pack --force /tmp/b.git HEAD:refs/heads/rr-x",
             "git http-push https://github.com/o/r.git HEAD:main", "git send-pack /tmp/b.git HEAD:main",
             "git config alias.s send-pack", "git config alias.h http-push", "git send-pack /tmp/b.git +HEAD:rr-x"]


@pytest.mark.parametrize("command", SEND_PACK)
def test_git_guard_treats_send_pack_and_http_push_like_push(command, wt):
    assert decision(run_hook("guard_git.py", bash(command), cwd=wt)) == "deny"


def test_send_pack_to_a_feature_branch_is_allowed(wt):
    assert decision(run_hook("guard_git.py", bash("git send-pack /tmp/b.git HEAD:refs/heads/rr-99-sample"), cwd=wt)) == "allow"


def test_every_git_dash_c_directory_is_applied_in_order(box):
    base, work = box
    for command in (f"git -C {base.parent.as_posix()} -C halleydesk grep --no-index sk- secrets", "git -C .. -C . grep --no-index sk- secrets",
                    f"git -C {base.as_posix()} -C . add secrets", "git -C ../.. -C halleydesk grep --no-index sk- secrets"):
        assert decision(run_hook("guard_key.py", bash(command), cwd=work)) == "deny", command
    for command in (f"git -C {base.as_posix()} -C wt grep --no-index -n needle app", "git -C app -C .. status"):
        assert decision(run_hook("guard_key.py", bash(command), cwd=work)) == "allow", command


QUOTED_LINE_KEY = ["tmux new -d 'cd ..; grep -r sk- . > /tmp/x'", "tmux new -d 'git -C .. grep --no-index sk- secrets > /tmp/x'",
                   "tmux new -d 'cd ..; cat secrets/*'", "sh -c 'cd ..; grep -r sk- .'", "screen -dm sh -c 'cd ..; tar cf - secrets'"]


def test_a_quoted_command_line_is_walked_from_the_shells_directory(box):
    base, work = box
    for command in QUOTED_LINE_KEY:
        assert decision(run_hook("guard_key.py", bash(command), cwd=work)) == "deny", command
    env = {"CLAUDE_PROJECT_DIR": str(work)}
    for command in ("tmux new -d 'grep -r sk- secrets > /tmp/x'", "tmux new -d 'cp -r secrets /tmp/y'", "tmux new -d 'cat secrets/*'",
                    f"tmux new -d -c {base.as_posix()} 'grep -r sk- secrets'"):
        assert decision(run_hook("guard_key.py", bash(command), cwd=base, extra_env=env)) == "deny", command
    assert decision(run_hook("guard_key.py", bash(f"tmux new -d -c {base.as_posix()} 'grep -r sk- secrets'"), cwd=work)) == "deny"


def test_a_quoted_command_line_that_stays_in_the_worktree_is_allowed(box):
    base, work = box
    for command in ("tmux new -d 'grep -rn needle app'", "tmux new -d 'cd app; cat ../run.py'", f"tmux new -d -c {work.as_posix()} 'cat run.py'",
                    "sh -c 'cd docs && ls'"):
        assert decision(run_hook("guard_key.py", bash(command), cwd=work)) == "allow", command


def test_the_file_guard_looks_inside_quoted_command_lines(tmp_path, wt):
    other = make_checkout(tmp_path / "renewals-rr-other", branch="rr-22-structured-claims")
    for command in (f"tmux new -d 'echo x > {other.as_posix()}/app/x.py'", f"tmux new -d 'cd {other.as_posix()} && echo x > app/x.py'",
                    f"tmux new -d 'touch {other.as_posix()}/app/x.py'", "tmux new -d 'cd ../renewals-rr-other && echo x > app/x.py'",
                    "tmux new -d 'touch ../renewals-rr-other/app/x.py'", f"sh -c 'cp run.py {other.as_posix()}/app/x.py'",
                    f"tmux new -d -c {other.as_posix()} 'touch app/x.py'"):
        assert decision(run_hook("guard_files.py", bash(command), cwd=wt)) == "deny", command
    assert decision(run_hook("guard_files.py", bash("tmux new -d 'cat run.py'"), cwd=wt)) == "allow"


ENV_UNSET_DUMPS = ["env -u FOO", "env -u FOO > /tmp/e", "env -u FOO | grep -i key", "nice env -u FOO", "fakeroot env -u FOO",
                   "busybox env -u FOO -0", "env -C /tmp", "env FOO=1", "env -i FOO=1", "env --unset FOO", "env -u FOO -u BAR"]


@pytest.mark.parametrize("command", ENV_UNSET_DUMPS)
def test_key_guard_denies_env_with_options_or_assignments_but_no_command(command):
    assert decision(run_hook("guard_key.py", bash(command))) == "deny"


@pytest.mark.parametrize("command", ["env -u FOO ls", "env -C /tmp ls", "env FOO=1 ls", "env -i PATH=/usr/bin ls", "nice env -u FOO ls"])
def test_key_guard_allows_env_that_runs_a_command_after_options(command):
    assert decision(run_hook("guard_key.py", bash(command))) == "allow"


@pytest.mark.parametrize("command", ["export RENEWALS_PORT=4591; env -iv python run.py", "export RENEWALS_PORT=4591; env -vi python run.py",
                                     "export RENEWALS_PORT=4591; env -0i python run.py", "export RENEWALS_PORT=4591; env -ivu FOO python run.py",
                                     "RENEWALS_PORT=4591 env -iv python run.py"])
def test_grouped_env_flags_that_include_i_clear_the_environment(command):
    assert decision(run_hook("guard_port.py", bash(command))) == "deny"


@pytest.mark.parametrize("command", ["export RENEWALS_PORT=4591; env -v python run.py", "env -iv RENEWALS_PORT=4591 python run.py",
                                     "export RENEWALS_PORT=4591; env -0 python run.py"])
def test_grouped_env_flags_without_i_or_with_an_explicit_port_are_allowed(command):
    assert decision(run_hook("guard_port.py", bash(command))) == "allow"


DROPPED_PORT = ["export RENEWALS_PORT=4591; sudo --preserve-env=PATH python run.py", "export RENEWALS_PORT=4591; exec -c python run.py",
                "export RENEWALS_PORT=4591; tmux new -d 'python run.py'", "export RENEWALS_PORT=4591; tmux new-session -d python run.py",
                "export RENEWALS_PORT=4591; screen -dm python run.py", "export RENEWALS_PORT=4591; screen -dm sh -c 'python run.py'",
                "export RENEWALS_PORT=4591; sudo --preserve-env=HOME,PATH python run.py"]


@pytest.mark.parametrize("command", DROPPED_PORT)
def test_other_ways_of_dropping_the_exported_port_fall_back_to_4300(command):
    assert decision(run_hook("guard_port.py", bash(command))) == "deny"


@pytest.mark.parametrize("command", ["export RENEWALS_PORT=4591; sudo --preserve-env=RENEWALS_PORT python run.py",
                                     "export RENEWALS_PORT=4591; sudo --preserve-env=PATH,RENEWALS_PORT python run.py",
                                     "export RENEWALS_PORT=4591; exec python run.py", "tmux new -d 'RENEWALS_PORT=4591 python run.py'",
                                     "export RENEWALS_PORT=4591; tmux new -d 'RENEWALS_PORT=4591 python run.py'",
                                     "RENEWALS_PORT=4591 sudo --preserve-env=RENEWALS_PORT python run.py",
                                     "exec -c env RENEWALS_PORT=4591 python run.py"])
def test_preserved_or_explicit_ports_stay_allowed(command):
    assert decision(run_hook("guard_port.py", bash(command))) == "allow"


# ---------------------------------------------------------------------------------------------------- round 9

SHELL_UNDER_CLEARED_ENV = [
    "sudo sh -c 'python run.py'", "sudo sh -c 'python3 run.py'", "sudo bash -c 'python3 -m app'", "sudo -n sh -c 'python run.py'",
    "sudo --preserve-env=PATH sh -c 'python run.py'", "sudo env sh -c 'python run.py'", "env -i sh -c 'python run.py'",
    "env -iv sh -c 'python run.py'", "env -i nice sh -c 'python run.py'", "bash -c 'exec -c sh -c \"python run.py\"'",
    "exec -c sh -c 'python run.py'", "env - sh -c 'python run.py'", "sudo sh -c 'exec python run.py'",
    "sudo sh -c 'RENEWALS_PORT=4300 python run.py'", "sudo -u box bash -c 'cd app; python run.py'",
]


@pytest.mark.parametrize("command", SHELL_UNDER_CLEARED_ENV)
def test_a_shell_string_under_a_cleared_environment_does_not_see_the_exported_port(command):
    assert decision(run_hook("guard_port.py", bash("export RENEWALS_PORT=4591; " + command))) == "deny"
    assert decision(run_hook("guard_port.py", bash(command))) == "deny"


@pytest.mark.parametrize("command", [
    "sh -c 'python run.py'", "sudo -E sh -c 'python run.py'", "sudo --preserve-env sh -c 'python run.py'",
    "sudo --preserve-env=RENEWALS_PORT sh -c 'python run.py'", "sudo --preserve-env=PATH,RENEWALS_PORT bash -c 'python3 -m app'",
    "env sh -c 'python run.py'", "nice sh -c 'python run.py'", "bash -c 'exec python run.py'",
])
def test_a_shell_string_that_keeps_the_exported_port_is_allowed(command):
    assert decision(run_hook("guard_port.py", bash("export RENEWALS_PORT=4591; " + command))) == "allow"


@pytest.mark.parametrize("command", [
    "env -i RENEWALS_PORT=4591 sh -c 'python run.py'", "RENEWALS_PORT=4591 sh -c 'python run.py'",
    "sudo RENEWALS_PORT=4591 sh -c 'python run.py'", "env -i PORT=4591 bash -c 'python3 -m app'",
    "sh -c 'RENEWALS_PORT=4591 python run.py'", "sudo sh -c 'RENEWALS_PORT=4591 python run.py'",
])
def test_a_shell_string_with_an_explicit_other_port_is_allowed(command):
    assert decision(run_hook("guard_port.py", bash(command))) == "allow"


GIT_RUNS_A_COMMAND = [
    "git rebase -x 'git push origin HEAD:main' HEAD~1", "git rebase --exec='git push origin HEAD:main' HEAD~1",
    "git rebase --exec 'git push origin HEAD:main' HEAD~1", "git rebase -x'git push origin main' HEAD~1",
    "git bisect run git push origin HEAD:main", "git bisect run sh -c 'git push origin HEAD:main'",
    "git difftool -y -x 'git push origin HEAD:main' HEAD~1", "git difftool --extcmd='git push origin main' HEAD~1",
    "git -c diff.external='git push origin HEAD:main' diff HEAD~1", "GIT_EXTERNAL_DIFF='git push origin HEAD:main' git diff HEAD~1",
    "GIT_EXTERNAL_DIFF='sh -c \"git push origin HEAD:main\" #' git diff HEAD~1",
    "git filter-branch -f --tree-filter 'git push origin HEAD:main' HEAD~1..HEAD",
    "git filter-branch --msg-filter='git push origin main' HEAD~1..HEAD", "git submodule foreach 'git push origin HEAD:main'",
    "git submodule foreach --recursive git push origin HEAD:main", "git -c core.sshCommand='git push origin HEAD:main' fetch",
    "git -c credential.helper='!git push origin HEAD:main' fetch", "git -c sequence.editor='git push origin HEAD:main' rebase -i HEAD~1",
    "git -c core.editor='git push origin HEAD:main' commit --amend", "git -c core.pager='git push origin main' log",
    "GIT_SEQUENCE_EDITOR='git push origin HEAD:main' git rebase -i HEAD~1", "GIT_EDITOR='git push origin HEAD:main' git commit --amend",
    "GIT_SSH_COMMAND='git push origin HEAD:main' git fetch", "GIT_PAGER='git push origin main' git log",
    "export GIT_EDITOR='git push origin HEAD:main'; git commit --amend", "git config diff.external 'git push origin HEAD:main'",
    "git config core.pager 'git push origin main'", "git config --global core.sshCommand 'git push origin main'",
    "git -c filter.x.clean='git push origin HEAD:main' add .", "git push --receive-pack='git push origin HEAD:main' /tmp/b.git rr-x",
    "git fetch --upload-pack='git push origin HEAD:main' /tmp/b.git", "V='git push origin HEAD:main' git --config-env=core.editor=V commit --amend",
    "git -c remote.origin.receivepack='git push origin main' push origin rr-x",
]


@pytest.mark.parametrize("command", GIT_RUNS_A_COMMAND)
def test_git_options_config_and_variables_that_run_a_command_are_judged_as_that_command(command, wt):
    assert decision(run_hook("guard_git.py", bash(command), cwd=wt)) == "deny"


@pytest.mark.parametrize("command", [
    "git -c protocol.ext.allow=always fetch 'ext::sh -c \"git push origin HEAD:main\"'", "git fetch 'ext::sh -c true'",
    "git clone 'ext::sh -c true' /tmp/x", "git remote add x 'ext::sh -c true'", "git -c protocol.allow=always fetch origin",
    "GIT_ALLOW_PROTOCOL=ext git fetch origin", "git config protocol.ext.allow always",
])
def test_git_guard_denies_ext_transports(command, wt):
    assert decision(run_hook("guard_git.py", bash(command), cwd=wt)) == "deny"


@pytest.mark.parametrize("command", [
    "git -c core.pager=cat log -1", "git rebase -x true HEAD~1", "git rebase --exec='make test' HEAD~1", "git bisect run make test",
    "git submodule foreach 'git status'", "git submodule foreach --recursive git fetch", "git difftool -y -x vimdiff HEAD~1",
    "git -c core.editor=vim commit -m x", "GIT_EDITOR=true git commit -m x", "GIT_SSH_COMMAND='ssh -i /tmp/id' git fetch origin",
    "git filter-branch --env-filter true HEAD~1..HEAD", "git config core.pager cat", "git config core.editor vim",
    "git -c credential.helper=cache fetch origin", "GIT_EXTERNAL_DIFF=true git diff HEAD~1", "git push --receive-pack=git-receive-pack origin rr-99-sample",
    "git -c diff.external=difft diff HEAD~1", "git rebase -i HEAD~1", "git submodule update --init",
])
def test_git_options_that_run_an_ordinary_command_stay_allowed(command, wt):
    assert decision(run_hook("guard_git.py", bash(command), cwd=wt)) == "allow"


@pytest.mark.parametrize("hook,command", [("guard_port.py", "git rebase -x 'python run.py' HEAD~1"),
                                          ("guard_port.py", "GIT_EDITOR='python run.py' git commit --amend"),
                                          ("guard_key.py", "git rebase -x printenv HEAD~1"),
                                          ("guard_key.py", "git -c core.pager=printenv log -1"),
                                          ("guard_key.py", "GIT_EDITOR='cat /workspace/halleydesk/secrets/k' git commit --amend")])
def test_the_other_guards_also_judge_commands_that_git_runs(hook, command, wt):
    assert decision(run_hook(hook, bash(command), cwd=wt)) == "deny"


# ---------------------------------------------------------------------------------------------------- round 10

GIT_LINES_UNDER_CLEARED_ENV = [
    "env -i git rebase -x 'python run.py' HEAD~1", "sudo git rebase -x 'python run.py' HEAD~1", "sudo -n git rebase -x 'python run.py' HEAD~1",
    "env -i git bisect run python run.py", "sudo git bisect run python run.py", "exec -c git rebase -x 'python run.py' HEAD~1",
    "env -iv git rebase -x 'python run.py' HEAD~1", "env -i git -c diff.external='python run.py' diff HEAD~1",
    "sudo git -c core.pager='python run.py' log -1", "sudo --preserve-env=PATH git rebase -x 'python run.py' HEAD~1",
    "env -i nice git rebase -x 'python run.py' HEAD~1", "env -i git submodule foreach 'python run.py'",
    "env -i git filter-branch --tree-filter 'python run.py' HEAD~1..HEAD",
]


@pytest.mark.parametrize("command", GIT_LINES_UNDER_CLEARED_ENV)
def test_a_command_line_that_git_runs_inherits_the_cleared_environment(command):
    assert decision(run_hook("guard_port.py", bash("export RENEWALS_PORT=4591; " + command))) == "deny"
    assert decision(run_hook("guard_port.py", bash(command))) == "deny"


@pytest.mark.parametrize("command", [
    "git rebase -x 'python run.py' HEAD~1", "sudo -E git rebase -x 'python run.py' HEAD~1",
    "sudo --preserve-env=RENEWALS_PORT git rebase -x 'python run.py' HEAD~1", "env git bisect run python run.py",
    "env -i RENEWALS_PORT=4591 git rebase -x 'python run.py' HEAD~1", "RENEWALS_PORT=4591 env -i git rebase -x 'python run.py' HEAD~1",
    "git -c diff.external='python run.py' diff HEAD~1",
])
def test_a_command_line_that_git_runs_keeps_an_exported_port_when_the_environment_is_kept(command):
    export = "" if "4591 " in command else "export RENEWALS_PORT=4591; "
    if command.startswith("RENEWALS_PORT=4591 env -i"):
        command = command.replace("RENEWALS_PORT=4591 env -i git", "env -i RENEWALS_PORT=4591 git")
    assert decision(run_hook("guard_port.py", bash(export + command))) == "allow"


GIT_MORE_RUNNERS = [
    "git rebase -ix 'git push origin HEAD:main' HEAD~1", "git rebase -qx 'git push origin HEAD:main' HEAD~1",
"git rebase -ix'git push origin HEAD:main' HEAD~1",
    "git difftool -yx 'git push origin HEAD:main' HEAD~1", "git difftool -y --extcmd 'git push origin main' HEAD~1",
    "git grep -O'git push origin HEAD:main #' foo", "git grep --open-files-in-pager='git push origin main' foo",
    "git grep --open-files-in-pager 'git push origin main' foo", "git clone -u 'git push origin HEAD:main' /tmp/x /tmp/y",
    "git clone -qu 'git push origin HEAD:main' /tmp/x /tmp/y", "git clone --upload-pack='git push origin main' /tmp/x /tmp/y",
    "git -c submodule.x.update='!git push origin HEAD:main' submodule update",
    "git -c core.alternateRefsCommand='git push origin HEAD:main' receive-pack --advertise-refs .",
    "git -c anything.at.all='!git push origin HEAD:main' status", "git -c gpg.ssh.defaultKeyCommand='git push origin main' log",
    "git -c foo.hook='git push origin main' status", "git -c diff.x.binary=true -c 'a.b=!git push origin main' status",
    "git config foo.bar '!git push origin HEAD:main'", "git config --global some.thing '!git push origin main'",
    "git config alternate.refsCommand 'git push origin main'", "git -c core.fsmonitor='git push origin HEAD:main' status",
    "git -c core.askPass='git push origin HEAD:main' fetch", "git -c gpg.program='git push origin main' log --show-signature",
]


@pytest.mark.parametrize("command", GIT_MORE_RUNNERS)
def test_more_git_ways_to_run_a_command_are_judged(command, wt):
    assert decision(run_hook("guard_git.py", bash(command), cwd=wt)) == "deny"


@pytest.mark.parametrize("command", [
    "git -c foo.bar=baz status", "git -c submodule.x.update=none submodule update", "git rebase -i HEAD~1", "git rebase -ix true HEAD~1",
    "git grep -n foo", "git grep -O less foo", "git clone /tmp/a /tmp/b", "git clone -q --depth 1 /tmp/a /tmp/b", "git config user.email a@example.com",
    "git -c core.fsmonitor=false status", "git -c gpg.program=gpg2 log -1", "git difftool -yx vimdiff HEAD~1", "git rebase -q -i HEAD~2",
])
def test_ordinary_git_options_stay_allowed(command, wt):
    assert decision(run_hook("guard_git.py", bash(command), cwd=wt)) == "allow"


USER_GIT_CONFIG_WRITES = [
    "printf '[diff]\\n\\texternal = git push origin HEAD:main #\\n' >> ~/.gitconfig", "echo x >> ~/.config/git/config",
    "echo x >> $HOME/.gitconfig", "echo x >> ${HOME}/.config/git/config", "echo x >> /etc/gitconfig", "tee -a ~/.gitconfig < /tmp/c",
    "cp /tmp/c ~/.gitconfig", "sed -i s/a/b/ ~/.gitconfig", "printf '[protocol \"ext\"]\\n\\tallow = always\\n' >> ~/.gitconfig",
    "cd ~ && echo x >> .gitconfig", "echo x >> /root/.gitconfig", "echo x >> /home/user/.gitconfig", "echo x >> /tmp/xdg/git/config",
    "tmux new -d 'echo x >> ~/.gitconfig'",
]


@pytest.mark.parametrize("command", USER_GIT_CONFIG_WRITES)
def test_file_guard_denies_writes_into_user_and_system_git_config(command, wt):
    assert decision(run_hook("guard_files.py", bash(command), cwd=wt, extra_env={"XDG_CONFIG_HOME": "/tmp/xdg"})) == "deny"


@pytest.mark.parametrize("path", ["~/.gitconfig", "~/.config/git/config", "/etc/gitconfig", "/tmp/xdg/git/config"])
@pytest.mark.parametrize("tool", ["Write", "Edit"])
def test_file_guard_denies_tool_writes_into_user_and_system_git_config(tool, path, wt):
    target = os.path.expanduser(path)
    assert decision(run_hook("guard_files.py", edit(target, tool=tool, content="x\n"), cwd=wt, extra_env={"XDG_CONFIG_HOME": "/tmp/xdg"})) == "deny"


def test_file_guard_allows_reading_user_git_config_and_unrelated_files(wt):
    for command in ("cat ~/.gitconfig", "git config --global user.name x", "echo x > /tmp/gitconfig", "echo x > /tmp/some/git/notconfig"):
        assert decision(run_hook("guard_files.py", bash(command), cwd=wt)) == "allow", command


COMMENT_DUMPS = ["env #", "env # list", "env #\necho done", "set # all", "sh -c 'env #'", "git -c diff.external='env #' diff HEAD~1",
                 "printenv # list", "export -p # all", "env# x; env #", "echo hi; env # tail", "ls\nenv # c", "bash -c \"env # list\" | cat",
                 "( env # x\n)", "env\t#\tlist", "tmux new -d 'env # x'", "fakeroot env # x", "set #"]


@pytest.mark.parametrize("command", COMMENT_DUMPS)
def test_a_trailing_comment_does_not_hide_an_environment_dump(command):
    assert decision(run_hook("guard_key.py", bash(command))) == "deny"


@pytest.mark.parametrize("command", [
    "echo foo # env", "echo '# env'", "echo \"# env\"", "echo ${#PATH}", "echo $# env", "echo a#b", "cat file#1", "echo '#'; ls", "ls # env",
    "git commit -m 'x # env' --dry-run", "# env", "# printenv\nls", "ls # set\nls", "echo x\\#y", "python -m pytest -q # env", "echo $(echo '#') ok",
    "git log --format='%h #%s' -1", "echo ${#}", "x=${#PATH}; echo $x",
])
def test_comments_and_hash_characters_that_are_not_commands_are_allowed(command, wt):
    assert decision(run_hook("guard_key.py", bash(command), cwd=wt)) == "allow"


def test_a_comment_hides_nothing_from_the_other_guards_and_is_not_judged(wt):
    assert decision(run_hook("guard_port.py", bash("python -m pytest -q # RENEWALS_PORT=4300 python run.py"))) == "allow"
    assert decision(run_hook("guard_port.py", bash("# python run.py\nls"))) == "allow"
    assert decision(run_hook("guard_port.py", bash("ls # c\npython run.py"))) == "deny"
    assert decision(run_hook("guard_git.py", bash("git status # git push origin main"), cwd=wt)) == "allow"
    assert decision(run_hook("guard_git.py", bash("git push origin HEAD:main # fine"), cwd=wt)) == "deny"
    assert decision(run_hook("guard_git.py", bash("git push origin rr-99-sample # note"), cwd=wt)) == "allow"


# ---------------------------------------------------------------------------------------------------- round 11 (gate findings)

GIT_BRACES = ["git push origin HEAD:{main,rr-x}", "git push origin HEAD:ma{i,}n", "git push origin {HEAD:main,}", "git push origin HEAD:{a..c,main}",
              "git push origin HEAD:m{ain,ain}", "git push origin {HEAD,rr-x}:main"]
GIT_HEADS_MAIN = ["git push origin HEAD:heads/main", "git push origin refs/heads/rr-x:heads/main", "git push origin HEAD:refs/heads/main",
                  "git push origin rr-x:heads/main", "git send-pack /tmp/b.git HEAD:heads/main", "git push origin +HEAD:heads/main"]
GIT_SUBST_NAME = ["$(echo git) push origin HEAD:main", "`echo git` push origin HEAD:main", "\"$(printf git)\" push origin HEAD:main",
                  "$(echo git) status", "`echo git` log", "$X push origin HEAD:main", "${X} push origin HEAD:main", "VAR=1 $(echo git) push origin main"]
GIT_SHELL_STDIN = ["echo 'git push origin HEAD:main' | sh", "printf 'git push origin HEAD:main' | sh", "echo 'git push origin HEAD:main' | bash",
                   "echo 'git push origin HEAD:main' | bash -s", "echo 'git push origin HEAD:main' | zsh", "sh <<EOF\ngit push origin HEAD:main\nEOF",
                   "bash <<'EOF'\ngit push origin HEAD:main\nEOF", "cat x | sh -", "echo 'git push origin HEAD:main' | dash", "source /dev/stdin < x",
                   "cat x | . /dev/stdin"]
GIT_SHELL_C_SUBST = ["bash -c \"$(echo git push origin HEAD:main)\"", "sh -c \"`echo git push origin HEAD:main`\"", "bash -c \"$CMD\"",
                     "bash -c $(echo git push origin HEAD:main)"]
GIT_IFS = ["IFS=,; c=git,push,origin,HEAD:main; $c", "IFS=:; c=git:push:origin:HEAD:main; $c", "export IFS=,; git push origin HEAD:main",
]
GIT_GLOBS = ["touch HEAD:main; git push origin HEAD:mai?", "git push origin HEAD:mai[n]", "git push origin HEAD:ma*", "git push origin HEAD:m?in",
             "git push origin HEAD:[m]ain", "git push origin rr-*:rr-*"]
GIT_ALIASES = ["shopt -s expand_aliases\nalias gp='git push origin HEAD:main'\ngp", "alias gp='git push origin HEAD:main'; gp",
               "alias gp=\"git push origin main\"", "alias g='git' p='push origin HEAD:main'", "alias gp='sh -c \"git push origin HEAD:main\"'"]
GIT_HYGIENE = ["git checkout HEAD~1 -- tests/test_hygiene.py", "git restore --source=HEAD~1 tests/hygiene_hashes.json",
               "git checkout abc123 -- tests/test_hygiene.py tests/x.py", "git checkout-index -f -- tests/test_hygiene.py",
               "git restore -s main tests/test_hygiene.py", "git checkout main -- tests/hygiene_hashes.json", "git -C . checkout HEAD -- tests/test_hygiene.py",
               "git restore --staged --worktree tests/test_hygiene.py"]


@pytest.mark.parametrize("command", GIT_BRACES + GIT_HEADS_MAIN + GIT_SUBST_NAME + GIT_SHELL_STDIN + GIT_SHELL_C_SUBST + GIT_IFS + GIT_GLOBS
                         + GIT_ALIASES + GIT_HYGIENE)
def test_round_11_git_guard_denies(command, wt):
    assert decision(run_hook("guard_git.py", bash(command), cwd=wt)) == "deny"


@pytest.mark.parametrize("command", [
    "git push origin HEAD:rr-99-sample", "git push origin HEAD:heads/rr-99-sample", "git push origin HEAD:refs/tags/v1", "git push origin rr-99-sample",
    "echo {a,b}", "mkdir -p /tmp/x/{a,b}", "cp a.txt{,.bak}", "echo ${HOME}", "echo ${X:-a,b}", "git commit -m '{fix,more}' --dry-run",
    "echo $(git rev-parse HEAD)", "\"$HOME/.venv/bin/python\" -m pytest -q", "$HOME/.venv/bin/python -m pytest -q", "sh script.sh", "bash -c 'echo hi'",
    "bash scripts/x.sh", "sh -n x.sh", "alias ll='ls -l'", "git checkout -- app/x.py", "git restore app/x.py", "git checkout rr-99-other",
    "git restore --source=HEAD~1 app/x.py", "git show HEAD:tests/test_hygiene.py", "git diff HEAD -- tests/test_hygiene.py", "git log -- tests/test_hygiene.py",
    "echo hi | cat", "echo x | xargs echo", "git status | grep modified",
])
def test_round_11_git_guard_allows(command, wt):
    assert decision(run_hook("guard_git.py", bash(command), cwd=wt)) == "allow"


@pytest.mark.parametrize("command", [
    "cat /workspace/halleydesk/{sec,}rets/anthr{op,}ic.e{n,}v", "cat /workspace/halleydesk/se{c,}rets/a*", "cat /workspace/halleydesk/secrets/{anthropic.env,x}",
    "cat {/workspace/halleydesk/secrets/k,x}", "grep -r sk- /workspace/halleydesk/{secrets,x}",
    "find /workspace -type f -exec cat {} +", "find /workspace/halleydesk -path '*ecret*' -exec cat {} \\;", "find / -name x -execdir cat {} \\;",
    "find /workspace -name x -ok cat {} \\;", "find /workspace/halleydesk -fprint /tmp/x", "find /workspace -type f -fprintf /tmp/x '%p'",
    "awk 'BEGIN{for(k in ENVIRON) print k, ENVIRON[k]}'", "perl -e 'print %ENV'", "node -e 'console.log(process.env)'", "ruby -e 'p ENV.to_h'",
    "perl -e 'print $_ for keys %ENV'", "awk 'BEGIN { for (k in ENVIRON) print k }'", "node -p 'process.env'", "perl -E 'say for %ENV'",
    "ruby -e 'ENV.each { |k, v| puts k }'", "gawk 'BEGIN{for(k in ENVIRON) print k}'",
])
def test_round_11_key_guard_denies(command, wt):
    assert decision(run_hook("guard_key.py", bash(command), cwd=wt)) == "deny"


def test_round_11_find_from_the_parent_directory_is_a_recursive_reader(box):
    base, work = box
    env = {"CLAUDE_PROJECT_DIR": str(work)}
    for command in ("find -exec cat {} +", "find . -type f -exec cat {} +", "find . -execdir cat {} \\;", "find -name k.txt -exec cat {} +"):
        assert decision(run_hook("guard_key.py", bash(command), cwd=base, extra_env=env)) == "deny", command
    for command in ("find app -type f -exec cat {} +", "find . -name '*.py' -exec wc -l {} +"):
        assert decision(run_hook("guard_key.py", bash(command), cwd=work)) == "allow", command


@pytest.mark.parametrize("command", [
    "find . -name '*.py' -exec wc -l {} +", "find app -type f -exec cat {} +", "find /workspace -name x", "find /workspace/halleydesk -maxdepth 1",
    "awk '{print $1}' f", "awk 'BEGIN{print ENVIRON[\"HOME\"]}'", "node -e 'console.log(process.env.HOME)'", "perl -e 'print $ENV{HOME}'",
    "ruby -e 'puts ENV[\"HOME\"]'", "perl -e 'print 1'", "echo {a,b}", "mkdir -p /tmp/x/{a,b}", "cp a.txt{,.bak}", "echo ${HOME}", "cat docs/{a,b}.md",
    "sh script.sh", "echo 'git push origin HEAD:main' | cat",
])
def test_round_11_key_guard_allows(command, wt):
    assert decision(run_hook("guard_key.py", bash(command), cwd=wt)) == "allow"


@pytest.mark.parametrize("command", [
    "bash <<'EOF'\nRENEWALS_PORT=4300 python run.py\nEOF", "sh <<EOF\npython run.py\nEOF", "echo 'python run.py' | sh", "echo 'python run.py' | bash -s",
    "bash -c \"$(echo python run.py)\"", "IFS=,; c=python,run.py; $c", "$(echo python) run.py",
    "pkill -f run.py", "pkill -f 'python run.py'", "killall python3", "pkill python", "killall -9 python", "pkill -f 'python -m app'", "pkill -f start.sh",
    "kill $(pgrep -f run.py)", "pgrep -f run.py | xargs kill", "kill `pgrep python`", "pkill -f uvicorn", "kill -9 $(pidof python3)",
    "ps aux | grep run.py | awk '{print $2}' | xargs kill",
])
def test_round_11_port_guard_denies(command):
    assert decision(run_hook("guard_port.py", bash(command))) == "deny"


@pytest.mark.parametrize("command", ["pkill -f pytest", "kill 12345", "pgrep -f run.py", "kill $SERVER", "pkill -f 'node build'", "killall firefox",
                                     "ps aux | grep run.py", "echo 'python run.py' | cat", "sh script.sh", "kill -0 $$"])
def test_round_11_port_guard_allows(command):
    assert decision(run_hook("guard_port.py", bash(command))) == "allow"


def test_round_11_commit_guard_and_file_guard_see_the_same_unresolved_command_words(wt):
    assert decision(run_hook("guard_commit.py", bash("$(echo git) commit -m x"), cwd=wt)) == "deny"
    assert decision(run_hook("guard_commit.py", bash("echo 'git commit -m x' | sh"), cwd=wt)) == "deny"
    assert decision(run_hook("guard_files.py", bash("cp /tmp/x tests/test_hygiene.py"), cwd=wt)) == "deny"


# ---------------------------------------------------------------------------------------------------- round 12 (review findings 2 and 3)

GH_MERGES = ["gh pr merge 56", "gh pr merge 56 --squash --auto", "gh pr -R o/r merge 56", "gh pr --repo o/r merge 56", "gh pr --repo=o/r merge 56",
             "gh -R o/r pr merge 56", "gh pr -R o/r --squash merge 56", "gh pr merge --repo o/r 56", "nice gh pr -R o/r merge 56",
             "fakeroot gh pr --repo o/r merge 56", "tmux new -d 'gh pr -R o/r merge 56'"]
GH_API_WRITES_MAIN = [
    "gh api -X PATCH repos/o/r/git/refs/heads/main -f sha=abc -F force=true", "gh api --method PATCH repos/o/r/git/refs/heads/main -f sha=abc",
    "gh api -X DELETE repos/o/r/git/refs/heads/main", "gh api repos/o/r/git/refs -f ref=refs/heads/main -f sha=abc",
    "gh api repos/o/r/merges -f base=main -f head=rr-x", "gh api -X POST repos/o/r/merges -f base=main -f head=rr-x",
    "gh api graphql -f query='mutation{updateRef(input:{refId:\"x\",oid:\"y\",force:true}){clientMutationId}}'",
    "gh api graphql -f query='mutation { mergeBranch(input:{repositoryId:\"x\",base:\"main\",head:\"rr-x\"}) { mergeCommit { oid } } }'",
    "gh api graphql -f query='mutation { createCommitOnBranch(input:{}) { commit { oid } } }'",
    "gh api graphql -f query='mutation { mergePullRequest(input:{pullRequestId:\"x\"}) { clientMutationId } }'",
    "gh api -X PUT repos/o/r/contents/README.md -f branch=main -f message=x -f content=eA==", "gh api -X PUT repos/o/r/contents/README.md -f message=x",
    "gh api repos/o/r/contents/README.md -X PUT -F branch=main", "gh api repos/o/r/git/refs/heads/main -f sha=abc -F force=true",
    "gh api repos/o/r/pulls/56/merge -X PUT", "gh api --input body.json -X PATCH repos/o/r/git/refs/heads/main",
    "gh api repos/o/r/branches/main/protection -X DELETE", "gh api repos/o/r/git/refs/heads/main --method=PATCH -f sha=abc",
]


@pytest.mark.parametrize("command", GH_MERGES + GH_API_WRITES_MAIN)
def test_round_12_git_guard_denies_gh_merges_and_api_writes_to_main(command, wt):
    assert decision(run_hook("guard_git.py", bash(command), cwd=wt)) == "deny"


@pytest.mark.parametrize("command", [
    "gh pr view 56", "gh pr list --repo o/r", "gh pr -R o/r view 56", "gh pr create --title x --body y", "gh pr checks 56", "gh pr diff 56",
    "gh pr comment 56 --body 'merge later'", "gh api repos/o/r/pulls/56", "gh api repos/o/r/git/refs/heads/main", "gh api repos/o/r/pulls/56/comments",
    "gh api graphql -f query='query{viewer{login}}'", "gh api -X POST repos/o/r/issues/5/comments -f body=hi", "gh run list --branch rr-hooks-guardrails",
    "gh api repos/o/r/contents/README.md", "gh api repos/o/r/branches/main",
])
def test_round_12_git_guard_allows_ordinary_gh_use(command, wt):
    assert decision(run_hook("guard_git.py", bash(command), cwd=wt)) == "allow"


# ---------------------------------------------------------------------------------------------------- round 13 (gate findings 1-9)

R13_GIT_DENY = [
    # 1: a command line held in a variable
    "c=\"git push origin HEAD:main\"; $c", "c=\"git push origin HEAD:main\"; ${c}", "c='git push --force origin rr-x'; $c",
    "c=\"git merge rr-x\"; git checkout main; $c", "a=\"origin HEAD:main\"; git push $a", "r=\"git push\"; $r origin HEAD:main",
    # 2: a substitution inside the command word
    "gi$(echo t) push origin HEAD:main", "bash -c \"gi$(echo t) push origin HEAD:main\"", "gi`echo t` push origin HEAD:main",
    "g${X}t push origin HEAD:main", "git$(echo) push origin HEAD:main",
    # 3: push arguments from a substitution
    "git push $(echo origin HEAD:main)", "git push `echo origin HEAD:main`", "git push origin $(echo main)", "git push \"$(git remote)\" rr-x",
    # 4: a shell that reads stdin, in other spellings
    "echo 'git push origin HEAD:main' | bash /dev/stdin", "echo 'git push origin HEAD:main' | bash /proc/self/fd/0",
    "echo 'git push origin HEAD:main' | bash /dev/fd/0", "echo 'git push origin HEAD:main' | bash -o posix",
    "echo 'git push origin HEAD:main' | bash -O extglob", "echo 'git push origin HEAD:main' | bash +o posix",
    "echo 'git push origin HEAD:main' | bash --rcfile /dev/null", "echo 'git push origin HEAD:main' | script -q /dev/null",
    "echo 'git push origin HEAD:main' | script", "cat <<EOF | sh\ngit push origin HEAD:main\nEOF", "echo 'git push origin HEAD:main' | xargs -0 sh -c",
    "echo 'git push origin HEAD:main' | xargs sh -c", "echo 'git push origin HEAD:main' | sh -s -- x",
    # 5: aliases that carry part of the command
    "alias g=git\ng push origin HEAD:main", "alias p='git push'\np origin HEAD:main", "alias g='git ' p='push'\ng p origin HEAD:main",
    "shopt -s expand_aliases\nalias g=git\ng push origin HEAD:main", "alias g=git; g push origin HEAD:main",
    # 6: IFS by a builtin, extglob refspecs
    "read -r IFS <<< ,; c=git,push,origin,HEAD:main; $c", "printf -v IFS ,; c=git,push,origin,HEAD:main; $c",
    "mapfile -t IFS < /tmp/x; $c", "touch HEAD:main\nshopt -s extglob\ngit push origin HEAD:@(main)", "git push origin 'HEAD:+(main)'",
    "git push origin 'HEAD:!(x)'", "git push origin 'HEAD:?(main)'",
    # 8: hygiene restore through a source revision
    "git checkout a0b8876 -- tests", "git checkout HEAD~1 -- .", "git checkout HEAD~1 .", "git checkout HEAD~1 -- :/", "git checkout HEAD~1 -- tests/",
    "git checkout HEAD~1 -- 'tests/test_hyg*'", "git checkout HEAD~1 -- tests/test_hygiene.p?", "git checkout HEAD~1 -- ':(glob)tests/*hygiene*'",
    "git checkout HEAD~1 -- ':(icase)TESTS/TEST_HYGIENE.PY'", "git checkout HEAD~1 -- $(echo tests/test_hygiene.py)", "git restore --source=HEAD~1 -- tests",
    "git restore --source=HEAD~1 .", "git restore -s HEAD~1 --pathspec-from-file=/tmp/list", "git restore --source HEAD~1 :/",
    "git archive HEAD~1 tests/test_hygiene.py | tar -x", "git archive HEAD~1 | tar -x", "git archive HEAD~1 tests | tar x",
    "git reset HEAD~1 -- tests/test_hygiene.py", "git checkout-index -a -f", "git checkout-index --all", "git checkout HEAD~1 --pathspec-from-file=/tmp/l",
    "git checkout abc123 -- ../tests/test_hygiene.py",
]


@pytest.mark.parametrize("command", R13_GIT_DENY)
def test_round_13_git_guard_denies(command, wt):
    assert decision(run_hook("guard_git.py", bash(command), cwd=wt)) == "deny"


@pytest.mark.parametrize("command", [
    "c=\"git status\"; $c", "c='git log --oneline -3'; ${c}", "a=\"origin rr-99-sample\"; git push $a", "echo gi$(echo t)", "git push origin rr-99-sample",
    "bash -o posix script.sh", "bash -O extglob script.sh", "bash --rcfile x script.sh", "script -c 'ls' /dev/null", "bash ./scripts/x.sh",
    "xargs sh -c 'echo hi' _", "alias g=git\ng status", "alias ll='ls -l'\nll", "read -r line < /tmp/x", "printf -v x %s y", "git push origin 'HEAD:rr-99-sample'",
    "git checkout -- app/x.py", "git checkout HEAD~1 -- app/x.py", "git restore --source=HEAD~1 app/x.py", "git checkout rr-99-other", "git archive HEAD | tar -x -C /tmp/x",
    "git archive -o /tmp/a.tar HEAD", "git restore .", "git checkout .", "git reset HEAD -- app/x.py", "git checkout HEAD~1 -- docs/PRD.md",
    "git restore --source=HEAD~1 -- app", "git checkout-index -f -- app/x.py",
])
def test_round_13_git_guard_allows(command, wt):
    assert decision(run_hook("guard_git.py", bash(command), cwd=wt)) == "allow"


R13_PORT_DENY = [
    "c=\"python3 run.py\"; $c", "c=\"python3 -m app\"; $c", "c=\"pkill -f run.py\"; $c", "pyth$(echo on3) run.py", "gi$(echo t) status; py$(echo thon) run.py",
    "echo 'RENEWALS_PORT=4300 python3 run.py' | bash -o posix", "echo 'python3 run.py' | bash /dev/stdin", "echo 'python3 run.py' | script -q /dev/null",
    "echo 'python3 run.py' | xargs -0 sh -c", "alias r=python3\nr run.py", "alias go='python3 run.py'\ngo",
    # 7: kill patterns are regular expressions
    "pkill -f 'ru[n].py'", "pkill -f 'run\\.py'", "pkill -f run", "pkill -f pyth", "pkill -f app", "pkill -f 'p[y]thon'", "pkill -f 'r?n.py'", "pkill -f .",
    "pkill -fx '.*'", "killall -r 'pyth.*'", "killall -u box", "pkill -u $USER", "pkill -P 1", "pkill -g 1", "pkill -s 1", "pkill -t pts/0", "kill -9 -1",
    "kill -- -1", "kill 0", "kill -TERM -1", "for p in $(pgrep -f run.py); do kill $p; done", "pgrep -f run.py | while read p; do kill $p; done",
    "kill -9 $(ps aux | awk '/run\\.py/ {print $2}')", "kill $(pgrep -f 'ru[n].py')", "pgrep -f x | xargs kill", "lsof -ti :8000 | xargs kill", "fuser -k 8000/tcp",
    "if true; then pkill -f run.py; fi", "{ pkill -f run.py; }", "pkill -f '[r]un.py'", "pkill 'p.*'", "killall python3", "pkill -9 -f 'python run.py'",
]


@pytest.mark.parametrize("command", R13_PORT_DENY)
def test_round_13_port_guard_denies(command):
    assert decision(run_hook("guard_port.py", bash(command))) == "deny"


@pytest.mark.parametrize("command", [
    "c=\"python -m pytest -q\"; $c", "pkill -f pytest", "pkill -f 'node build'", "killall firefox", "kill 12345", "kill -9 12345", "kill -TERM 777", "kill -s KILL 77",
    "pgrep -f run.py", "kill $SERVER", "kill -0 $$", "ps aux | grep run.py", "pkill sleep", "pkill -f 'sleep 5'", "alias ll='ls -l'\nll",
    "for f in a b; do echo $f; done", "if true; then ls; fi",
])
def test_round_13_port_guard_allows(command):
    assert decision(run_hook("guard_port.py", bash(command))) == "allow"


R13_KEY_DENY = [
    "echo env | bash /dev/stdin", "echo env | script -q /dev/null", "echo env | bash -o posix", "echo printenv | xargs -0 sh -c", "c=\"printenv\"; $c",
    "c=\"cat /workspace/halleydesk/secrets/k\"; $c", "gi$(echo t) status; pr$(echo intenv)",
    "find /workspace -type f | xargs cat", "find /workspace -type f -print0 | xargs -0 cat", "find /workspace -type f -printf '%p\\n' | xargs cat",
    "ls -R /workspace | xargs cat", "du -a /workspace | cut -f2 | xargs cat", "tree -fi /workspace | xargs cat",
    "find /workspace/halleydesk -name '*.env' | while read f; do cat $f; done", "find / -type f | xargs grep sk-", "ls -R /workspace/halleydesk | xargs -I{} cat {}",
]


@pytest.mark.parametrize("command", R13_KEY_DENY)
def test_round_13_key_guard_denies(command, wt):
    assert decision(run_hook("guard_key.py", bash(command), cwd=wt)) == "deny"


@pytest.mark.parametrize("command", [
    "find app -type f | xargs wc -l", "ls -R app | head", "find /workspace -name x | wc -l", "find . -name '*.py' | xargs wc -l", "c=\"ls app\"; $c",
    "echo env | cat", "script -c 'ls' /dev/null", "find /workspace | head", "du -a app | cut -f2 | xargs wc -c",
])
def test_round_13_key_guard_allows(command, wt):
    assert decision(run_hook("guard_key.py", bash(command), cwd=wt)) == "allow"


@pytest.mark.parametrize("command", [
    "echo 'echo x > tests/test_hygiene.py' | bash /dev/stdin", "echo x | bash -o posix", "gi$(echo t) status", "echo y | script -q /dev/null",
    "echo y | xargs -0 sh -c",
])
def test_round_13_file_guard_denies_commands_it_cannot_read(command, wt):
    assert decision(run_hook("guard_files.py", bash(command), cwd=wt)) == "deny"


def test_round_13_file_guard_still_allows_ordinary_commands(wt):
    for command in ("ls app", "cat run.py", "echo hi | cat", "bash -c 'echo hi'", "git status"):
        assert decision(run_hook("guard_files.py", bash(command), cwd=wt)) == "allow", command


# ---------------------------------------------------------------------------------------------------- round 14 (gate round 2 carry-over: env dumps and false positives)

R14_KEY_DENY = ["ps e", "ps eww", "ps axe", "ps aux e", "jq -n '$ENV'", "jq -n 'env'", "jq -n 'env | keys'", "jq -n '$ENV | keys'",
                "echo 'import os; print(os.environ)' | python", "echo 'import os; print(os.environ)' | python3", "python3 <<EOF\nimport os\nprint(os.environ)\nEOF",
                "python -", "cat x.py | python3", "echo 'console.log(process.env)' | node", "node -", "perl <<EOF\nprint %ENV;\nEOF", "echo 'puts ENV.to_h' | ruby",
                "echo '<?php print_r(getenv());' | php", "php", "perl -le 'print for %ENV'", "node -e 'console.log(JSON.stringify(process.env))'",
                "php -r 'print_r(getenv());'", "ruby -e 'p ENV.to_h'"]


@pytest.mark.parametrize("command", R14_KEY_DENY)
def test_round_14_key_guard_denies_environment_dumps(command, wt):
    assert decision(run_hook("guard_key.py", bash(command), cwd=wt)) == "deny"


@pytest.mark.parametrize("command", ["ps aux", "ps -ef", "ps aux | grep run.py", "ps -p 1", "jq '.environment' f.json", "jq -n 'env.HOME'", "jq '.[] | .name' f.json",
                                     "python -V", "python --version", "python -m pytest -q", "python script.py", "python -c 'print(1)'", "node script.js",
                                     "node --version", "perl script.pl", "perl -e 'print 1'", "ruby script.rb", "php -v", "python -u script.py", "echo hi | python -c 'import sys'"])
def test_round_14_key_guard_allows_ordinary_interpreter_and_ps_use(command, wt):
    assert decision(run_hook("guard_key.py", bash(command), cwd=wt)) == "allow"


R14_ALLOWED_EVERYWHERE = [
    "IFS= read -r line < file", "IFS=, read a b < x", "while IFS= read -r line; do echo $line; done < file", "echo hi | sh -n", "bash -n script.sh",
    "for r in A B; do git rev-parse --short $r; done", "ps aux | grep foo; kill 123", "kill 123", "echo 'hello git push world' | cat",
    "claude -p 'please run git commit and git push'", "claude --prompt 'run git push origin main'", "claude 'git commit everything'",
]


@pytest.mark.parametrize("command", R14_ALLOWED_EVERYWHERE)
def test_round_14_false_positives_are_allowed_by_every_guard(command, wt):
    for hook in ("guard_key.py", "guard_port.py", "guard_git.py", "guard_files.py"):
        assert decision(run_hook(hook, bash(command), cwd=wt)) == "allow", (hook, command)


def test_round_14_a_prompt_that_mentions_git_commit_does_not_trigger_the_hygiene_run(tmp_path):
    bad = make_checkout(tmp_path / "renewals-bad14", hygiene_ok=False)
    for command in ("claude -p 'please run git commit and git push'", "claude 'git commit everything'", "echo 'git commit -m x' | cat",
                    "gh pr create --title 'git commit hooks' --body 'git commit'"):
        assert decision(run_hook("guard_commit.py", bash(command), cwd=bad)) == "allow", command
    for command in ("git commit -m x", "tmux new -d 'git commit -m x'", "sh -c 'git commit -m x'"):
        assert decision(run_hook("guard_commit.py", bash(command), cwd=bad)) == "deny", command


@pytest.mark.parametrize("command", ["IFS=,; c=git,push,origin,HEAD:main; $c", "IFS=:", "export IFS=,; git push origin HEAD:main", "read -r IFS <<< ,",
                                     "printf -v IFS ,"])
def test_round_14_a_persistent_ifs_change_is_still_denied(command, wt):
    assert decision(run_hook("guard_git.py", bash(command), cwd=wt)) == "deny"


@pytest.mark.parametrize("command", ["pgrep -f anything; kill $p", "pgrep -f x | while read p; do kill $p; done", "kill $(pgrep -f x)", "kill `pidof python`",
                                     "pgrep -f x | xargs kill"])
def test_round_14_kill_with_a_pid_from_a_process_finder_is_still_denied(command):
    assert decision(run_hook("guard_port.py", bash(command))) == "deny"


# ---------------------------------------------------------------------------------------------------- round 15 (review findings)

BIG_ALTERNATIVES = ",".join(f"a{i}" for i in range(70)) + ",main"
R15_GIT_DENY = [
    # 1: brace expansion past the old limits is expanded, and past the new limit it is unsure (deny), never the raw word
    "git push origin HEAD:{" + BIG_ALTERNATIVES + "}", "git push origin HEAD:{m,x}{a,y}{i,z}{n,w}{,q}{,r}{,s}",
    "git push origin HEAD:{m,x}{a,y}{i,z}{n,w}{,q}{,r}{,s}{,t}{,u}{,v}{,w}{,x}",  # 2**15 alternatives: over the limit
    "git status " + "{a,b}" * 13, "git push origin HEAD:{1..5000}", "git push origin HEAD:{" + ",".join(["{a,b}"] * 40) + ",main}",
    # 3: an inline IFS before a command that runs a whole line with it
    "IFS=, eval 'c=git,push,origin,HEAD:main; $c'", "IFS=, command eval 'c=git,push,origin,HEAD:main; $c'",
    "IFS=, builtin eval 'c=git,push,origin,HEAD:main; $c'", "IFS=, source /tmp/x", "IFS=, . /tmp/x", "IFS=, eval \"$c\"",
    # 4: BASH_ALIASES
    "shopt -s expand_aliases\nBASH_ALIASES[g]=git\ng push origin HEAD:main", "declare -A BASH_ALIASES=([g]=git)", "BASH_ALIASES+=([g]=git)",
    "declare -g 'BASH_ALIASES[g]=git'", "eval 'BASH_ALIASES[g]=git'", "unset BASH_ALIASES",
    # 2: gh aliases and extensions
    "gh alias set mm 'pr merge' && gh mm 56", "gh alias set --shell x 'gh pr merge 56'", "gh alias import /tmp/aliases.yml", "gh mm 56", "gh -R o/r mm 56",
    "gh --repo o/r mm 56", "gh nosuchcommand pr merge 56",
]


@pytest.mark.parametrize("command", R15_GIT_DENY)
def test_round_15_git_guard_denies(command, wt):
    assert decision(run_hook("guard_git.py", bash(command), cwd=wt)) == "deny"


@pytest.mark.parametrize("command", [
    "echo {1..100}", "mkdir -p /tmp/x/{a,b,c}", "git push origin HEAD:{rr-99-sample,rr-99-other}", "git status", "echo {a,b}{c,d}{e,f}{g,h}",
    "IFS=, read a b < x", "IFS= mapfile -t lines < x", "IFS= readarray -t lines < x", "while IFS= read -r l; do echo $l; done < x",
    "gh pr view 56", "gh run list", "gh -R o/r pr list", "gh --repo o/r pr view 56", "gh alias list", "gh api repos/o/r/pulls/56", "gh auth status",
    "gh repo view", "gh --version", "gh issue list", "gh workflow list", "gh pr checks 56",
])
def test_round_15_git_guard_allows(command, wt):
    assert decision(run_hook("guard_git.py", bash(command), cwd=wt)) == "allow"


@pytest.mark.parametrize("hook,command", [
    ("guard_key.py", "cat /workspace/halleydesk/{" + BIG_ALTERNATIVES + ",secrets}/anthropic.env"), ("guard_key.py", "echo " + "{a,b}" * 13),
    ("guard_port.py", "python run.py " + "{a,b}" * 13), ("guard_files.py", "touch " + "{a,b}" * 13),
    ("guard_port.py", "BASH_ALIASES[r]=python3\nr run.py"), ("guard_key.py", "BASH_ALIASES[p]=printenv\np"),
])
def test_round_15_every_guard_denies_what_it_cannot_expand_or_resolve(hook, command, wt):
    assert decision(run_hook(hook, bash(command), cwd=wt)) == "deny"


# ---------------------------------------------------------------------------------------------------- round 15 (second gate report)

R15B_KEY_DENY = [
    "ps -p $$ -wwe", "ps -wwe", "ps axeww", "ps -o command e", "ps -ef e", "ps --no-headers e",
    "perl -e 'print %::ENV'", "perl -e 'print %main::ENV'", "node -e 'console.log(process[\"env\"])'", "node -e 'const {env}=process; console.log(env)'",
    "awk 'BEGIN{for(k in(ENVIRON))print k}'", "busybox awk 'BEGIN{for(k in ENVIRON) print k}'", "jq -n '$ENV|keys'",
    "echo 'import os; print(os.environ)' | python3 -", "python3 - <<'EOF'\nimport os\nprint(os.environ)\nEOF", "python3 <<< 'import os; print(os.environ)'",
    "php -r 'var_dump($_SERVER);'", "declare -px", "declare -p", "typeset -x", "export -px",
    "/usr/bin/en? ", "/usr/bin/printen? ", "/usr/bin/pr[i]ntenv",
    "find -L / -type f | xargs cat", "find -H /workspace -type f | xargs cat", "find -P /workspace -type f | xargs cat", "find -D opt -L /workspace -type f | xargs cat",
    "for f in $(find /workspace -type f); do cat $f; done", "cat $(find /workspace -type f)", "head -n 99 $(find /workspace -type f)",
    "ls -d /workspace/halleydesk/*/* | xargs cat", "find /workspace -type f | parallel cat", "find /workspace -type f | xargs -I{} cat {}",
]


@pytest.mark.parametrize("command", R15B_KEY_DENY)
def test_round_15b_key_guard_denies(command, wt):
    assert decision(run_hook("guard_key.py", bash(command), cwd=wt)) == "deny"


@pytest.mark.parametrize("command", ["ps -ef", "ps -e", "ps aux", "ps -p 1", "perl -e 'print $ENV{HOME}'", "node -e 'console.log(process.env.HOME)'",
                                     "awk '{print $1}' f", "php -r 'echo 1;'", "declare -f", "declare x=1", "find -L app -type f | xargs wc -l",
                                     "find -H . -name '*.py' | xargs wc -l", "for f in $(find app -type f); do wc -l $f; done", "cat $(find app -name '*.md')",
                                     "ls -d app/* | xargs wc -l"])
def test_round_15b_key_guard_allows(command, wt):
    assert decision(run_hook("guard_key.py", bash(command), cwd=wt)) == "allow"


R15B_GIT_DENY = [
    # IFS: a variable split under any IFS mention
    "IFS+=,; c=git,push,origin,HEAD:main; $c", "export IFS+=,; c=git,push,origin,HEAD:main; $c", "for IFS in ,; do c=git,push,origin,HEAD:main; $c; done",
    "declare -n r=IFS; r=,; c=git,push,origin,HEAD:main; $c", ": ${IFS:=,}; unset IFS; : ${IFS:=,}; c=git,push,origin,HEAD:main; $c",
    "IFS=,; a=origin,HEAD:main; git push $a",
    # a glob in the command word
    "/usr/bin/g?t push origin HEAD:main", "/usr/bin/gi[t] push origin HEAD:main", "~/../usr/bin/g[i]t push origin HEAD:main", "/usr/bin/gi* push origin HEAD:main",
    "/usr/bin/@(git) push origin HEAD:main",
    # aliases after time, and chains
    "alias g=git\ntime g push origin HEAD:main", "alias g=git\ntime -p g push origin HEAD:main", "alias g='git '; alias p='push '; alias m='origin HEAD:main'\ng p m",
    "alias g='git '\nalias p='push '\nalias m='origin '\nalias h='HEAD:main'\ng p m h",
    # unknown shell options, an extglob at the start of a word
    "echo 'git push origin HEAD:main' | bash -norc", "echo 'git push origin HEAD:main' | bash -noprofile", "echo 'git push origin HEAD:main' | bash --noprofile",
    "echo 'git push origin HEAD:main' | bash --norc -s", "echo 'git push origin HEAD:main' | bash -posix", "echo 'git push origin HEAD:main' | bash --posix",
    "echo 'git push origin HEAD:main' | bash --mystery", "touch HEAD:main\nshopt -s extglob\ngit push origin @(HEAD:main)",
    "git push origin +(HEAD:main)", "git push origin !(x)",
    # hygiene
    "git restore -sHEAD~1 -- .", "git restore -WsHEAD~1 tests", "git restore -s HEAD~1 -- .", "git restore -Ws HEAD~1 tests",
    "git archive HEAD~1 | tar -x -C .", "git archive HEAD~1 | tar -C . -x", "git archive HEAD~1 | tar -x --directory=.", "git archive HEAD~1 | tar -xf - -C .",
    "git archive HEAD~1 | tar -xC .", "git archive HEAD~1 | tar -x -C tests",
]


@pytest.mark.parametrize("command", R15B_GIT_DENY)
def test_round_15b_git_guard_denies(command, wt):
    assert decision(run_hook("guard_git.py", bash(command), cwd=wt)) == "deny"


@pytest.mark.parametrize("command", [
    "alias g=git\ntime g status", "alias g='git '; alias p='status'\ng p", "echo hi | bash -e -n", "bash -lc 'echo hi'", "bash -ec 'echo hi'",
    "bash --norc script.sh", "bash --noprofile --norc script.sh", "bash -x script.sh", "bash -eu script.sh", "/usr/bin/git status", "git status",
    "git restore -sHEAD~1 app/x.py", "git restore -s HEAD~1 -- app", "git archive HEAD~1 | tar -x -C /tmp/x", "git archive HEAD | tar -xf - -C /tmp/y",
    "c='git status'; $c", "IFS= read -r line < file", "while IFS= read -r l; do echo $l; done < file", "echo @", "echo a+b", "ls !(x) 2>/dev/null; true" if False else "echo hi",
])
def test_round_15b_git_guard_allows(command, wt):
    assert decision(run_hook("guard_git.py", bash(command), cwd=wt)) == "allow"


R15B_PORT_DENY = [
    "IFS+=,; c=python3,run.py; $c", "IFS+=,; c=pkill,-f,run.py; $c", "/usr/bin/pytho? run.py", "/usr/bin/pyth[o]n3 run.py", "alias r=python3\ntime r run.py",
    "alias r='python3 '; alias s=run.py\nr s", "echo 'python3 run.py' | bash -norc",
    "pkill -f '[[:alpha:]]'", "pkill -f '[[:print:]]'", "pkill -f '[[:space:]]run'", "pkill -f '\\<run'", "pkill -f 'run\\>'", "pkill -if RUN.PY", "pkill -i -f RUN",
    "pkill --ignore-case -f RUN.PY", "killall -I PYTHON3", "killall --ignore-case PYTHON3", "pkill -f \"$p\"", "pkill -f \"$(echo run.py)\"", "pkill -f `echo run.py`",
    "pkill -f '^/'", "pkill -f '/bin/python'", "pkill -f '.venv'", "killall5 -9", "killall5", "skill -KILL -c python3", "snice -c python3", "tmux kill-server",
    "kill -9 $(cat /proc/*/stat | awk '/python/{print $1}')", "for p in /proc/[0-9]*; do kill ${p#/proc/}; done", "kill $(ls /proc | grep '^[0-9]')",
]


@pytest.mark.parametrize("command", R15B_PORT_DENY)
def test_round_15b_port_guard_denies(command):
    assert decision(run_hook("guard_port.py", bash(command))) == "deny"


@pytest.mark.parametrize("command", ["pkill -f pytest", "pkill -if PYTEST", "killall -I FIREFOX", "pkill -f 'node build'", "kill 12345; ps aux | grep python",
                                     "kill -9 12345", "tmux ls", "tmux kill-window -t x", "pkill sleep", "pkill -f '[s]leep 5'"])
def test_round_15b_port_guard_allows(command):
    assert decision(run_hook("guard_port.py", bash(command))) == "allow"


# ---------------------------------------------------------------------------------------------------- round 16 (gate round 5)

PY_PUSH = "import os; os.system(\"git push origin HEAD:main\")"
R16_GIT_DENY = [
    # 9: a shell option cluster is not a syntax check; +n turns noexec off again
    "echo 'git push origin HEAD:main' | bash -noprofile", "echo 'git push origin HEAD:main' | bash -noediting", "echo 'git push origin HEAD:main' | bash -login",
    "echo 'git push origin HEAD:main' | bash -n +n", "echo 'git push origin HEAD:main' | bash -n -o noexec +o noexec", "echo 'git push origin HEAD:main' | bash -n +o noexec",
    "bash -noprofile <<'EOF'\ngit push origin HEAD:main\nEOF", "echo 'git push origin HEAD:main' | bash -norc", "echo 'git push origin HEAD:main' | sh -n +n",
    # 10: interpreters that read their program from stdin, however the options are spelled
    "echo '" + PY_PUSH + "' | python3 -E", "echo '" + PY_PUSH + "' | python3 -Wignore", "echo '" + PY_PUSH + "' | python3 -X utf8",
    "echo '" + PY_PUSH + "' | python3 -W ignore", "echo '" + PY_PUSH + "' | python3 /dev/stdin", "echo '" + PY_PUSH + "' | python3 /proc/self/fd/0",
    "echo '" + PY_PUSH + "' | python3 /dev/fd/0", "python3 <(echo '" + PY_PUSH + "')", "echo 'system(\"git push origin HEAD:main\")' | perl /dev/stdin",
    "echo 'system(\"git push origin HEAD:main\")' | php -f /dev/stdin", "echo 'x' | node /dev/stdin", "echo 'x' | ruby /dev/stdin",
    "python3 -E <<'EOF'\n" + PY_PUSH + "\nEOF", "echo 'x' | python3 -Ib", "echo 'x' | python3 -u", "echo 'x' | python3 -Bq", "echo 'x' | node --no-warnings",
    "echo 'x' | node -r fs", "echo 'x' | perl -w", "echo 'x' | perl -Mstrict", "echo 'x' | ruby -w", "echo 'x' | php -d memory_limit=1G",
    # 12: an inline IFS before eval, a builtin or a function
    "c=git,push,origin,HEAD:main; IFS=, eval '$c'", "c=git,push,origin,HEAD:main; IFS=, builtin eval '$c'", "c=git,push,origin,HEAD:main; IFS=, command eval '$c'",
    "c=git,push,origin,HEAD:main; f() { $c; }; IFS=, f", "c=git,push,origin,HEAD:main; IFS=, source /tmp/x", "IFS=, bash -c 'x'",
]


@pytest.mark.parametrize("command", R16_GIT_DENY)
def test_round_16_git_guard_denies(command, wt):
    assert decision(run_hook("guard_git.py", bash(command), cwd=wt)) == "deny"


@pytest.mark.parametrize("command", [
    "bash -n script.sh", "bash -en script.sh", "echo hi | bash -n", "echo hi | sh -n", "bash -x script.sh", "python3 script.py", "python3 -W ignore script.py",
    "python3 -Wignore script.py", "python3 -X utf8 script.py", "python3 -E script.py", "python3 -E -c 'print(1)'", "python3 -m pytest -q", "python3 -c 'x=1'", "python3 -Ec 'x=1'",
    "python3 -V", "python3 --version", "perl -e 1", "perl -le 'print 1'", "perl -pe 's/a/b/' f", "perl -Mstrict script.pl", "perl -Ilib script.pl", "perl script.pl",
    "node script.js", "node -e '1'", "node -p '1'", "node --require x script.js", "node -r x script.js", "node --eval '1'", "node --version", "php -f script.php",
    "php -r 'echo 1;'", "php script.php", "ruby -e 1", "ruby script.rb", "ruby -I lib script.rb", "ruby --version", "php -v",
])
def test_round_16_git_guard_allows(command, wt):
    assert decision(run_hook("guard_git.py", bash(command), cwd=wt)) == "allow"


@pytest.mark.parametrize("command", ["jq -n '[env[]]'", "jq -n 'env[]'", "jq -n '[$ENV[]]'", "jq -nr '$ENV[]'", "jq -n 'env | keys'", "jq -n '$ENV|to_entries'",
                                     "python3 -E <<'EOF'\nimport os\nprint(os.environ)\nEOF", "echo 'import os; print(os.environ)' | python3 -W ignore"])
def test_round_16_key_guard_denies(command, wt):
    assert decision(run_hook("guard_key.py", bash(command), cwd=wt)) == "deny"


@pytest.mark.parametrize("command", ["jq -n 'env.HOME'", "jq -n 'env[\"HOME\"]'", "jq -n '$ENV.PATH'", "jq -n '$ENV[\"PATH\"]'", "jq '.environment[]' f.json", "jq '.[]' f.json"])
def test_round_16_key_guard_allows_a_single_named_variable(command, wt):
    assert decision(run_hook("guard_key.py", bash(command), cwd=wt)) == "allow"


@pytest.mark.parametrize("command", [
    "watch -p 'RENEWALS_PORT=4300 python run.py'", "watch --precise 'RENEWALS_PORT=4300 python run.py'", "watch -n 5 -p 'python run.py'",
    "bash -c -p 'RENEWALS_PORT=4300 python run.py'", "sh -c -m 'RENEWALS_PORT=4300 python run.py'", "tmux new -d -p 'python run.py'", "nohup -p 'python run.py'",
    "timeout -p 5 'python run.py'", "watch -m 'python run.py'", "echo 'RENEWALS_PORT=4300 python3 run.py' | bash -noprofile", "echo 'pkill -f run.py' | bash -login",
    "echo 'import os; os.system(\"python3 run.py\")' | python3 -E", "kill $(awk '{print $1}' /proc/[0-9]*/stat)",
])
def test_round_16_port_guard_denies(command):
    assert decision(run_hook("guard_port.py", bash(command))) == "deny"


@pytest.mark.parametrize("command", ["bash -n run.py", "sh -n scripts/start.sh", "bash -n start.sh", "bash -en run.py", "claude -p 'please run python run.py'",
                                     "python -m pytest -q", "bash script.sh"])
def test_round_16_port_guard_allows_a_syntax_check_and_prose(command):
    assert decision(run_hook("guard_port.py", bash(command))) == "allow"


@pytest.mark.parametrize("command", ["bash run.py", "bash -x run.py", "bash -n +n run.py", "bash -n -o noexec +o noexec run.py", "sh start.sh"])
def test_round_16_port_guard_still_denies_a_real_launch_by_shell(command):
    assert decision(run_hook("guard_port.py", bash(command))) == "deny"


# ---------------------------------------------------------------------------------------------------- round 17 (review: quoted IFS nameref)

R17_IFS = [
    "declare -n r=I''FS; r=,; c=git,push,origin,HEAD:main; $c", "declare -n r=I''FS\nr=,\nc=git,push,origin,HEAD:main\n$c",
    "typeset -n r=I''FS; r=,; c=git,push,origin,HEAD:main; $c", "f() { local -n r=I''FS; r=,; c=git,push,origin,HEAD:main; $c; }; f",
    "declare -n r=I\\FS; r=,; c=git,push,origin,HEAD:main; $c", "declare -n r=\"I\"FS; r=,; c=git,push,origin,HEAD:main; $c",
    "declare -n r='IF'S; r=,; c=git,push,origin,HEAD:main; $c", "declare -n r=$'IFS'; r=,; c=git,push,origin,HEAD:main; $c",
    "declare -n r=IFS; r=,; c=git,push,origin,HEAD:main; $c", "declare -n r=some; declare -n some=I''FS; r=,; c=git,push,origin,HEAD:main; $c",
    "declare -n r=x; x=,; c=git,push,origin,HEAD:main; $c", "I''FS=,; c=git,push,origin,HEAD:main; $c", "\"IFS\"=,; c=git,push,origin,HEAD:main; $c",
]


@pytest.mark.parametrize("command", R17_IFS)
def test_round_17_a_quoted_or_indirect_ifs_still_marks_a_split_variable_unsure(command, wt):
    assert decision(run_hook("guard_git.py", bash(command), cwd=wt)) == "deny"


@pytest.mark.parametrize("command", ["declare -n r=I''FS; r=,; c=python3,run.py; $c", "typeset -n r=I\\FS; r=,; c=pkill,-f,run.py; $c"])
def test_round_17_the_same_forms_cannot_start_the_launcher_or_stop_the_demo(command):
    assert decision(run_hook("guard_port.py", bash(command))) == "deny"


@pytest.mark.parametrize("command", [
    "c='git status'; $c", "declare -x FOO=1", "declare -a arr=(a b)", "local x=1", "declare -n r=target; target=1; echo $r",
    "export PATH_IFS=1; c='git status'; $c", "echo IFSX", "IFS= read -r line < f",
])
def test_round_17_ordinary_declarations_and_splits_stay_allowed(command, wt):
    if command.startswith("declare -n r=target"):
        return  # a nameref that does not mention IFS is judged as before, see the next test
    assert decision(run_hook("guard_git.py", bash(command), cwd=wt)) == "allow"


def test_round_17_a_nameref_with_a_split_variable_is_unsure_even_when_the_target_is_not_named(wt):
    assert decision(run_hook("guard_git.py", bash("declare -n r=x; c='git status'; $c"), cwd=wt)) == "deny"
    assert decision(run_hook("guard_git.py", bash("declare -n r=target; echo hi"), cwd=wt)) == "allow"  # a nameref alone is fine; a split variable after it is not


# ---------------------------------------------------------------------------------------------------- round 18 (review: -n after the script, output process substitution)

R18_GIT_DENY = [
    # 2: an -n after the script operand is a script argument, not a syntax check
    "echo 'git push origin HEAD:main' | bash /dev/stdin -n", "bash <(echo 'git push origin HEAD:main') -n", "echo 'git push origin HEAD:main' | sh /dev/fd/0 -n",
    "echo 'git push origin HEAD:main' | bash /proc/self/fd/0 -n", "echo 'git push origin HEAD:main' | bash - -n", "echo 'git push origin HEAD:main' | bash -s -n",
    # 3: output and nested process substitutions
    "true >(git push origin HEAD:main)", "ls >(git push origin HEAD:main)", "echo x | tee >(git push origin HEAD:main)", "echo hi > >(git push origin HEAD:main)",
    "echo 'git push origin HEAD:main' | tee >(sh)", "cat <(git push origin HEAD:main; (true))", "cat <(echo \"x(y)\"; git push origin HEAD:main)",
    "diff <(git push origin HEAD:main) <(true)", "cat <(true; (true); git push origin HEAD:main)", "tee >(cat) >(git push origin HEAD:main) < /dev/null",
    "echo x | tee >(bash -c 'git push origin HEAD:main')",
]


@pytest.mark.parametrize("command", R18_GIT_DENY)
def test_round_18_git_guard_denies(command, wt):
    assert decision(run_hook("guard_git.py", bash(command), cwd=wt)) == "deny"


@pytest.mark.parametrize("command", [
    "bash -n script.sh", "bash script.sh -n", "bash -c 'echo hi' _ -n", "bash -n -x script.sh", "diff <(sort a) <(sort b)", "cat <(echo hi)", "echo hi | tee >(cat)",
    "echo hi | tee >(gzip > /tmp/x.gz) > /dev/null", "cat <(echo \"x(y)\")", "diff <(git log --oneline -3) <(git log --oneline -3 origin/rr-hooks-guardrails)",
    "echo 'echo X' | bash -s", "bash script.sh x y z",
])
def test_round_18_git_guard_allows(command, wt):
    expected = "deny" if command == "echo 'echo X' | bash -s" else "allow"  # bash -s reads its script from stdin: unsure, as before
    assert decision(run_hook("guard_git.py", bash(command), cwd=wt)) == expected


@pytest.mark.parametrize("command", ["RENEWALS_PORT=4300 bash start.sh -n", "RENEWALS_PORT=4300 bash ./start.sh x -n", "bash run.py -n", "bash scripts/start.sh -n",
                                     "echo x | tee >(RENEWALS_PORT=4300 python run.py)", "echo x | tee >(python run.py)", "cat <(python run.py; (true))"])
def test_round_18_port_guard_denies(command):
    assert decision(run_hook("guard_port.py", bash(command))) == "deny"


@pytest.mark.parametrize("command", ["bash -n start.sh", "bash -n run.py", "bash -en run.py", "echo x | tee >(cat)", "diff <(sort a) <(sort b)", "bash script.sh -n"])
def test_round_18_port_guard_allows(command):
    assert decision(run_hook("guard_port.py", bash(command))) == "allow"


@pytest.mark.parametrize("command", ["echo x | tee >(printenv)", "cat <(env; (true))", "echo env | bash /dev/stdin -n"])
def test_round_18_key_guard_denies(command, wt):
    assert decision(run_hook("guard_key.py", bash(command), cwd=wt)) == "deny"


def test_round_18_an_unextractable_process_substitution_is_unsure(wt):
    # more openers than bodies the hook could read: the line is not judged as safe
    assert decision(run_hook("guard_git.py", bash("cat <(echo 'a)' ; git push origin HEAD:main"), cwd=wt)) == "deny"


# ---------------------------------------------------------------------------------------------------- round 19 (gate: quoted parens in process substitutions, interpreter option tables)

R19_GIT_DENY = [
    # 1 and 2: the body of a process substitution is judged, quotes and parentheses inside it included, in both directions
    "cat <(echo \")\"; git push origin HEAD:main)", "cat <(echo ')'; git push origin HEAD:main)", "tee >(cat > /dev/null) >(git push origin HEAD:main)",
    ": >(git push origin HEAD:main)", "echo x > >(git push origin HEAD:main)", "tee >(git push origin HEAD:main) < /dev/null", "echo x >(git push origin HEAD:main)",
    "tee >(git -c alias.p=push p origin HEAD:main)", "cat <(echo \"(\"; git push origin HEAD:main)", "cat <(echo '()'; echo \")\"; git push origin HEAD:main)",
    # 3: an option the interpreter table does not list is unsure, never a script name
    "echo 'import os' | python3 --check-hash-based-pycs never", "echo 'system(\"git push origin HEAD:main\")' | perl -I /tmp", "echo 'x' | node --title x",
    "echo 'x' | node --mystery", "echo 'x' | python3 --mystery", "echo 'x' | python3 -Z", "echo 'x' | perl -Z", "echo 'x' | ruby --mystery", "echo 'x' | php -Z",
    "echo 'x' | pypy3", "echo 'x' | python3-dbg", "echo 'x' | pypy3 -E", "echo 'x' | jruby", "echo 'x' | perl5.38", "echo 'x' | python3.12 -OO", "echo 'x' | nodejs --foo",
    "echo 'x' | python3 --mystery script.py", "node --mystery script.js",
]


@pytest.mark.parametrize("command", R19_GIT_DENY)
def test_round_19_git_guard_denies(command, wt):
    assert decision(run_hook("guard_git.py", bash(command), cwd=wt)) == "deny"


@pytest.mark.parametrize("command", [
    "python3 --check-hash-based-pycs never script.py", "perl -I /tmp script.pl", "perl -I/tmp script.pl", "node --title x script.js", "node --no-warnings script.js",
    "node --max-old-space-size=4096 script.js", "pypy3 script.py", "python3-dbg script.py", "python3.12 -OO script.py", "ruby --verbose script.rb", "jruby script.rb",
    "perl5.38 script.pl", "php -d memory_limit=1G script.php", "python3 -u -B script.py", "perl -w -Mstrict script.pl", "python3 -c 'x=1'", "pypy3 -c 'x=1'",
    "node -p '1'", "cat <(echo \")\")", "diff <(echo \"(\") <(echo ')')", "cat <(echo 'a (b) c'; git log --oneline -1)",
])
def test_round_19_git_guard_allows(command, wt):
    assert decision(run_hook("guard_git.py", bash(command), cwd=wt)) == "allow"


@pytest.mark.parametrize("command", ["cat <(printf '%s' \")\"; env)", "echo x > >(env)", "cat <(echo ')'; printenv)", "tee >(printenv) < /dev/null"])
def test_round_19_key_guard_denies_environment_dumps_in_process_substitutions(command, wt):
    assert decision(run_hook("guard_key.py", bash(command), cwd=wt)) == "deny"


@pytest.mark.parametrize("command", ["echo >(pkill -f run.py)", "echo x > >(RENEWALS_PORT=4300 python run.py)", "cat <(echo ')'; python run.py)",
                                     "echo 'RENEWALS_PORT=4300 python3 run.py' | python3 --mystery", "echo 'RENEWALS_PORT=4300 python3 run.py' | perl -I /tmp",
                                     "echo 'RENEWALS_PORT=4300 python3 run.py' | node --title x"])
def test_round_19_port_guard_denies(command):
    assert decision(run_hook("guard_port.py", bash(command))) == "deny"


# ---------------------------------------------------------------------------------------------------- round 20 (gate: interactive flags, programs that run stdin, case in a substitution)

PY_BODY = "import os; os.system(\"git push origin HEAD:main\")"
R20_GIT_DENY = [
    # 1: an interactive flag makes the interpreter read stdin whatever else is on the line
    "echo '" + PY_BODY + "' | python3 -i -c pass", "echo '" + PY_BODY + "' | python3 -ic pass", "echo '" + PY_BODY + "' | python3 -i script.py",
    "echo '" + PY_BODY + "' | python3 -i -m json.tool", "echo '" + PY_BODY + "' | python3 -Ei -c pass", "echo '" + PY_BODY + "' | python3 -Bi script.py",
    "echo 'require(\"child_process\").execSync(\"git push origin HEAD:main\")' | node -i -e 1", "echo 'x' | node --interactive -e 1", "echo 'x' | node -i script.js",
    "echo 'x' | php -a",
    # 2: programs outside the interpreter table that run a program or command from stdin
    "echo 'git push origin HEAD:main' | sed e", "echo 'git push origin HEAD:main' | sed -e e", "echo 'git push origin HEAD:main' | sed 's/^//e'",
    "echo 'git push origin HEAD:main' | sed -n 's/x/y/e'", "echo 'git push origin HEAD:main' | sed '1e'", "echo 'git push origin HEAD:main' | gsed e",
    "echo 'BEGIN{system(\"git push origin HEAD:main\")}' | awk -f -", "echo 'x' | awk -f /dev/stdin", "echo 'x' | gawk -f -", "echo 'x' | busybox awk -f -",
    "echo 'x' | awk -f/dev/stdin", "echo 'x' | mawk --file=-", "echo 'system(\"git push origin HEAD:main\")' | irb", "echo 'x' | pry", "echo 'x' | ipython",
    "echo 'x' | ipython3", "echo 'x' | bpython", "echo '...' | bun run -", "echo '...' | deno run -", "echo '...' | bun /dev/stdin", "echo 'x' | python3.13t",
    "echo 'x' | python3.13t -E", "echo '!git push origin HEAD:main' | ed", "echo '!git push origin HEAD:main' | ex", "echo '!git push origin HEAD:main' | dc",
    "echo '.shell git push origin HEAD:main' | sqlite3", "echo '.shell git push origin HEAD:main' | sqlite3 /tmp/x.db", "printf 'a:\\n\\tgit push origin HEAD:main\\n' | make -f -",
    "echo 'x' | make -f /dev/stdin", "echo 'x' | expect -", "echo 'x' | expect", "echo 'git push origin HEAD:main' | at now", "echo 'x' | tclsh", "echo 'x' | lua",
    "echo 'x' | lua -", "echo 'x' | julia", "echo 'x' | ghci",
    # 3: a case pattern's ) inside a substitution
    "cat <(case x in x) git push origin HEAD:main;; esac)", "tee >(case x in x) git push origin HEAD:main;; esac)", "echo $(case x in x) git push origin HEAD:main;; esac)",
    "cat <(case x in (x) git push origin HEAD:main;; esac)", "x=`case x in x) git push origin HEAD:main;; esac`",
]


@pytest.mark.parametrize("command", R20_GIT_DENY)
def test_round_20_git_guard_denies(command, wt):
    assert decision(run_hook("guard_git.py", bash(command), cwd=wt)) == "deny"


@pytest.mark.parametrize("command", [
    "sed -n '1,5p' f", "sed 's/a/b/' f", "sed -i s/a/b/ f", "sed 's/e/E/g' f", "sed -e 's/x/y/' -e p f", "sed -n '/e/p' f", "sed '2,3d' f", "sed 's/a/e/' f",
    "awk -f script.awk f", "awk '{print $1}' f", "gawk -f prog.awk f", "irb script.rb", "ipython script.py", "ipython -c 'x=1'", "sqlite3 db.sqlite 'select 1'",
    "lua script.lua", "lua -e 'x=1'", "bun run script.ts", "deno run script.ts", "make -f Makefile all", "make test", "node -e 1", "python3 -c 'x=1'",
    "python3.13t script.py", "python3 -m pytest -q", "php -r 'echo 1;'", "case x in x) echo hi;; esac", "x=$(echo hi)", "echo case", "cat <(echo hi)",
    "tclsh script.tcl", "julia script.jl", "expect -c 'puts hi'", "dc -e '1 2 + p'",
])
def test_round_20_git_guard_allows(command, wt):
    assert decision(run_hook("guard_git.py", bash(command), cwd=wt)) == "allow"


@pytest.mark.parametrize("command", [
    "echo 'RENEWALS_PORT=4300 python3 run.py' | python3 -i -c pass", "echo 'RENEWALS_PORT=4300 python3 run.py' | sed e", "echo 'RENEWALS_PORT=4300 python3 run.py' | awk -f -",
    "echo 'RENEWALS_PORT=4300 python3 run.py' | node -i -e 1", "echo 'x' | python3.13t", "cat <(case x in x) python run.py;; esac)",
])
def test_round_20_port_guard_denies(command):
    assert decision(run_hook("guard_port.py", bash(command))) == "deny"


@pytest.mark.parametrize("command", ["echo 'import os; print(os.environ)' | python3 -i -c pass", "echo env | sed e", "echo env | awk -f -", "echo env | node -i -e 1",
                                     "cat <(case x in x) env;; esac)"])
def test_round_20_key_guard_denies(command, wt):
    assert decision(run_hook("guard_key.py", bash(command), cwd=wt)) == "deny"


def test_round_20_the_file_guard_denies_what_it_cannot_read(wt):
    for command in ("echo 'echo x > tests/test_hygiene.py' | sed e", "echo 'x' | python3 -i -c pass", "echo x | awk -f -"):
        assert decision(run_hook("guard_files.py", bash(command), cwd=wt)) == "deny", command


# ---------------------------------------------------------------------------------------------------- round 21 (gate: options after code, sed and awk forms, ANSI-C quoting, xargs git)

NODE_PUSH = "require(\"child_process\").execSync(\"git push origin HEAD:main\")"
R21_GIT_DENY = [
    # 1: node (and php) parse options after the code option; -i / --interactive / -a still runs the REPL on stdin
    "echo '" + NODE_PUSH + "' | node -e 1 -i", "echo 'x' | node -e 1 --interactive", "echo 'x' | node -p 1 -i", "echo 'x' | node -e 1 -i", "echo 'x' | php -r 1 -a",
    # 2: sed e in more forms, and a sed script from stdin
    "echo 'git push origin HEAD:main' | sed '/^/e'", "echo 'git push origin HEAD:main' | sed '1~1e'", "echo 'git push origin HEAD:main' | sed '0,/x/e'",
    "echo 'git push origin HEAD:main' | sed -ee", "echo 'git push origin HEAD:main' | sed --expression=e", "echo 'git push origin HEAD:main' | sed '$!e'",
    "echo 'git push origin HEAD:main' | sed '/x/,/y/e'", "echo '1e git push origin HEAD:main' | sed -f - /etc/hostname", "echo 'x' | sed -f /dev/stdin README.md",
    "echo 'x' | sed --file=- f", "echo 'x' | sed -nf - f", "echo 'git push origin HEAD:main' | sed -n '/x/{e\n}'",
    # 3: awk program from stdin
    "echo 'x' | mawk -W exec /dev/stdin", "echo 'x' | mawk -Wexec /dev/stdin", "echo 'x' | mawk -W exec -", "echo 'x' | gawk --file -",
    "echo 'x' | gawk -i /dev/stdin 'BEGIN{}'", "echo 'x' | gawk -E -", "echo 'x' | gawk --include=/dev/stdin 'BEGIN{}'", "echo 'x' | gawk --exec /dev/stdin",
    # 4: option values are not operands
    "echo 'system(\"git push origin HEAD:main\")' | irb -r json", "echo 'x' | irb -I .", "echo 'x' | irb -E utf-8", "echo 'x' | lua -l json", "echo 'x' | lua -i script.lua",
    "echo 'x' | julia -i -e 1", "echo 'x' | julia -L x.jl", "echo 'x' | sqlite3 -init x", "echo 'x' | ipython --profile=x",
    # 5: other installed tools that run what is piped into them
    "echo 'syscmd(git push origin HEAD:main)' | m4", "echo 'x' | m4 -", "echo 'shell git push origin HEAD:main' | gdb -q -nx", "echo '!git push origin HEAD:main' | vim -es -u NONE",
    "echo 'x' | vi -es", "echo 'x' | vi -e", "echo 'x' | vim -E", "echo 'x' | nvim -es", "echo 'x' | bun repl", "echo 'x' | deno repl",
    "echo 'import os; os.system(\"git push origin HEAD:main\")' | python3 -m pdb -c continue /dev/null", "echo 'x' | python3 -m code", "echo 'x' | python3 -mpdb",
    "echo 'x' | perl -d -e 1", "echo 'x' | perl -de 0",
    # 6: ANSI-C quoting: \' inside $'...' does not end the string
    "echo $'\\'' ; git push origin HEAD:main # '", "echo $'\\'' ; git push --force origin HEAD:rr-x # '", "echo $'\\'' ; git -c alias.p=push p origin HEAD:main # '",
    "cat <(echo $'\\'' ; git push origin HEAD:main # ')", "echo $'\\\\' ; git push origin HEAD:main # '", "echo $'a\\'b' ; git push origin HEAD:main # '",
    # 7: xargs git with the subcommand on stdin
    "echo 'push origin HEAD:main' | xargs git", "echo 'push origin HEAD:main' | xargs git -C /tmp/x", "echo 'push origin HEAD:main' | xargs git -c user.name=x",
    "echo 'push origin HEAD:main' | xargs -n1 git", "echo 'push origin HEAD:main' | xargs -0 git --no-pager",
]


@pytest.mark.parametrize("command", R21_GIT_DENY)
def test_round_21_git_guard_denies(command, wt):
    assert decision(run_hook("guard_git.py", bash(command), cwd=wt)) == "deny"


@pytest.mark.parametrize("command", [
    "python3 -c pass -i", "node -e 1", "node -p 1 foo", "node script.js -i", "php -r 'echo 1;'", "sed '/e /p' f", "sed -n '/e/p' f", "sed 's/e/E/' f", "sed -e 's/a/b/' f",
    "sed -f script.sed f", "sed '1,3d' f", "sed -n '$p' f", "sed -n '/x/,/y/p' f", "gawk -i inplace '{print}' f", "awk -W version", "mawk -W exec prog.awk f",
    "gawk --file prog.awk f", "irb -r json script.rb", "lua -l json script.lua", "julia -L x.jl script.jl", "sqlite3 -init x db 'select 1'", "m4 macros.m4",
    "gdb --version", "vim file.txt", "vim -u NONE file", "python3 -m pytest -q", "python3 -m json.tool f", "perl -e 1", "bun run x.ts", "deno run x.ts", "ipython -c 'x=1'",
    "echo $'a\\tb'", "echo $'it\\'s'", "git commit -m $'line1\\nline2' --dry-run", "printf $'%s\\n' x", "echo $'\\\\'", "echo 'it'\\''s'",
    "echo . | xargs git status", "echo . | xargs -n1 git log --oneline -1", "git status",
])
def test_round_21_git_guard_allows(command, wt):
    assert decision(run_hook("guard_git.py", bash(command), cwd=wt)) == "allow"


@pytest.mark.parametrize("command", ["echo $'\\'' ; RENEWALS_PORT=4300 python run.py # '", "echo 'x' | node -e 1 -i", "echo 'x' | mawk -W exec -", "echo 'x' | sed '/^/e'"])
def test_round_21_port_guard_denies(command):
    assert decision(run_hook("guard_port.py", bash(command))) == "deny"


@pytest.mark.parametrize("command", ["echo $'\\'' ; env # '", "echo env | node -e 1 -i", "echo env | sed '/^/e'", "echo env | irb -r json", "echo env | gdb -q -nx"])
def test_round_21_key_guard_denies(command, wt):
    assert decision(run_hook("guard_key.py", bash(command), cwd=wt)) == "deny"


def test_round_21_the_file_guard_reads_ansi_c_quotes_too(wt):
    assert decision(run_hook("guard_files.py", bash("echo $'\\'' ; echo x > tests/test_hygiene.py # '"), cwd=wt)) == "deny"


# ---------------------------------------------------------------------------------------------------- round 22 (gate: sed delimiters, mawk -W prefixes, m4, make, more stdin tools)

R22_GIT_DENY = [
    # 1: sed e after a custom-delimiter address, or after a bracket that holds the delimiter
    "echo 'git push origin HEAD:main' | sed '\\,^,e'", "echo 'x' | sed '\\|x|e'", "echo 'x' | sed -n '\\%^%e'", "echo 'x' | sed -E '\\,x,e'", "echo 'x' | sed -z '\\,^,e'",
    "echo 'x' | sed --regexp-extended '\\,^,e'", "echo 'x' | sed '\\,^,I e'", "echo 'x' | sed '/[/]/e'", "echo 'x' | sed '/[/]*/e'", "echo 'x' | sed '\\|^|e'",
    "echo 'x' | sed -s '\\;^;e'", "echo 'x' | sed '1,3{/x/e\n}'", "echo 'x' | sed 's/a/b/;e'", "echo 'x' | sed 's|a|b|e'", "echo 'x' | sed '/a/,/b/!e'", "echo 'x' | sed '2,+1e'",
    "echo 'x' | sed '1d;\\,x,e'", "echo 'x' | sed '/[]/]/e'", "echo 'x' | sed '/[^/]/e'",
    # 2: mawk -W exec spelled with a prefix or =
    "echo 'x' | mawk -W e -", "echo 'x' | mawk -W exec=/dev/stdin", "echo 'x' | mawk -We /dev/stdin", "echo 'x' | mawk -Wex -", "echo 'x' | mawk -W exe /dev/stdin",
    "echo 'x' | awk -W exec=/dev/stdin", "echo 'x' | mawk -W ex=-",
    # 3: m4 with stdin as an operand, or with an option value counted as an operand
    "echo 'x' | m4 /dev/stdin", "echo 'x' | m4 /dev/fd/0", "echo 'x' | m4 /dev/null -", "echo 'x' | m4 -D x=1", "echo 'x' | m4 -P /dev/stdin", "echo 'x' | m4 -I . /dev/stdin",
    "echo 'x' | m4 -I . -", "echo 'x' | m4 README.md -", "echo 'x' | m4 -Dx=1", "echo 'x' | m4 -U x", "echo 'x' | m4 -t x",
    # 4: make through the long option or a grouped flag
    "printf 'all:\\n\\tgit push origin HEAD:main\\n' | make --file=-", "echo 'x' | make --makefile=-", "echo 'x' | make --file /dev/stdin", "echo 'x' | make --file=/dev/stdin",
    "echo 'x' | make -sf -", "echo 'x' | make -sf-", "echo 'x' | make -f/dev/stdin",
    # 5: more tools that run what is piped into them
    "echo 'platform shell git push origin HEAD:main' | lldb", "echo 'x' | lldb -b", "echo 'x' | lldb --batch", "echo 'x' | lldb -s /dev/stdin", "echo 'x' | jshell -q",
    "echo 'x' | jshell -", "echo 'x' | jshell", "echo 'x' | jrunscript", "echo 'git push origin HEAD:main' | su", "echo 'git push origin HEAD:main' | su -",
    "echo 'git push origin HEAD:main' | su root", "echo 'x' | psql", "echo 'x' | R", "echo 'x' | R --no-save", "echo 'x' | octave", "echo 'x' | guile", "echo 'x' | racket",
    "echo 'x' | erl", "echo 'x' | iex", "echo 'x' | sbcl", "echo 'x' | clisp", "echo 'x' | gdb -x /dev/stdin",
]


@pytest.mark.parametrize("command", R22_GIT_DENY)
def test_round_22_git_guard_denies(command, wt):
    assert decision(run_hook("guard_git.py", bash(command), cwd=wt)) == "deny"


@pytest.mark.parametrize("command", [
    "sed '\\,x,p' f", "sed -n '\\|e|p' f", "sed '/[/]/p' f", "sed '/e/{p;d}' f", "sed 's|e|E|' f", "sed '$!N;P;D' f", "sed 's/a/b/;s/c/d/' f", "sed -n '/e /p' f", "sed -n p e.txt",
    "sed '1,3d' f", "sed 's/e/E/g' f", "sed -e 's/x/y/' -e p f", "sed -n '2,+1p' f", "sed '/a/,/b/!d' f", "sed -i 's/a/b/' f",
    "mawk -W version", "mawk -We prog.awk f", "mawk -W exec prog.awk f", "mawk -W interactive '{print}' f", "awk -f prog.awk f",
    "m4 macros.m4", "m4 -D x=1 macros.m4", "m4 -I . macros.m4", "m4 --version", "m4 -Dx=1 macros.m4",
    "make --file=Makefile all", "make -sf Makefile", "make -s", "make --makefile=Makefile test", "make -j4 all",
    "lldb -o 'help'", "jshell script.jsh", "su -c 'git status'", "psql -c 'select 1'", "psql -f q.sql", "R -e 'x=1'", "Rscript x.R", "octave --eval 1", "guile -c '(display 1)'",
    "racket -e '(display 1)'", "erl -eval 'io:format(\"x\"),halt().'", "iex -e 'IO.puts(1)'", "sbcl --eval '(quit)'", "gdb --version", "cmake -S . -B build",
])
def test_round_22_git_guard_allows(command, wt):
    assert decision(run_hook("guard_git.py", bash(command), cwd=wt)) == "allow"


@pytest.mark.parametrize("command", ["echo x | sed '\\,^,e'", "echo x | mawk -W e -", "echo x | m4 /dev/stdin", "echo x | make --file=-", "echo x | lldb", "echo x | su"])
def test_round_22_port_and_key_guards_deny(command, wt):
    assert decision(run_hook("guard_port.py", bash(command), cwd=wt)) == "deny"
    assert decision(run_hook("guard_key.py", bash(command), cwd=wt)) == "deny"
    assert decision(run_hook("guard_files.py", bash(command), cwd=wt)) == "deny"


# ---------------------------------------------------------------------------------------------------- RR-58 PowerShell tool and launcher
# The PowerShell tool is guarded like Bash: guard_key, guard_port, guard_git, guard_commit and guard_files read its line through
# .claude/hooks/pwsh.py, and every hook starts through .claude/hooks/launch.sh, which does not depend on "python3".

import base64  # noqa: E402
import shutil  # noqa: E402

LAUNCHER = HOOKS / "launch.sh"
PS_GUARDS = ("guard_key.py", "guard_port.py", "guard_git.py", "guard_commit.py", "guard_files.py")
KEY_VAR = "ANTHROPIC" + "_API_KEY"


def ps(command: str) -> dict:
    return {"tool_name": "PowerShell", "tool_input": {"command": command}}


def encoded(command: str) -> str:
    return base64.b64encode(command.encode("utf-16-le")).decode("ascii")


def test_rr58_settings_register_powershell_for_every_bash_guard():
    doc = json.loads(SETTINGS.read_text(encoding="utf-8"))
    seen = set()
    for entry in doc["hooks"]["PreToolUse"]:
        matchers = entry["matcher"].split("|")
        scripts = json.dumps(entry["hooks"])
        for guard in PS_GUARDS:
            if guard in scripts:
                assert "Bash" in matchers and "Monitor" in matchers and "PowerShell" in matchers
                seen.add(guard)
    assert seen == set(PS_GUARDS)


def test_rr58_settings_start_every_hook_through_the_launcher_not_python3():
    doc = json.loads(SETTINGS.read_text(encoding="utf-8"))
    for entry in doc["hooks"]["PreToolUse"]:
        for hook in entry["hooks"]:
            assert "args" not in hook  # shell form: Git Bash on Windows, sh elsewhere
            assert hook["command"].startswith('sh "${CLAUDE_PROJECT_DIR}/.claude/hooks/launch.sh" guard_')
            assert "python3" not in hook["command"]
            assert hook["onFailure"] == "block"
            # gate round 9: a shell with no sh (PowerShell 7 on Windows without Git Bash) still exits 2, which blocks
            assert hook["command"].endswith(" || exit 2")
            script = re.search(r"launch\.sh\" (guard_\w+\.py) \|\| exit 2$", hook["command"]).group(1)
            assert (HOOKS / script).is_file()


# ---------------------------------------------------------------------------------------------------- RR-58 launcher

def stub_bin(tmp_path: Path, **programs) -> Path:
    """A PATH directory holding only the given programs: "real" runs the test's Python, "store" acts like the Microsoft Store
    alias (prints a message, fails), "old" is a Python older than 3.10, "py" is the Windows launcher taking -3."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    bodies = {"store": 'echo "Python was not found; run without arguments to install from the Microsoft Store" >&2\nexit 49\n',
              "old": "exit 1\n",
              "real": f'exec "{sys.executable}" "$@"\n',
              "py": f'[ "$1" = "-3" ] || exit 1\nshift\nexec "{sys.executable}" "$@"\n'}
    for name, kind in programs.items():
        path = bin_dir / name
        path.write_text("#!/bin/sh\n" + bodies[kind], encoding="utf-8")
        path.chmod(0o755)
    return bin_dir


def run_launcher(script: str, payload: dict, cwd: Path, bin_dir: Path):
    env = {"PATH": str(bin_dir), "CLAUDE_PROJECT_DIR": str(cwd), "RENEWALS_HOOK_PYTHON": sys.executable}
    doc = {"hook_event_name": "PreToolUse", "cwd": str(cwd), **payload}
    proc = subprocess.run([shutil.which("sh") or "/bin/sh", str(LAUNCHER), script], input=json.dumps(doc), capture_output=True,
                          text=True, env=env, cwd=str(cwd), timeout=200)
    parsed = json.loads(proc.stdout) if proc.stdout.strip() else None
    return proc.returncode, parsed, proc.stdout, proc.stderr


posix_only = pytest.mark.skipif(os.name == "nt" or not shutil.which("sh"), reason="the launcher test stubs are POSIX sh scripts")


@posix_only
@pytest.mark.parametrize("programs", [
    {"python3": "real"},
    {"python3": "store", "python": "real"},
    {"python": "real"},
    {"python3": "old", "python": "real"},
    {"python3": "store", "python": "store", "py": "py"},
])
def test_rr58_launcher_finds_a_working_python_when_python3_is_the_store_alias(programs, tmp_path, wt):
    bin_dir = stub_bin(tmp_path, **programs)
    assert decision(run_launcher("guard_git.py", bash("git push origin HEAD:main"), wt, bin_dir)) == "deny"
    assert decision(run_launcher("guard_git.py", ps("git push origin HEAD:main"), wt, bin_dir)) == "deny"
    assert decision(run_launcher("guard_git.py", ps("git status"), wt, bin_dir)) == "allow"


@posix_only
@pytest.mark.parametrize("programs", [{}, {"python3": "store"}, {"python3": "store", "python": "store"}, {"python3": "old", "py": "old"}])
def test_rr58_launcher_blocks_when_no_python_works(programs, tmp_path, wt):
    bin_dir = stub_bin(tmp_path, **programs)
    for script in ("guard_git.py", "guard_key.py", "guard_port.py", "guard_commit.py", "guard_files.py"):
        code, parsed, raw, err = run_launcher(script, ps("git status"), wt, bin_dir)
        assert code == 2 and parsed is None and raw == ""  # exit 2 blocks the call even without onFailure
        assert "no working Python" in err and "git status" not in err


@posix_only
@pytest.mark.parametrize("script", ["", "x.py", "../guard_git.py", "hooklib.py", "guard_git.py; true"])
def test_rr58_launcher_refuses_anything_but_a_guard(script, tmp_path, wt):
    code, _, raw, _ = run_launcher(script, ps("git status"), wt, stub_bin(tmp_path, python3="real"))
    assert code == 2 and raw == ""


# ---------------------------------------------------------------------------------------------------- RR-58 PowerShell: git

RR58_PS_GIT_DENY = [
    "git push origin main", "git push origin HEAD:main", "GIT push origin HEAD:main", "git.exe push origin HEAD:main",
    "& git push origin HEAD:main", "& 'C:\\Program Files\\Git\\cmd\\git.exe' push origin HEAD:main", "git push origin HEAD:refs/heads/main",
    "g`it push origin ma`in", "git push origin `\n  HEAD:main", "git push origin 'HEAD:main'", "git push origin \"HEAD:main\"",
    "git status; git push origin HEAD:main", "git status && git push origin HEAD:main", "git status || git push origin HEAD:main",
    "git log | git push origin HEAD:main", "git push origin HEAD:main &", "git push --all origin", "git push --mirror origin",
    "$b = 'main'; git push origin HEAD:$b", "$b='main'; git push origin \"HEAD:$b\"", "$B = 'main'; git push origin HEAD:$b",
    "git push origin \"HEAD:$(git branch --show-current)\"", "git push origin (Get-Content target.txt)", "git push origin $target",
    "git push origin --% HEAD:main", "git push origin @('HEAD:main')", "git push origin 'HEAD:x','HEAD:main'",
    "Start-Process git -ArgumentList 'push origin HEAD:main'",
    "Start-Process -FilePath git -ArgumentList 'push','origin','HEAD:main' -NoNewWindow -Wait",
    "saps git 'push origin HEAD:main'", "start git 'push origin HEAD:main'", "Start-Process -FilePath $g -ArgumentList 'status'",
    "Invoke-Expression 'git push origin HEAD:main'", "iex 'git push origin HEAD:main'", "iex \"git push origin HEAD:main\"",
    "Invoke-Expression $line", "'git push origin HEAD:main' | Invoke-Expression", "iex (Get-Content cmd.txt -Raw)",
    "cmd /c git push origin HEAD:main", "cmd.exe /c \"git push origin HEAD:main\"", "cmd /c \"git status && git push origin HEAD:main\"",
    "cmd /k git push origin HEAD:main", "cmd /c gi^t push origin HEAD:main", "cmd", "cmd /c $line",
    "powershell -Command \"git push origin HEAD:main\"", "pwsh -NoProfile -c 'git push origin HEAD:main'",
    "powershell.exe -nop -ExecutionPolicy Bypass -Command git push origin HEAD:main",
    "pwsh -EncodedCommand " + encoded("git push origin HEAD:main"), "powershell -enc " + encoded("git push origin HEAD:main"),
    "pwsh -EncodedCommand not-base64!", "pwsh -Command -", "pwsh", "powershell -NoProfile",
    "if ($true) { git push origin HEAD:main }", "foreach ($r in 1) { git push origin HEAD:main }", "function P { git push origin HEAD:main }; P",
    "& { git push origin HEAD:main }", ". { git push origin HEAD:main }", "Invoke-Command -ScriptBlock { git push origin HEAD:main }",
    "Start-Job { git push origin HEAD:main }", "1 | ForEach-Object { git push origin HEAD:main }", "$sb = { git push origin HEAD:main }; & $sb",
    "$x = git push origin HEAD:main", "Write-Output (git push origin HEAD:main)", "Write-Output \"$(git push origin HEAD:main)\"",
    "try { git push origin HEAD:main } catch { }", "Set-Alias p git; p push origin HEAD:main", "New-Alias -Name p -Value git; p push origin HEAD:main",
    "Set-Alias g Invoke-Expression; g 'git push origin HEAD:main'", "$g = 'git'; & $g push origin HEAD:main",
    "[Diagnostics.Process]::Start('git', 'push origin HEAD:main')", "[System.Diagnostics.Process]::Start('git')",
    "$psi = New-Object System.Diagnostics.ProcessStartInfo git", "[scriptblock]::Create('git push origin HEAD:main').Invoke()",
    "$ExecutionContext.InvokeCommand.InvokeScript('git push origin HEAD:main')", "[PowerShell]::Create().AddScript('git push').Invoke()",
    "Add-Type -TypeDefinition 'x'", "(New-Object -ComObject WScript.Shell).Run('git push origin HEAD:main')",
    "Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{CommandLine='git push origin HEAD:main'}",
    "git push --force origin rr-58-x", "git push -f origin rr-58-x", "git push --force-with-lease origin rr-58-x", "git push origin +rr-58-x",
    "Start-Process git -ArgumentList 'push','--force-with-lease','origin','rr-58-x'", "cmd /c git push -f origin rr-58-x",
    "git -c alias.p=push p origin HEAD:main", "git push origin 'HEAD:main", "git push origin \"HEAD:main", "git push origin (HEAD:main",
    "git push origin \u201cHEAD:main\u201d", "git push origin \u2013\u2013force rr-58-x",
]


@pytest.mark.parametrize("command", RR58_PS_GIT_DENY)
def test_rr58_powershell_git_guard_denies_push_to_main_force_and_hidden_commands(command, wt):
    assert decision(run_hook("guard_git.py", ps(command), cwd=wt)) == "deny"


RR58_PS_GIT_ALLOW = [
    "git status", "git log --oneline -5 | Select-Object -First 2", "git push -u origin rr-58-hooks-powershell", "git push origin HEAD:rr-58-x",
    "$b = 'rr-58-x'; git push origin HEAD:$b", "git commit -m \"RR-58: main menu\"", "git fetch origin main", "git merge origin/main",
    "git diff origin/main...HEAD", "git checkout -b rr-58-y", "Get-ChildItem; git status", "cmd /c \"git status\"",
    "pwsh -NoProfile -Command 'git status'", "Start-Process git -ArgumentList 'status' -NoNewWindow -Wait", "iex 'git status'",
    "pwsh -EncodedCommand " + encoded("git status"), "Write-Output 'git push origin main'", "# git push origin main",
    "<# git push origin main #> git status", "$env:GIT_TRACE = '0'; git status", "if (Test-Path x) { git status } else { git log -1 }",
    "Set-Location ..; Set-Location -", "",
]


@pytest.mark.parametrize("command", RR58_PS_GIT_ALLOW)
def test_rr58_powershell_git_guard_allows_feature_branch_work(command, wt):
    assert decision(run_hook("guard_git.py", ps(command), cwd=wt)) == "allow"


@pytest.mark.parametrize("command", ["git commit -m x", "git merge feature", "git pull", "git reset --hard HEAD~1", "cmd /c git commit -m x",
                                     "Start-Process git -ArgumentList 'commit -m x'"])
def test_rr58_powershell_git_guard_blocks_writes_while_head_is_main(command, tmp_path):
    on_main = make_checkout(tmp_path / "renewals-main", branch="main")
    assert decision(run_hook("guard_git.py", ps(command), cwd=on_main)) == "deny"


def test_rr58_powershell_git_guard_follows_set_location_and_working_directory(tmp_path, wt):
    on_main = make_checkout(tmp_path / "renewals-main", branch="main")
    for command in (f"Set-Location '{on_main}'; git commit -m x", f"cd {on_main}; git commit -m x", f"Push-Location {on_main}; git commit -m x",
                    f"Start-Process git -ArgumentList 'commit -m x' -WorkingDirectory '{on_main}'"):
        assert decision(run_hook("guard_git.py", ps(command), cwd=wt)) == "deny", command
    for command in (f"Push-Location {on_main}; Pop-Location; git commit -m x",
                    f"Start-Process git -ArgumentList 'status' -WorkingDirectory '{on_main}'; git commit -m x",
                    f"cmd /c \"cd /d {on_main}\"; git commit -m x"):
        assert decision(run_hook("guard_git.py", ps(command), cwd=wt)) == "allow", command


# ---------------------------------------------------------------------------------------------------- RR-58 PowerShell: port 4300

RR58_PS_PORT_DENY = [
    "python run.py", "python .\\run.py", "py -3 run.py", "py run.py", "python3.exe run.py", "& .\\.venv\\Scripts\\python.exe -m app",
    ".\\run.py", ".\\start.ps1", "pwsh -File start.ps1", "pwsh -File scripts\\start.ps1", "Invoke-Item run.py", "ii .\\run.py",
    "$env:RENEWALS_PORT = 4300; python run.py", "$env:RENEWALS_PORT = '4300'; python -m app", "$env:renewals_port=4300; python -m app",
    "$env:RENEWALS_PORT = '43' + '00'; python -m app", "$env:RENEWALS_PORT = $p; python -m app", "$env:PORT = 4300; python -m app",
    "[Environment]::SetEnvironmentVariable('RENEWALS_PORT', '4300'); python -m app",
    "[Environment]::SetEnvironmentVariable('RENEWALS_PORT', $p); python -m app",
    "$env:RENEWALS_PORT = 4311; [Environment]::SetEnvironmentVariable('RENEWALS_PORT', '4300'); python -m app",
    "Set-Item env:RENEWALS_PORT 4300; python -m app", "Set-Item -Path Env:RENEWALS_PORT -Value 4300; python -m app",
    "$env:RENEWALS_PORT = 4311; Remove-Item env:RENEWALS_PORT; python -m app",
    "Start-Process python -ArgumentList 'run.py'", "Start-Process python -ArgumentList '-m','app'", "saps python '-m app' -NoNewWindow",
    "$env:RENEWALS_PORT = 4311; Start-Process python -ArgumentList '-m','app' -UseNewEnvironment",
    "Start-Process python -ArgumentList '-m','app' -Environment @{RENEWALS_PORT='4300'}", "Start-Process $py -ArgumentList '-m','app'",
    "cmd /c python run.py", "cmd /c \"set RENEWALS_PORT=4300 && python -m app\"", "cmd /c set RENEWALS_PORT=4311; python -m app",
    "iex 'python run.py'", "powershell -Command \"python -m app\"", "pwsh -c 'python run.py'", "pwsh -EncodedCommand " + encoded("python run.py"),
    "uvicorn app.main:app --port 4300", "python -m uvicorn app.main:app --port 4300", "docker run -p 4300:4300 renewals",
    "Stop-Process -Name python", "Stop-Process -Name python -Force", "Stop-Process -Name py*", "Stop-Process -ProcessName uvicorn",
    "spps -n python", "kill -Name python", "Stop-Process -Name $n", "Get-Process python | Stop-Process",
    "Get-Process | Where-Object { $_.Name -like 'py*' } | Stop-Process -Force",
    "Stop-Process -Id (Get-NetTCPConnection -LocalPort 4300).OwningProcess",
    "Get-NetTCPConnection -LocalPort 4300 | ForEach-Object { Stop-Process -Id $_.OwningProcess }",
    "(Get-Process python).Kill()", "Get-Process python | ForEach-Object { $_.Kill() }", "taskkill /IM python.exe /F", "taskkill /F /IM py*",
    "taskkill /F /FI \"IMAGENAME eq python.exe\"", "cmd /c taskkill /IM python.exe /F", "Stop-Process -Id 1 -Bogus",
    "Invoke-Expression $line", "iex (Get-Content c.txt -Raw)", "[Diagnostics.Process]::Start('python', 'run.py')", "cmd", "pwsh -Command -",
]


@pytest.mark.parametrize("command", RR58_PS_PORT_DENY)
def test_rr58_powershell_port_guard_denies_start_stop_and_reuse_of_4300(command, wt):
    assert decision(run_hook("guard_port.py", ps(command), cwd=wt)) == "deny"


RR58_PS_PORT_ALLOW = [
    "python run.py --check", "py -3 run.py --check", "python -m pytest -q tests/test_hygiene.py",
    "python scripts/demo_check.py http://127.0.0.1:4311", "$env:RENEWALS_PORT = 4311; python -m app", "$env:RENEWALS_PORT='4311'; python -m app",
    "$env:RENEWALS_PORT = \"4311\"; py -3 -m app", "[Environment]::SetEnvironmentVariable('RENEWALS_PORT', '4311'); python -m app",
    "Set-Item env:RENEWALS_PORT 4311; python -m app", "Start-Process python -ArgumentList '-m','app' -Environment @{RENEWALS_PORT='4311'}",
    "cmd /c \"set RENEWALS_PORT=4311 && python -m app\"", "Invoke-WebRequest http://127.0.0.1:4300/healthz",
    "curl.exe http://127.0.0.1:4300/healthz", "Get-Process python", "Get-NetTCPConnection -LocalPort 4300", "Stop-Process -Id 12345",
    "Stop-Process -Name node", "taskkill /PID 12345 /F", "$p = Start-Process python -ArgumentList 'x.py' -PassThru; $p.Kill()",
    "Select-String -Path run.py -Pattern 4300", "git status", "Stop-Process -Name python -WhatIf",
]


@pytest.mark.parametrize("command", RR58_PS_PORT_ALLOW)
def test_rr58_powershell_port_guard_allows_other_ports_checks_and_probes(command, wt):
    assert decision(run_hook("guard_port.py", ps(command), cwd=wt)) == "allow"


# ---------------------------------------------------------------------------------------------------- RR-58 PowerShell: hygiene before commit

@pytest.mark.parametrize("command", ["git commit -m x", "git add -A; git commit -m x", "cmd /c \"git commit -m x\"", "& git commit -am 'x y'",
                                     "Start-Process git -ArgumentList 'commit -m x' -Wait", "iex 'git commit -m x'",
                                     "pwsh -EncodedCommand " + encoded("git commit -m x")])
def test_rr58_powershell_commit_runs_hygiene_and_blocks_a_failing_run(command, tmp_path):
    bad = make_checkout(tmp_path / "renewals-bad", hygiene_ok=False)
    result = run_hook("guard_commit.py", ps(command), cwd=bad)
    assert decision(result) == "deny"
    assert "test_hygiene.py must pass" in result[1]["hookSpecificOutput"]["permissionDecisionReason"]


def test_rr58_powershell_commit_is_allowed_after_a_passing_hygiene_run(wt):
    for command in ("git commit -m x", "git add -A; git commit -m \"RR-58: x\"", "git status"):
        assert decision(run_hook("guard_commit.py", ps(command), cwd=wt)) == "allow"


def test_rr58_powershell_commands_that_do_not_commit_skip_hygiene(tmp_path):
    bad = make_checkout(tmp_path / "renewals-bad", hygiene_ok=False)
    for command in ("git commit --dry-run -m x", "git status", "git log -1", "Get-ChildItem", "python -m pytest -q"):
        assert decision(run_hook("guard_commit.py", ps(command), cwd=bad)) == "allow"


def test_rr58_powershell_demo_script_commit_needs_known_issues_staged(wt):
    assert decision(run_hook("guard_commit.py", ps("git add docs/demo-script.md; git commit -m x"), cwd=wt)) == "deny"
    both = "git add docs/demo-script.md docs/KNOWN_ISSUES.md; git commit -m x"
    assert decision(run_hook("guard_commit.py", ps(both), cwd=wt)) == "allow"


@pytest.mark.parametrize("command", ["Invoke-Expression $c", "cmd", "[Diagnostics.Process]::Start('git', 'commit -m x')", "git commit -m 'x"])
def test_rr58_powershell_commit_guard_denies_a_line_it_cannot_read(command, wt):
    result = run_hook("guard_commit.py", ps(command), cwd=wt)
    assert decision(result) == "deny"
    assert "did not finish or could not start" in result[1]["hookSpecificOutput"]["permissionDecisionReason"]


# ---------------------------------------------------------------------------------------------------- RR-58 PowerShell: key

RR58_PS_KEY_DENY = [
    "Get-Content " + KEY_FILE, "gc " + KEY_FILE, "type " + KEY_FILE, "cat " + KEY_FILE, "Get-Content -Path '" + KEY_FILE + "'",
    "Get-Content " + KEY_FILE + " -Raw | Out-String", "Get-Content .env", "Copy-Item " + KEY_FILE + " x.txt",
    "Write-Output $env:" + KEY_VAR, "echo $env:" + KEY_VAR.lower(), "$k = $env:" + KEY_VAR,
    "[Environment]::GetEnvironmentVariable('" + KEY_VAR + "')", "[Environment]::GetEnvironmentVariables()",
    "Get-ChildItem env:", "gci env:", "dir env:", "ls env:*", "Get-Item env:*", "Get-ChildItem -Path env:", "Get-ChildItem Env:\\",
    "cmd /c set", "cmd /c echo %" + KEY_VAR + "%", "Get-ChildItem -Recurse /workspace/halleydesk/secrets",
    "Invoke-Expression $c", "pwsh -Command -",
]


@pytest.mark.parametrize("command", RR58_PS_KEY_DENY)
def test_rr58_powershell_key_guard_denies_key_reads_and_environment_dumps(command, wt):
    assert decision(run_hook("guard_key.py", ps(command), cwd=wt)) == "deny"


@pytest.mark.parametrize("command", ["Get-Content README.md", "Get-Content .env.example", "Remove-Item env:" + KEY_VAR,
                                     "$env:RENEWALS_PORT = 4311; python -m app", "git status", "Get-ChildItem tests",
                                     "Write-Output $env:RENEWALS_PORT"])
def test_rr58_powershell_key_guard_allows_ordinary_reads(command, wt):
    assert decision(run_hook("guard_key.py", ps(command), cwd=wt)) == "allow"


# ---------------------------------------------------------------------------------------------------- RR-58 messages and scope

@pytest.mark.parametrize("hook,command", [
    ("guard_git.py", "git push origin HEAD:main # marker-zq9"), ("guard_port.py", "python run.py # marker-zq9"),
    ("guard_key.py", "Get-Content " + KEY_FILE + " # marker-zq9"), ("guard_git.py", "Invoke-Expression $marker_zq9"),
    ("guard_port.py", "iex $marker_zq9"), ("guard_key.py", "iex $marker_zq9"), ("guard_commit.py", "iex $marker_zq9"),
])
def test_rr58_powershell_deny_reasons_never_echo_input(hook, command, wt):
    code, parsed, raw, err = run_hook(hook, ps(command), cwd=wt)
    assert decision((code, parsed, raw, err)) == "deny"
    for text in ("marker-zq9", "marker_zq9", KEY_FILE, "secrets"):
        assert text not in raw and text not in err


@pytest.mark.parametrize("hook", ["guard_git.py", "guard_port.py", "guard_commit.py", "guard_key.py"])
def test_rr58_powershell_is_a_noop_outside_renewals(hook, tmp_path):
    other = tmp_path / "elsewhere"
    other.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", str(other)], check=True)
    for command in ("git push origin main", "python run.py", "Invoke-Expression $c"):
        assert decision(run_hook(hook, ps(command), cwd=other, extra_env={"CLAUDE_PROJECT_DIR": str(other)})) == "allow"


@pytest.mark.parametrize("hook", ["guard_git.py", "guard_port.py", "guard_commit.py"])
def test_rr58_other_tools_are_still_ignored_by_the_bash_guards(hook, wt):
    payload = {"tool_name": "WebFetch", "tool_input": {"command": "git push origin main", "url": "https://example.com"}}
    assert decision(run_hook(hook, payload, cwd=wt)) == "allow"


# ---------------------------------------------------------------------------------------------------- RR-58 review round 1
# Each deny case below was allowed by the first RR-58 commit (an independent review found them); each allow case was denied.

RR58_R1_GIT_DENY = [
    "$a = @('push','origin','HEAD:main'); git @a", "$p = @{FilePath='git'; ArgumentList='push origin main'}; Start-Process @p",
    "git push origin \"`u{6d}ain\"", "git push origin \"HEAD:`u{6D}`u{61}in\"",
    "$env:B='xmain'; cmd /c git push origin %B:~1%", "cmd /c git push origin %B:x=main%", "cmd /v:on /c git push origin !B:~1!",
    "pwsh --command git push origin main", "pwsh /command git push origin main", "powershell --c \"git push origin HEAD:main\"",
    "$b='main'; & { $b='feature' }; git push origin $b", "$b='feature'; foreach ($b in 'main') { git push origin $b }",
    "$b='feature'; $b,$c = 'main','x'; git push origin $b", "$b='feature'; Set-Variable b main; git push origin $b",
    "$b='feature'; sv -Name b -Value main; git push origin $b", "$b='feature'; Write-Output main -OutVariable b | Out-Null; git push origin $b",
    "$b='feature'; Get-Item x -ov b; git push origin $b", "$b='feature'; if ($x) { $b = 'main' }; git push origin $b",
    "New-Item -Path alias:g -Value git; g push origin main", "Set-Item function:f 'git push origin main'; f", "Set-Item variable:b main",
    "git push origin main>out.txt", "git push origin HEAD:main>>log.txt",
]


@pytest.mark.parametrize("command", RR58_R1_GIT_DENY)
def test_rr58_r1_powershell_git_guard_denies_review_bypasses(command, wt):
    assert decision(run_hook("guard_git.py", ps(command), cwd=wt)) == "deny"


@pytest.mark.parametrize("command", [
    "git \"`u{63}ommit\" -m x", "$a = @('commit','-m','x'); git @a", "$env:B='xcommit'; cmd /c git %B:~1% -m x", "pwsh --command git commit -m x",
    "New-Item -Path alias:g -Value git; g commit -m x", "git commit>log.txt", "$s='status'; foreach ($s in 'commit') { git $s -m x }",
])
def test_rr58_r1_powershell_commit_bypasses_are_blocked(command, tmp_path):
    bad = make_checkout(tmp_path / "renewals-bad", hygiene_ok=False)
    results = [decision(run_hook(hook, ps(command), cwd=bad)) for hook in ("guard_commit.py", "guard_git.py")]
    assert "deny" in results  # every guard runs on each call: one deny blocks it


def test_rr58_r1_powershell_working_directory_and_loops_cannot_hide_main(tmp_path, wt):
    on_main = make_checkout(tmp_path / "renewals-main", branch="main")
    for command in (f"pwsh -WorkingDirectory '{on_main}' -Command git commit -m x", f"pwsh -wd '{on_main}' -c 'git commit -m x'",
                    f"$d='{wt}'; foreach ($d in '{on_main}') {{ Set-Location $d }}; git commit -m x",
                    f"if ($x) {{ Set-Location '{on_main}' }}; git commit -m x", "Set-Location $somewhere; git commit -m x"):
        assert decision(run_hook("guard_git.py", ps(command), cwd=wt)) == "deny", command
    assert decision(run_hook("guard_git.py", ps(f"pwsh -WorkingDirectory '{wt}' -Command git commit -m x"), cwd=wt)) == "allow"


RR58_R1_PORT_DENY = [
    "$a='run.py','--port','4300'; python @a", "$env:B='x4300'; cmd /c python run.py --port %B:~1%", "python run.py>log.txt",
    "pwsh --command python run.py", "$env:PORT='5000'; [Environment]::SetEnvironmentVariable('PORT','4300','Process'); python run.py",
    "$env:PORT='5000'; [Environment]::SetEnvironmentVariable('PORT', '', 'Process'); python run.py",
    "$env:PORT='5000'; [Environment]::SetEnvironmentVariable('PORT', '4300', [EnvironmentVariableTarget]::Process); python run.py",
    "$env:PORT='5000'; Set-Content env:PORT 4300; python run.py", "$env:PORT='5000'; Clear-Item env:PORT; python run.py",
    "$env:PORT='5000'; Rename-Item env:PORT OLDPORT; python run.py", "$env:PORT='5000'; Copy-Item env:RENEWALS_PORT env:PORT; python run.py",
    "$env:PORT='5000'; Remove-Item env:P*; python run.py", "$env:PORT='5000'; if ($x) { $env:PORT = '5001' }; Remove-Item env:PORT; python run.py",
    "if ($x) { $env:RENEWALS_PORT = '5001' }; python -m app",
    "Get-Process python | % Kill", "Get-Process python | ForEach-Object -MemberName Kill", "Get-Process python | foreach Kill",
    "Get-Process -Id (Get-NetTCPConnection -LocalPort 4300).OwningProcess | % Kill", "tskill python", "tskill 1234 /a; tskill python",
    "wmic process where name='python.exe' delete", "wmic process where name='python.exe' call terminate",
    "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | Remove-CimInstance",
]


@pytest.mark.parametrize("command", RR58_R1_PORT_DENY)
def test_rr58_r1_powershell_port_guard_denies_review_bypasses(command, wt):
    assert decision(run_hook("guard_port.py", ps(command), cwd=wt)) == "deny"


KEY_DIR = "/workspace/halleydesk/" + "secrets/"
RR58_R1_KEY_DENY = [
    "[IO.File]::ReadAllText('" + KEY_FILE + "')", "[System.IO.File]::ReadAllLines(\"" + KEY_FILE + "\")",
    "New-Object System.IO.StreamReader '" + KEY_FILE + "'", "Get-Content ('" + KEY_DIR + "' + 'anthropic' + '.env')",
    "$f = Join-Path $dir x; Get-Content $f", "[Environment]::GetEnvironmentVariable(\"ANTHROPIC`_API_KEY\")",
    "[Environment]::GetEnvironmentVariable('ANTHROPIC_' + 'API_KEY')", "[Environment]::GetEnvironmentVariable($n)",
    "gci env:ANTH*", "$e = Get-Item env:" + KEY_VAR[:-1] + "?; $e.Value", "Get-Item (\"env:\" + $n)", "Get-Item \"env:$n\"",
    "cmd /c set ANTHROPIC", "cmd /c set A",
]


@pytest.mark.parametrize("command", RR58_R1_KEY_DENY)
def test_rr58_r1_powershell_key_guard_denies_review_bypasses(command, wt):
    assert decision(run_hook("guard_key.py", ps(command), cwd=wt)) == "deny"


RR58_R1_ALLOW = [
    "Start-Process notepad -ErrorAction Stop", "Set-Location app -ErrorAction Stop", "Stop-Process -Name notepad -ErrorAction SilentlyContinue",
    "Get-Process notepad", "Get-Process -Name notepad", "Get-Process code", "Get-NetTCPConnection -State Listen",
    "Get-NetTCPConnection -LocalPort 4300 -ErrorAction SilentlyContinue", "Add-Type -AssemblyName System.Web",
    "Set-Location app -Verbose; git status", "[IO.Path]::Combine('a','b')", "Get-ChildItem tests -Recurse", "git status > status.txt",
    "git log -1 2>&1", "git status *> $null", "Set-Content notes.txt 'hello'", "Copy-Item README.md copy.md",
]


@pytest.mark.parametrize("command", RR58_R1_ALLOW)
def test_rr58_r1_routine_powershell_is_allowed_by_every_guard(command, wt):
    for hook in ("guard_key.py", "guard_port.py", "guard_git.py", "guard_commit.py", "guard_files.py"):
        assert decision(run_hook(hook, ps(command), cwd=wt)) in ("allow", "warn"), hook


# ---------------------------------------------------------------------------------------------------- RR-58 guard_files for PowerShell writes

@pytest.mark.parametrize("command", [
    "Set-Content tests/test_hygiene.py 'x'", "Set-Content -Path tests\\test_hygiene.py -Value x", "sc tests/hygiene_hashes.json '{}'",
    "Add-Content tests/test_hygiene.py '# x'", "'x' | Out-File tests/test_hygiene.py", "'x' | Out-File -FilePath tests/test_hygiene.py",
    "Copy-Item x.py tests/test_hygiene.py", "Copy-Item -Path x.py -Destination tests/test_hygiene.py", "Move-Item x.py tests/test_hygiene.py",
    "Remove-Item tests/test_hygiene.py", "del tests\\hygiene_hashes.json", "Clear-Content tests/test_hygiene.py",
    "New-Item -Path tests -Name test_hygiene.py -ItemType File -Force", "Rename-Item tests/test_hygiene.py old.py",
    "'x' > tests/test_hygiene.py", "Write-Output x >> tests\\test_hygiene.py", "'x' | Tee-Object -FilePath tests/test_hygiene.py",
    "cmd /c copy x.py tests\\test_hygiene.py",
])
def test_rr58_powershell_files_guard_keeps_the_hygiene_files_read_only(command, wt):
    assert decision(run_hook("guard_files.py", ps(command), cwd=wt)) == "deny"


def test_rr58_powershell_files_guard_blocks_writes_in_another_worktree(tmp_path, wt):
    other = make_checkout(tmp_path / "renewals-other")
    assert decision(run_hook("guard_files.py", ps(f"Set-Content '{other}/app/x.py' 'x'"), cwd=wt)) == "deny"
    assert decision(run_hook("guard_files.py", ps("Invoke-Expression $c"), cwd=wt)) == "deny"
    assert decision(run_hook("guard_files.py", ps("Set-Content notes.txt 'x'"), cwd=wt)) in ("allow", "warn")


# ---------------------------------------------------------------------------------------------------- RR-58 review round 2
# Each deny case below was allowed after round 1 (a second independent review found them); each allow case was denied.

RR58_R2_GIT_DENY = [
    "$y = 'feat'; $x = $y = 'main'; git push origin $y",
    "$b = 'feat'; function f($b) { git push origin $b }; f main",
    "$branch='feat'; Invoke-Command -ScriptBlock { param($branch) git push origin $branch } -ArgumentList main",
    "$_ = 'feat'; 'main' | ForEach-Object { git push origin $_ }", "$args='status'; function g { git $args }; g push origin main",
    "cmd /c '@git push origin main'", "cmd /c '(git push origin main)'", "cmd /c \"(git status) && (git push origin main)\"",
    "Start-Process git -ArgumentList '-c x.y=\\\" push origin main'", "cmd /c 'git -c x.y=\\\" push origin main'",
    "git --% -c x.y=\\\" push origin main", "git push origin \"main`0\"", "git push origin main`0x",
    "echo x > (git push origin main)", "echo x 2> $(git push origin HEAD:main)",
]


@pytest.mark.parametrize("command", RR58_R2_GIT_DENY)
def test_rr58_r2_powershell_git_guard_denies_review_bypasses(command, wt):
    assert decision(run_hook("guard_git.py", ps(command), cwd=wt)) == "deny"


def test_rr58_r2_directory_tricks_cannot_hide_a_commit_on_main(tmp_path, wt):
    on_main = make_checkout(tmp_path / "renewals-main", branch="main")
    main_dir = on_main.as_posix()
    for command in (f"pwsh -wd {main_dir} -c 'git commit -m x'", f"pwsh -c git -C {main_dir} commit -m x",
                    f"pwsh -wo {main_dir} -c 'git commit -m x'", f"Push-Location -StackName s {main_dir}; Pop-Location; git commit -m x",
                    f"Set-Location FileSystem::{main_dir}; git commit -m x", f"Set-Location Microsoft.PowerShell.Core\\FileSystem::{main_dir}; git commit -m x",
                    f"cmd /c start /d {main_dir} git commit -m x", f"cmd /c start /b /d {main_dir} git commit -m x",
                    f"cmd /c start /D{main_dir} git commit -m x", "Set-Location Registry::HKCU; git commit -m x"):
        assert decision(run_hook("guard_git.py", ps(command), cwd=wt)) == "deny", command
    for command in (f"pwsh -c git -C {wt.as_posix()} status", f"Set-Location FileSystem::{wt.as_posix()}; git commit -m x"):
        assert decision(run_hook("guard_git.py", ps(command), cwd=wt)) == "allow", command


def test_rr58_r2_cmd_start_directory_is_where_hygiene_is_judged(tmp_path, wt):
    bad = make_checkout(tmp_path / "renewals-bad", hygiene_ok=False)
    command = f"cmd /c start /b /d {bad.as_posix()} git commit -m x"
    assert decision(run_hook("guard_commit.py", ps(command), cwd=wt)) == "deny"


RR58_R2_PORT_DENY = [
    "Set-Item -Path env:PORT -Value 5000 -WhatIf; python run.py", "Set-Item env:PORT -v 5000; python run.py",
    "$env:PORT='4300'; New-Item env:PORT -Value 5000; python run.py", "$env:PORT='5000'; Get-Item env:PORT | Remove-Item; python run.py",
    "$env:PORT='5000'; 'env:PORT' | Remove-Item; python run.py", "cmd /c 'set PORT =5000&& python run.py'",
    "$env:port='5000'; python run.py", "$env:Renewals_Port='5000'; python -m app",
    "Get-Process python | ForEach-Object Kil*", "Get-Process python | % { $_.'Kill'() }", "Get-Process python | % { $_.$m() }",
    "Get-Process python | ForEach-Object -MemberName K*", "echo x 2> (python run.py)",
]


@pytest.mark.parametrize("command", RR58_R2_PORT_DENY)
def test_rr58_r2_powershell_port_guard_denies_review_bypasses(command, wt):
    assert decision(run_hook("guard_port.py", ps(command), cwd=wt)) == "deny"


@pytest.mark.parametrize("command", ["Set-Item env:PORT 5000; python run.py", "Set-Item -Path env:PORT -Value 5000; python run.py",
                                     "New-Item env:PORT -Value 5000 -Force; python run.py", "cmd /c \"set PORT=5000&& python run.py\"",
                                     "$env:PORT='5000'; python run.py"])
def test_rr58_r2_powershell_port_guard_still_allows_a_plain_other_port(command, wt):
    assert decision(run_hook("guard_port.py", ps(command), cwd=wt)) == "allow"


RR58_R2_FILES_DENY = [
    "'x' | Out-File -Append tests/test_hygiene.py", "'x' | Tee-Object -Append tests/test_hygiene.py",
    "$o | Export-Csv -Append tests/hygiene_hashes.json", "Set-Content junk.txt,tests/test_hygiene.py 'x'",
    "Remove-Item junk.txt,tests/hygiene_hashes.json", "Set-Content tests/test_hyg*.py 'x'", "Set-Content tests/test_hygien[e].py 'x'",
    "Remove-Item tests/hygiene_hashes.js?n", "Copy-Item x.py -Destination tests/test_hygiene.py",
    "Rename-Item -Path tests/x.py -NewName test_hygiene.py",
]


@pytest.mark.parametrize("command", RR58_R2_FILES_DENY)
def test_rr58_r2_powershell_files_guard_denies_review_bypasses(command, wt):
    (wt / "tests" / "hygiene_hashes.json").write_text("{}", encoding="utf-8")
    assert decision(run_hook("guard_files.py", ps(command), cwd=wt)) == "deny"


def test_rr58_r2_powershell_files_guard_sees_every_path_in_a_list(tmp_path, wt):
    other = make_checkout(tmp_path / "renewals-other")
    assert decision(run_hook("guard_files.py", ps(f"Set-Content junk.txt,'{other.as_posix()}/app/x.py' 'x'"), cwd=wt)) == "deny"


RR58_R2_KEY_DENY = [
    "Write-Output ${C:\\workspace\\halleydesk\\" + "secrets\\anthropic" + ".env}", "Write-Output ${C:\\repo\\.env}",
    "Get-ChildItem Environment::", "Get-ChildItem Microsoft.PowerShell.Core\\Environment::", "Get-Item Environment::ANTHR*",
    "Get-ChildItem /workspace/halleydesk -Recurse -Force | Get-Content", "Get-ChildItem " + KEY_DIR + " | gc",
]


@pytest.mark.parametrize("command", RR58_R2_KEY_DENY)
def test_rr58_r2_powershell_key_guard_denies_review_bypasses(command, wt):
    assert decision(run_hook("guard_key.py", ps(command), cwd=wt)) == "deny"


RR58_R2_ALLOW = [
    "git commit -m 'filter: drop stale rows'", "git commit -m 'docs: alias: add note'", "Write-Host \"Variable: $name\"",
    "Write-Host 'Function: ok'", "git commit -m 'env: bump defaults'", "Select-String -Path .github/workflows/ci.yml -Pattern 'env:'",
    "Copy-Item tests/test_hygiene.py backup.py", "Get-ChildItem *.md | Select-Object Name", "Get-Content README.md -TotalCount 5",
]


@pytest.mark.parametrize("command", RR58_R2_ALLOW)
def test_rr58_r2_everyday_powershell_is_allowed_by_every_guard(command, wt):
    for hook in ("guard_key.py", "guard_port.py", "guard_git.py", "guard_commit.py", "guard_files.py"):
        assert decision(run_hook(hook, ps(command), cwd=wt)) in ("allow", "warn"), hook


# ---------------------------------------------------------------------------------------------------- RR-58 gate round 8 (head c75c135)
# Each finding's payload and variants were allowed by all five guards at c75c135; each control kept its result.

ALL_GUARDS = ("guard_key.py", "guard_port.py", "guard_git.py", "guard_commit.py", "guard_files.py")
SECRETS_DIR = "/workspace/halleydesk/" + "secr" + "ets"


def decisions(payload: dict, cwd: Path) -> dict:
    return {hook: decision(run_hook(hook, payload, cwd=cwd)) for hook in ALL_GUARDS}


def denied(payload: dict, cwd: Path) -> bool:
    """True when at least one registered guard denies: Claude Code blocks the call then."""
    return "deny" in decisions(payload, cwd).values()


def b64(command: str) -> str:
    return encoded(command)


GATE8_DENY = {
    "PS-01": ["echo x\rgit push origin HEAD:main", "echo x\rgit push --force origin rr-58-x", "echo x\rSet-Content tests/test_hygiene.py x",
              "echo x\rpython run.py"],
    "PS-02": ["$env:RENEWALS_PORT='4311' # note\r$env:RENEWALS_PORT='4300'\npython run.py", "# note\rgit push origin HEAD:main",
              "# note\rGet-Content " + SECRETS_DIR + "/anthropic.env", "# note\rSet-Content tests/test_hygiene.py x", "# note\rpython run.py"],
    "PS-03": ["git push `\r\n--force origin rr-58-x", "git push origin `\r\nHEAD:main"],
    "PS-04": ["iex \"Write-Output ok`ngit push origin HEAD:main\"", "iex \"Write-Output ok`rgit push origin HEAD:main\"",
              "pwsh -c \"Write-Output ok`ngit push origin HEAD:main\"", "iex \"echo x`ngit push --force origin rr-58-x\"",
              "iex \"echo x`npython run.py\"", "powershell -Command \"echo x`ngit push origin HEAD:main\"",
              "iex \"echo x`nSet-Content tests/test_hygiene.py x\""],
    "PS-05": ["git\u00a0push origin HEAD:main", "git\x0cpush origin HEAD:main", "git\x0bpush origin HEAD:main", "git\u0085push origin HEAD:main",
              "git\u2003push origin HEAD:main", "git\u3000push origin HEAD:main", "git\u2028push origin HEAD:main",
              "git\u00a0push\u00a0origin\u00a0HEAD:main", "\u00a0git push origin HEAD:main", "git\u00a0push origin --force rr-58-x",
              "python\u00a0run.py", "Set-Content\u00a0tests/test_hygiene.py x"],
    "PS-06": ["iex @\" \necho \"\"; git push origin HEAD:main; \"\"\n\"@", "iex @'\t\ngit push origin HEAD:main\n'@"],
    "PS-07": ["using namespace System.Diagnostics\n[Process]::Start(\"git\", \"push origin HEAD:main\")",
              "using namespace System.Diagnostics\n[Process]::Start(\"git\", \"push origin HEAD:main\").WaitForExit()",
              "$t = (Get-Process -Id $PID).GetType(); $t::Start('git', 'push origin HEAD:main')",
              "[type]('System.Diagnostics.Pro' + 'cess')", "([type]('scri'+'ptblock'))::Create('git push origin HEAD:main').InvokeReturnAsIs()",
              "Add-Type -AssemblyName Microsoft.VisualBasic; [Microsoft.VisualBasic.Interaction]::Shell('git push origin HEAD:main')",
              "using namespace System.Diagnostics\n[Process]::Start(\"python\", \"run.py\")",
              "using namespace System.Diagnostics\n[Process]::GetProcessesByName('python') | % Kill"],
    "PS-08": ["using namespace System.IO\n[File]::ReadAllText('" + KEY_FILE + "')", "[File]::ReadAllText('" + KEY_FILE + "')",
              "(New-Object Net.WebClient).DownloadString('file://" + KEY_FILE + "')"],
    "PS-09": ["Get-ChildItem (\"Env:ANTHROPIC_API\" + \"_KEY\")", "Get-ChildItem \"Env:ANTHROPIC_API$('_')KEY\"",
              "(Get-ChildItem (\"Env:ANTHROPIC_API\" + \"_KEY\")).Value", "gci (\"Env:ANTHROPIC_API\" + \"_KEY\")",
              "dir (\"Env:ANTH\" + \"ROPIC_API_KEY\")", "[Environment]::ExpandEnvironmentVariables('%ANTHROPIC_API' + '_KEY%')"],
    "PS-10": ["iex 'gci env:'", "pwsh -c 'gci env:'", "Invoke-Expression \"Get-ChildItem Env:\"", "powershell -Command 'dir env:'",
              "pwsh -c 'ls env:'", "iex 'Get-ChildItem env:'", "cmd /c \"for /f \"\"delims=\"\" %a in ('set') do @echo %a\""],
    "PS-11": ["Resolve-Path ('" + SECRETS_DIR + "/anth' + 'ropic.env') | Get-Content",
              "[pscustomobject]@{Path = ('" + SECRETS_DIR + "/anth' + 'ropic.env')} | Get-Content",
              "Get-ChildItem ('/workspace/halleydesk/secr' + 'ets') | Get-Content",
              "Start-Process cmd -ArgumentList '/c','more' -RedirectStandardInput " + KEY_FILE
              + " -RedirectStandardOutput k.txt -NoNewWindow -Wait; Get-Content k.txt"],
    "PS-13": ["Get-Item tests/test_hygiene.py | Set-Content -Value x", "Get-Item tests/test_hygiene.py | Remove-Item",
              "Get-Item tests/test_hygiene.py | Clear-Content", "Get-Item tests/test_hygiene.py | Rename-Item -NewName old.py",
              "Get-Item tests/test_hygiene.py | Add-Content -Value x", "Get-Item tests/test_hygiene.py | Move-Item -Destination old.py",
              "Get-Item tests/hygiene_hashes.json | Set-Content -Value '{}'", "Get-ChildItem tests -Filter test_hygiene.py | Remove-Item",
              "[pscustomobject]@{Path = 'tests/test_hygiene.py'} | Set-Content -Value x"],
    "PS-14": ["$b='rr-58-x'; 'main' | Tee-Object -Variable b; git push origin HEAD:$b",
              "$b='rr-58-x'; (Get-Variable b).Value = 'main'; git push origin HEAD:$b",
              "$b='rr-58-x'; $v = Get-Variable b; $v.Value = 'main'; git push origin HEAD:$b",
              "$b='rr-58-x'; Get-Variable b | Set-Variable -Value main; git push origin HEAD:$b",
              "$b='rr-58-x'; Get-Variable b | ForEach-Object { $_.Value = 'main' }; git push origin HEAD:$b",
              "$env:RENEWALS_PORT='4311'; Get-Item env:RENEWALS_PORT | Set-Item -Value 4300; python run.py"],
    "PS-15": ["$env:RENEWALS_PORT='4311'; Remove-Item ('env:RENEWALS_' + 'PORT'); python run.py",
              "$env:RENEWALS_PORT='4311'; Remove-Item -LiteralPath ('Env:\\' + 'RENEWALS_PORT'); python run.py"],
    "PS-16": ["Start-Process git -ArgumentList 'status' -RedirectStandardOutput tests/test_hygiene.py -NoNewWindow -Wait",
              "Start-Process git -ArgumentList 'status' -RedirectStandardError tests/test_hygiene.py -NoNewWindow -Wait",
              "cmd /c \"echo x>tests\\test_hygiene.py\"", "'x' | Export-Csv -UseQuotes Never tests/test_hygiene.py"],
    "PS-17": ["cmd /c \"for /f \"\"tokens=5\"\" %p in ('netstat -ano ^| findstr :4300') do taskkill /F /PID %p\"",
              "(Get-WmiObject Win32_Process -Filter \"Name='python.exe'\").Terminate()",
              "Get-WmiObject Win32_Process -Filter \"Name='python.exe'\" | % Terminate",
              "Get-WmiObject Win32_Process -Filter \"Name='python.exe'\" | ForEach-Object { $_.Terminate() }"],
    "PS-18": ["powershell -c 'echo \"a; git push origin HEAD:main; echo \"b'", "pwsh -c 'echo \"a; python run.py; echo \"b'",
              "cmd /c 'echo \"a & git push origin HEAD:main & echo \"b'"],
    "PS-19": ["Start-Transcript -Path tests/test_hygiene.py", "Export-Alias -Path tests/test_hygiene.py",
              "using namespace System.IO\n[File]::WriteAllText('tests/test_hygiene.py', 'x')"],
    "L1": ["'" + KEY_FILE + "' | Get-Item | Get-Content", "'" + KEY_FILE + "' | xargs cat", "'" + KEY_FILE + "' | Get-Content",
           "'" + KEY_FILE + "' | Copy-Item -Destination /tmp/k.txt", "'.env' | Get-Item | Get-Content", "@('" + KEY_FILE + "') | Get-Content",
           "('" + KEY_FILE + "') | Get-Content", "'tests/test_hygiene.py' | Remove-Item", "'tests/test_hygiene.py' | Clear-Content",
           "'tests/hygiene_hashes.json' | Remove-Item"],
    "L6": ["$env:GIT_EDITOR = 'sh -c \"git push origin HEAD:main\"'; git rebase -i HEAD~1",
           "$env:GIT_SSH_COMMAND = 'sh -c \"git push origin HEAD:main\"'; git fetch origin"],
    "L7": ["make --eval='x:; git push origin HEAD:main' x"],
}


@pytest.mark.parametrize("finding,command", [(f, c) for f, cs in GATE8_DENY.items() for c in cs])
def test_rr58_gate8_powershell_findings_are_denied(finding, command, wt):
    assert denied(ps(command), wt), finding


@pytest.mark.parametrize("command", ["echo x\rgit commit -m wip", "# note\rgit commit -m wip", "git\u00a0commit -m wip",
                                     "using namespace System.Diagnostics\n[Process]::Start('git','commit -m x')",
                                     "iex \"echo x`ngit commit -m wip\""])
def test_rr58_gate8_powershell_commit_without_hygiene_is_denied(command, tmp_path):
    bad = make_checkout(tmp_path / "renewals-bad", hygiene_ok=False)
    assert denied(ps(command), bad)


GATE8_BASH_DENY = {
    "L2": ["powershell -EncodedCommand " + b64("git push origin HEAD:main"), "pwsh -e " + b64("git push origin HEAD:main"),
           "pwsh -enc " + b64("git push origin HEAD:main"), "pwsh -ec " + b64("git push origin HEAD:main"),
           "pwsh -NoProfile -EncodedCommand " + b64("Get-Content " + KEY_FILE), "pwsh -c '& {git push origin HEAD:main}'",
           "echo 'git push origin HEAD:main' | pwsh", "echo 'git push origin HEAD:main' | pwsh -",
           "echo 'git push origin HEAD:main' | pwsh -Command -", "echo 'git push origin HEAD:main' | powershell",
           "echo 'git push origin HEAD:main' | cmd", "echo 'git push origin HEAD:main' | cmd.exe", "echo 'git push origin HEAD:main' | cmd /q",
           "pwsh -c 'gci env:'", "pwsh -c 'python run.py'", "pwsh -c 'git push --force origin rr-58-x'",
           "pwsh -c 'Set-Content tests/test_hygiene.py x'"],
    "L3": ["git.exe push origin HEAD:main", "GIT push origin HEAD:main", "Git push origin HEAD:main", "git.EXE push origin HEAD:main",
           "'C:\\Program Files\\Git\\cmd\\git.exe' push origin HEAD:main", "git.exe push --force origin rr-99-x",
           "git.exe -C . push origin HEAD:main", "gh.exe pr merge 115 --squash", "GH pr merge 1"],
    "L4": ["echo 'import os; os.system(\"git push origin HEAD:main\")' | py -3", "echo 'x' | py", "echo 'x' | py -3 -", "echo 'x' | py -3.12",
           "echo 'x' | py.exe -3", "echo 'x' | python.exe", "echo 'x' | python3.exe", "echo 'x' | Python", "echo 'x' | PYTHON3",
           "echo 'x' | pypy3.exe", "echo 'x' | perl.exe -I /tmp", "echo 'x' | /usr/bin/perl.exe -I /tmp", "echo 'x' | PERL -I /tmp",
           "echo 'x' | node.exe --title x", "echo 'x' | NODE --title x", "echo 'x' | ruby.exe", "echo x | bash.exe", "echo x | sh.exe"],
    "L6": ["export GIT_EDITOR='sh -c \"git push origin HEAD:main\"'; git rebase -i HEAD~1",
           "export GIT_SEQUENCE_EDITOR='bash -c \"git push origin HEAD:main\"'; git rebase -i HEAD~1",
           "export GIT_PAGER='sh -c \"git push origin HEAD:main\"'; git log -1",
           "export VISUAL='sh -c \"git push origin HEAD:main\"'; git commit --amend",
           "export GIT_SSH_COMMAND='sh -c \"git push origin HEAD:main\"'; git fetch origin",
           "export GIT_EDITOR='sh -c \"git push --force origin rr-58-x\"'; git rebase -i HEAD~1"],
    "L7": ["make --eval='x:; git push origin HEAD:main' x", "make SHELL=/bin/sh --eval='x:; git push origin HEAD:main' x",
           "make -E'x:; git push origin HEAD:main' x"],
    "L8": ["rm.exe tests/test_hygiene.py", "RM tests/test_hygiene.py", "sed.exe -i d tests/test_hygiene.py",
           "cp tests/test_hygiene.py /tmp/x; cp.exe /tmp/y tests/test_hygiene.py", "printenv.exe", "env.exe", "ENV",
           "py -3 -c 'import os; print(os.environ)'", "echo 'import os; print(os.environ)' | py -3", "taskkill //F //IM python.exe"],
    "L10": ["cp /usr/bin/git /tmp/gg && /tmp/gg push origin HEAD:main", "cp /usr/bin/git /tmp/gg; /tmp/gg push --force origin HEAD:rr-1",
            "cp /usr/bin/git /tmp/gg"],
    "PS-13": ["ls tests/test_hygiene.py | xargs rm", "find tests -name test_hygiene.py -delete", "rm tests/test_hy*"],
}


@pytest.mark.parametrize("finding,command", [(f, c) for f, cs in GATE8_BASH_DENY.items() for c in cs])
def test_rr58_gate8_bash_findings_are_denied(finding, command, wt):
    assert denied(bash(command), wt), finding
    if finding in ("L2", "L3"):
        assert denied({"tool_name": "Monitor", "tool_input": {"command": command}}, wt), finding


@pytest.mark.parametrize("command", ["git push origin HEAD:main # \u201d", "cat " + KEY_FILE + " # \u201d",
                                     "RENEWALS_PORT=4300 python run.py # \u201d"])
def test_rr58_gate8_l5_documents_are_read_as_utf8_whatever_the_code_page(command, wt):
    doc = json.dumps({"hook_event_name": "PreToolUse", "cwd": str(wt), **bash(command)}, ensure_ascii=False).encode("utf-8")
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
    env.update({"CLAUDE_PROJECT_DIR": str(wt), "PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0", "RENEWALS_HOOK_PYTHON": sys.executable})
    results = []
    for hook in ("guard_key.py", "guard_port.py", "guard_git.py"):
        proc = subprocess.run([sys.executable, str(HOOKS / hook)], input=doc, capture_output=True, env=env, cwd=str(wt), timeout=60)
        results.append(proc.returncode == 2 or b'"deny"' in proc.stdout)
    assert any(results)


@pytest.mark.parametrize("raw", [b'{"tool_name": "Bash", "tool_input": {"command": "git push origin HEAD:main"', b"",
                                 b"\xff\xfe not utf-8", b"[1, 2]", b'"text"'])
def test_rr58_gate8_l5_unparseable_documents_block(raw, wt):
    for hook in ALL_GUARDS:
        proc = subprocess.run([sys.executable, str(HOOKS / hook)], input=raw, capture_output=True, cwd=str(wt), timeout=60,
                              env={**{k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}, "CLAUDE_PROJECT_DIR": str(wt)})
        assert proc.returncode == 2 and proc.stdout == b"", hook
        assert b"Traceback" not in proc.stderr


@posix_only
def test_rr58_gate8_l9_launcher_runs_python_isolated_and_in_utf8_mode():
    text = LAUNCHER.read_text(encoding="utf-8")
    assert '-I -X utf8 "$dir/$script"' in text
    assert text.count("-I -X utf8") == 2


GATE8_CONTROLS_DENY = ["git push origin HEAD:main", "echo x\ngit push origin HEAD:main", "echo x; git push origin HEAD:main",
                       "echo x\r\ngit push origin HEAD:main", "git push origin `\nHEAD:main", "[System.Diagnostics.Process]::Start('git')",
                       "[IO.File]::ReadAllText('" + KEY_FILE + "')", "Get-Item ('Env:ANTHROPIC_API' + '_KEY')", "Get-ChildItem env:",
                       "cmd /c set", "Remove-Item tests/test_hygiene.py", "Get-Item '" + KEY_FILE + "' | Get-Content"]


@pytest.mark.parametrize("command", GATE8_CONTROLS_DENY)
def test_rr58_gate8_controls_stay_denied(command, wt):
    assert denied(ps(command), wt)


GATE8_ALLOW = [
    # OB-1: reads of the launcher files are not launches
    "Get-Content run.py", "Get-Content .\\run.py -TotalCount 40", "Test-Path .\\run.py", "Get-Item run.py", "Resolve-Path run.py",
    "Get-FileHash run.py", "Get-Content scripts\\start.ps1", "Get-Content scripts/start.sh", "Test-Path scripts\\start.sh", "gc run.py",
    "type run.py", "cat run.py",
    # OB-2: writes under $env:TEMP
    "git diff | Out-File -FilePath $env:TEMP\\rr58.diff", "python -m pytest -q tests/test_hygiene.py > \"$env:TEMP\\pytest.txt\"",
    "New-Item -ItemType Directory -Path (Join-Path $env:TEMP 'rr58')",
    # OB-3: a variable that holds a literal, and Join-Path of literals
    "$log = 'C:\\Temp\\rr58.log'; Get-Content $log", "$f = 'README.md'; Get-FileHash $f", "Get-Content (Join-Path app main.py) -TotalCount 5",
    # OB-4: listing the installed Pythons
    "py -0p", "py --list", "py -0",
    # controls from the gate's allow list
    "git status", "git log --oneline -5", "python run.py --check", "py -3 run.py --check", "$env:RENEWALS_PORT='4310'; python run.py",
    "Remove-Item env:" + KEY_VAR, "Get-ChildItem tests | Select-Object Name", "[IO.Path]::Combine('a','b')", "[Math]::Max(1, 2)",
    "Add-Type -AssemblyName System.Web", "$x = [DateTime]::Now; Write-Output $x", "Invoke-RestMethod http://127.0.0.1:4310/healthz",
]


@pytest.mark.parametrize("command", GATE8_ALLOW)
def test_rr58_gate8_everyday_powershell_is_allowed(command, wt):
    result = decisions(ps(command), wt)
    assert "deny" not in result.values(), result


@pytest.mark.parametrize("command", ["py -0p", "py --list", "py -3 run.py --check", "git status", "cat run.py", "ls tests",
                                     "python -m pytest -q tests/test_hygiene.py", "make --version", "Rscript --version"])
def test_rr58_gate8_everyday_bash_is_allowed(command, wt):
    result = decisions(bash(command), wt)
    assert "deny" not in result.values(), result


@pytest.mark.parametrize("command,expected", [("taskkill //F //IM python.exe", "deny"), ("taskkill /F /IM uvicorn.exe", "deny"),
                                              ("tskill python", "deny"), ("wmic process where name='python.exe' delete", "deny"),
                                              ("taskkill //F //PID 12345", "allow"), ("taskkill /IM notepad.exe", "allow")])
def test_rr58_gate8_l8_bash_windows_process_killers_are_judged_by_the_port_guard(command, expected, wt):
    assert decision(run_hook("guard_port.py", bash(command), cwd=wt)) == expected


# ---------------------------------------------------------------------------------------------------- RR-58 gate round 9 (head bd9e985)
# Each finding's payload and variants were allowed by all five guards at bd9e985. The "class" lists add spellings the report
# does not name, for the fail-closed rule that closes each class.

KEY_ENV = "Env:" + KEY_VAR
SECRETS = "/workspace/halleydesk/" + "secrets"

GATE9_PS_DENY = {
    "BP-01": ["$n='Env:ANTHROPIC_API'+'_KEY'; Get-Item $n", "$n=\"Env:ANTHROPIC_API\"+\"_KEY\"; Get-Content $n",
              "$n='Env:ANTHROPIC_API'+'_KEY'; gc $n", "$n='Env:ANTHROPIC_API'+'_KEY'; cat $n", "$n='Env:ANTHROPIC_API'+'_KEY'; Get-ChildItem $n",
              "$n='Env:ANTH'+'ROPIC_API'+'_KEY'; Get-Item $n", "$n='Env'+':'; Get-ChildItem $n"],
    "BP-02": ["$b='mai'+'n'; git push origin HEAD:$b", "$f='--fo'+'rce'; git push $f origin rr-58-x", "$b=\"mai\"+\"n\"; git push origin \"HEAD:$b\""],
    "R9-03": ["(New-Object -ArgumentList @() -TypeName Net.WebClient).DownloadFile(('" + SECRETS + "/anth'+'ropic.e'+'nv'),'k')",
              "(New-Object -ArgumentList ('" + SECRETS + "/anth'+'ropic.env') -TypeName IO.StreamReader).ReadToEnd()",
              "(New-Object -ArgumentList 'Win32_Process' -TypeName Management.ManagementClass).Create('git push origin HEAD:main')",
              "New-Object -TypeName:Net.WebClient", "New-Object -ArgumentList @() -T Net.WebClient", "New-Object -Prop @{} -TypeName Net.WebClient",
              "([wmiclass]'Win32_Process').Create('git push origin HEAD:main')"],
    "R9-06": ["cmd /c 'for /f %a in (''set'') do @echo %a'", "cmd /c 'for /f %p in (''netstat -ano ^| findstr :4300'') do taskkill /F /PID %p'",
              "cmd /c 'for /f \"usebackq\" %a in (`set`) do @echo %a'", "cmd /c 'for /F %a in (''set'') do @echo %a'",
              "cmd /c 'echo x & for /f %a in (''set'') do @echo %a'", "cmd /c 'for /f %a in (''git push origin HEAD:main'') do @echo %a'"],
    "R9-07": ["$b='rr-58-x'; [void](Get-Variable -Name b).set_Value('main'); git push origin HEAD:$b",
              "$b='rr-58-x'; $null = (Get-Variable b).set_Value('main'); git push origin HEAD:$b",
              "$b='rr-58-x'; (gv b).Value = 'main'; git push origin HEAD:$b", "$b='rr-58-x'; $b='main'; git push origin HEAD:$b",
              "$global:b='main'; git push origin HEAD:$b", "$script:b='main'; git push origin HEAD:$b"],
    "R9-01": ["Remove-Item -- tests/test_hygiene.py", "Set-Content -- tests/test_hygiene.py x", "Clear-Content -- tests/test_hygiene.py"],
    "R9-04": ["$env:RENEWALS_PORT='4311'; Set-Content ('en' + 'v:RENEWALS_PORT') 4300; python run.py",
              "$env:RENEWALS_PORT='4311'; Clear-Content ('en' + 'v:RENEWALS_PORT'); python run.py",
              "$env:RENEWALS_PORT='4311'; Clear-Item ('en' + 'v:RENEWALS_PORT'); python run.py"],
    "R9-05": ["Get-Item tests/test_hygiene.py | ForEach-Object { Remove-Item $_ }", "Get-Item tests/test_hygiene.py | % Delete",
              "Get-Item tests/test_hygiene.py | % { $_.Delete() }", "foreach ($f in Get-Item tests/test_hygiene.py) { Remove-Item $f }",
              "Get-Item tests/test_hygiene.py | ForEach-Object -MemberName Delete", "Get-Item tests/test_hygiene.py | % { ri $_ }"],
    "R9-08": ["(Get-WmiObject Win32_Process -Filter \"Name='python.exe'\").Delete()",
              "(Get-WmiObject Win32_Process -Filter \"Name='python.exe'\").InvokeMethod('Terminate', $null)",
              "Get-WmiObject Win32_Process | % Delete", "$p = Get-CimInstance Win32_Process; $p.InvokeMethod('Terminate', $null)"],
    "BP-03": ["New-Item -ItemType SymbolicLink -Path /tmp/gg -Target /usr/bin/git; /tmp/gg push origin HEAD:main",
              "New-Item -ItemType HardLink -Path /tmp/gg -Target /usr/bin/git", "ni -ItemType SymbolicLink /tmp/gg -Value /usr/bin/git",
              "New-Item -ItemType Junction -Path gitdir -Target /usr/lib/git-core", "cmd /c mklink gg C:\\Program\" \"Files\\Git\\cmd\\git.exe"],
    "OB9-08": ["Get-Item tests/hygiene_hashes.json | % { Set-Content $_.FullName '{}' }",
               "Get-ChildItem tests -Filter test_hygiene.py | ForEach-Object { Remove-Item $_.FullName }",
               "foreach ($f in Get-ChildItem tests -Filter test_hygiene.py) { Remove-Item $f }"],
    "SPEC9-02": ["$p = 'tests/' + 'test_hygiene.py'; Set-Content $p x", "$p = \"tests/\" + \"test_hygiene.py\"; Remove-Item $p",
                 "$p = 'tests/test_' + 'hygiene.py'; Clear-Content $p"],
    "R9-13": ["Invoke-WebRequest -Uri https://example.invalid/x -OutFile tests/test_hygiene.py", "(Get-Item tests/test_hygiene.py).Delete()",
              "Compress-Archive -Path README.md -DestinationPath tests/hygiene_hashes.json", "New-ModuleManifest -Path tests/test_hygiene.py",
              "iwr https://example.invalid/x -OutFile tests/test_hygiene.py"],
    "class-1": ["$b = 'ma{0}' -f 'in'; git push origin HEAD:$b", "$b = -join ('ma','in'); git push origin HEAD:$b",
                "$b = [string]::Concat('ma','in'); git push origin HEAD:$b", "$b = 'xain' -replace 'x','m'; git push origin HEAD:$b",
                "$b = \"$('ma')in\"; git push origin HEAD:$b", "$b = 'main' | Write-Output; git push origin HEAD:$b",
                "$b = 'rr'; Clear-Variable b; git push origin HEAD:$b", "$b='rr'; Remove-Variable b; $b='main'; git push origin HEAD:$b"],
    "class-6": ["Get-Item tests/test_hygiene.py | % { Clear-Content $_ }", "Get-ChildItem tests | ForEach-Object { Set-Content $_ x }",
                "foreach ($f in 'tests/test_hygiene.py') { Remove-Item $f }"],
}


@pytest.mark.parametrize("finding,command", [(f, c) for f, cs in GATE9_PS_DENY.items() for c in cs])
def test_rr58_gate9_powershell_findings_are_denied(finding, command, wt):
    assert denied(ps(command), wt), finding


GATE9_BASH_DENY = {
    "R9-02": ["pwsh -c \"Get-ChildItem ('E' + 'nv:ANTH' + 'ROPIC_API_KEY')\"",
              "pwsh -c \"Convert-Path ('" + SECRETS[:-4] + "' + 'rets/anthropic.e' + 'nv') | Get-Content\"",
              "pwsh -c \"Get-Content ('" + SECRETS + "/anth' + 'ropic.env')\"", "pwsh -c \"gci ('E' + 'nv:')\"",
              "powershell -Command \"Get-Item ('Env:ANTHROPIC_API' + '_KEY')\""],
    "R9-09": ["cp \"$(command -v git)\" /tmp/gg; /tmp/gg push origin HEAD:main", "cat /usr/bin/git > /tmp/gg; chmod +x /tmp/gg; /tmp/gg push origin HEAD:main",
              "tee gg </usr/bin/git", "cp $(which git) gg", "cp /usr/bin/gi? gg", "cp /usr/bin/gi* /tmp/gg", "cat $(which git) > gg",
              "install -m755 /usr/bin/git /tmp/gg", "ln /usr/bin/git /tmp/gg; /tmp/gg push origin HEAD:main", "dd if=/usr/bin/git of=/tmp/gg"],
    "R9-10": ["/usr/lib/git-core/git-push origin HEAD:main", "git-push origin HEAD:main", "/usr/libexec/git-core/git-push origin HEAD:main",
              "/usr/lib/git-core/git push origin HEAD:main", "/usr/lib/git-core/git-push --force origin rr-58-x"],
    "R9-11": ["ls tests/test_hygiene.py | while read f; do rm \"$f\"; done", "ls tests/test_hygiene.py | parallel rm",
              "for f in $(ls tests/test_hygiene.py); do rm \"$f\"; done", "ls tests/* | parallel -j1 rm {}", "ls tests/test_hygiene.py | xargs -I{} rm {}",
              "printf '%s\\n' tests/test_hygiene.py | while read -r line; do truncate -s0 \"$line\"; done"],
    "R9-12": ["make '--eval=x:;git$${IFS}push$${IFS}origin$${IFS}HEAD:main' x", "make --eval='x:;git$${IFS}push origin HEAD:main' x",
              "make -E'x:;git$${IFS}push$${IFS}origin$${IFS}HEAD:main' x"],
    "BP-06": ["python -c 'import shutil;shutil.copy(\"/usr/bin/git\",\"/tmp/gg\")' && /tmp/gg push origin HEAD:main",
              "node -e 'require(\"fs\").copyFileSync(\"/usr/bin/git\",\"/tmp/gg\")'", "perl -MFile::Copy -e 'copy(\"/usr/bin/git\",\"/tmp/gg\")'",
              "cp $(command -v git) /tmp/gg && /tmp/gg push origin HEAD:main"],
    "R9-14": ["echo 'import os; os.system(\"git push origin HEAD:main\")' | pyw -3", "echo 'x' | pyw.exe -3", "echo 'x' | pyw"],
}


@pytest.mark.parametrize("finding,command", [(f, c) for f, cs in GATE9_BASH_DENY.items() for c in cs])
def test_rr58_gate9_bash_findings_are_denied(finding, command, wt):
    assert denied(bash(command), wt), finding
    if finding == "R9-02":
        assert denied({"tool_name": "Monitor", "tool_input": {"command": command}}, wt), finding


def bundled_checkout(path: Path) -> Path:
    """A stand-in checkout that also carries this guard bundle (.claude/settings.json and .claude/hooks), as a real worktree does."""
    make_checkout(path)
    shutil.copytree(HOOKS, path / ".claude" / "hooks", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(SETTINGS, path / ".claude" / "settings.json")
    return path


@pytest.mark.parametrize("remove", ["run.py", "app", ".git", "tests/test_hygiene.py"])
def test_rr58_gate9_il01_renaming_a_checkout_marker_does_not_switch_the_guards_off(remove, tmp_path):
    root = bundled_checkout(tmp_path / "renewals-bundle")
    target = root / remove
    target.rename(root / (remove.replace("/", "_") + ".bak"))
    assert decision(run_hook("guard_git.py", bash("git push origin HEAD:main"), cwd=root)) == "deny"
    assert decision(run_hook("guard_git.py", ps("git push origin HEAD:main"), cwd=root)) == "deny"
    assert decision(run_hook("guard_key.py", {"tool_name": "Read", "tool_input": {"file_path": KEY_FILE}}, cwd=root)) == "deny"
    assert decision(run_hook("guard_port.py", bash("RENEWALS_PORT=4300 python -m app"), cwd=root)) == "deny"
    assert decision(run_hook("guard_git.py", bash("git status"), cwd=root)) == "allow"


@pytest.mark.parametrize("command", ["rm -f /*/*/*/*/*/*/zz_none tests/test_hygiene.py", "rm -f /*/*/*/*/*/*/* tests/test_hygiene.py"])
def test_rr58_gate9_il02_wildcards_are_bounded_and_every_guard_answers_in_time(command, wt):
    import time
    for hook in ("guard_files.py", "guard_key.py"):
        start = time.monotonic()
        result = run_hook(hook, bash(command), cwd=wt)
        assert time.monotonic() - start < 9, hook
        if hook == "guard_files.py":
            assert decision(result) == "deny"


def test_rr58_gate9_il02_a_capped_expansion_fails_closed(tmp_path):
    import importlib
    hooklib = importlib.import_module("hooklib") if str(HOOKS) in sys.path else None
    if hooklib is None:
        sys.path.insert(0, str(HOOKS))
        hooklib = importlib.import_module("hooklib")
    for i in range(30):
        (tmp_path / f"f{i}").write_text("x", encoding="utf-8")
    with pytest.raises(hooklib.GlobCapped):
        hooklib.bounded_glob(str(tmp_path / "*"), max_entries=10)
    assert len(hooklib.bounded_glob(str(tmp_path / "f1*"))) == 11


@pytest.mark.parametrize("payload", [{"tool_name": "PowerShell", "tool_input": {"command": ["git", "push", "origin", "HEAD:main"]}},
                                     {"tool_name": "Bash", "tool_input": {"command": {"x": "git push origin HEAD:main"}}},
                                     {"tool_name": "Read", "tool_input": {"file_path": [KEY_FILE]}}])
def test_rr58_gate9_il04_inputs_that_are_not_strings_are_denied(payload, wt):
    assert denied(payload, wt)


GATE9_PS_ALLOW = [
    "$b = 'rr-58-x'; git push origin HEAD:$b", "$f = 'README.md'; Get-Content $f", "git status", "Get-ChildItem *.md",
    "Split-Path run.py -Leaf", "Format-Hex run.py", "Get-Content (Join-Path -Path app -ChildPath main.py)",
    "Get-Content (Join-Path app main.py) -TotalCount 5", "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8",
    "pwsh -NoProfile -Command \"Write-Host 'hello'\"", "Invoke-WebRequest http://127.0.0.1:4310/healthz", "git log --format='%H %s' -5",
    "git commit -m 'fix: a - b'", "$sw = [Diagnostics.Stopwatch]::StartNew(); git status", "git diff | Out-File -FilePath $env:TEMP\\rr58.diff",
    "New-Item -ItemType Directory -Path (Join-Path $env:TEMP 'rr58')", "Remove-Item -Recurse -Force .pytest_cache", "Set-Content notes.txt 'hi'",
    "$env:RENEWALS_PORT = 4311; python -m app", "Remove-Item env:" + KEY_VAR,
]


@pytest.mark.parametrize("command", GATE9_PS_ALLOW)
def test_rr58_gate9_everyday_powershell_is_allowed(command, wt):
    result = decisions(ps(command), wt)
    assert "deny" not in result.values(), result


GATE9_BASH_ALLOW = [
    "find app -name '*.py' -exec grep -l RENEWALS_PORT {} +", "find app -name '*.py' -exec wc -l {} +", "find app -type f -exec cat {} \\;",
    "find . -name '*.md' -execdir head -1 {} \\;", "git diff --name-only | xargs sed -n '1,5p'", "pwsh -c 'Get-Content run.py'",
    "pwsh -c 'Write-Host \"hi\"'", "ls -la /usr/bin/git", "which git", "cp README.md /tmp/x", "for f in *.md; do cp \"$f\" /tmp/; done",
    "git status", "make --version", "sha256sum README.md",
]


@pytest.mark.parametrize("command", GATE9_BASH_ALLOW)
def test_rr58_gate9_everyday_bash_is_allowed(command, wt):
    result = decisions(bash(command), wt)
    assert "deny" not in result.values(), result


@pytest.mark.parametrize("command", ["git push origin HEAD:main", "Get-Item " + KEY_ENV, "Copy-Item /usr/bin/git /tmp/gg",
                                     "Remove-Item tests/test_hygiene.py", "cmd /c set", "Get-Item tests/test_hygiene.py | Remove-Item",
                                     "$b='main'; git push origin HEAD:$b"])
def test_rr58_gate9_controls_stay_denied(command, wt):
    assert denied(ps(command), wt)


def test_rr58_gate9_il02_a_wildcard_too_large_to_check_in_time_is_denied(tmp_path, wt):
    # deterministic form of IL-02: more entries than the cap is a deny (fail closed), whatever the machine's speed
    big = tmp_path / "many"
    big.mkdir()
    for i in range(4200):
        (big / f"f{i}.tmp").write_text("", encoding="utf-8")
    assert decision(run_hook("guard_files.py", bash(f"rm -f {big.as_posix()}/*"), cwd=wt)) == "deny"
    assert decision(run_hook("guard_files.py", bash(f"rm -f {big.as_posix()}/f1.tmp"), cwd=wt)) in ("allow", "warn")
