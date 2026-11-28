"""Tests for scripts/ui_smoke.py using two small fixture pages and a throw-away server."""

from __future__ import annotations

import functools
import os
import signal
import sys
import time
import http.server
import importlib.util
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "ui"

_spec = importlib.util.spec_from_file_location("ui_smoke", ROOT / "scripts" / "ui_smoke.py")
ui_smoke = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ui_smoke)


class _Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):  # keep test output clean
        pass


@pytest.fixture(scope="module")
def base_url():
    handler = functools.partial(_Quiet, directory=str(FIXTURES))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


@pytest.fixture(scope="module")
def browser():
    found = ui_smoke.find_browser()
    if not found:
        pytest.skip("no Edge, Chrome or Chromium installed")
    return found


def test_static_part_passes_a_good_page(base_url):
    assert ui_smoke.static_check(base_url + "/", "/ok.html") == []


def test_static_part_flags_a_missing_file(base_url):
    problems = ui_smoke.static_check(base_url + "/", "/missing-file.html")
    assert any("does-not-exist.js" in line and "404" in line for line in problems)


def test_static_part_flags_a_missing_page(base_url):
    assert ui_smoke.static_check(base_url + "/", "/nope.html")


def test_files_on_another_address_are_flagged(tmp_path):
    page = tmp_path / "p.html"
    page.write_text('<html><body><script src="http://example.com/x.js"></script></body></html>')
    handler = functools.partial(_Quiet, directory=str(tmp_path))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{server.server_address[1]}/"
        problems = ui_smoke.static_check(base, "/p.html")
    finally:
        server.shutdown()
        server.server_close()
    assert any("same address" in line for line in problems)


def test_whole_run_passes_the_good_page(base_url, capsys):
    code = ui_smoke.run(base_url + "/", {"/ok.html": ["alpha", "beta"]}, require_browser=False)
    assert code == 0


def test_whole_run_fails_the_missing_file(base_url):
    assert ui_smoke.run(base_url + "/", {"/missing-file.html": []}, require_browser=False) == 1


def test_browser_part_passes_the_good_page(base_url, browser):
    assert ui_smoke.browser_check(browser, base_url + "/", "/ok.html", ["alpha", "beta"]) == []


def test_browser_part_fails_the_broken_page_for_both_reasons(base_url, browser):
    problems = ui_smoke.browser_check(browser, base_url + "/", "/broken.html", ["alpha", "beta"])
    text = "\n".join(problems)
    assert "script error" in text
    assert "'alpha' is missing" in text
    assert "'beta'" not in text


def test_no_browser_skips_or_fails_when_required(base_url, monkeypatch, capsys):
    monkeypatch.setattr(ui_smoke, "find_browser", lambda: None)
    assert ui_smoke.run(base_url + "/", {"/ok.html": []}, require_browser=False) == 0
    assert "browser check skipped" in capsys.readouterr().out
    assert ui_smoke.run(base_url + "/", {"/ok.html": []}, require_browser=True) == 1


# --- a browser that hangs (RR-76) -------------------------------------------------------
# On a loaded Linux box headless Chrome's --dump-dom has been seen never to return, or to
# leave a child holding its output open. These tests use a fake browser program to prove the
# smoke test reports that as a clear failure within a bounded time and leaves nothing running.

_FAKE_BROWSER = """\
import os, subprocess, sys, time
mode = os.environ["FAKE_BROWSER_MODE"]
dom = '<html data-ready="1"><body><div id="alpha"></div></body></html>\\n'
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(3600)"])
with open(os.environ["FAKE_BROWSER_PIDS"], "a") as handle:
    handle.write(f"{os.getpid()} {child.pid}\\n")
if mode == "hang":                 # never writes, never exits
    time.sleep(3600)
elif mode == "dom_then_hang":      # draws the page, then never exits
    sys.stdout.write(dom); sys.stdout.flush()
    time.sleep(3600)
elif mode == "orphan_child":       # draws the page, exits, a child keeps stdout open
    sys.stdout.write(dom); sys.stdout.flush()
elif mode == "empty_exit":         # exits at once with nothing
    pass
"""

_DEADLINE = 4


def _alive(pid: int) -> bool:
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
    except (OSError, IndexError):
        return False
    return state != "Z"


@pytest.fixture
def fake_browser(tmp_path, monkeypatch):
    if not Path("/proc/self/stat").exists():
        pytest.skip("needs /proc to look for leftover processes")
    script = tmp_path / "fake-browser"
    script.write_text(f"#!{sys.executable}\n{_FAKE_BROWSER}")
    script.chmod(0o755)
    pids = tmp_path / "pids.txt"
    monkeypatch.setenv("FAKE_BROWSER_PIDS", str(pids))
    monkeypatch.setattr(ui_smoke, "BROWSER_TIMEOUT_S", _DEADLINE)

    def use(mode: str) -> str:
        monkeypatch.setenv("FAKE_BROWSER_MODE", mode)
        return str(script)

    yield use
    for line in pids.read_text().splitlines() if pids.exists() else []:
        for pid in map(int, line.split()):
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass


def _leftovers(tmp_path) -> list[int]:
    pids = tmp_path / "pids.txt"
    found = [int(p) for line in pids.read_text().splitlines() for p in line.split()] if pids.exists() else []
    for _ in range(40):  # a killed process takes a moment to go
        left = [pid for pid in found if _alive(pid)]
        if not left:
            break
        time.sleep(0.05)
    return left


@pytest.mark.parametrize("mode", ["hang", "dom_then_hang"])
def test_a_browser_that_never_exits_is_a_clear_failure_in_bounded_time(fake_browser, tmp_path, mode):
    browser = fake_browser(mode)
    started = time.monotonic()
    problems = ui_smoke.browser_check(browser, "http://127.0.0.1:4699/", "/ok.html", ["alpha"])
    elapsed = time.monotonic() - started if mode == "hang" else None
    if mode == "hang":
        assert any("did not finish" in line for line in problems), problems
        assert elapsed < _DEADLINE + 20
    else:
        # the page was drawn before the browser stuck: that is a pass, and quick
        assert problems == []
        assert time.monotonic() - started < _DEADLINE
    assert _leftovers(tmp_path) == []


def test_a_child_that_keeps_the_output_open_does_not_block_the_check(fake_browser, tmp_path):
    browser = fake_browser("orphan_child")
    started = time.monotonic()
    problems = ui_smoke.browser_check(browser, "http://127.0.0.1:4699/", "/ok.html", ["alpha"])
    assert problems == []
    assert time.monotonic() - started < _DEADLINE
    assert _leftovers(tmp_path) == []


def test_a_browser_that_returns_nothing_is_a_failure(fake_browser, tmp_path):
    browser = fake_browser("empty_exit")
    problems = ui_smoke.browser_check(browser, "http://127.0.0.1:4699/", "/ok.html", [])
    assert any("no page" in line for line in problems)
    assert _leftovers(tmp_path) == []
