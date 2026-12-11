#!/usr/bin/env python3
"""H-05 (hygiene files), H-06 (demo-script reminder), H-07 (one writer per set of files) and H-08 (synthetic data only),
for Edit, Write, MultiEdit and NotebookEdit calls and for Bash commands that write files."""
import importlib.util
import json
import os
import re
import sys
import types
from fnmatch import fnmatch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hooklib as h  # noqa: E402
import pwsh  # noqa: E402

HYGIENE_MESSAGE = ("Blocked: tests/test_hygiene.py and tests/hygiene_hashes.json may not be edited in a normal task. Open a "
                   "dedicated change if a skip path is truly required, and have a gate session review it.")
GIT_CONFIG_MESSAGE = ("Blocked: a git config file may not be written from a task. An alias or include in it can hide a push to main. "
                      "Use git config for ordinary settings, or ask the orchestrator.")
UNREADABLE_MESSAGE = ("Blocked: this command line hides what it runs (a command word from a substitution or variable, or a shell that reads "
                      "its commands from stdin), so the hook cannot tell which files it writes. Write the command out in full.")
WORKTREE_MESSAGE = "Blocked: that path is in another Renewals worktree. Edit only files in this session's worktree."
SYNTHETIC_MESSAGE = ("Blocked: only synthetic demo data may be written (example.com emails, seed phones, the named seed owners "
                     "and 'Demo Motors Insurance Broking').")
DEMO_WARNING = ("Reminder: docs/demo-script.md is a contract. If this change alters what the founder sees or says, update the "
                "script and docs/KNOWN_ISSUES.md in the same commit.")
