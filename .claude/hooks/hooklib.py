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
ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_SUBST_BODY = r"(?:[^()'\"]|'[^']*'|\"[^\"]*\"|\((?:[^()'\"]|'[^']*'|\"[^\"]*\")*\))*"
SUBST = re.compile(r"\$\((" + _SUBST_BODY + r")\)|`([^`]*)`|[<>]\((" + _SUBST_BODY + r")\)")
PROCESS_SUBST_OPEN = re.compile(r"(?<![<>&\d])[<>]\(")
HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1([^\n]*)\n.*?\n[ \t]*\2[ \t]*(?=\n|$)", re.S)


# ------------------------------------------------------------------------------------------------ hook input and output

def read_input() -> dict:
    """The hook's stdin document, read as UTF-8 whatever the platform's code page. A document that cannot be decoded or parsed,
    or is not a JSON object, raises ValueError: run_guard then blocks the call (exit 2), never allows it (RR-58 L5)."""
    raw = sys.stdin.buffer.read() if hasattr(sys.stdin, "buffer") else sys.stdin.read().encode("utf-8")
    doc = json.loads(raw.decode("utf-8"))  # UnicodeDecodeError and JSONDecodeError are ValueErrors
    if not isinstance(doc, dict):
        raise ValueError("the hook document is not a JSON object")
    return doc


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
    """A Renewals checkout: the app markers, or (RR-58 IL-01) this guard bundle itself, so renaming run.py, app/ or .git does not
    switch the guards off."""
    if (path / ".claude" / "settings.json").is_file() and (path / ".claude" / "hooks" / "hooklib.py").is_file() and \
            (path / ".claude" / "hooks" / "guard_git.py").is_file():
        return True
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


def posix_path(path: str) -> str:
    """A path with forward slashes and no drive letter, so that fixed box paths such as /workspace/halleydesk/secrets and
    /etc/gitconfig compare the same on Linux and on Windows (where resolve() turns them into C:\\workspace\\...)."""
    return re.sub(r"^[A-Za-z]:", "", path.replace("\\", "/"))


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

QUOTED_HEREDOC = re.compile(r"<<-?\s*(['\"])(\w+)\1([^\n]*)\n.*?\n[ \t]*\2[ \t]*(?=\n|$)", re.S)


def strip_heredocs(command: str, quoted_only: bool = False) -> str:
    """Remove heredoc bodies. With quoted_only, only <<'EOF' bodies go: an unquoted heredoc expands $VARIABLES."""
    # the rest of the operator line (| sh, && git push ...) is a command and stays; only the body goes
    return (QUOTED_HEREDOC if quoted_only else HEREDOC).sub(lambda m: " " + m.group(3), command)


_ANSI_SIMPLE = {"a": "\a", "b": "\b", "e": "\x1b", "E": "\x1b", "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v", "\\": "\\", "'": "'",
                '"': '"', "?": "?"}


def _decode_ansi_body(body: str) -> str:
    """The text of the inside of $'...': backslash escapes as bash reads them."""
    out, i, n = [], 0, len(body)
    while i < n:
        c = body[i]
        if c != "\\" or i + 1 >= n:
            out.append(c)
            i += 1
            continue
        nxt = body[i + 1]
        if nxt in _ANSI_SIMPLE:
            out.append(_ANSI_SIMPLE[nxt])
            i += 2
        elif nxt in "xuU":
            width = {"x": 2, "u": 4, "U": 8}[nxt]
            digits = re.match(r"[0-9A-Fa-f]{1,%d}" % width, body[i + 2:])
            if digits:
                out.append(chr(int(digits.group(0), 16) or 32))
                i += 2 + len(digits.group(0))
            else:
                out.append("\\" + nxt)
                i += 2
        elif nxt in "01234567":
            digits = re.match(r"[0-7]{1,3}", body[i + 1:])
            out.append(chr(int(digits.group(0), 8) or 32))
            i += 1 + len(digits.group(0))
        elif nxt == "c" and i + 2 < n:
            out.append(chr(ord(body[i + 2]) & 0x1f or 32))
            i += 3
        else:
            out.append("\\" + nxt)
            i += 2
    return "".join(out)


def decode_ansi_c(text: str) -> str:
    """Rewrite each $'...' word (ANSI-C quoting, where \\' does not end the string) as an ordinary single-quoted word with the escapes
    decoded, so that the tokenizer, the comment stripper and bash agree about where a quote ends."""
    out, i, n, state = [], 0, len(text), None
    while i < n:
        c = text[i]
        if state == "'":
            out.append(c)
            if c == "'":
                state = None
            i += 1
            continue
        if state == '"':
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if c == '"':
                state = None
            i += 1
            continue
        if c == "\\" and i + 1 < n:
            out.append(text[i:i + 2])
            i += 2
            continue
        if c == "$" and text[i + 1:i + 2] == "'":
            j = i + 2
            while j < n and text[j] != "'":
                j += 2 if text[j] == "\\" else 1
            if j < n:
                out.append(shlex.quote(_decode_ansi_body(text[i + 2:j])))
                i = j + 1
                continue
        if c in "'\"":
            state = c
        out.append(c)
        i += 1
    return "".join(out)


def strip_comments(text: str) -> str:
    """Remove shell comments: a # that starts a word outside quotes (not $#, ${#x}, a#b or \\#) runs to the end of its line.
    The shell never runs a comment, so a guard must not read it as arguments (env # list is just env)."""
    out, i, n, quote = [], 0, len(text), None
    while i < n:
        c = text[i]
        if quote:
            out.append(c)
            if c == "\\" and quote == '"' and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if c == quote:
                quote = None
            i += 1
            continue
        if c == "\\" and i + 1 < n:
            out.append(c + text[i + 1])
            i += 2
            continue
        if c in "'\"":
            quote = c
        elif c == "#" and (i == 0 or text[i - 1] in " \t\n;&|()"):
            while i < n and text[i] != "\n":
                i += 1
            continue
        out.append(c)
        i += 1
    return "".join(out)


def split_segments(command: str) -> list[list[str]]:
    """Simple commands of a shell line as token lists, split at ; && || | & and newlines. Heredoc bodies are dropped."""
    text = strip_comments(decode_ansi_c(strip_heredocs(command))).replace("\n", " ; ")
    # an extended glob inside a word (HEAD:@(main), x+(a|b)) is a pattern, not a subshell: make it a bracket glob so it stays one word
    text = re.sub(r"(?<!\$)([@+!?*])\(([^()]*)\)", r"\1[\2]", text)
    # a process substitution <(...) / >(...) is a /dev/fd path as an argument; its body is judged separately (see substitutions())
    text = re.sub(r"(?<![<>&\d])[<>]\(" + _SUBST_BODY + r"\)", " /dev/fd/63 ", text)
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


# Programs that only print, search or list: a program name seen later in their words is text, not a command to run.
NON_RUNNERS = {"echo", "printf", "grep", "egrep", "fgrep", "rg", "ag", "ack", "pgrep", "pkill", "cat", "ls", "head", "tail", "wc",
               "which", "type", "man", "less", "more", "sed", "awk", "tee", "diff", "cmp", "sort", "uniq", "tr", "cut", "basename",
               "dirname", "test", "true", "false", "mkdir", "touch", "rm", "cp", "mv", "stat", "file", "du"}
BRACE_GROUP = re.compile(r"(?<!\$)\{([^{}]*,[^{}]*|[^{},\s]+\.\.[^{},\s]+)\}")
GLOB_CHARS_RE = re.compile(r"[?*\[]|[@+!]\(")


class GlobCapped(Exception):
    """A wildcard expansion that would take too long or match too much to judge inside the hook's timeout."""


