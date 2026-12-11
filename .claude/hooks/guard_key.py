#!/usr/bin/env python3
"""H-01: never read, source, print, write or commit the Anthropic key file or the ANTHROPIC_API_KEY variable."""
import fnmatch
import glob
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hooklib as h  # noqa: E402
import pwsh  # noqa: E402

MESSAGE = ("Blocked: the Anthropic key may only reach a process through the ANTHROPIC_API_KEY environment variable, set by "
           "the founder. Do not read, print, write or commit the key file or the variable.")
VAR = "ANTHROPIC_API_KEY"
KEY_VALUE = re.compile(r"sk-ant-[\w-]{8,}")
ALLOWED_VAR = re.compile(r"(?:\bunset(?:\s+-\w+)*\s+(?:\w+\s+)*|\benv\s+(?:-\w+\s+)*-u\s*|\s-u\s*)" + VAR)
ENV_DUMP = {"printenv"}
WORD = re.compile(r"[^\s\"'=<>:;|&()`]+")
PROC_ENV = re.compile(r"/proc/[^\s]*/environ")


BOX_SECRETS = "/workspace/halleydesk/secrets"
GLOB_CHARS = re.compile(r"[*?\[]")
RECURSIVE_ALWAYS = {"rg", "ag", "ack", "tar", "zip", "rsync", "7z", "bsdtar", "scp"}


def reads_key_path(command: str, cwd: str) -> bool:
    """True when a word of the command names a key file or a path under a secrets directory (a word with a slash, or one that
    starts with . or ~, or an absolute one). The bare word is judged per command by bare_secrets."""
    for w in WORD.findall(command):
        if ".env" in w or "anthropic" in w:
            if h.is_key_path(w):
                return True
        elif "secrets" in w.lower() and not is_bare(w):
            resolved = h.resolve(w, cwd)
            if h.is_key_path(resolved):
                return True
    return False


def is_bare(word: str) -> bool:
    """The directory name on its own, with or without a trailing slash: not yet a path into it."""
    return word.strip("/").lower() == "secrets" and not word.startswith(("/", "~", "."))


TEXT_ONLY = {"echo", "printf", "pgrep", "pkill", "which", "man", "type", "true", "false"}
GIT_PATH_SUBS = {"grep", "add", "rm", "mv", "restore", "checkout", "archive", "show", "cat-file", "stash", "apply", "clean", "stage"}
PATTERN_FIRST = {"grep", "egrep", "fgrep", "rg", "ag", "ack"}
PATTERN_FLAGS = ("-e", "-f", "--regexp", "--file")


def path_operands(cmd: h.Cmd) -> list:
    """Non-option words of the command that are paths. For grep and friends the first one is the search pattern."""
    operands = [a for a in cmd.args if not a.startswith("-")]
    if cmd.name in PATTERN_FIRST and operands and not any(a in PATTERN_FLAGS for a in cmd.args):
        operands = operands[1:]
    return operands


def git_dir(cmd: h.Cmd, here: str) -> str:
    """The directory a git command works in: its -C option, else where the shell is."""
    parsed = h.parse_git(cmd)
    return h.resolve(parsed[0], here) if parsed and parsed[0] else here


def bare_secrets(cmd: h.Cmd, here: str) -> bool:
    """True when the bare directory name is a path operand of this command and names the key directory from where it runs.
    A message word (echo, git commit -m), a search pattern or a --grep value is only text."""
    if cmd.name in TEXT_ONLY:
        return False
    here = git_dir(cmd, here)
    if cmd.name == "git":
        parsed = h.parse_git(cmd)
        if parsed is None or parsed[1] not in GIT_PATH_SUBS:
            return False
        operands = [a for a in parsed[2] if not a.startswith("-")]
        if parsed[1] == "grep" and operands and not any(a in PATTERN_FLAGS for a in parsed[2]):
            operands = operands[1:]  # git grep PATTERN [path ...]
    else:
        operands = path_operands(cmd)
    for w in operands:
        if is_bare(w):
            resolved = h.resolve(w, here)
            if h.is_key_path(resolved) and (os.path.isdir(resolved) or h.posix_path(resolved) == BOX_SECRETS):
                return True
    return False


