#!/usr/bin/env python3
"""H-02: port 4300 is the founder's demo. Block start, stop, bind or reuse of it; read-only probes stay allowed."""
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hooklib as h  # noqa: E402

MESSAGE = ("Blocked: port 4300 is the founder's running demo. Start test servers on 127.0.0.1 with another port and a temp "
           "RENEWALS_DB_PATH outside the repository. Do not stop or reuse 4300.")
DEFAULT_PORT = "4300"
SERVERS = {"uvicorn", "gunicorn", "hypercorn", "daphne", "docker", "docker-compose", "podman", "socat", "nginx", "caddy",
           "nc", "ncat", "netcat", "flask", "fastapi", "npx", "node", "serve", "ssh"}
PORT_FLAG = re.compile(r"^(?:--port|--bind|--publish|--listen|-p|-b|-L|--host-port)(?:[= ]?(.*))?$")
BIND_4300 = re.compile(r"(?<![\d.])(?:[\w.\[\]:*-]*:)?4300(?![\d])")
KILL_WORD = re.compile(r"(?:^|[;&|(\n`]|\$\(|\bxargs\s+(?:-\S+\s+)*|\bsudo\s+)\s*(?:kill|pkill|killall|fuser|docker\s+(?:stop|kill|rm|restart))\b")


LAUNCHER_FILES = {"run.py", "start.sh", "start.ps1"}
INTERPRETERS = {"bash", "sh", "zsh", "dash", "ksh", "pwsh", "powershell", "uv", "poetry", "pipenv", "pdm", "pipx", "hatch"}


def stdin_names_script(args: list) -> bool:
    """True when xargs leaves the script or module of a python-like command to stdin: nothing after the interpreter, a trailing
    -m, or a {} (or other unresolved word) where the script or the module after -m belongs."""
    if args[-1:] == ["-m"] or not any(a == "-m" or a == "-c" or not a.startswith("-") for a in args):
        return True
    if "-m" in args:
        i = args.index("-m")
        return i + 1 < len(args) and h.has_unresolved(args[i + 1])
    first = next((a for a in args if not a.startswith("-")), "")
    return h.has_unresolved(first)


def is_launcher(cmd: h.Cmd) -> bool:
    """True when the command starts the demo server: the launcher script itself, or an interpreter or shell given run.py,
    start.sh, or -m app (the module run.py launches, which defaults to port 4300). Other programs that merely name these
    files (grep, pgrep, printf, cat, git ...) do not count."""
    if cmd.name in LAUNCHER_FILES:
        return True
    if not (cmd.name.startswith("python") or cmd.name in INTERPRETERS):
        return False
    args = cmd.args
    if cmd.stdin_args and stdin_names_script(args):
        return True  # xargs python [-m] [{}]: the script or module name comes from stdin and could be run.py or app
    if any(os.path.basename(a) in LAUNCHER_FILES for a in args[:5]):
        return True
    for i, a in enumerate(args[:-1]):
        if a == "-m" and (args[i + 1] == "app" or args[i + 1].startswith("app.")):
            return True
    return any(a.replace("\\", "/").endswith("app/__main__.py") for a in args[:5])


def runs_server(cmd: h.Cmd) -> bool:
    if cmd.name in SERVERS or is_launcher(cmd):
        return True
    if cmd.name.startswith("python"):
        joined = " ".join(cmd.args)
        if "pytest" in joined:
            return False
        return bool(re.search(r"-m\s+(?:uvicorn|http\.server|flask|gunicorn)|\bbind\b|HTTPServer|listen\(", joined))
    return False


def port_number(value: str):
    """The integer the app would read from a port value (it uses int(): 04300, +4300, 4_300 and ' 4300' are all 4300), or None."""
    try:
        return int(value.strip().strip("\"'").strip())
    except ValueError:
        return None


def maybe_default(value: str) -> bool:
    """True for 4300 itself, however written, and for a value the hook cannot resolve ($X, ${P:-4300}, backtick, xargs {})."""
    return h.has_unresolved(value) or port_number(value) == int(DEFAULT_PORT)


def effective_port(command_assigns: dict, cmd: h.Cmd) -> str:
    port = None
    for key in ("RENEWALS_PORT", "PORT"):
        if key in command_assigns:
            value = command_assigns[key]
            if not h.has_unresolved(value) and (port_number(value) or 0) < 1:
                continue  # the app reads PORT first; 0, negative or text is ignored there and RENEWALS_PORT / 4300 is used
            port = value
    for i, a in enumerate(cmd.args):
        if a == "--port" and i + 1 < len(cmd.args):
            port = cmd.args[i + 1]
        elif a.startswith("--port="):
            port = a.split("=", 1)[1]
    if port is None or not port.strip() or h.has_unresolved(port):
        return DEFAULT_PORT
    number = port_number(port)
    return str(number) if number is not None else port