def bounded_glob(pattern: str, max_entries: int = 4000, max_seconds: float = 2.0) -> list:
    """The existing paths a shell-style wildcard pattern matches, read directory by directory. Raises GlobCapped when more than
    max_entries directory entries would be read or max_seconds pass (RR-58 IL-02: every guard must answer well inside 10 s)."""
    import fnmatch
    import time
    deadline, seen = time.monotonic() + max_seconds, [0]
    pattern = pattern.replace("\\", "/")
    # The root the walk starts from: "/" on POSIX, or a drive root such as "C:/" on Windows. Without the drive's own "/",
    # os.path.join("C:", "Users") is "C:Users", a path relative to drive C's current directory, so an absolute Windows
    # pattern matched nothing and every wildcard read of the secrets directory was allowed there.
    anchor = re.match(r"[A-Za-z]:/|/", pattern)
    root = anchor.group(0) if anchor else ""
    parts = [x for x in pattern[len(root):].split("/") if x not in ("",)]
    out: list = []

    def tick():
        seen[0] += 1
        if seen[0] > max_entries or time.monotonic() > deadline:
            raise GlobCapped()

    def walk_parts(base: str, idx: int) -> None:
        if idx == len(parts):
            out.append(base)
            return
        part = parts[idx]
        if not has_glob(part):
            nxt = os.path.join(base, part) if base else part
            tick()
            if idx == len(parts) - 1:
                if os.path.lexists(nxt):
                    out.append(nxt)
            elif os.path.isdir(nxt):
                walk_parts(nxt, idx + 1)
            return
        try:
            entries = list(os.scandir(base or "."))
        except OSError:
            return
        for entry in entries:
            tick()
            if entry.name.startswith(".") and not part.startswith("."):
                continue
            if fnmatch.fnmatchcase(entry.name, part):
                nxt = os.path.join(base, entry.name) if base else entry.name
                if idx == len(parts) - 1:
                    out.append(nxt)
                elif entry.is_dir(follow_symlinks=False) or os.path.isdir(nxt):
                    walk_parts(nxt, idx + 1)

    walk_parts(root, 0)
    return out


def has_glob(text: str) -> bool:
    """True when a word has a shell pattern character (? * [): the shell may turn it into a different name."""
    return bool(GLOB_CHARS_RE.search(text))


MAX_BRACE = 2048


class BraceLimit(Exception):
    """A brace expansion grew past MAX_BRACE alternatives or nested too deep: the hook cannot read what it would produce."""


def _range_alternatives(body: str):
    a, _, b = body.partition("..")
    b = b.split("..")[0]
    try:
        lo, hi = int(a), int(b)
        if abs(hi - lo) >= MAX_BRACE:
            raise BraceLimit
        step = 1 if hi >= lo else -1
        return [str(v) for v in range(lo, hi + step, step)]
    except ValueError:
        pass
    if len(a) == 1 and len(b) == 1 and a.isalpha() and b.isalpha():
        lo, hi = ord(a), ord(b)
        step = 1 if hi >= lo else -1
        return [chr(v) for v in range(lo, hi + step, step)]
    return None


def expand_word(word: str, depth: int = 0) -> list:
    """Brace expansion of one word, as bash does it: a{b,c}d -> abd acd, x{1..3} -> x1 x2 x3. Words with spaces (quoted command
    lines) are left alone: they are expanded when they are parsed as lines. Raises BraceLimit past MAX_BRACE alternatives."""
    if re.search(r"\s", word):
        return [word]
    if depth > 24:
        raise BraceLimit
    m = BRACE_GROUP.search(word)
    if not m:
        return [word]
    body = m.group(1)
    alts = body.split(",") if "," in body else _range_alternatives(body)
    if not alts:
        return [word]
    out = []
    for alt in alts:
        out += expand_word(word[:m.start()] + alt + word[m.end():], depth + 1)
        if len(out) > MAX_BRACE:
            raise BraceLimit
    return out


def expand_braces_checked(tokens: list):
    """(expanded tokens, overflow). On overflow the raw word is kept and the caller must treat the command as unreadable."""
    out, overflow = [], False
    for t in tokens:
        try:
            out += expand_word(t)
        except BraceLimit:
            out.append(t)
            overflow = True
    return out, overflow


def expand_braces(tokens: list) -> list:
    return expand_braces_checked(tokens)[0]


REDIRECT_OP = re.compile(r"^(?:\d*[<>]+&?|&>>?)$")


def strip_redirects(tokens: list) -> list:
    """Drop redirections (> file, 2>&1, < file, &> file) from a token list: they are not arguments of the command."""
    out, skip = [], False
    for t in tokens:
        if skip:
            skip = False
            continue
        if REDIRECT_OP.match(t):
            if out and out[-1].isdigit():
                out.pop()
            skip = True
            continue
        if re.match(r"^\d*[<>]", t) or t.startswith("&>"):
            continue
        out.append(t)
    return out


UNRESOLVED = re.compile(r"\$|`|\{\}")


def has_unresolved(text: str) -> bool:
    """True when a word carries a shell expansion the hooks cannot evaluate: $VAR, ${...}, a backtick or xargs {}."""
    return bool(UNRESOLVED.search(text))


def expand_vars(token: str, env: dict) -> str:
    """Replace $NAME and ${NAME} with the value of a plain earlier NAME=value assignment. Anything else is left as it is."""
    def sub(m):
        name = m.group(1) or m.group(2)
        return env.get(name, m.group(0))
    return re.sub(r"\$(?:\{([A-Za-z_]\w*)\}|([A-Za-z_]\w*))", sub, token)


def track_assignments(cmd, env: dict) -> None:
    """Record a plain assignment line (NAME=value, export NAME=value) in env; a value with an expansion forgets the name."""
    if cmd.name == "unset":
        for a in cmd.args:
            env.pop(a, None)
        return
    if cmd.name == "export" and "-n" in cmd.args:
        for a in cmd.args:
            env.pop(a.split("=", 1)[0], None)
        return
    pairs = list(cmd.assigns.items()) if not cmd.name else (
        [tuple(a.split("=", 1)) for a in cmd.args if ASSIGN.match(a)] if cmd.name in ("export", "declare", "typeset", "readonly") else [])
    for k, v in pairs:
        if has_unresolved(v):
            env.pop(k, None)
        else:
            env[k] = v[1:-1] if len(v) > 1 and v[0] == v[-1] and v[0] in "\"'" else v  # only a matched outer pair


SHELLS = {"sh", "bash", "dash", "zsh", "ksh"}
GIT_CORE = re.compile(r"(?:^|/)(?:git-core|libexec/git)(?:/|$)", re.I)
KEEP_CASE = {"R"}  # program names whose letter case matters to the tables
PY_LAUNCHER_FLAG = re.compile(r"-[23](?:\.\d+)?t?(?:-(?:32|64|arm64))?|-V:\S+")


def program_word(tok: str) -> str:
    """The program a command word runs, as the tables name it: any directory (/ or \\) dropped, .exe / .cmd / .bat / .com dropped,
    lower case (Windows and Git Bash find GIT.EXE as git). RR-58 L3, L4, L8."""
    base = os.path.basename(tok.replace("\\", "/"))
    low = base.lower()
    for ext in (".exe", ".cmd", ".bat", ".com"):
        if low.endswith(ext) and len(low) > len(ext):
            base, low = base[:-len(ext)], low[:-len(ext)]
            break
    return base if base in KEEP_CASE else low


def embedded(cmd, wanted, skip=()):
    """Commands that some unlisted runner (parallel, sshpass, chroot, fakeroot, tmux ...) would run, found by looking at the later
    words of cmd. wanted(basename, previous word, next word) says which words start a command the caller cares about. Quoted
    command lines and sh -c strings are walked by walk(), not here. Programs that only print or search are skipped."""
    if cmd.name in NON_RUNNERS or cmd.name in skip:
        return
    toks = cmd.tokens
    for k in range(1, len(toks)):
        word = os.path.basename(toks[k])
        nxt = toks[k + 1] if k + 1 < len(toks) else None
        if re.search(r"\s", toks[k]):
            continue
        if wanted(word, toks[k - 1], nxt):
            sub = Cmd(["env"]) if word == "env" and nxt in (":::", "::::") else Cmd(toks[k:])
            sub.stdin_args = cmd.stdin_args
            if cmd.name in FRESH_ENV_RUNNERS:
                sub.clear_env = True
            yield sub


FRESH_ENV_RUNNERS = {"tmux", "screen"}  # a running tmux or screen server does not hand its client's exported variables on
NO_DESCENT = NON_RUNNERS | {"pwsh", "powershell", "cmd", "git", "gh", "cd", "pushd", "popd", "export", "declare", "typeset", "readonly", "pytest", "curl", "wget",
                            "jq", "node", "perl", "ruby", "php", "claude", "codex", "gemini", "aider", "llm", "sgpt"}
RUNNER_NAMES = {"tmux", "screen", "parallel", "ssh", "su", "sudo", "doas", "env", "script", "docker", "podman", "kubectl", "nsenter", "chroot",
                "fakeroot", "firejail", "proxychains", "sshpass", "xargs", "nohup", "timeout", "watch", "flock", "runuser", "unbuffer", "setsid"}


def runs_commands(cmd) -> bool:
    """True when the program (or a wrapper in front of it) runs the command line it is given, so -p / -m are not prose there."""
    lead = next((os.path.basename(t) for t in cmd.tokens if not ASSIGN.match(t)), "")
    return lead in RUNNER_NAMES or lead in WRAPPER_SPECS or lead in SHELLS or cmd.name in RUNNER_NAMES or cmd.name in SHELLS