FIND_ACTIONS = {"-exec", "-execdir", "-ok", "-okdir", "-fprint", "-fprint0", "-fprintf", "-fls"}
INTERPRETER_ENV_DUMPS = {
    "awk": r"\bin\s*\(?\s*ENVIRON\b", "gawk": r"\bin\s*\(?\s*ENVIRON\b", "mawk": r"\bin\s*\(?\s*ENVIRON\b",
    "nawk": r"\bin\s*\(?\s*ENVIRON\b",
    "perl": r"%\{?\s*\$?(?:(?:main)?::)?ENV\b|\\%ENV",
    "node": r"process\.env(?![.\[\w])|process\[\s*[\"']env[\"']\s*\]|\{[^}]*\benv\b[^}]*\}\s*=\s*process\b",
    "nodejs": r"process\.env(?![.\[\w])|process\[\s*[\"']env[\"']\s*\]|\{[^}]*\benv\b[^}]*\}\s*=\s*process\b",
    "jq": r"(?<![.\w])env\b(?!\s*(?:\.[A-Za-z_]|\[\s*[\"']))|\$ENV\b(?!\s*(?:\.[A-Za-z_]|\[\s*[\"']))",
    "ruby": r"\bENV\b(?!\s*\[|\.fetch|\.key\?|\.dig)", "php": r"getenv\(\s*\)|\$_ENV(?!\s*\[)|\$_SERVER(?!\s*\[)|phpinfo\(",
}


def is_recursive(cmd: h.Cmd) -> bool:
    if cmd.name == "find":
        return any(a in FIND_ACTIONS for a in cmd.args)  # find that acts on what it finds reads it
    if cmd.name in RECURSIVE_ALWAYS:
        return True
    short = [a for a in cmd.args if a.startswith("-") and not a.startswith("--")]
    if cmd.name in ("grep", "egrep", "fgrep", "cp", "mv", "ln"):
        return any(set("rRa") & set(a[1:]) for a in short) or any(
            a in ("--recursive", "--dereference-recursive", "--archive") for a in cmd.args)
    return False


def holds_secrets(path: str) -> bool:
    """True when path is the box's secrets directory, an ancestor of it, or a directory that has a secrets directory inside."""
    p = h.posix_path(path).rstrip("/") or "/"
    return p == "/" or BOX_SECRETS == p or BOX_SECRETS.startswith(p + "/") or os.path.isdir(os.path.join(path, "secrets"))


def glob_could_match_secrets(pattern: str, cwd: str) -> bool:
    absolute = os.path.join(cwd, os.path.expanduser(pattern))
    if any(fnmatch.fnmatch(p, h.posix_path(os.path.normpath(absolute))) for p in (BOX_SECRETS, BOX_SECRETS + "/anthropic.env")):
        return True
    try:
        return any(h.is_key_path(m) for m in h.bounded_glob(absolute))
    except h.GlobCapped:
        return True  # too many entries to check in time: fail closed (RR-58 IL-02)


LISTERS = {"ls", "stat", "du", "file", "dir", "vdir", "tree"}  # show names or sizes, never contents: a glob is harmless


def as_grep(cmd: h.Cmd) -> h.Cmd:
    """git grep --no-index searches untracked files: judge it like grep -r."""
    parsed = h.parse_git(cmd)
    if parsed and parsed[1] == "grep" and "--no-index" in parsed[2]:
        return h.Cmd(["grep", "-r", *parsed[2]])
    return cmd


LISTING_READERS = {"cat", "head", "tail", "less", "more", "grep", "egrep", "fgrep", "rg", "sed", "awk", "cut", "sort", "uniq", "strings", "od", "xxd",
                   "hexdump", "base64", "tac", "nl", "paste", "tar", "zip", "cp", "mv", "scp", "rsync", "source", ".", "bat", "jq", "diff", "cmp",
                   "tee", "fold", "fmt", "rev"}


