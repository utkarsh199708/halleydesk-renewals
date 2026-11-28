"""Check that the demo's pages load and draw, without a person watching.

    python scripts/ui_smoke.py http://127.0.0.1:4300
    python scripts/ui_smoke.py http://127.0.0.1:4300 --page / --ids banner
    python scripts/ui_smoke.py http://127.0.0.1:4300 --require-browser

Static part (always): each page answers 200, and every script, stylesheet, image
and frame it points to is on the same address and answers 200. Scripts that import
other scripts are followed one level at a time.

Browser part: Edge, Chrome or Chromium runs headless (output to a file, hard deadline,
process group killed) and dumps the page after it
has drawn. The check fails unless the html element has data-ready="1", has no
data-js-error attribute, and every expected id is on the page. With no browser
installed it prints "browser check skipped" and passes (or fails with --require-browser).

Standard library only. Exit code 0 means every check passed.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse

# Pages checked when --page is not given, with the section ids each must show
# (docs/PRD.md sections 6 and 11.4).
DEFAULT_PAGES: dict[str, list[str]] = {
    "/": ["banner"],
    "/phone": ["owner-switcher", "chat", "composer"],
    "/console": ["this-renewal", "funnel", "tat", "needs-person", "book", "tab-integration"],
}

VIRTUAL_TIME_MS = 8000
# A headless browser with a fresh profile can take minutes to start on a busy
# Windows machine (a one-line static page has been seen to take 45 to 170 s),
# so the wait is generous. UI_SMOKE_TIMEOUT (seconds) changes it.
BROWSER_TIMEOUT_S = int(os.environ.get("UI_SMOKE_TIMEOUT", "240") or 240)
FETCH_TIMEOUT_S = 15

# Switches that stop the browser's own background work (updates, sync, safety
# lookups) from slowing the start-up. None of them change how the page runs.
_QUIET_SWITCHES = [
    "--disable-background-networking",
    "--disable-component-update",
    "--disable-sync",
    "--no-default-browser-check",
    "--disable-default-apps",
    "--disable-domain-reliability",
    "--disable-client-side-phishing-detection",
    "--no-pings",
]

_IMPORT_RE = re.compile(r"""(?:import|export)\s[^'"`;]*?from\s*['"]([^'"]+)['"]|import\s*['"]([^'"]+)['"]""")


class _PageScan(HTMLParser):
    """Collects the files a page points to, the ids it has and its html attributes."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.refs: list[str] = []
        self.ids: set[str] = set()
        self.html_attrs: dict[str, str | None] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag == "html":
            self.html_attrs = values
        if values.get("id"):
            self.ids.add(str(values["id"]))
        ref = None
        if tag in ("script", "img", "iframe", "source", "video", "audio"):
            ref = values.get("src")
        elif tag == "link":
            kind = (values.get("rel") or "").lower()
            if any(word in kind for word in ("stylesheet", "icon", "modulepreload", "preload")):
                ref = values.get("href")
        if ref and not ref.startswith(("data:", "javascript:", "#", "about:")):
            self.refs.append(ref)


def fetch(url: str) -> tuple[int, bytes]:
    """GET a URL. Returns (status, body); status 0 means nothing answered."""
    try:
        with urllib.request.urlopen(url, timeout=FETCH_TIMEOUT_S) as response:
            return int(response.status), response.read()
    except urllib.error.HTTPError as error:
        return int(error.code), b""
    except (OSError, ValueError):
        return 0, b""


def same_origin(base: str, other: str) -> bool:
    """True when both addresses have the same scheme, host and port."""
    a, b = urlparse(base), urlparse(other)
    return (a.scheme, a.netloc) == (b.scheme, b.netloc)


def static_check(base_url: str, path: str) -> list[str]:
    """Check one page and every file it references. Returns a list of problems."""
    problems: list[str] = []
    page_url = urljoin(base_url, path)
    status, body = fetch(page_url)
    if status != 200:
        return [f"{path}: the page answered {status or 'nothing'}, expected 200"]
    scan = _PageScan()
    scan.feed(body.decode("utf-8", errors="replace"))

    seen: set[str] = set()
    queue = [(urljoin(page_url, ref), ref) for ref in scan.refs]
    while queue:
        url, shown = queue.pop(0)
        url = url.split("#", 1)[0]
        if url in seen:
            continue
        seen.add(url)
        if not same_origin(base_url, url):
            problems.append(f"{path}: {shown} is not on the same address as the page")
            continue
        code, content = fetch(url)
        if code != 200:
            problems.append(f"{path}: {shown} answered {code or 'nothing'}, expected 200")
            continue
        if urlparse(url).path.endswith((".js", ".mjs")):
            for match in _IMPORT_RE.finditer(content.decode("utf-8", errors="replace")):
                target = match.group(1) or match.group(2)
                if target.startswith((".", "/")):
                    queue.append((urljoin(url, target), target))
    return problems


def find_browser() -> str | None:
    """Find Edge, Chrome or Chromium: UI_SMOKE_BROWSER, then common places, then PATH."""
    chosen = os.environ.get("UI_SMOKE_BROWSER")
    if chosen:
        return chosen if Path(chosen).exists() else shutil.which(chosen)
    candidates: list[str] = []
    if sys.platform == "win32":
        for var in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
            root = os.environ.get(var)
            if root:
                candidates += [
                    os.path.join(root, "Microsoft", "Edge", "Application", "msedge.exe"),
                    os.path.join(root, "Google", "Chrome", "Application", "chrome.exe"),
                    os.path.join(root, "Chromium", "Application", "chrome.exe"),
                ]
    elif sys.platform == "darwin":
        candidates += [
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
        ]
    for path in candidates:
        if Path(path).exists():
            return path
    for name in ("msedge", "microsoft-edge", "google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome"):
        found = shutil.which(name)
        if found:
            return found
    return None


def dump_dom(browser: str, url: str) -> str:
    """Load a page in a headless browser and return the page after it has drawn.

    The browser writes to a file, not a pipe, so a child process that keeps its
    output open cannot block this. The wait has a hard deadline (BROWSER_TIMEOUT_S);
    it ends early once the dumped page is complete. The browser's whole process
    group is always stopped before returning. Raises TimeoutExpired at the deadline.
    """
    work = tempfile.mkdtemp(prefix="ui-smoke-")
    out_path = os.path.join(work, "dom.html")
    command = [
        browser,
        # Prefer the new headless mode and a private /dev/shm. On some Linux
        # hosts, headless Chrome --dump-dom still does not exit; _stop_browser
        # then kills the process group so leftover browsers are not left running.
        "--headless=new",
        "--disable-dev-shm-usage",
        "--disable-gpu",
        "--no-sandbox",
        "--no-first-run",
        "--disable-extensions",
        *_QUIET_SWITCHES,
        f"--user-data-dir={os.path.join(work, 'profile')}",
        f"--virtual-time-budget={VIRTUAL_TIME_MS}",
        "--dump-dom",
        url,
    ]
    process = None
    try:
        with open(out_path, "wb") as out, open(os.path.join(work, "err.txt"), "wb") as err:
            process = subprocess.Popen(
                command,
                stdout=out,
                stderr=err,
                stdin=subprocess.DEVNULL,
                start_new_session=(os.name != "nt"),
            )
        deadline = time.monotonic() + BROWSER_TIMEOUT_S
        while process.poll() is None and not _dom_complete(out_path):
            if time.monotonic() >= deadline:
                raise subprocess.TimeoutExpired(command, BROWSER_TIMEOUT_S)
            time.sleep(0.2)
        return Path(out_path).read_bytes().decode("utf-8", errors="replace")
    finally:
        if process is not None:
            _stop_browser(process)
        shutil.rmtree(work, ignore_errors=True)


def _dom_complete(path: str) -> bool:
    """True when the browser has written a whole page (it ends with </html>)."""
    try:
        return Path(path).read_bytes().rstrip().lower().endswith(b"</html>")
    except OSError:
        return False


def _stop_browser(process: subprocess.Popen) -> None:
    """Stop the browser and every process it started (they can outlive it)."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True, stdin=subprocess.DEVNULL)
        process.kill()
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except OSError:
            process.kill()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        pass


def browser_check(browser: str, base_url: str, path: str, ids: list[str]) -> list[str]:
    """Check one page in the browser. Returns a list of problems."""
    try:
        dom = dump_dom(browser, urljoin(base_url, path))
    except subprocess.TimeoutExpired:
        return [f"{path}: the browser did not finish within {BROWSER_TIMEOUT_S} seconds"]
    except OSError as error:
        return [f"{path}: could not run the browser ({error})"]
    if "<html" not in dom.lower():
        return [f"{path}: the browser returned no page"]
    scan = _PageScan()
    scan.feed(dom)
    problems: list[str] = []
    attrs = scan.html_attrs
    if "data-js-error" in attrs:
        problems.append(f"{path}: a script error was recorded: {attrs.get('data-js-error') or '(no message)'}")
    if attrs.get("data-ready") != "1":
        problems.append(f"{path}: the page never became ready (the html element lacks data-ready=\"1\")")
    for wanted in ids:
        if wanted not in scan.ids:
            problems.append(f"{path}: the section id '{wanted}' is missing")
    return problems


def run(base_url: str, pages: dict[str, list[str]], require_browser: bool) -> int:
    """Run both parts over every page. Returns the exit code."""
    failures: list[str] = []
    for path in pages:
        found = static_check(base_url, path)
        print(f"static   {path}: {'ok' if not found else 'FAILED'}")
        failures += found

    browser = find_browser()
    if browser is None:
        print("browser check skipped: no Edge, Chrome or Chromium found (set UI_SMOKE_BROWSER to point at one)")
        if require_browser:
            failures.append("a browser was required (--require-browser) but none was found")
    else:
        for path, ids in pages.items():
            found = browser_check(browser, base_url, path, ids)
            print(f"browser  {path}: {'ok' if not found else 'FAILED'}")
            failures += found

    if failures:
        print("\nUI smoke check FAILED:", file=sys.stderr)
        for line in failures:
            print(f"  - {line}", file=sys.stderr)
        return 1
    print("UI smoke check passed.")
    return 0


def main(argv: list[str] | None = None) -> int:
    """Entry point."""
    parser = argparse.ArgumentParser(description="Check that the demo's pages load and draw.")
    parser.add_argument("base_url", help="for example http://127.0.0.1:4300")
    parser.add_argument("--page", help="one page path to check instead of /, /phone and /console")
    parser.add_argument("--ids", default="", help="comma-separated ids that page must contain")
    parser.add_argument("--require-browser", action="store_true", help="fail when no browser is installed")
    args = parser.parse_args(argv)

    if args.page:
        pages = {args.page: [part.strip() for part in args.ids.split(",") if part.strip()]}
    else:
        pages = DEFAULT_PAGES
    return run(args.base_url.rstrip("/") + "/", pages, args.require_browser)


if __name__ == "__main__":
    sys.exit(main())