PROSE_OPTIONS = {"-p", "--prompt", "-m", "--message", "--body", "--title", "--description", "--text", "--subject", "--comment", "--notes"}


# Wrapper programs that run another command: (options that take a value, options without one, positional words to skip).
# A dash word that is not listed marks the command as "unsure" and the guards deny it rather than allow it.
WRAPPER_SPECS = {
    "nice": ({"-n", "--adjustment"}, set(), 0),
    "ionice": ({"-c", "-n", "-p", "-P", "-u", "--class", "--classdata", "--pid", "--pgid", "--uid"}, {"-t", "--ignore"}, 0),
    "timeout": ({"-s", "--signal", "-k", "--kill-after"}, {"--foreground", "--preserve-status", "-v", "--verbose"}, 1),
    "stdbuf": ({"-o", "-e", "-i", "--output", "--error", "--input"}, set(), 0),
    "sudo": ({"-u", "-g", "-h", "-p", "-C", "-D", "-r", "-t", "-U", "-T", "--user", "--group", "--host", "--prompt", "--chdir"},
             {"-E", "-H", "-n", "-S", "-b", "-A", "-k", "-K", "-P", "-B", "--preserve-env", "--non-interactive"}, 0),
    "setsid": (set(), {"-f", "-w", "-c", "--fork", "--wait", "--ctty"}, 0),
    "time": ({"-f", "-o", "--format", "--output"}, {"-p", "-v", "-a", "--portability", "--verbose", "--append"}, 0),
    "command": (set(), {"-p", "-v", "-V"}, 0),
    "nohup": (set(), set(), 0),
    "busybox": (set(), set(), 0),
    "exec": ({"-a"}, {"-c", "-l"}, 0),
    "builtin": (set(), set(), 0),
    "chrt": ({"-T", "-P", "-D", "--sched-runtime", "--sched-period", "--sched-deadline"},
             {"-b", "-f", "-i", "-o", "-r", "-d", "-R", "-m", "-v", "-a", "-p", "--batch", "--fifo", "--idle", "--other", "--rr",
              "--deadline", "--reset-on-fork", "--max", "--verbose", "--all-tasks", "--pid"}, 1),
    "taskset": (set(), {"-c", "-a", "-p", "--cpu-list", "--all-tasks", "--pid"}, 1),
    "flock": ({"-w", "-E", "--timeout", "--wait", "--conflict-exit-code"},
              {"-s", "-x", "-e", "-n", "-u", "-o", "-F", "--shared", "--exclusive", "--nonblock", "--nb", "--unlock", "--close",
               "--no-fork", "--verbose"}, 1),
    "xargs": ({"-I", "-n", "-L", "-P", "-d", "-E", "-s", "-a", "--max-args", "--max-lines", "--max-procs",
               "--delimiter", "--eof", "--max-chars", "--arg-file"},
              {"-0", "-t", "-r", "-p", "-x", "-o", "-i", "-l", "-e", "--null", "--replace", "--verbose", "--no-run-if-empty", "--interactive",
               "--open-tty", "--exit", "--show-limits"}, 0),
    "doas": ({"-u", "-C"}, {"-n", "-s"}, 0),
    "unbuffer": (set(), {"-p"}, 0),
    "nsenter": ({"-t", "-S", "-G", "-N", "--target", "--setuid", "--setgid", "--wd", "--wdns", "--root"},
                {"-a", "-m", "-u", "-i", "-n", "-p", "-C", "-T", "-U", "-F", "-r", "-e", "-Z", "-c",
                 "--all", "--mount", "--uts", "--ipc", "--net", "--pid", "--cgroup", "--time", "--user", "--preserve-credentials",
                 "--no-fork", "--follow-context", "--keep-caps"}, 0),
    "systemd-run": ({"-p", "-E", "-u", "-M", "-H", "-G", "--property", "--setenv", "--unit", "--description", "--slice", "--uid",
                     "--gid", "--working-directory", "--machine", "--host", "--on-calendar", "--on-active", "--on-boot",
                     "--on-startup", "--on-unit-active", "--on-unit-inactive", "--service-type", "--nice"},
                    {"--user", "--system", "--scope", "--pty", "--pipe", "--wait", "-t", "-d", "-q", "-P", "-S", "--quiet",
                     "--collect", "--no-block", "--no-ask-password", "--send-sighup", "--remain-after-exit", "--shell",
                     "--same-dir", "--no-pager", "--no-wall"}, 0),
    "watch": ({"-n", "-q", "--interval", "--equexit"},
              {"-d", "-g", "-e", "-c", "-x", "-t", "-b", "-p", "-w", "-r", "--differences", "--chgexit", "--errexit", "--color",
               "--exec", "--no-title", "--beep", "--precise", "--no-wrap", "--no-color"}, 0),
    "runuser": ({"-u", "-g", "-G", "-s", "-w", "--user", "--group", "--supp-group", "--shell", "--whitelist-environment"},
                {"-l", "-m", "-p", "--login", "--preserve-environment"}, 0),
}
# Programs that read the real command's arguments from stdin (xargs): the hooks judge them as if any argument could follow.
STDIN_ARG_RUNNERS = {"xargs"}
JOINED_FLAG = {"nice": re.compile(r"^-\d+$|^--adjustment=\S+$"), "stdbuf": re.compile(r"^-[oei]\S+$|^--(?:output|error|input)=\S+$"),
               "ionice": re.compile(r"^-[cnpPu]\S+$|^--\w+=\S+$"), "timeout": re.compile(r"^-[sk]\S+$|^--(?:signal|kill-after)=\S+$"),
               "sudo": re.compile(r"^--\w[\w-]*=\S+$"), "chrt": re.compile(r"^--[\w-]+=\S+$"), "flock": re.compile(r"^-[wE]\S+$|^--[\w-]+=\S+$"),
               "xargs": re.compile(r"^-[InLPdEsa]\S+$|^-[ile]\S*$|^--[\w-]+=\S*$"), "doas": re.compile(r"^-[uC]\S+$"),
               "nsenter": re.compile(r"^-[tSGN]\S+$|^--[\w-]+(?:=\S*)?$"), "taskset": re.compile(r"^--[\w-]+=\S+$"),
               "systemd-run": re.compile(r"^-[pEuMHG]\S+$|^--[\w-]+=\S*$"), "time": re.compile(r"^-[fo]\S+$|^--(?:format|output)=\S+$"),
               "watch": re.compile(r"^-n\S+$|^-q\S+$|^-[dgecxtbpwr]+$|^--[\w-]+=\S*$"),
               "runuser": re.compile(r"^-[ugGsw]\S+$|^--[\w-]+=\S+$")}
ENV_VALUE_OPTS = {"-u", "-C", "--unset", "--chdir"}
SHELL_STRING_OPTS = {"flock": ("-c", "--command"), "script": ("-c", "--command"), "su": ("-c", "--command"),
                     "runuser": ("-c", "--command")}
SCAN_FOR_C = {"script", "su", "runuser"}  # programs whose -c string may sit anywhere among their words


def _split_string(cur: str, nxt):
    """For an env -S / --split-string option word: (the command string, tokens used), else None."""
    if cur in ("-S", "--split-string"):
        return (nxt, 2) if nxt is not None else ("", 1)
    if cur.startswith("--split-string="):
        return cur.split("=", 1)[1], 1
    if re.match(r"^-[A-Za-z]*S", cur) and not re.match(r"^-[A-Za-z]*[uC]", cur):
        rest = cur.partition("S")[2]
        return (rest, 1) if rest else ((nxt, 2) if nxt is not None else ("", 1))
    return None


def _shell_string(base: str, cur: str, nxt):
    """The command string given to flock -c / script -c (also joined -cCMD and --command=CMD), else None."""
    if cur in SHELL_STRING_OPTS[base]:
        return nxt
    if cur.startswith("--command="):
        return cur.split("=", 1)[1]
    if base in SCAN_FOR_C and re.match(r"^-[A-Za-z]*c$", cur):
        return nxt
    if base in SCAN_FOR_C and re.match(r"^-[A-Za-z]*c.+", cur) and not cur.startswith("--"):
        return cur.split("c", 1)[1]
    return None


_SED_ADDR = r"(?:\d+(?:~\d+)?|\$|/(?:\\.|[^/\\])*/[IM]*)"
SED_EXEC = [re.compile(r"(?:^|[;{}\n])\s*(?:" + _SED_ADDR + r"(?:\s*,\s*(?:" + _SED_ADDR + r"|\+\d+|~\d+))?\s*!?\s*)?e(?:\s|;|}|$)"),
            re.compile(r"s(.)(?:\\.|(?!\1).)*\1(?:\\.|(?!\1).)*\1[0-9gpiImMwx]*e")]
