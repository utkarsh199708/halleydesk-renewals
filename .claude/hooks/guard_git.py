#!/usr/bin/env python3
"""H-03 and H-04: nothing moves main, and nothing is force-pushed (including --force-with-lease)."""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hooklib as h  # noqa: E402

MAIN_MESSAGE = ("Blocked: nobody commits to, pushes to, or merges into main. Open a pull request from the task branch. "
                "Merging main into a feature branch is allowed.")
FORCE_MESSAGE = ("Blocked: force-push is not allowed, including --force-with-lease. Recover without rewriting a remote "
                 "branch, or ask the orchestrator.")
PUSH_VALUE_OPTS = {"-o", "--push-option", "--repo", "--receive-pack", "--exec", "--signed"}
WRITES_HEAD = {"commit", "merge", "rebase", "cherry-pick", "revert", "pull", "am", "apply"}
MAIN_NAMES = {"main"}
ALIAS_SHELL = re.compile(r"^(?:-c)?alias\.[^=]*=\s*!", re.I)
GH_MERGE_API = re.compile(r"pulls/\d+/merge|/merge\b|enablePullRequestAutoMerge|mergePullRequest")


def short_ref(ref: str) -> str:
    ref = ref.lstrip("+")
    return ref[len("refs/heads/"):] if ref.startswith("refs/heads/") else ref


def check_push(args: list, branch: str | None) -> str | None:
    """A deny message for a git push, or None. args are the arguments after 'push'."""
    positional, i = [], 0
    while i < len(args):
        a = args[i]
        if a == "--":
            positional += args[i + 1:]
            break
        if a in ("--force", "--force-if-includes") or a.startswith(("--force-with-lease", "--force-if-includes")):
            return FORCE_MESSAGE
        if a in ("--all", "--mirror", "--branches"):
            return MAIN_MESSAGE
        if a in PUSH_VALUE_OPTS:
            i += 1
        elif a.startswith("-") and not a.startswith("--") and "f" in a[1:] and not a.startswith("-o"):
            return FORCE_MESSAGE
        elif not a.startswith("-"):
            positional.append(a)
        i += 1
    refspecs = positional[1:]
    if any(h.has_unresolved(r) for r in refspecs):
        return MAIN_MESSAGE  # $VAR, backtick or xargs {}: the target could be main
    if any(r.startswith("+") for r in refspecs):
        return FORCE_MESSAGE
    if not refspecs:
        return MAIN_MESSAGE if branch in MAIN_NAMES else None
    for spec in refspecs:
        src, _, dst = spec.partition(":")
        target = short_ref(dst) if ":" in spec else short_ref(src)
        if target == "HEAD":
            target = branch or ""
        if target in MAIN_NAMES:
            return MAIN_MESSAGE
    return None


def check_git(sub: str, args: list, branch: str | None) -> str | None:
    if sub == "push":
        return check_push(args, branch)
    on_main = branch in MAIN_NAMES
    flags = [a for a in args if a.startswith("-")]
    names = [a for a in args if not a.startswith("-")]
    if any(h.has_unresolved(n) for n in names) and (
            (sub in ("checkout", "switch") and any(f in ("-B", "-C", "--force-create") for f in flags))
            or (sub == "branch" and any(f in ("-f", "--force", "-M", "-m", "-D", "-d") for f in flags)) or sub == "update-ref"):
        return MAIN_MESSAGE
    if sub in ("checkout", "switch") and any(f in ("-B", "-C", "--force-create") for f in flags) and any(n in MAIN_NAMES for n in names):
        return MAIN_MESSAGE
    if sub == "branch" and any(f in ("-f", "--force", "-M", "-m", "-D", "-d") for f in flags) and any(n in MAIN_NAMES for n in names):
        return MAIN_MESSAGE
    if sub == "update-ref" and any(short_ref(n) in MAIN_NAMES for n in names):
        return MAIN_MESSAGE
    if not on_main:
        return None
    if sub in ("commit", "merge", "rebase", "cherry-pick", "revert", "pull", "am") and not any(
            f in ("--dry-run", "--abort", "--quit", "-h", "--help") for f in flags):
        return MAIN_MESSAGE
    if sub == "reset" and "--hard" in flags:
        return MAIN_MESSAGE
    return None


def main(data: dict) -> None:
    root = h.session_root(data)
    if root is None:
        return
    inp = data.get("tool_input") or {}
    if data.get("tool_name") not in ("Bash", "Monitor"):
        return
    command = str(inp.get("command") or "")
    cwd = data.get("cwd") or str(root)
    simulated: dict = {}
    variables: dict = {}
    for cmd0, here in h.walk(command, cwd):
        h.track_assignments(cmd0, variables)
        if variables:
            cmd0 = h.Cmd([h.expand_vars(t, variables) for t in cmd0.tokens])
        if cmd0.name == "gh":
            words = [a for a in cmd0.args if not a.startswith("-")]
            if words[:2] == ["pr", "merge"]:
                h.deny(MAIN_MESSAGE)
            if words[:1] == ["api"] and GH_MERGE_API.search(" ".join(cmd0.args)):
                h.deny(MAIN_MESSAGE)
            continue
        if cmd0.unsure:
            h.deny(MAIN_MESSAGE)
        if cmd0.name == "git" and any(ALIAS_SHELL.search(t) for t in cmd0.tokens):
            h.deny(MAIN_MESSAGE)  # git -c alias.x='!git push ...' x runs a shell command that this hook cannot see
        # the command itself, then any git that an unlisted runner (parallel, fakeroot, chroot ...) would run
        for cmd in [cmd0, *h.embedded(cmd0, lambda word, prev, nxt: word == "git", skip=("git",))]:
            parsed = h.parse_git(cmd)
            if parsed is None:
                continue
            cdir, sub, args = parsed
            if cmd.stdin_args and sub == "push":
                h.deny(MAIN_MESSAGE)  # xargs supplies the refspec from stdin: it could be main
            where = h.resolve(cdir, here) if cdir else here
            repo = h.find_root(where)
            key = str(repo) if repo else None
            branch = simulated.get(key, h.current_branch(repo)) if repo else h.current_branch(root)
            message = check_git(sub, args, branch)
            if message:
                h.deny(message)
            if sub in ("checkout", "switch") and repo:
                names = [a for a in args if not a.startswith("-")]
                create = [a for a in args if a in ("-b", "-B", "-c", "-C")]
                if create:
                    idx = max(args.index(c) for c in create)
                    if idx + 1 < len(args):
                        simulated[key] = args[idx + 1]
                elif names and "--" not in args:
                    simulated[key] = names[0]


if __name__ == "__main__":
    h.run_guard(main)