def lists_an_ancestor(cmd: h.Cmd, here: str) -> bool:
    """True for a lister that walks a directory holding secrets/ and prints file names (find, ls -R, du -a, tree, fd, rg --files)."""
    args = cmd.args
    if cmd.name == "find":
        points, skip = [], False
        for a in args:
            if skip:
                skip = False
                continue
            if a in ("-H", "-L", "-P") or re.fullmatch(r"-O\d?", a):
                continue
            if a == "-D":
                skip = True
                continue
            if a.startswith(("-", "(", "!")):
                break
            points.append(a)
    elif cmd.name == "ls" and any(h.has_glob(a) and glob_could_match_secrets(a, here) for a in args if not a.startswith("-")):
        return True
    elif cmd.name == "ls" and any(a in ("-R", "--recursive") or (a.startswith("-") and not a.startswith("--") and "R" in a[1:]) for a in args):
        points = [a for a in args if not a.startswith("-")]
    elif cmd.name == "du" and any(a == "--all" or (a.startswith("-") and not a.startswith("--") and "a" in a[1:]) for a in args):
        points = [a for a in args if not a.startswith("-")]
    elif cmd.name in ("tree", "fd", "fdfind", "locate", "mlocate"):
        points = [a for a in args if not a.startswith("-")]
    elif cmd.name == "rg" and "--files" in args:
        points = [a for a in args if not a.startswith("-")]
    else:
        return False
    return any(holds_secrets(h.resolve(p, here)) for p in points) or (not points and holds_secrets(here))


def reaches_secrets(command: str, cwd: str) -> bool:
    """Operand checks per simple command, each resolved against the directory that command runs in (cd and pushd followed)."""
    listed = False
    for cmd, here in h.walk(command, cwd):
        if listed and (cmd.stdin_args or cmd.name in ("read", "parallel") or (
                (cmd.name in LISTING_READERS or cmd.name == "for") and any(h.has_unresolved(a) for a in cmd.args))):
            return True  # a listing of the key directory's parent is fed to xargs, a read loop, a for list or a reader's operands
        listed = listed or lists_an_ancestor(cmd, here)
        here = git_dir(cmd, here)
        cmd = as_grep(cmd)
        operands = path_operands(cmd)
        recursive = is_recursive(cmd)
        for op in operands:
            if GLOB_CHARS.search(op) and cmd.name not in LISTERS and glob_could_match_secrets(op, here):
                return True
            if recursive and holds_secrets(h.resolve(op, here)):
                return True
        if recursive and not operands and holds_secrets(here):
            return True
        if cmd.name == "find" and recursive and cmd.args[:1] and cmd.args[0].startswith(("-", "(", "!")) and holds_secrets(here):
            return True  # find -exec ... with no starting point searches the current directory
        if cmd.name not in ("cd", "pushd") and (h.is_key_path(here) or h.is_key_path(here.rstrip("/") + "/x")):
            return True
    return False


NOT_RUNNERS_OF_ENV = h.NON_RUNNERS | {"cd", "pushd", "popd", "source", ".", "virtualenv", "pip", "pip3", "conda", "rmdir", "chmod",
                                      "chown", "ln", "find", "tree", "git", "uv", "poetry", "npm", "module"}


def runs_env_reader(outer: str):
    """wanted() for h.embedded: a later word that an unlisted runner (parallel, fakeroot, sshpass, chroot ...) would run as an
    environment reader: printenv, a python word, set, export -p, or env with nothing after it."""
    def wanted(word: str, prev: str, nxt=None) -> bool:
        if word == "printenv" or word.startswith("python") or word == "export":
            return True
        if outer.startswith("python") or outer in NOT_RUNNERS_OF_ENV:
            return False
        if word == "env":
            return True  # the dump rules below judge what follows: options only (env -0) or nothing is a dump
        return word == "set" and nxt is None
    return wanted