STDIN_PROGRAM_VALUED = {"irb": {"-r", "-I", "-E", "-W", "-f"}, "lua": {"-l", "-e"}, "luajit": {"-l", "-e", "-j", "-O"}, "julia": {"-L", "-J", "-p", "-t", "-C", "-O"},
                        "sqlite3": {"-init", "-cmd", "-separator", "-newline", "-nullvalue", "-vfs"}, "ipython": {"--profile"}, "ipython3": {"--profile"}}
STDIN_PROGRAM_CODE = {"lldb": ("-o", "--one-line"), "psql": ("-c", "--command", "-f", "--file"), "R": ("-e",), "octave": ("--eval",), "guile": ("-c",),
                      "racket": ("-e",), "erl": ("-eval",), "iex": ("-e", "--eval"), "sbcl": ("--eval",), "clisp": ("-x",), "irb": (), "ipython": ("-c", "-m"), "ipython3": ("-c", "-m"), "lua": ("-e",), "luajit": ("-e",), "julia": ("-e", "-E", "--eval"),
                      "dc": ("-e",), "expect": ("-c",)}
STDIN_PROGRAM_INTERACTIVE = {"lua", "luajit", "julia", "ipython", "ipython3", "ptpython", "bpython"}
VIM_NAMES = {"vim", "vi", "nvim", "view", "rvim", "gvim", "vimx", "ex"}
PYTHON_STDIN_MODULES = {"pdb", "code", "idlelib", "IPython", "ipdb", "bdb"}
# Programs that read their commands from stdin unless given code: name -> number of operands (script, database ...) that means "not stdin".
# 99: always reads commands from stdin (ed, ex, at ...).
STDIN_PROGRAMS = {"irb": 1, "pry": 99, "ipython": 1, "ipython3": 1, "bpython": 99, "ptpython": 1, "ed": 99, "ex": 99, "red": 99, "dc": 1, "sqlite3": 2,
                  "expect": 1, "tclsh": 1, "lua": 1, "luajit": 1, "julia": 1, "ghci": 99, "swipl": 99, "at": 99, "batch": 99, "m4": 1, "gdb": 99, "lldb": 99, "jshell": 1, "jrunscript": 1,
                  "psql": 99, "R": 99, "octave": 99, "guile": 99, "racket": 99, "erl": 99, "iex": 99, "sbcl": 99, "clisp": 99}
def sed_script_executes(script: str) -> bool:
    """True when a sed script has an e command (after any address: N, N~M, $, /re/, \\cREc, ranges, !) or an s///e flag. The address
    regular expression is scanned the way sed does: a backslash escapes, a bracket expression may hold the delimiter, and \\cREc
    uses any character as the delimiter. A script that cannot be scanned counts as executing."""
    n = len(script)

    def skip_regex(i: int, delim: str) -> int:
        while i < n:
            c = script[i]
            if c == "\\":
                i += 2
            elif c == "[":
                j = i + 1
                j += 1 if j < n and script[j] == "^" else 0
                j += 1 if j < n and script[j] == "]" else 0
                while j < n and script[j] != "]":
                    j += 1
                i = j + 1
            elif c == delim:
                return i + 1
            else:
                i += 1
        return -1

    def skip_plain(i: int, delim: str) -> int:
        while i < n:
            if script[i] == "\\":
                i += 2
            elif script[i] == delim:
                return i + 1
            else:
                i += 1
        return -1

    def address(i: int) -> int:
        """Index after one address starting at i, i itself if there is none, -1 if it cannot be scanned."""
        if i < n and script[i].isdigit():
            while i < n and script[i].isdigit():
                i += 1
            if i < n and script[i] == "~":
                i += 1
                while i < n and script[i].isdigit():
                    i += 1
            return i
        if i < n and script[i] == "$":
            return i + 1
        if i < n and script[i] in "/\\":
            start = i + 2 if script[i] == "\\" else i + 1
            if script[i] == "\\" and i + 1 >= n:
                return -1
            end = skip_regex(start, script[i + 1] if script[i] == "\\" else "/")
            if end < 0:
                return -1
            while end < n and script[end] in "IM":
                end += 1
            return end
        return i

    i = 0
    while i < n:
        while i < n and script[i] in " \t\n;{}":
            i += 1
        if i >= n:
            break
        j = address(i)
        if j < 0:
            return True
        if j != i:
            i = j
            while i < n and script[i] in " \t":
                i += 1
            if i < n and script[i] == ",":
                i += 1
                while i < n and script[i] in " \t":
                    i += 1
                if i < n and script[i] in "+~":
                    i += 1
                    while i < n and script[i].isdigit():
                        i += 1
                else:
                    k = address(i)
                    if k < 0:
                        return True
                    i = k
            while i < n and script[i] in " \t!":
                i += 1
        if i >= n:
            break
        c = script[i]
        if c == "e" and (i + 1 >= n or script[i + 1] in " \t\n;}"):
            return True
        if c == "s" and i + 1 < n:
            delim = script[i + 1]
            first = skip_regex(i + 2, delim)
            second = skip_plain(first, delim) if first >= 0 else -1
            if second < 0:
                return True
            while second < n and (script[second].isalnum()):
                if script[second] == "e":
                    return True
                second += 1
            i = second
        elif c == "y" and i + 1 < n:
            first = skip_plain(i + 2, script[i + 1])
            second = skip_plain(first, script[i + 1]) if first >= 0 else -1
            if second < 0:
                return True
            i = second
        elif c in "aicrRwWbtTlLqQ":
            while i < n and script[i] != "\n":
                i += 2 if script[i] == "\\" else 1
        else:
            i += 1
    return False


SHELL_KEYWORDS = {"do", "then", "else", "elif", "if", "while", "until", "{", "!"}
SHELL_VALUED_OPTS = {"-o", "-O", "+o", "+O", "--rcfile", "--init-file"}
STDIN_SCRIPT = re.compile(r"^(?:-|/dev/stdin|/dev/fd/\d+|/proc/[^/]+/fd/\d+)$")
IFS_WRITERS = ("read", "printf", "mapfile", "readarray", "declare", "typeset", "local", "export", "readonly", "getopts", "eval")


SHELL_KNOWN_SHORT = set("abefhiklmnprstuvxBCEHPTcs")
SHELL_KNOWN_LONG = {"--norc", "--noprofile", "--posix", "--login", "--verbose", "--restricted", "--debugger", "--noediting", "--pretty-print",
                    "--dump-strings", "--dump-po-strings", "--rpm-requires"}


def scan_shell_args(args: list) -> dict:
    """Read the options a shell (sh, bash ...) is given, up to its first operand: everything after the script file, or after the
    command string of -c, belongs to the script ($1 ...) and is not an option. Returns noexec (a syntax check: -n or -o noexec, not
    turned off by a later +n), command (-c), stdin (-s, -, or a script that is /dev/stdin ...), unknown (an option bash would read
    differently from the single-letter bundle it looks like, -norc, -noprofile, -login ...), version and script."""
    out = {"noexec": False, "command": False, "stdin": False, "unknown": False, "version": False, "script": None}
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("-o", "+o", "-O", "+O"):
            if a in ("-o", "+o") and i + 1 < len(args) and args[i + 1] == "noexec":
                out["noexec"] = a == "-o"
            i += 2
            continue
        if a in ("--rcfile", "--init-file"):
            i += 2
            continue
        if a in ("--version", "--help"):
            out["version"] = True
            i += 1
            continue
        if a == "-":
            out["stdin"] = True
            out["script"] = "-"
            break
        if a == "--":
            out["script"] = args[i + 1] if i + 1 < len(args) else None
            break
        if a.startswith("--"):
            if not (a in SHELL_KNOWN_LONG or a.startswith(("--rcfile=", "--init-file="))):
                out["unknown"] = True
            i += 1
            continue
        if a.startswith(("-", "+")):
            body = a[1:]
            letters = body[:-1] if body[-1:] in ("o", "O") else body
            if (not letters and body not in ("o", "O")) or any(ch not in SHELL_KNOWN_SHORT for ch in letters):
                out["unknown"] = True
            else:
                if a[0] == "-" and "s" in letters:
                    out["stdin"] = True
                if a[0] == "-" and "c" in letters:
                    out["command"] = True
                if "n" in letters:
                    out["noexec"] = a[0] == "-"
                if body[-1:] in ("o", "O"):
                    if body[-1:] == "o" and i + 1 < len(args) and args[i + 1] == "noexec":
                        out["noexec"] = a[0] == "-"
                    i += 1
            i += 1
            continue
        out["script"] = a
        break
    return out


