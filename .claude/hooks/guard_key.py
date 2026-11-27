#!/usr/bin/env python3
"""H-01: never read, source, print, write or commit the Anthropic key file or the ANTHROPIC_API_KEY variable."""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hooklib as h  # noqa: E402

MESSAGE = ("Blocked: the Anthropic key may only reach a process through the ANTHROPIC_API_KEY environment variable, set by "
           "the founder. Do not read, print, write or commit the key file or the variable.")
VAR = "ANTHROPIC_API_KEY"
KEY_VALUE = re.compile(r"sk-ant-[\w-]{8,}")
ALLOWED_VAR = re.compile(r"(?:\bunset(?:\s+-\w+)*\s+(?:\w+\s+)*|\benv\s+(?:-\w+\s+)*-u\s*|\s-u\s*)" + VAR)
ENV_DUMP = {"printenv"}
WORD = re.compile(r"[^\s\"'=<>:;|&()`]+")
PROC_ENV = re.compile(r"/proc/[^\s]*/environ")


def reads_key_path(command: str) -> bool:
    return any(h.is_key_path(w) for w in WORD.findall(command) if ".env" in w or "secrets" in w.lower() or "anthropic" in w)


def command_blocked(command: str) -> bool:
    if KEY_VALUE.search(command) or PROC_ENV.search(command) or reads_key_path(command):
        return True
    if re.search(r"\$\{?" + VAR, command):
        return True
    for cmd in h.iter_commands(command):
        args = [a for a in cmd.args if not a.startswith("-")]
        if cmd.name in ENV_DUMP:
            return True
        if cmd.name == "env" and not cmd.args:
            return True
        if cmd.name in ("export", "declare", "typeset", "readonly") and (not cmd.args or any(a in ("-p", "-x", "-xp") for a in cmd.args)):
            return True
        if cmd.name == "set" and not cmd.args:
            return True
        if cmd.name == "compgen" and "-e" in cmd.args:
            return True
        if cmd.name.startswith("python") and "-c" in cmd.args and re.search(r"environ(?!\.get\(|\[)", " ".join(cmd.args)):
            return True
        if cmd.name == "env" and not [a for a in cmd.args if not a.startswith("-") and a != VAR and "=" not in a]:
            return True
    cleaned = ALLOWED_VAR.sub(" ", command)
    if VAR in cleaned:
        committing = [c for c in h.iter_commands(command) if c.name == "git" and "commit" in c.args]
        if not committing:
            return True
    return False


def main(data: dict) -> None:
    root = h.session_root(data)
    if root is None:
        return
    tool, inp = data.get("tool_name", ""), data.get("tool_input") or {}
    cwd = data.get("cwd") or str(root)
    if tool in ("Read", "Edit", "Write", "MultiEdit", "NotebookEdit", "NotebookRead", "Grep", "Glob"):
        for key in ("file_path", "notebook_path", "path", "glob"):
            value = inp.get(key)
            if isinstance(value, str) and value and h.is_key_path(h.resolve(value, cwd) if key != "glob" else value):
                h.deny(MESSAGE)
        return
    if tool in ("Bash", "Monitor"):
        command = str(inp.get("command") or "")
        in_secrets = h.is_key_path(cwd) or h.is_key_path(cwd.rstrip("/") + "/x")
        if command_blocked(command) or (in_secrets and any(c.name != "cd" for c in h.iter_commands(command))):
            h.deny(MESSAGE)


if __name__ == "__main__":
    h.run_guard(main)
