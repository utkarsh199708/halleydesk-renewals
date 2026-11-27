"""Shared helpers for the Renewals guardrail hooks (plain Python 3 standard library only).

Every hook reads one JSON document from stdin and either prints nothing (allow), prints a PreToolUse deny
document, or prints a systemMessage warning. Messages are fixed strings: they never carry command text,
file contents, environment values or hook input.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import sys
from pathlib import Path

SHARED_DOCS = ("README.md", "docs/KNOWN_ISSUES.md", "docs/PRD.md")
WRAPPERS = {"sudo", "command", "nohup", "time", "exec", "nice", "setsid", "stdbuf", "builtin", "ionice"}
ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
SUBST = re.compile(r"\$\(([^()]*(?:\([^()]*\)[^()]*)*)\)|`([^`]*)`|<\(([^()]*)\)")
HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1[^\n]*\n.*?\n[ \t]*\2[ \t]*(?=\n|$)", re.S)


# ------------------------------------------------------------------------------------------------ hook input and output

def read_input() -> dict:
    """The hook's stdin document, or {} when it is empty or not a JSON object."""
    try:
        doc = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        return {}
    return doc if isinstance(doc, dict) else {}


def deny(reason: str) -> None:
    """Print a PreToolUse deny decision and stop."""
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                             "permissionDecisionReason": reason}}))
    sys.exit(0)


def warn(message: str) -> None:
    """Print a warning that does not block the call, and stop."""
    print(json.dumps({"systemMessage": message}))
    sys.exit(0)


# ------------------------------------------------------------------------------------------------ Renewals checkouts

def is_checkout(path: Path) -> bool:
    return ((path / ".git").exists() and (path / "run.py").is_file() and (path / "app").is_dir()
            and (path / "tests" / "test_hygiene.py").is_file())


def find_root(path) -> Path | None:
    """The Renewals checkout (main checkout or worktree) that holds path, or None."""
    try:
        p = Path(os.path.realpath(os.path.expanduser(str(path))))
    except (OSError, ValueError):
        return None
    for candidate in [p, *p.parents]:
        try:
            if candidate.is_dir() and is_checkout(candidate):
                return candidate
        except OSError:
            return None
    return None


def current_branch(root: Path | None) -> str | None:
    """The checked-out branch name of a checkout, read from HEAD without running git. None if detached or unknown."""
    if root is None:
        return None
    try:
        dot = root / ".git"
        if dot.is_file():
            text = dot.read_text(encoding="utf-8", errors="replace").strip()
            if not text.startswith("gitdir:"):
                return None
            gitdir = Path(text.split(":", 1)[1].strip())
            if not gitdir.is_absolute():
                gitdir = root / gitdir
        else:
            gitdir = dot
        head = (gitdir / "HEAD").read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None
    if head.startswith("ref: refs/heads/"):
        return head[len("ref: refs/heads/"):]
    return None


def session_root(data: dict) -> Path | None:
    """The Renewals checkout this session belongs to: its start directory first, then the JSON cwd."""
    for base in (os.environ.get("CLAUDE_PROJECT_DIR"), data.get("cwd"), os.getcwd()):
        if base:
            root = find_root(base)
            if root:
                return root
    return None


def resolve(path: str, cwd: str) -> str:
    p = os.path.expanduser(path)
    if not os.path.isabs(p):
        p = os.path.join(cwd, p)
    return os.path.realpath(p)


# ------------------------------------------------------------------------------------------------ key and path rules

def is_key_path(path: str) -> bool:
    """True for the key file, any file under a secrets directory and any .env file except .env.example."""
    norm = path.replace("\\", "/")
    parts = [x for x in norm.split("/") if x]
    if not parts:
        return False
    base = parts[-1].lower()
    if base == ".env.example":
        return False
    if base.endswith(".env") or base.startswith(".env.") or base == "secrets":
        return True
    return "secrets" in [x.lower() for x in parts[:-1]]


# ------------------------------------------------------------------------------------------------ shell parsing

def strip_heredocs(command: str) -> str:
    return HEREDOC.sub(" ", command)