def shell_noexec(args: list) -> bool:
    """True when the shell is told only to check syntax (-n alone or in a bundle of known letters, or -o noexec) before its first
    operand, and not turned off again by a later +n or +o noexec. An -n after the script file is an argument of the script."""
    return scan_shell_args(args)["noexec"]


def shell_reads_stdin(args: list) -> bool:
    """True when a shell takes its commands from stdin: no script operand, a script operand that is -, /dev/stdin, /dev/fd/N or
    /proc/.../fd/N (a process substitution is one), -s, or an option the hook does not know. -c, -n and --version read nothing from
    stdin."""
    r = scan_shell_args(args)
    if r["version"]:
        return False
    if r["unknown"] or r["stdin"]:
        return True
    if r["command"] or r["noexec"]:
        return False
    return r["script"] is None or bool(STDIN_SCRIPT.match(r["script"]))


# Interpreters that run a program from stdin when they are given no code and no script file. Per interpreter: "code" letters take the
# program on the command line; "valued" letters take the next word (or the rest of the word) as a value; "attached" letters take the
# rest of the word; "file" letters name the script; "letters" are every other flag the interpreter knows; "long_flags" are long flags
# without a value; "long_valued" take a value (separate or after =); "long_code" are long code options. Anything not listed is unknown:
# with no code option the call is unsure, because the word after an unknown option may be its value, not a script.
INTERPRETER_SPECS = {
    "python": {"code": "cm", "valued": "WXQ", "attached": "", "file": "", "interactive": "i", "long_interactive": (), "letters": "bBdEhIOPqRsSuvVx?",
               "long_code": (),
               "long_valued": ("--check-hash-based-pycs",), "long_flags": ("--version", "--help"),
               "version": ("-V", "--version", "-h", "--help", "-?")},
    "perl": {"code": "eE", "valued": "I", "attached": "MmCDFVx", "file": "", "interactive": "d", "long_interactive": (), "letters": "0123456789acfFhilnpsStTuUvwW", "long_code": (),
             "long_valued": (), "long_flags": ("--version", "--help"), "version": ("-v", "-V", "--version", "-h")},
    "node": {"code": "ep", "valued": "rC", "attached": "", "file": "", "interactive": "i", "long_interactive": ("--interactive",), "after_code": True, "letters": "chv", "long_code": ("--eval", "--print"),
             "long_valued": ("--require", "--import", "--input-type", "--conditions", "--loader", "--experimental-loader", "--title",
                             "--max-old-space-size", "--stack-size", "--env-file", "--inspect-port", "--redirect-warnings"),
             "long_flags": ("--no-warnings", "--trace-warnings", "--trace-deprecation", "--no-deprecation", "--harmony", "--enable-source-maps",
                            "--experimental-vm-modules", "--expose-gc", "--use-strict", "--abort-on-uncaught-exception", "--inspect", "--inspect-brk",
                            "--test", "--watch", "--check", "--version", "--help", "--preserve-symlinks", "--throw-deprecation"),
             "version": ("-v", "--version", "-h", "--help")},
    "ruby": {"code": "e", "valued": "rIC", "attached": "", "file": "", "interactive": "", "long_interactive": (), "letters": "acdFhlnpsSTuvwWxXyU0", "long_code": (), "long_valued": (),
             "long_flags": ("--verbose", "--version", "--help", "--disable-gems", "--yjit", "--jit", "--copyright"),
             "version": ("-v", "--version", "-h", "--help")},
    "php": {"code": "r", "valued": "dc", "attached": "", "file": "f", "interactive": "a", "long_interactive": ("--interactive",), "after_code": True,
            "letters": "BCEFhHilmnqRsSTvVwzZ", "long_code": (), "long_valued": (),
            "long_flags": ("--version", "--help", "--info", "--modules"), "version": ("-v", "--version", "-h", "--help", "-i", "-m")},
}


def interpreter_kind(name: str):
    """The INTERPRETER_SPECS entry for a program name (python3.12, python3-dbg, pypy3, nodejs, jruby, perl5.38 ...), or None."""
    if re.fullmatch(r"(?:python|pypy)[\d.]*(?:-dbg|-config|[wmt])?", name or ""):
        return "python"
    if name in ("node", "nodejs"):
        return "node"
    for kind in ("perl", "ruby", "php"):
        if re.fullmatch(kind + r"[\d.]*", name or "") or (kind == "ruby" and name == "jruby"):
            return kind
    return None


def interpreter_reads_stdin(kind: str, args: list) -> bool:
    """True when the interpreter would run a program that comes from stdin: no code option, no script file, a script file that is -,
    /dev/stdin, /dev/fd/N or /proc/.../fd/N (also what a process substitution becomes), or an option the table does not list (the
    word after it may be its value, not a script). The values of options such as python -W and -X, perl -I, node -r and php -d are
    not script files."""
    spec = INTERPRETER_SPECS[kind]
    script, i, unknown = None, 0, False

    def after_code(position: int) -> bool:
        """node and php go on reading options after the code option: a later -i / --interactive / -a still runs the REPL on stdin."""
        if not spec.get("after_code"):
            return False
        for later in args[position + 1:]:
            if later in spec["long_interactive"] or (later.startswith("-") and not later.startswith("--") and any(ch in spec["interactive"] for ch in later[1:])):
                return True
        return False

    while i < len(args):
        a = args[i]
        if a in spec["version"]:
            return False
        if a == "-":
            return True
        if a == "--":
            script = args[i + 1] if i + 1 < len(args) else None
            break
        if a.startswith("--"):
            name = a.split("=", 1)[0]
            if name in spec["long_interactive"]:
                return True  # --interactive reads stdin whatever else is given
            if name in spec["long_code"]:
                return after_code(i)
            if name in spec["long_valued"]:
                i += 1 if "=" in a else 2
            else:
                unknown = unknown or not (name in spec["long_flags"] or "=" in a)
                i += 1
            continue
        if a.startswith("-"):
            body, step = a[1:], 1
            for j, ch in enumerate(body):
                rest = body[j + 1:]
                if ch in spec["interactive"]:
                    return True  # -i (python, node) and -a (php) run an interactive loop on stdin, even with -c, -e or a script
                if ch in spec["code"]:
                    return after_code(i)
                if ch in spec["file"]:
                    script = rest or (args[i + 1] if i + 1 < len(args) else None)
                    break
                if ch in spec["attached"]:
                    break
                if ch in spec["valued"]:
                    if not rest:
                        step = 2
                    break
                if ch not in spec["letters"]:
                    unknown = True
            if script is not None:
                break
            i += step
            continue
        script = a
        break
    return script is None or unknown or bool(STDIN_SCRIPT.match(script))


