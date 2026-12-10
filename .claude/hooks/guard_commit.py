#!/usr/bin/env python3
"""H-05 and H-06: a real git commit in a Renewals checkout needs a green tests/test_hygiene.py, and a commit that changes
docs/demo-script.md must also stage docs/KNOWN_ISSUES.md. Commits in other repositories are ignored."""
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hooklib as h  # noqa: E402
import pwsh  # noqa: E402

HYGIENE_MESSAGE = "Blocked: tests/test_hygiene.py must pass before every commit. Fix the findings; do not weaken the test."
HYGIENE_UNRUN = ("Blocked: tests/test_hygiene.py must pass before every commit, and the hygiene run did not finish or could "
                 "not start. Fix the findings; do not weaken the test.")
DEMO_MESSAGE = "Blocked: a commit that changes docs/demo-script.md must also stage docs/KNOWN_ISSUES.md in the same commit."
DEMO, ISSUES = "docs/demo-script.md", "docs/KNOWN_ISSUES.md"
TIMEOUT = int(os.environ.get("RENEWALS_HOOK_HYGIENE_TIMEOUT") or 150)


def git_lines(root: Path, *args: str) -> list:
    try:
        out = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    return [line for line in out.split("\0" if "-z" in args else "\n") if line]


def status_paths(root: Path) -> set:
    paths = set()
    for entry in git_lines(root, "status", "--porcelain", "-z", "--untracked-files=all"):
        if len(entry) > 3:
            paths.add(entry[3:])
    return paths


def committed_paths(root: Path, pending_adds: list, commit_args: list) -> set:
    """Paths a commit would carry: what is staged, what earlier git add commands in the same line will stage, and
    what -a or explicit pathspecs add."""
    staged = set(git_lines(root, "diff", "--cached", "--name-only"))
    for add_args in pending_adds:
        names = [a for a in add_args if not a.startswith("-")]
        if any(a in ("-A", "--all", "-u", "--update", "-a") for a in add_args) or "." in names:
            staged |= status_paths(root)
        staged |= {n.lstrip("./") for n in names if n != "."}
    flags = [a for a in commit_args if a.startswith("-") and not a.startswith("--")]
    if any(a == "--all" for a in commit_args) or any("a" in f for f in flags if not f.startswith("-m")):
        staged |= set(git_lines(root, "diff", "--name-only"))
    if "--" in commit_args:
        staged |= set(commit_args[commit_args.index("--") + 1:])
    return staged


def python_candidates(root: Path, project: Path | None) -> list:
    found = [os.environ.get("RENEWALS_HOOK_PYTHON")]
    for base in (root, project):
        if base:
            found.append(str(base / ".venv" / "bin" / "python"))
            found.append(str(base / ".venv" / "Scripts" / "python.exe"))
    found += [sys.executable, "python3", "python"]
    return [c for c in found if c]


def hygiene_result(root: Path, project: Path | None) -> str:
    """"pass", "fail", or "unrun" when the test could not start or did not finish in time."""
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
    for python in python_candidates(root, project):
        try:
            probe = subprocess.run([python, "-c", "import pytest"], capture_output=True, timeout=20, env=env)
            if probe.returncode != 0:
                continue
            run = subprocess.run([python, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--noconftest", "tests/test_hygiene.py"],
                                 cwd=str(root), env=env, capture_output=True, timeout=TIMEOUT)
            return "pass" if run.returncode == 0 else "fail"
        except subprocess.TimeoutExpired:
            return "unrun"
        except (OSError, subprocess.SubprocessError):
            continue
    return "unrun"


def main(data: dict) -> None:
    project = h.session_root(data)
    if project is None or data.get("tool_name") not in pwsh.SHELL_TOOLS:
        return
    command = pwsh.command_line(data)  # a PowerShell line is read as the bash-style line it stands for
    if command is None:
        h.deny(HYGIENE_UNRUN)  # a PowerShell line the hook cannot read
    cwd = data.get("cwd") or str(project)
    pending_adds: list = []
    for cmd, here in h.walk(command, cwd):
        if cmd.unsure:
            h.deny(HYGIENE_UNRUN)
        parsed = h.parse_git(cmd)
        if parsed is None:
            continue
        cdir, sub, args = parsed
        if sub == "add":
            pending_adds.append(args)
            continue
        if sub != "commit" or any(a in ("--dry-run", "-h", "--help") for a in args):
            continue
        root = h.find_root(h.resolve(cdir, here) if cdir else here)
        if root is None:
            continue
        paths = committed_paths(root, pending_adds, args)
        if DEMO in paths and ISSUES not in paths:
            h.deny(DEMO_MESSAGE)
        result = hygiene_result(root, project)
        if result != "pass":
            h.deny(HYGIENE_MESSAGE if result == "fail" else HYGIENE_UNRUN)


if __name__ == "__main__":
    h.run_guard(main)