HYGIENE_FILES = {"tests/test_hygiene.py", "tests/hygiene_hashes.json"}
DATA_SUFFIXES = {".json", ".md", ".csv", ".txt", ".yml", ".yaml", ".html"}
ALLOWED_EMAILS = {"git@github.com"}
EMAIL = re.compile(r"[A-Za-z0-9._+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
PLUS91 = re.compile(r"\+\s?91[\d\s-]{8,}\d")
MOBILE_SHAPE = re.compile(r"(?<!\d)[6-9]\d{9}(?!\d)")
SEED_PHONE = re.compile(r"^\+9100000001\d{2}$")
LOCAL_KEY_PATTERNS = [re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}"), re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
                      re.compile(r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----")]
WRITE_OPS = {"touch", "tee", "truncate", "rm", "mkdir", "rmdir", "chmod", "ln", "install", "unlink", "shred"}


class _Stub(types.ModuleType):
    def __getattr__(self, name):
        return self

    def __call__(self, *args, **kwargs):
        return args[0] if len(args) == 1 and callable(args[0]) and not kwargs else self


def key_patterns(root: Path) -> list:
    """The key patterns the hygiene test uses, loaded from the checkout; a local copy of the same shapes if that fails."""
    try:
        path = root / "tests" / "test_hygiene.py"
        had = "pytest" in sys.modules
        if not had:
            try:
                import pytest  # noqa: F401
            except ImportError:
                sys.modules["pytest"] = _Stub("pytest")
        spec = importlib.util.spec_from_file_location("renewals_hygiene_helpers", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        patterns = list(module.KEY_PATTERNS)
        if patterns:
            return patterns
    except Exception:  # noqa: BLE001 - any failure falls back to the local copy
        pass
    return LOCAL_KEY_PATTERNS


def synthetic_problem(text: str, root: Path, suffix: str) -> bool:
    if any(p.search(text) for p in key_patterns(root)):
        return True
    for email in EMAIL.findall(text):
        domain = email.rsplit("@", 1)[1].lower()
        if email.lower() in ALLOWED_EMAILS or domain == "example.com" or not domain.rsplit(".", 1)[1].isalpha():
            continue
        return True
    for raw in PLUS91.findall(text):
        if not SEED_PHONE.match(re.sub(r"[\s-]", "", raw)):
            return True
    return suffix in DATA_SUFFIXES and bool(MOBILE_SHAPE.search(text))


def new_text(inp: dict) -> str:
    parts = [inp.get("content"), inp.get("new_string"), inp.get("new_source")]
    for edit in inp.get("edits") or []:
        if isinstance(edit, dict):
            parts.append(edit.get("new_string"))
    return "\n".join(p for p in parts if isinstance(p, str))


def glob_re(pattern: str):
    out, i = "", 0
    while i < len(pattern):
        if pattern.startswith("**", i):
            out, i = out + ".*", i + 2
        elif pattern[i] == "*":
            out, i = out + "[^/]*", i + 1
        else:
            out, i = out + re.escape(pattern[i]), i + 1
    return re.compile("^" + out + "$")


def owner_of(manifest: dict, rel: str):
    for task in manifest.get("tasks", []):
        if any(glob_re(p).match(rel) for p in task.get("owns", [])):
            return task
    return None


def task_for(manifest: dict, branch: str | None):
    if not branch:
        return None
    best = None
    for task in manifest.get("tasks", []):
        name = task.get("branch", "")
        if name and (branch == name or name in branch) and (best is None or len(name) > len(best["branch"])):
            best = task
    return best


def ownership_warning(root: Path, rel: str) -> str | None:
    manifest = {}
    for candidate in (Path(__file__).resolve().parent.parent / "ownership.json", root / ".claude" / "ownership.json"):
        try:
            manifest = json.loads(candidate.read_text(encoding="utf-8"))
            break
        except (OSError, ValueError):
            continue
    if rel in manifest.get("shared_docs", ["README.md", "docs/KNOWN_ISSUES.md", "docs/PRD.md"]):
        return f"{rel} is a shared doc that several tasks update. Keep the edit small and do not overwrite another session's change."
    branch = h.current_branch(root)
    mine = task_for(manifest, branch)
    if mine is None or any(glob_re(p).match(rel) for p in mine.get("owns", [])):
        return None
    owner = owner_of(manifest, rel)
    who = f"is owned by {owner['id']}" if owner else "is not listed in .claude/ownership.json"
    return f"{rel} {who}. This session's branch is {branch}. Two sessions must not edit the same file at the same time."


def is_user_git_config(path: str, cwd: str) -> bool:
    """True for the user and system git configuration files: ~/.gitconfig, ~/.config/git/config, $XDG_CONFIG_HOME/git/config
    and /etc/gitconfig. An alias, include or command-valued key written there changes every later git command."""
    resolved = h.posix_path(h.resolve(os.path.expandvars(os.path.expanduser(path)), cwd))
    if os.path.basename(resolved) == ".gitconfig" or resolved == "/etc/gitconfig" or resolved.endswith("/.config/git/config"):
        return True
    xdg = os.environ.get("XDG_CONFIG_HOME")
    return bool(xdg) and resolved == h.posix_path(h.resolve(os.path.join(os.path.expanduser(xdg), "git", "config"), cwd))


def check_path(path: str, session: Path, inp: dict | None, cwd: str, warnings: list) -> None:
    if is_user_git_config(path, cwd):
        h.deny(GIT_CONFIG_MESSAGE)
    resolved = h.resolve(path, cwd)
    root = h.find_root(resolved if os.path.isdir(resolved) else os.path.dirname(resolved))
    if root is None:
        return
    if root != session:
        h.deny(WORKTREE_MESSAGE)
    rel = os.path.relpath(resolved, root).replace(os.sep, "/")
    parts = rel.split("/")
    if ".git" in parts and parts[-1] in ("config", "config.worktree"):
        h.deny(GIT_CONFIG_MESSAGE)
    if rel in HYGIENE_FILES:
        h.deny(HYGIENE_MESSAGE)
    if rel.startswith(".git/"):
        return
    if inp is not None:
        text = new_text(inp)
        if text and synthetic_problem(text, root, Path(rel).suffix.lower()):
            h.deny(SYNTHETIC_MESSAGE)
    if rel == "docs/demo-script.md":
        warnings.append(DEMO_WARNING)
    note = ownership_warning(root, rel)
    if note:
        warnings.append(note)


READ_ONLY_EXEC = {"grep", "egrep", "fgrep", "rg", "wc", "cat", "head", "tail", "ls", "stat", "file", "sha256sum", "sha1sum", "md5sum",
                  "echo", "printf", "basename", "dirname", "du", "readlink", "realpath", "test", "[", "true", "false", "diff", "cmp",
                  "less", "more", "strings", "od", "xxd", "hexdump", "nl", "sort", "uniq", "cut"}


def find_writes(args: list) -> bool:
    """find -delete, -fprint*, -fls, or -exec / -execdir / -ok of anything but a read-only command (grep, wc, cat, head ...)."""
    if any(a in ("-delete", "-fprint", "-fprint0", "-fprintf", "-fls") for a in args):
        return True
    for i, a in enumerate(args):
        if a in ("-exec", "-execdir", "-ok", "-okdir"):
            if i + 1 >= len(args):
                return True
            program = h.program_word(args[i + 1])
            if program not in READ_ONLY_EXEC:
                return True
    return False


def writes_files(cmd) -> bool:
    """A command that writes the files it is given: rm, cp, mv, tee ..., and sed / perl / ruby only with -i (in place)."""
    if cmd.name in WRITE_OPS | {"cp", "mv", "dd"}:
        return True
    if cmd.name in ("sed", "gsed", "perl", "ruby"):
        return any(a.startswith("-i") or a == "--in-place" or a.startswith("--in-place=") or
                   (a.startswith("-") and not a.startswith("--") and "i" in a[1:] and cmd.name != "sed") for a in cmd.args)
    return False


def bash_write_targets(command: str, cwd: str):
    """(path, directory) for every file a Bash command writes, as far as it can be seen."""
    for cmd, here in h.walk(command, cwd):
        args = cmd.args
        words = cmd.tokens  # redirections live in the raw tokens; cmd.args has them removed
        for i, tok in enumerate(words):
            if tok in (">", ">>", ">|", "&>", ">&") and i + 1 < len(words) and not words[i + 1].isdigit():
                yield words[i + 1], here
        for tok in args:
            if tok.startswith("of=") and cmd.name == "dd":
                yield tok[3:], here
        plain = [a for a in args if not a.startswith("-") and a not in (">", ">>", ">|", "&>", ">&")]
        if cmd.name == "cp" or cmd.name == "install":
            if plain:
                yield plain[-1], here
        elif cmd.name == "mv":
            for p in plain:
                yield p, here
        elif cmd.name in ("sed", "perl", "ruby") and any(a.startswith("-i") or a == "--in-place" for a in args):
            for p in plain[1:]:
                yield p, here
        elif cmd.name in WRITE_OPS:
            for p in plain:
                yield p, here


def main(data: dict) -> None:
    session = h.session_root(data)
    if session is None:
        return
    tool, inp = data.get("tool_name", ""), data.get("tool_input") or {}
    cwd = data.get("cwd") or str(session)
    warnings: list = []
    if tool in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
        path = inp.get("file_path") or inp.get("notebook_path")
        if isinstance(path, str) and path:
            check_path(path, session, inp, cwd, warnings)
    elif tool in pwsh.SHELL_TOOLS:
        command = pwsh.command_line(data)  # a PowerShell line is read as the bash-style line it stands for (RR-58)
        if command is None:
            h.deny(UNREADABLE_MESSAGE)
        for walked, _ in h.walk(command, cwd):
            if walked.unsure:
                h.deny(UNREADABLE_MESSAGE)  # a command word or script the hook cannot read could write any file
            if walked.stdin_args and writes_files(walked):
                h.deny(UNREADABLE_MESSAGE)  # xargs rm: the files come from stdin (RR-58 PS-13)
            if walked.name == "parallel" and any(h.program_word(a) in WRITE_OPS | {"cp", "mv", "dd", "shred"} for a in walked.args):
                h.deny(UNREADABLE_MESSAGE)  # ls x | parallel rm: the files come from stdin (RR-58 R9-11)
            if walked.name == "find" and find_writes(walked.args):
                h.deny(UNREADABLE_MESSAGE)  # find -delete / -exec rm: the files it writes are not named in the line
        targets = [(path, here) for path, here in bash_write_targets(command, cwd)
                   if path and path not in ("/dev/null", "-") and not path.startswith(("&", "/dev/"))]
        loop_vars = set(re.findall(r"\b(?:read(?:\s+-[a-zA-Z]+)*|for|select|mapfile|readarray)\s+([a-z_][a-z0-9_]*)", command))
        for path, here in targets:  # literal targets first: a slow wildcard must not delay the answer for them (IL-02)
            check_path(path, session, None, here, [])
            if any(re.search(r"\$\{?" + v + r"\b", path) for v in loop_vars) or re.search(r"\$\{?(?:REPLY|MAPFILE)\b", path):
                h.deny(UNREADABLE_MESSAGE)  # while read f; do rm "$f"; done: the file comes from a loop (RR-58 R9-11)
        for path, here in targets:
            if h.has_glob(path) and not h.has_unresolved(path):  # rm tests/test_hy*: the shell expands it to the files that exist
                try:
                    matches = h.bounded_glob(h.resolve(path, here) if not os.path.isabs(path) else path)
                except h.GlobCapped:
                    h.deny(UNREADABLE_MESSAGE)  # too many files to check in time: fail closed
                for match in matches:
                    check_path(match, session, None, here, [])
    if warnings:
        h.warn(" ".join(dict.fromkeys(warnings)))


if __name__ == "__main__":
    h.run_guard(main)