class Cmd:
    """One simple command: env assignments, the program name and its arguments. Wrappers such as nice, timeout, sudo and env
    are skipped together with their own options. unsure is set when a wrapper option is not understood."""

    def _delegate(self, value, rest: list[str]) -> None:
        """Adopt the command that a shell string (env -S, flock -c, script -c) plus the words after it stands for."""
        try:
            words = shlex.split(value or "")
        except ValueError:
            words = []
            self.unsure = True
        if not (words or rest):
            self.name, self.args, self.unsure = "env", [], True
            return
        sub = Cmd(words + rest)
        self.assigns.update(sub.assigns)
        self.name, self.args = sub.name, sub.args
        self.unset |= sub.unset
        self.clear_env = self.clear_env or sub.clear_env
        self.keep_env |= sub.keep_env
        self.env_dump = self.env_dump or sub.env_dump
        self.repl |= sub.repl
        self.unsure = self.unsure or sub.unsure
        self.stdin_args = self.stdin_args or sub.stdin_args

    def __init__(self, tokens: list[str]):
        self.repl: set = set()
        self.clear_env = False
        self.keep_env: set = set()
        self.env_dump = False
        self._parse(tokens)
        self._flag_hidden_commands()
        for r in self.repl:  # an xargs replace string stands for text from stdin, like {}
            if r and r != "{}":
                self.args = [a.replace(r, "{}") for a in self.args]

    def _flag_hidden_commands(self) -> None:
        """Mark the command unsure when what it runs cannot be read from the line: a command word with a substitution or variable
        in it, a shell that reads its commands from stdin (a pipe, a heredoc, /dev/stdin, -s, script), source of a stream, and
        any change of IFS (it re-splits every later word)."""
        name = self.name
        if self.brace_overflow:
            self.unsure = True  # a brace expansion too large to read
        if any(t.startswith("BASH_ALIASES") or "BASH_ALIASES[" in t for t in self.tokens):
            self.unsure = True  # an alias table written by name is not tracked
        if self.command_token and self.command_token not in ("[", "[[") and has_glob(self.command_token):
            self.unsure = True  # /usr/bin/g?t: the shell picks the program
        if ("IFS" in self.assigns and name not in ("read", "mapfile", "readarray")) or (name in IFS_WRITERS and any(re.search(r"\bIFS\b", a) for a in self.args)):
            self.unsure = True
        if name and ("$" in name or "`" in name):
            self.unsure = True
        if name in SHELLS:
            if shell_reads_stdin(self.args):
                self.unsure = True
            if self.stdin_args and self.args and re.fullmatch(r"-[A-Za-z]*c", self.args[-1]):
                self.unsure = True  # xargs sh -c: the command string comes from stdin
        if self._runs_stdin_program():
            self.unsure = True
        kind = interpreter_kind(name)
        if kind and interpreter_reads_stdin(kind, self.args):
            self.unsure = True  # python / node / perl ... with no code and no script file runs what is piped or heredoc'd into it
        if name == "script" and not any(re.fullmatch(r"-[A-Za-z]*c|--command(?:=.*)?", a) for a in self.args):
            self.unsure = True  # script starts $SHELL, which reads the pipe
        if name in ("source", ".") and any(a.startswith(("/dev/", "/proc/")) for a in self.args):
            self.unsure = True

    def _runs_stdin_program(self) -> bool:
        """Programs outside the interpreter table that run a command or program that arrives on stdin or in an inline script: sed with
        an e command or an s///e flag (also a sed script read from stdin), awk with a program file on stdin (-f -, -W exec, --file, -i,
        -E), REPLs (irb, pry, ipython ...), ed, ex, vim -e / -es, dc, sqlite3 (.shell), m4, gdb, make -f -, expect, at, bun / deno
        reading - or repl, and python -m pdb / code."""
        name, args = self.name, self.args

        def from_stdin(value) -> bool:
            return value is not None and (value == "-" or bool(STDIN_SCRIPT.match(value)))

        if name in ("sed", "gsed"):
            # the script is the value of -e / --expression, or the first operand when there is no -e and no -f; the other operands are files
            scripts = _option_values(args, ("--expression",), ("e",))
            if not scripts and not _option_values(args, ("--file",), ("f",)):
                first = next((a for a in args if not a.startswith("-")), None)
                scripts = [first] if first is not None else []
            if any(sed_script_executes(sc) for sc in scripts):
                return True
            if any(from_stdin(v) for v in _option_values(args, ("--file",), ("f",))):
                return True
        if name in ("awk", "gawk", "mawk", "nawk"):
            if any(from_stdin(v) for v in _option_values(args, ("--file", "--include", "--exec"), ("f", "i", "E"))):
                return True
            for i, a in enumerate(args):
                word, following = (args[i + 1] if i + 1 < len(args) else "", args[i + 2] if i + 2 < len(args) else None) if a == "-W" else (
                    (a[2:], args[i + 1] if i + 1 < len(args) else None) if a.startswith("-W") and len(a) > 2 else (None, None))
                if word:
                    option, _, value = word.partition("=")
                    # mawk accepts any unique prefix of -W exec (e, ex, exe, exec) and exec=FILE
                    if option and "exec".startswith(option) and from_stdin(value if "=" in word else following):
                        return True
        if name == "make" and any(from_stdin(v) for v in _option_values(args, ("--file", "--makefile"), ("f",))):
            return True
        if name == "m4":
            valued, operands, skip = {"-D", "-U", "-I", "-t", "-l", "-L", "-H", "-N", "-o", "-s"}, [], False
            for a in args:
                if skip:
                    skip = False
                elif a in valued:
                    skip = True
                elif a == "-" or not a.startswith("-"):
                    operands.append(a)
            if any(x in ("--version", "--help", "-V") for x in args):
                return False
            return not operands or any(from_stdin(o) for o in operands)
        if name in ("bun", "deno") and (args[:1] == ["repl"] or any(from_stdin(a) for a in args)):
            return True
        if name in VIM_NAMES and any(re.fullmatch(r"-[A-Za-z]*[eE][A-Za-z]*", a) for a in args):
            return True  # vim -e / -es / -E is ex mode: it reads commands, :! included, from stdin
        if interpreter_kind(name) == "python":
            for i, a in enumerate(args):
                module = args[i + 1] if a == "-m" and i + 1 < len(args) else (a[2:] if a.startswith("-m") and len(a) > 2 else None)
                if module and module.split(".")[0] in PYTHON_STDIN_MODULES:
                    return True
        if name == "git" and self.stdin_args and parse_git(self) is None:
            return True  # xargs git: the subcommand itself comes from stdin
        if name == "su" and not any(a in ("-c", "--command") or a.startswith("--command=") for a in args):
            return True  # su without -c starts a login shell that reads the pipe
        needed = STDIN_PROGRAMS.get(name)
        if needed is not None:
            if any(x in ("--version", "-V", "--help", "-h") for x in args):
                return False
            if name in STDIN_PROGRAM_INTERACTIVE and "-i" in args:
                return True
            if any(STDIN_SCRIPT.match(a) and a != "-" for a in args):
                return True  # a script, input or command file that is stdin
            valued, operands, skip = STDIN_PROGRAM_VALUED.get(name, set()), 0, False
            for a in args:
                if skip:
                    skip = False
                elif a in valued:
                    skip = True
                elif not a.startswith("-"):
                    operands += 1
            code_options = STDIN_PROGRAM_CODE.get(name, ("-e", "-c", "-E", "--eval", "-x"))
            code = any(a in code_options or (a.startswith("-c") and len(a) > 2 and "-c" in code_options) for a in args)
            return not code and operands < needed
        return False

    def _parse(self, tokens: list[str]) -> None:
        self.assigns: dict[str, str] = {}
        self.name = ""
        self.args: list[str] = []
        tokens, self.brace_overflow = expand_braces_checked(tokens)
        self.command_token = ""
        self.tokens = tokens
        tokens = strip_redirects(tokens)
        self.unsure = False
        self.stdin_args = False
        self.unset: set = set()
        i, n = 0, len(tokens)
        while i < n:
            tok = tokens[i]
            if tok in SHELL_KEYWORDS and i + 1 < n:
                i += 1  # do / then / else / { / ! ... : the command follows
                continue
            if ASSIGN.match(tok):
                k, v = tok.split("=", 1)
                self.assigns[k] = v
                i += 1
                continue
            base = program_word(tok)
            if base == "env" and i + 1 < n:
                start = i
                i += 1
                while i < n:
                    cur = tokens[i]
                    if cur == "--":
                        i += 1
                        break
                    if cur in ("--ignore-environment", "-") or re.fullmatch(r"-[0-9A-Za-z]*i[0-9A-Za-z]*", cur):
                        self.clear_env = True
                        self.assigns = {}
                        if cur[-1] in "uC" and cur.startswith("-") and not cur.startswith("--") and len(cur) > 1 and i + 1 < n:
                            if cur[-1] == "u":
                                self.unset.add(tokens[i + 1])
                            i += 1
                        if "S" not in cur or cur in ("--ignore-environment", "-"):
                            i += 1
                            continue
                    split = _split_string(cur, tokens[i + 1] if i + 1 < n else None)
                    if split is not None:
                        value, used = split
                        self._delegate(value, tokens[i + used:])
                        return
                    if ASSIGN.match(cur):
                        k, v = cur.split("=", 1)
                        self.assigns[k] = v
                    elif cur in ("-u", "--unset") and i + 1 < n:
                        self.unset.add(tokens[i + 1])
                        i += 1
                    elif cur.startswith("--unset="):
                        self.unset.add(cur.split("=", 1)[1])
                    elif re.match(r"^-u.+", cur) and not cur.startswith("--"):
                        self.unset.add(cur[2:])
                    elif cur in ENV_VALUE_OPTS:
                        i += 1
                    elif not cur.startswith("-") or cur == "-":
                        break
                    i += 1
                if i >= n:
                    self.name, self.args = "env", tokens[start + 1:]
                    self.env_dump = True  # options or assignments but no command: env prints the environment
                    return
                continue
            if base in SCAN_FOR_C:
                for j in range(i + 1, n):
                    value = _shell_string(base, tokens[j], tokens[j + 1] if j + 1 < n else None)
                    if value is not None:
                        self._delegate(value, [])
                        return
            if base in WRAPPER_SPECS and i + 1 < n:
                valued, flags, positional = WRAPPER_SPECS[base]
                joined = JOINED_FLAG.get(base)
                i += 1
                preserve = False
                while i < n and tokens[i].startswith("-") and tokens[i] != "-":
                    cur = tokens[i]
                    if cur == "--":
                        i += 1
                        break
                    if base in ("sudo", "doas") and (cur == "-E" or cur == "--preserve-env"):
                        preserve = True
                    elif base == "sudo" and cur.startswith("--preserve-env="):
                        self.keep_env |= set(cur.split("=", 1)[1].split(","))
                    if base == "exec" and cur == "-c":
                        self.clear_env = True
                        self.assigns = {}
                    if base == "xargs":
                        if cur == "-I" and i + 1 < n:
                            self.repl.add(tokens[i + 1])
                        elif re.match(r"^-[Ii].+", cur):
                            self.repl.add(cur[2:])
                        elif cur.startswith("--replace="):
                            self.repl.add(cur.split("=", 1)[1])
                    if cur in valued:
                        i += 2
                        continue
                    if cur not in flags and not (joined and joined.match(cur)):
                        self.unsure = True
                    i += 1
                i += positional
                if base in ("sudo", "doas") and not preserve:
                    self.clear_env = True  # env_reset: exported variables and earlier assignments do not reach the command
                    self.assigns = {k: v for k, v in self.assigns.items() if k in self.keep_env}
                if base in STDIN_ARG_RUNNERS:
                    self.stdin_args = True
                if i < n and re.search(r"\s", tokens[i]) and not (ASSIGN.match(tokens[i]) and base in ("sudo", "doas")):
                    self._delegate(tokens[i], tokens[i + 1:])  # watch 'git push ...': the word is itself a command line
                    return
                if base in SHELL_STRING_OPTS and i + 1 < n:
                    value = _shell_string(base, tokens[i], tokens[i + 1])
                    if value is not None:
                        self._delegate(value, tokens[i + 2:])
                        return
                continue
            self.name = base
            self.command_token = tok
            self.args = tokens[i + 1:]
            if base.startswith("git-") or GIT_CORE.search(tok.replace("\\", "/")):
                # /usr/lib/git-core/git-push and git-push are git push (git runs a dashed argv[0] as the subcommand): RR-58 R9-10
                self.name = "git"
                self.args = ([base[4:]] if base.startswith("git-") and len(base) > 4 else []) + self.args
            if base in ("py", "pyw"):  # the Windows launcher: py [-3[.N]] [-V:tag] python-arguments, or py -0 / --list to list them
                rest = list(self.args)
                if rest[:1] and rest[0] in ("-0", "-0p", "--list", "--list-paths", "-h", "--help"):
                    self.name = "py-list"
                else:
                    while rest and PY_LAUNCHER_FLAG.fullmatch(rest[0]):
                        rest.pop(0)
                    self.name, self.args = "python", rest
            if self.name.startswith("-"):
                self.unsure = True
            return