def split_segments(command: str) -> list[list[str]]:
    """Simple commands of a shell line as token lists, split at ; && || | & and newlines. Heredoc bodies are dropped."""
    text = strip_heredocs(command).replace("\n", " ; ")
    try:
        lex = shlex.shlex(text, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        lex.commenters = ""
        tokens = list(lex)
    except ValueError:
        tokens = []
        for part in re.split(r"[;&|\n]+", text):
            tokens += part.split() + [";"]
    segments, current = [], []
    for tok in tokens:
        if tok and set(tok) <= set(";&|()") :
            if current:
                segments.append(current)
            current = []
        else:
            current.append(tok)
    if current:
        segments.append(current)
    return segments


def substitutions(command: str) -> list[str]:
    """Bodies of $(...), backtick and <(...) substitutions, excluding `cat <<` message heredocs."""
    found = []
    for m in SUBST.finditer(command):
        body = next(g for g in m.groups() if g is not None)
        if not re.match(r"\s*cat\s*<<", body):
            found.append(body)
    return found


class Cmd:
    """One simple command: env assignments, the program name and its arguments."""

    def __init__(self, tokens: list[str]):
        self.assigns: dict[str, str] = {}
        self.name = ""
        self.args: list[str] = []
        self.tokens = tokens
        i = 0
        while i < len(tokens):
            tok = tokens[i]
            if ASSIGN.match(tok):
                k, v = tok.split("=", 1)
                self.assigns[k] = v
            elif tok in WRAPPERS or (tok == "timeout" and i + 1 < len(tokens)):
                if tok == "timeout":
                    i += 1
            elif tok == "env" and i + 1 < len(tokens):
                while i + 1 < len(tokens) and (tokens[i + 1].startswith("-") or ASSIGN.match(tokens[i + 1])):
                    i += 1
                    nxt = tokens[i]
                    if ASSIGN.match(nxt):
                        k, v = nxt.split("=", 1)
                        self.assigns[k] = v
                    elif nxt in ("-u", "-C", "-S") and i + 1 < len(tokens):
                        i += 1
            else:
                self.name = os.path.basename(tok)
                self.args = tokens[i + 1:]
                return
            i += 1


def iter_commands(command: str, depth: int = 0):
    """Every simple command in a shell line, including those inside sh -c strings, eval and substitutions."""
    if depth > 4:
        return
    command = strip_heredocs(command)
    for body in substitutions(command):
        yield from iter_commands(body, depth + 1)
    for seg in split_segments(command):
        cmd = Cmd(seg)
        yield cmd
        if cmd.name in ("bash", "sh", "zsh", "dash", "ksh") and "-c" in cmd.args:
            idx = cmd.args.index("-c")
            if idx + 1 < len(cmd.args):
                yield from iter_commands(cmd.args[idx + 1], depth + 1)
        elif cmd.name == "eval" and cmd.args:
            yield from iter_commands(" ".join(cmd.args), depth + 1)


# ------------------------------------------------------------------------------------------------ git parsing

GIT_VALUE_OPTS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--super-prefix", "--config-env"}


def parse_git(cmd: Cmd):
    """(directory option, subcommand, subcommand args) for a git command, or None for any other program."""
    if cmd.name != "git":
        return None
    args, i, cdir = cmd.args, 0, None
    while i < len(args) and args[i].startswith("-"):
        opt = args[i]
        if opt == "-C" and i + 1 < len(args):
            cdir = args[i + 1]
            i += 1
        elif opt in GIT_VALUE_OPTS:
            i += 1
        i += 1
    if i >= len(args):
        return None
    return cdir, args[i], args[i + 1:]


def walk(command: str, cwd: str):
    """(simple command, working directory) for every command in a shell line, following cd and pushd."""
    for cmd in iter_commands(command):
        if cmd.name in ("cd", "pushd") and cmd.args:
            target = [a for a in cmd.args if not a.startswith("-")]
            if target:
                cwd = resolve(target[0], cwd)
        yield cmd, cwd


FAILURE_MESSAGE = "Blocked: a guardrail hook failed and could not decide, so the call was stopped. Ask the orchestrator."


def run_guard(main) -> None:
    """Run a guard. Input that is not a hook document is ignored. Any unexpected error stops the call with a fixed message
    on stderr (exit 2), never a traceback, which could quote part of the tool input."""
    try:
        data = read_input()
        if data:
            main(data)
    except Exception:  # noqa: BLE001 - deliberate catch-all, see above
        sys.stderr.write(FAILURE_MESSAGE + "\n")
        sys.exit(2)
    sys.exit(0)
