"""Tests for scripts/ui_smoke.py using two small fixture pages and a throw-away server."""

from __future__ import annotations

import functools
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