def inherit_env(inner, outer) -> None:
    """A command run by outer (sh -c STRING, eval, a quoted line) starts with outer's environment: the variables cleared by
    sudo, env -i or exec -c, the names sudo --preserve-env keeps, the names env -u removes, and outer's own NAME=value words."""
    inner.clear_env = inner.clear_env or outer.clear_env
    inner.keep_env |= outer.keep_env
    inner.unset |= outer.unset
    if outer.assigns:
        inner.assigns = {**outer.assigns, **inner.assigns}


def iter_commands(command: str, depth: int = 0):
    """Every simple command in a shell line, including those inside sh -c strings, eval and substitutions."""
    if depth > 4:
        return
    command = strip_comments(decode_ansi_c(strip_heredocs(command)))
    for body in substitutions(command):
        yield from iter_commands(body, depth + 1)
    # more <( / >( openers than bodies the hook could read: part of the line is not judged, so the line is unsure
    unread = len(PROCESS_SUBST_OPEN.findall(command)) > sum(1 for m in SUBST.finditer(command) if m.group(0)[:1] in "<>")
    # a case pattern's ) ends a substitution body early: a case in a line that has a substitution is not read
    if re.search(r"[<>$]\(|`", command) and re.search(r"\bcase\b", command):
        unread = True
    for seg in split_segments(command):
        cmd = Cmd(seg)
        if unread:
            cmd.unsure = True
            unread = False
        if cmd.name in ("bash", "sh", "zsh", "dash", "ksh") and "-c" in cmd.args:
            idx = cmd.args.index("-c")
            if idx + 1 < len(cmd.args) and cmd.args[idx + 1].lstrip().startswith(("$", "`")):
                cmd.unsure = True  # the command string comes from a substitution or a variable: it cannot be read
        yield cmd
        if cmd.name in ("bash", "sh", "zsh", "dash", "ksh") and "-c" in cmd.args:
            idx = cmd.args.index("-c")
            if idx + 1 < len(cmd.args):
                for inner in iter_commands(cmd.args[idx + 1], depth + 1):
                    inherit_env(inner, cmd)
                    yield inner
        elif cmd.name == "eval" and cmd.args:
            for inner in iter_commands(" ".join(cmd.args), depth + 1):
                inherit_env(inner, cmd)
                yield inner


# ------------------------------------------------------------------------------------------------ git parsing

GIT_VALUE_OPTS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--super-prefix", "--config-env"}


def parse_git(cmd: Cmd):
    """(directory option, subcommand, subcommand args) for a git command, or None for any other program. Several -C options
    combine in order, each relative to the one before."""
    if cmd.name != "git":
        return None
    args, i, cdirs = cmd.args, 0, []
    while i < len(args) and args[i].startswith("-"):
        opt = args[i]
        if opt == "-C" and i + 1 < len(args):
            cdirs.append(args[i + 1])
            i += 1
        elif opt in GIT_VALUE_OPTS:
            i += 1
        i += 1
    if i >= len(args):
        return None
    return (os.path.join(*cdirs) if cdirs else None), args[i], args[i + 1:]


def git_option_pairs(args: list) -> list:
    """(key, value, from_env) for each -c key=value, -ckey=value and --config-env key=ENVNAME given before the subcommand."""
    out, i = [], 0
    while i < len(args) and args[i].startswith("-"):
        opt = args[i]
        text, from_env = None, False
        if opt in ("-c", "--config-env") and i + 1 < len(args):
            text, from_env = args[i + 1], opt == "--config-env"
            i += 1
        elif opt.startswith("-c") and len(opt) > 2 and not opt.startswith("--"):
            text = opt[2:]
        elif opt.startswith("--config-env="):
            text, from_env = opt.split("=", 1)[1], True
        elif opt in GIT_VALUE_OPTS:
            i += 1
        if text is not None:
            key, _, value = text.partition("=")
            out.append((key, value, from_env))
        i += 1
    return out


# Configuration keys (last dotted part) and environment variables whose value is a command that git runs.
GIT_COMMAND_KEYS = {"external", "sshcommand", "editor", "pager", "helper", "command", "cmd", "program", "askpass", "fsmonitor",
                    "textconv", "driver", "clean", "smudge", "process", "packobjectshook", "gitproxy", "extcmd", "uploadpack",
                    "receivepack"}
GIT_COMMAND_ENV = ("GIT_EXTERNAL_DIFF", "GIT_SSH_COMMAND", "GIT_SSH", "GIT_SEQUENCE_EDITOR", "GIT_EDITOR", "GIT_PAGER", "GIT_ASKPASS",
                   "SSH_ASKPASS", "GIT_PROXY_COMMAND", "EDITOR", "VISUAL", "PAGER")
GIT_COMMAND_LONG_OPTS = ("--receive-pack", "--upload-pack", "--exec", "--extcmd", "--open-files-in-pager")
GIT_FILTER_OPTS = ("--env-filter", "--tree-filter", "--index-filter", "--parent-filter", "--msg-filter", "--commit-filter",
                   "--tag-name-filter")


COMMAND_KEY_ENDINGS = ("command", "cmd", "program", "helper", "editor", "pager", "external", "textconv", "driver", "clean", "smudge",
                       "process", "askpass", "fsmonitor", "hook", "update", "path", "uploadpack", "receivepack", "proxy", "extcmd")


def is_command_key(key: str) -> bool:
    """A configuration key whose value git may run as a command (diff.external, core.sshCommand, submodule.x.update ...)."""
    last = key.rsplit(".", 1)[-1].lower()
    return last in GIT_COMMAND_KEYS or last.endswith(COMMAND_KEY_ENDINGS)


def _option_values(args: list, longs=(), shorts=()) -> list:
    """Values of --long VALUE, --long=VALUE and short options, which may be bundled: -x VALUE, -xVALUE, -ix VALUE, -qxVALUE.
    shorts are option letters without the dash."""
    out, i = [], 0
    while i < len(args):
        a = args[i]
        hit = False
        for name in longs:
            if a == name and i + 1 < len(args):
                out.append(args[i + 1])
                i += 1
                hit = True
                break
            if a.startswith(name + "="):
                out.append(a.split("=", 1)[1])
                hit = True
                break
        if not hit and a.startswith("-") and not a.startswith("--") and len(a) > 1:
            body = a[1:]
            for letter in shorts:
                j = body.find(letter)
                if j >= 0:
                    rest = body[j + 1:]
                    if rest:
                        out.append(rest)
                    elif i + 1 < len(args):
                        out.append(args[i + 1])
                        i += 1
                    break
        i += 1
    return out


