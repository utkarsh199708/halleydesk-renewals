"""The frontend smoke test against the real app (FR-63; PRD sections 6 and 11.4).

Starts the demo with ``python -m app`` on a free port of 127.0.0.1 with a temporary database (it
seeds itself on start), then runs ``scripts/ui_smoke.py`` over ``/``, ``/phone`` and ``/console``
with the section ids of PRD section 6. The static part (each page and every file it points to
answers 200 from the same address) always runs. The browser part needs Edge, Chrome or Chromium;
without one it is skipped and says why.
"""

from __future__ import annotations

import importlib.util
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Iterator

import pytest

ROOT = Path(__file__).resolve().parent.parent
START_SECONDS = 90

PAGES: dict[str, list[str]] = {
    "/": ["banner", "phone-frame", "console-frame"],
    "/phone": ["owner-switcher", "chat", "composer"],
    "/console": [
        "this-renewal", "funnel", "tat", "needs-person", "book", "detail", "tab-integration",
        "dealers", "insurer-mix", "tab-audit",
    ],
}
"""Each page with the ids it must show: section 6 for the console, 11.4 for the phone and the banner."""

_spec = importlib.util.spec_from_file_location("ui_smoke", ROOT / "scripts" / "ui_smoke.py")
ui_smoke = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ui_smoke)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _healthy(url: str) -> bool:
    try:
        with urllib.request.urlopen(url + "/healthz", timeout=5) as response:
            return response.status == 200
    except (urllib.error.URLError, OSError):
        return False


def _stop(process: subprocess.Popen) -> None:
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=10)


@pytest.fixture(scope="module")
def server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    """The demo app running in its own process; yields its base URL and stops it afterwards."""
    folder = tmp_path_factory.mktemp("ui-smoke")
    port = _free_port()
    env = {key: value for key, value in os.environ.items()
           if not key.startswith("RENEWALS_") and key not in ("ANTHROPIC_API_KEY", "PORT")}
    env.update({
        "RENEWALS_DB_PATH": str(folder / "var" / "renewals.db"),
        "RENEWALS_BIND_HOST": "127.0.0.1",
        "RENEWALS_PORT": str(port),
        "RENEWALS_LLM": "simulated",
        "PYTHONIOENCODING": "utf-8",
    })
    log = open(folder / "server.log", "wb")
    process = subprocess.Popen(
        [sys.executable, "-m", "app"], cwd=str(ROOT), env=env,
        stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
    )
    url = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + START_SECONDS
        while not _healthy(url):
            if process.poll() is not None or time.monotonic() > deadline:
                log.flush()
                output = (folder / "server.log").read_text(encoding="utf-8", errors="replace")[-2000:]
                pytest.fail(f"the app did not start on {url}:\n{output}")
            time.sleep(0.25)
        yield url
    finally:
        _stop(process)
        log.close()


@pytest.mark.parametrize("path", list(PAGES))
def test_static_part_every_page_and_file_it_references_answers(server: str, path: str) -> None:
    assert ui_smoke.static_check(server + "/", path) == []


def test_the_seeded_book_is_there_for_the_pages(server: str) -> None:
    status, body = ui_smoke.fetch(server + "/api/console/renewals")
    assert status == 200 and b'"count":60' in body.replace(b" ", b"")


@pytest.fixture(scope="module")
def browser() -> str:
    found = ui_smoke.find_browser()
    if not found:
        pytest.skip("browser check skipped: no Edge, Chrome or Chromium is installed (set UI_SMOKE_BROWSER to use one)")
    return found


@pytest.mark.parametrize("path", list(PAGES))
def test_browser_part_each_page_draws_without_a_script_error(server: str, browser: str, path: str) -> None:
    assert ui_smoke.browser_check(browser, server + "/", path, PAGES[path]) == []


def test_the_script_itself_passes_over_the_three_pages(server: str) -> None:
    """The command the founder runs: ``python scripts/ui_smoke.py <url>``.

    Its browser part is switched off here (the tests above already ran it), so this stays quick.
    """
    env = {**os.environ, "UI_SMOKE_BROWSER": "no-such-browser-for-this-run"}
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "ui_smoke.py"), server],
        cwd=str(ROOT), capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL, env=env,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "static   /console: ok" in result.stdout