def docker_publishes_4300(args: list) -> bool:
    """True when a docker or podman -p / --publish maps host port 4300 (the container side may be 4300 freely)."""
    values = []
    for i, a in enumerate(args):
        if a in ("-p", "--publish") and i + 1 < len(args):
            values.append(args[i + 1])
        elif a.startswith(("--publish=", "-p=")):
            values.append(a.split("=", 1)[1])
        elif a.startswith("-p") and len(a) > 2 and a[2].isdigit():
            values.append(a[2:])
    for v in values:
        parts = v.split(":")
        if len(parts) >= 2 and parts[-2].split("-")[0] == DEFAULT_PORT:
            return True
    return False


def is_interpreter_word(word: str, prev: str, nxt=None) -> bool:
    return word.startswith("python") or word in INTERPRETERS or word in LAUNCHER_FILES


LAUNCHER_PATTERN = re.compile(r"run\.py|start\.(?:sh|ps1)|python|uvicorn|gunicorn|hypercorn|flask|-m\s+app\b|app/__main__")
PID_FINDER = re.compile(r"\b(?:pgrep|pidof|ps|lsof|fuser|ss|netstat)\b")


def stops_the_launcher(cmd: h.Cmd, command: str) -> bool:
    """True when a kill command would stop the demo without naming 4300: pkill / killall with a launcher pattern, or kill fed by
    a process finder that searches for the launcher."""
    if cmd.name in ("pkill", "killall"):
        return any(LAUNCHER_PATTERN.search(a) for a in cmd.args if not a.startswith("-"))
    if cmd.name == "kill":
        return bool(PID_FINDER.search(command) and LAUNCHER_PATTERN.search(command))
    return False


def blocked(command: str) -> bool:
    exported: dict = {}
    variables: dict = {}
    for cmd0, _ in h.walk(command, "/"):
        h.track_assignments(cmd0, variables)
        # walk() already expanded plain assignments
        if cmd0.unsure:
            return True
        if stops_the_launcher(cmd0, command):
            return True
        # the command itself, then any interpreter that an unlisted runner (parallel, fakeroot, chroot ...) would run
        for cmd in [cmd0, *h.embedded(cmd0, is_interpreter_word, skip=("git",))]:
            if judge(cmd, exported, cmd0):
                return True
    if re.search(r"\bxargs\b(?:\s+-\S+)*\s+kill\b", command) and PID_FINDER.search(command) and LAUNCHER_PATTERN.search(command):
        return True
    if "4300" in command and KILL_WORD.search(command):
        return True
    return False


def judge(cmd: h.Cmd, exported: dict, outer: h.Cmd) -> bool:
    """True when this one command starts, binds or reuses port 4300 (or a port value that could be 4300)."""
    if cmd.name == "export" and "-n" not in cmd.args and not cmd.clear_env:
        for a in cmd.args:
            if h.ASSIGN.match(a):
                k, v = a.split("=", 1)
                exported[k] = v
    elif cmd.name == "unset" or (cmd.name == "export" and "-n" in cmd.args):
        for a in cmd.args:
            exported.pop(a.split("=", 1)[0], None)
    if outer.clear_env or cmd.clear_env:
        # env -i, env -, exec -c, sudo without -E and a tmux or screen command line drop exported variables (keep_env excepted)
        kept = {k: v for k, v in exported.items() if k in outer.keep_env | cmd.keep_env}
        assigns = {**kept, **outer.assigns, **cmd.assigns}
    else:
        assigns = {**exported, **outer.assigns, **cmd.assigns}
    assigns = {k: v for k, v in assigns.items() if k not in outer.unset | cmd.unset}
    if not runs_server(cmd):
        return False
    if any(a in ("--check", "-h", "--help") for a in cmd.args):
        return False
    if is_launcher(cmd):
        return effective_port(assigns, cmd).strip("\"'") == DEFAULT_PORT
    text = " ".join(cmd.args)
    if any(maybe_default(assigns[k]) for k in ("RENEWALS_PORT", "PORT") if k in assigns):
        return True
    if cmd.name in ("docker", "podman", "docker-compose"):
        return docker_publishes_4300(cmd.args)
    if BIND_4300.search(text) and cmd.name != "ssh":
        return True
    return bool(re.search(r"TCP(?:4)?-LISTEN:4300|LISTEN:4300", text))


def main(data: dict) -> None:
    if h.session_root(data) is None:
        return
    inp = data.get("tool_input") or {}
    if data.get("tool_name") in ("Bash", "Monitor") and blocked(str(inp.get("command") or "")):
        h.deny(MESSAGE)


if __name__ == "__main__":
    h.run_guard(main)
