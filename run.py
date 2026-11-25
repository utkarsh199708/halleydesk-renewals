"""One command to start the Ria Renewals demo on Windows, Linux or macOS.

    python run.py            start the demo at http://127.0.0.1:4300
    python run.py --dev      also install the test tools
    python run.py --check    start on a free port, wait for /healthz, stop, exit 0

Uses only the standard library. It makes a virtual environment in .venv, installs
requirements.txt into it (again only when the file has changed) and starts
``python -m app`` from there. It never prints the Anthropic key.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
STAMP = VENV / ".requirements-stamp"
MIN_PYTHON = (3, 11)
DEFAULT_URL = "http://127.0.0.1:4300"
CHECK_SECONDS = 90


def version_problem(version: tuple[int, ...] = tuple(sys.version_info[:3])) -> str | None:
    """Return a plain-English message when this Python is too old, else None."""
    if tuple(version[:2]) >= MIN_PYTHON:
        return None
    have = ".".join(str(part) for part in version[:3])
    need = ".".join(str(part) for part in MIN_PYTHON)
    return (
        f"This demo needs Python {need} or later, and this is Python {have}. "
        f"Install Python {need} from https://www.python.org/downloads/ and run the command again."
    )


def venv_python() -> Path:
    """Path of the interpreter inside .venv for this operating system."""
    if os.name == "nt":
        return VENV / "Scripts" / "python.exe"
    return VENV / "bin" / "python"


def say(text: str) -> None:
    """Print one progress line."""
    print(f"[run] {text}", flush=True)


def ensure_venv() -> Path:
    """Create .venv when it is missing or belongs to another operating system."""
    python = venv_python()
    if python.exists():
        return python
    say("Creating the virtual environment in .venv (first run only)...")
    command = [sys.executable, "-m", "venv", str(VENV)]
    if VENV.exists():
        command.insert(-1, "--clear")  # a folder copied from another machine: start it fresh
    result = subprocess.run(command, cwd=ROOT)
    if result.returncode != 0 or not python.exists():
        raise SystemExit(
            "Could not create the virtual environment. On Debian or Ubuntu, install it with "
            "'sudo apt install python3-venv' and run the command again."
        )
    return python


def requirement_files(dev: bool) -> list[Path]:
    """The requirement file to install (the dev file includes the main one)."""
    return [ROOT / ("requirements-dev.txt" if dev else "requirements.txt")]


def requirements_fingerprint(dev: bool) -> str:
    """A hash of the requirement files, used to tell whether an install is needed."""
    digest = hashlib.sha256()
    for path in [ROOT / "requirements.txt", *requirement_files(dev)]:
        digest.update(path.name.encode())
        digest.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()


def ensure_packages(python: Path, dev: bool) -> None:
    """Install the requirements when the file has changed since the last install."""
    files = requirement_files(dev)
    for path in files:
        if not path.exists():
            raise SystemExit(f"{path.name} is missing, so the packages cannot be installed.")
    wanted = requirements_fingerprint(dev)
    try:
        installed = STAMP.read_text(encoding="utf-8").strip()
    except OSError:
        installed = ""
    if installed == wanted:
        say("Packages are up to date.")
        return
    say("Installing packages (this can take a minute)...")
    command = [str(python), "-m", "pip", "install", "--disable-pip-version-check", "-q"]
    for path in files:
        command += ["-r", str(path)]
    if subprocess.run(command, cwd=ROOT).returncode != 0:
        raise SystemExit("Installing the packages failed. Check your internet connection and try again.")
    STAMP.write_text(wanted, encoding="utf-8")


def free_port() -> int:
    """Ask the system for a port nobody is using."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def fetch_status(url: str) -> int:
    """GET a URL and return the status code, or 0 when nothing answers."""
    try:
        with urllib.request.urlopen(url, timeout=3) as response:
            return int(response.status)
    except urllib.error.HTTPError as error:
        return int(error.code)
    except (OSError, ValueError):
        return 0


def run_check(python: Path) -> int:
    """Start the server on a free port, wait for /healthz to answer 200, then stop it."""
    port = free_port()
    scratch = Path(tempfile.mkdtemp(prefix="renewals-check-"))
    log_path = scratch / "server.log"
    env = dict(os.environ)
    env.update(
        {
            "PORT": str(port),
            "RENEWALS_PORT": str(port),
            "RENEWALS_BIND_HOST": "127.0.0.1",
            "RENEWALS_DB_PATH": str(scratch / "renewals.db"),
            "PYTHONUNBUFFERED": "1",
        }
    )
    env.pop("RENEWALS_ACCESS_CODE", None)
    say(f"Checking: starting the server on port {port}...")
    status = 0
    with open(log_path, "wb") as log:
        server = subprocess.Popen([str(python), "-m", "app"], cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
        try:
            deadline = time.monotonic() + CHECK_SECONDS
            while time.monotonic() < deadline:
                if server.poll() is not None:
                    break
                status = fetch_status(f"http://127.0.0.1:{port}/healthz")
                if status == 200:
                    break
                time.sleep(0.5)
        finally:
            if server.poll() is None:
                server.terminate()
                try:
                    server.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    server.kill()
    if status == 200:
        say("Check passed: /healthz answered 200 and the server was stopped.")
        shutil.rmtree(scratch, ignore_errors=True)
        return 0
    tail = log_path.read_text(encoding="utf-8", errors="replace")[-2000:]
    say("Check failed: the server did not answer /healthz with 200.")
    if tail.strip():
        print("Last lines from the server:\n" + tail, file=sys.stderr)
    shutil.rmtree(scratch, ignore_errors=True)
    return 1


def run_server(python: Path) -> int:
    """Start the demo and stay in the foreground until it is stopped."""
    host = os.environ.get("RENEWALS_BIND_HOST") or "127.0.0.1"
    port = os.environ.get("PORT") or os.environ.get("RENEWALS_PORT") or "4300"
    url = DEFAULT_URL if (host, port) == ("127.0.0.1", "4300") else f"http://{host}:{port}"
    say(f"Starting the demo. Open {url} in your browser. Press Ctrl+C to stop.")
    try:
        return subprocess.call([str(python), "-m", "app"], cwd=ROOT)
    except KeyboardInterrupt:
        return 0


def main(argv: list[str] | None = None) -> int:
    """Entry point."""
    parser = argparse.ArgumentParser(description="Start the Ria Renewals demo.")
    parser.add_argument("--dev", action="store_true", help="also install the test tools (requirements-dev.txt)")
    parser.add_argument("--check", action="store_true", help="start on a free port, check /healthz, stop")
    args = parser.parse_args(argv)

    problem = version_problem()
    if problem:
        print(problem, file=sys.stderr)
        return 1
    try:
        python = ensure_venv()
        ensure_packages(python, args.dev)
    except SystemExit as stop:
        print(stop.code, file=sys.stderr)
        return 1
    return run_check(python) if args.check else run_server(python)


if __name__ == "__main__":
    sys.exit(main())