def command_blocked(command: str, cwd: str) -> bool:
    if KEY_VALUE.search(command) or PROC_ENV.search(command) or reads_key_path(command, cwd) or reaches_secrets(command, cwd):
        return True
    before = cwd
    walked = list(h.walk(command, cwd))
    fed_by_pipe = any(c.stdin_args for c, _ in walked)
    for cmd, here in walked:
        where = before if cmd.name in ("cd", "pushd") else here
        before = here
        if bare_secrets(cmd, where) or reads_key_path(" ".join(cmd.tokens), here):
            return True
        if fed_by_pipe and any(is_bare(t) and h.is_key_path(h.resolve(t, here)) and (os.path.isdir(h.resolve(t, here))
                                                                                       or h.posix_path(h.resolve(t, here)) == BOX_SECRETS)
                               for t in cmd.tokens):
            return True  # a bare directory name that a pipe may hand to xargs is a path
    scan = h.strip_heredocs(command, quoted_only=True)
    if re.search(r"\$\{?" + VAR, scan):
        return True
    for cmd in [c for c0, _ in h.walk(scan, cwd) for c in (c0, *h.embedded(c0, runs_env_reader(c0.name), skip=("git",)))]:
        if cmd.unsure:
            return True
        if cmd.name in ENV_DUMP:
            return True
        if cmd.name == "env" and (cmd.env_dump or not h.strip_redirects(cmd.args)):
            return True
        if cmd.name in ("export", "declare", "typeset", "readonly") and (not cmd.args or (
                not [a for a in cmd.args if not a.startswith("-")]
                and any(a.startswith("-") and not a.startswith("--") and set(a[1:]) & set("px") for a in cmd.args))):
            return True  # export -p, declare -px, typeset -x ... with no name: every variable, the key included
        if cmd.name == "set" and not cmd.args:
            return True
        if cmd.name == "compgen" and "-e" in cmd.args:
            return True
        if cmd.name == "ps" and any(re.fullmatch(r"[A-Za-z]*e[A-Za-z]*", a) or (a.startswith("-") and not a.startswith("--") and "e" in a[1:] and "w" in a[1:])
                                    for a in cmd.args):
            return True  # BSD-style ps e / ps eww / ps axe print each process's environment
        program, program_args = (cmd.args[0], cmd.args[1:]) if cmd.name == "busybox" and cmd.args else (cmd.name, cmd.args)
        if program in INTERPRETER_ENV_DUMPS and re.search(INTERPRETER_ENV_DUMPS[program], " ".join(program_args)):
            return True
        if cmd.name.startswith("python") and "-c" in cmd.args and re.search(r"environ(?!\.get\(|\[)", " ".join(cmd.args)):
            return True
        if cmd.name == "env" and not [a for a in cmd.args if not a.startswith("-") and a != VAR and "=" not in a]:
            return True
    cleaned = ALLOWED_VAR.sub(" ", scan)
    if VAR in cleaned:
        committing = [c for c in h.iter_commands(scan) if c.name == "git" and "commit" in c.args]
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
            if value is not None and not isinstance(value, str):
                h.deny(MESSAGE)  # a path that is not a string cannot be judged (RR-58 IL-04)
            if isinstance(value, str) and value and h.is_key_path(h.resolve(value, cwd) if key != "glob" else value):
                h.deny(MESSAGE)
            if key == "path" and tool in ("Grep", "Glob") and isinstance(value, str) and value and holds_secrets(h.resolve(value, cwd)):
                h.deny(MESSAGE)
        if tool in ("Grep", "Glob") and not inp.get("path") and holds_secrets(cwd):
            h.deny(MESSAGE)
        return
    if tool in ("Bash", "Monitor"):
        command = str(inp.get("command") or "")
        if command_blocked(command, cwd):
            h.deny(MESSAGE)
        line, texts = pwsh.command_line_and_children(data)  # pwsh, powershell or cmd started from the line (RR-58 L2)
        if line is None or any(powershell_text_blocked(t) for t in texts) or (line != command and command_blocked(line, cwd)):
            h.deny(MESSAGE)
        if line != command and PS_DYNAMIC_READ.search(line[len(command):]):
            h.deny(MESSAGE)  # the same PowerShell reader rules for a child line started from Bash or Monitor (RR-58 R9-02)
    if tool == "PowerShell":
        if powershell_blocked(str(inp.get("command") or ""), data, cwd):
            h.deny(MESSAGE)