def git_command_strings(cmd, variables: dict | None = None) -> list:
    """Command lines that a git command makes git run: rebase -x, difftool -x, bisect run, filter-branch filters, submodule
    foreach, --receive-pack and similar options, command-valued -c keys and git config writes, and command-valued environment
    variables. Each is walked like a quoted command line, so the guards judge what it would do."""
    parsed = parse_git(cmd)
    if parsed is None:
        return []
    _, sub_name, args = parsed
    env = {**(variables or {}), **cmd.assigns}
    out = []
    for key, value, from_env in git_option_pairs(cmd.args):
        if is_command_key(key) or value.startswith("!"):
            out.append(env.get(value, "") if from_env else value)
    for name in GIT_COMMAND_ENV:
        if name in env:
            out.append(env[name])
    out += _option_values(args, GIT_COMMAND_LONG_OPTS)
    if sub_name in ("rebase", "difftool"):
        out += _option_values(args, (), ("x",))
    elif sub_name == "clone":
        out += _option_values(args, (), ("u",))
    elif sub_name == "grep":
        out += _option_values(args, (), ("O",))
    elif sub_name == "bisect" and args[:1] == ["run"] and len(args) > 1:
        out.append(args[1] if len(args) == 2 else shlex.join(args[1:]))
    elif sub_name == "filter-branch":
        out += _option_values(args, GIT_FILTER_OPTS)
    elif sub_name == "submodule" and "foreach" in args:
        rest = [a for a in args[args.index("foreach") + 1:]]
        while rest and rest[0].startswith("-"):
            rest.pop(0)
        if rest:
            out.append(rest[0] if len(rest) == 1 else shlex.join(rest))
    elif sub_name == "config":
        words = [a for a in args if not a.startswith("-")]
        for idx, word in enumerate(words[:-1]):
            if is_command_key(word) or words[idx + 1].startswith("!"):
                out.append(words[idx + 1])
    return [o.lstrip("!") for o in out if o and o.strip()]


def _runner_dir(cmd, cwd: str) -> str:
    """Where a command line given to cmd starts: the shell's directory, or tmux's -c DIR."""
    if cmd.name == "tmux":
        for i, t in enumerate(cmd.args[:-1]):
            if t == "-c":
                return resolve(cmd.args[i + 1], cwd)
    return cwd


def is_nameref_declaration(cmd) -> bool:
    """declare -n / typeset -n / local -n: a name that stands for another variable, IFS included."""
    return cmd.name in ("declare", "typeset", "local") and any(a.startswith("-") and not a.startswith("--") and "n" in a[1:] for a in cmd.args)


def _split_words(text: str) -> list:
    try:
        return shlex.split(text)
    except ValueError:
        return text.split()


def expand_tokens(tokens: list, variables: dict, ifs: bool = False):
    """Substitute known variables. A word that was only a variable reference ($c, HEAD:$b) is split on blanks after substitution,
    as the shell splits an unquoted expansion. Returns (tokens, split_under_ifs): the flag is set when such a split happens while
    IFS is mentioned anywhere in the line, because the split then follows an IFS the hook cannot read."""
    out, flag = [], False
    for t in tokens:
        if "$" not in t:
            out.append(t)
            continue
        new = expand_vars(t, variables)
        if new != t and not re.search(r"\s", t) and not ASSIGN.match(t):
            out += new.split()
            flag = flag or ifs
        else:
            out.append(new)
    return out, flag


def _command_position(tokens: list):
    """Index of the command word: after assignments, reserved words, time (and its -p) and coproc."""
    i = 0
    while i < len(tokens):
        t = tokens[i]
        if ASSIGN.match(t) or t in SHELL_KEYWORDS or t in ("time", "coproc"):
            i += 1
            if t == "time":
                while i < len(tokens) and tokens[i] in ("-p", "--"):
                    i += 1
            continue
        return i
    return None


def apply_aliases(cmd, aliases: dict):
    """Replace an alias name at the command position by its value; after a value that ends in a blank the next word is
    alias-expanded too, as bash does, and so on along the chain (alias g='git '; alias p='push '; g p m)."""
    tokens = list(cmd.tokens)
    pos = _command_position(tokens)
    changed = False
    for _ in range(12):
        if pos is None or pos >= len(tokens) or tokens[pos] not in aliases:
            break
        name = tokens[pos]
        value = aliases[name]
        words = _split_words(value)
        tokens[pos:pos + 1] = words
        changed = True
        if value.endswith((" ", "\t")):
            pos += len(words)
        elif words and words[0] in aliases and words[0] != name:
            continue
        else:
            break
    return Cmd(tokens) if changed else cmd


def walk(command: str, cwd: str, _depth: int = 0, _variables: dict | None = None, _ifs: bool = False):
    """(simple command, working directory) for every command in a shell line, following cd and pushd. A plain NAME=value
    assignment earlier in the line is substituted into $NAME and ${NAME} of later commands. A quoted command line that a
    program is given (tmux new -d '...', sh -c '...', parallel ::: '...') is walked too, starting in the directory the
    program runs it in; its own cd does not move the outer line."""
    variables: dict = dict(_variables or {})
    _ifs = bool(_ifs) or bool(re.search(r"\bIFS\b", command))
    aliases: dict = {}
    for cmd in iter_commands(command):
        if not _ifs and (any(re.search(r"\bIFS\b", t) for t in cmd.tokens) or is_nameref_declaration(cmd)):
            _ifs = True  # judged on the words the shell sees (I''FS is IFS), and any nameref may point at IFS
        if aliases:
            cmd = apply_aliases(cmd, aliases)
        track_assignments(cmd, variables)
        if variables and any("$" in t for t in cmd.tokens):
            tokens, ifs_split = expand_tokens(cmd.tokens, variables, _ifs)
            cmd = Cmd(tokens)
            if ifs_split:
                cmd.unsure = True
        if cmd.name in ("cd", "pushd") and cmd.args:
            target = [a for a in cmd.args if not a.startswith("-")]
            if target:
                cwd = resolve(target[0], cwd)
        yield cmd, cwd
        if _depth < 3 and cmd.name == "git":
            where = resolve(parse_git(cmd)[0], cwd) if parse_git(cmd) and parse_git(cmd)[0] else cwd
            for line in git_command_strings(cmd, variables):
                for inner, inner_dir in walk(line, where, _depth + 1, variables, _ifs):
                    inherit_env(inner, cmd)
                    yield inner, inner_dir
        if cmd.name == "alias":
            for a in cmd.args:
                if "=" in a and not a.startswith("-"):
                    aliases[a.split("=", 1)[0]] = a.split("=", 1)[1]
        if _depth < 3 and cmd.name == "alias":
            values = [a.split("=", 1)[1] for a in cmd.args if "=" in a and not a.startswith("-")]
            for line in [*values, " ".join(values)] if len(values) > 1 else values:
                for inner, inner_dir in walk(line, cwd, _depth + 1, variables, _ifs):
                    yield inner, inner_dir
            continue
        if _depth < 3 and cmd.name not in NO_DESCENT and not cmd.name.startswith("python"):
            start = _runner_dir(cmd, cwd)
            for index, tok in enumerate(cmd.tokens[1:], 1):
                if cmd.tokens[index - 1] in PROSE_OPTIONS and not runs_commands(cmd):
                    continue  # the value of --prompt, --message, --body ... is prose, not a command line
                tok = re.sub(r"\$?\$\{IFS\}|\$?\$IFS\b", " ", tok)  # ${IFS} (also make's $${IFS}) splits words like a space
                if tok.startswith("-") and re.search(r"\s", tok):
                    # --eval=STRING and -ESTRING: an attached option value can be a command line too (RR-58 L7)
                    option, value = tok.split("=", 1) if tok.startswith("--") and "=" in tok else (tok[:2], tok[2:])
                    if option in PROSE_OPTIONS and not runs_commands(cmd):
                        continue
                    tok = value
                if re.search(r"\s", tok) and not tok.startswith("-"):
                    for inner, inner_dir in walk(tok, start, _depth + 1, variables, _ifs):
                        inner.stdin_args = inner.stdin_args or cmd.stdin_args
                        if cmd.name not in FRESH_ENV_RUNNERS:
                            inherit_env(inner, cmd)
                        if cmd.name in FRESH_ENV_RUNNERS:
                            inner.clear_env = True
                        yield inner, inner_dir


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