PS_ENV_DUMP = re.compile(r"(?:^|[;|({\s&'\"])(?:Get-ChildItem|gci|dir|ls|Get-Item|gi|Get-ItemProperty|gp|Get-Content|gc|cat|type|Copy-Item|cpi|"
                         r"copy|Select-Object|Export-\w+|Format-\w+|Out-\w+)\b[^;|\n]*?(?<![\w-])env:[\\/]?\*?(?![\w])|"
                         r"GetEnvironmentVariables\b|\$\{?env:\*|(?<![\]\w])(?:Microsoft\.PowerShell\.Core\\)?Environment::", re.I)
PS_UNSET = re.compile(r"\b(?:Remove-Item|ri|rm|del|erase)\s+(?:-(?:Literal)?Path\s+)?(['\"]?)env:" + VAR + r"\1(?=\s*(?:;|$))", re.I | re.M)


def powershell_blocked(command: str, data: dict, cwd: str) -> bool:
    """A PowerShell line: a line the hook cannot read, any mention of the key variable (PowerShell names are case-insensitive)
    except Remove-Item env:NAME, a listing of the whole env: drive or of every environment variable, and whatever the
    bash-style reading of the line (pwsh.py) would be blocked for."""
    line, texts = pwsh.command_line_and_children(data)
    if line is None:
        return True
    if any(powershell_text_blocked(t) for t in [command, *texts]):
        return True  # the rules hold for every line it runs: iex strings, -Command and cmd /c lines included
    if PS_DYNAMIC_READ.search(line):
        return True
    return command_blocked(line, cwd)


def powershell_text_blocked(text: str) -> bool:
    """Raw-text rules for one PowerShell or cmd line: the key variable in any case (backticks removed) except Remove-Item
    env:NAME; env: listings and names built from a value; .NET file reads; ExpandEnvironmentVariables of a non-literal; and any
    word that names a key path (the key file, a secrets directory, a .env file), whatever reads it."""
    plain = text.replace("`", "")
    if VAR.lower() in PS_UNSET.sub(" ", plain).lower() or PS_ENV_DUMP.search(plain) or PS_KEY_READ.search(plain):
        return True
    for word in re.findall(r"[^\s'\"(),;|&<>{}\[\]=+]+", plain.replace("\\", "/")):
        if ("/" in word or re.search(r"(?:^|/)\.env(?:$|\.)|\.env$", word, re.I)) and h.is_key_path(word.rstrip("/")):
            return True
    return False


# a name or path the hook cannot read: env:ANTH*, env:$name, ("env:" + ...), GetEnvironmentVariable($x) or ('A' + 'B'); .NET file reads
PS_KEY_READ = re.compile(r"\benv:(?:[\w]*[*?\[]|['\"]?\s*[+)]|['\"]?\$)|GetEnvironmentVariable\s*\(\s*(?!(['\"])\w+\1\s*[,)])|"
                         r"\[\s*(?:System\.)?IO\.(?:File|FileInfo|StreamReader|FileStream|BinaryReader)\s*\]|"
                         r"New-Object\s+(?:-TypeName\s+)?(?:System\.)?IO\.|"
                         r"ExpandEnvironmentVariables\s*\(\s*(?!(['\"])[^'\"$]*\2\s*\))|\bfor\s+/f\b[^\n]*\(\s*'\s*set\b", re.I)
# a reader whose path is a value the hook cannot read (in the bash-style reading of the line)
# (values the hook cannot read are $PSX or an unresolved $psv_ variable; $NAME environment values are judged by the bash rules)
PS_DYNAMIC_READ = re.compile(r"(?:^|[;|]\s*)(?:get-content|gc|cat|type|more|grep|cp|mv|get-filehash|format-hex|import-csv|"
                             r"import-clixml|get-item|gi|get-itemproperty|gp|copy|xcopy|robocopy|ls|find)\s[^;|]*\$(?:PSX|psv_)|"
                             r"\$PSX[^;]*\|\s*xargs\b", re.I)  # also: a value the hook cannot read piped into a reader


if __name__ == "__main__":
    h.run_guard(main)
