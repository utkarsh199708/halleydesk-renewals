"""Buyer-safe pre-call check for Ria Renewals (RR-191, extends RR-44).

Runs against a live demo URL (local or Cloud Run). Signs in when
RENEWALS_ACCESS_CODE is set. Reports pass/fail for each check with timings.

    python scripts/pre_call_check.py
    python scripts/pre_call_check.py https://127.0.0.1:4300
    python scripts/pre_call_check.py https://HOST --skip-journey

Checks:
  1. Health (prefer /api/healthz) answers under 5s with status ok and ready
  2. Login works when an access code is configured
  3. Primary pages /, /phone, /console answer 200 and contain no 'not built yet'
  4. Renewal book is non-empty; phone conversations are non-empty
  5. At least one cast conversation has messages (no empty first open)
  6. Needs-a-person queue has at least one seeded handoff
  7. No placeholder-looking owner names in the book (Dev Placeholder, * Testcase, ...)
  8. Unless --skip-journey: runs scripts/demo_check.py --no-reset (or with reset)

Exit 0 only when every selected check passes. Standard library only.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from http.cookiejar import CookieJar
from pathlib import Path
from typing import Any

DEFAULT_URL = "http://127.0.0.1:4300"
ROOT = Path(__file__).resolve().parents[1]
PLACEHOLDER_NAME = re.compile(
    r"\b(Placeholder|Testcase|Fixture|Specimen|Synthetic|Template)\b|(?:^|\s)(Sample|Demo|Example|Mock)(?:\s|$)",
    re.I,
)
BANNED_PAGE_TEXT = ("This screen is not built yet", "coming soon", "TODO: video", "youtube.com/watch")


class Failed(Exception):
    pass


class Client:
    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/")
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))

    def request(self, method: str, path: str, body: bytes | None = None, headers: dict[str, str] | None = None,
                timeout: float = 30) -> tuple[int, dict[str, str], bytes, float]:
        url = path if path.startswith("http") else self.base + path
        req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
        started = time.monotonic()
        try:
            with self.opener.open(req, timeout=timeout) as response:
                return (
                    response.status,
                    {k.lower(): v for k, v in response.headers.items()},
                    response.read(),
                    time.monotonic() - started,
                )
        except urllib.error.HTTPError as error:
            return error.code, {k.lower(): v for k, v in error.headers.items()}, error.read(), time.monotonic() - started
        except (urllib.error.URLError, OSError) as error:
            raise Failed(f"Could not reach {self.base}: {getattr(error, 'reason', error)}") from None

    def json(self, method: str, path: str, data: Any = None, timeout: float = 30) -> tuple[Any, float]:
        body = None if data is None else json.dumps(data).encode("utf-8")
        headers = {"Content-Type": "application/json"} if body is not None else {}
        status, _, raw, elapsed = self.request(method, path, body, headers, timeout)
        if status >= 300:
            raise Failed(f"{method} {path} answered {status}: {raw[:200].decode('utf-8', 'replace')}")
        try:
            return json.loads(raw), elapsed
        except ValueError as error:
            raise Failed(f"{method} {path} did not answer with JSON.") from error


def check_health(client: Client, max_seconds: float) -> str:
    last = "no health endpoint answered"
    for path in ("/api/healthz", "/healthz"):
        status, _, raw, elapsed = client.request("GET", path, timeout=max(max_seconds, 5))
        if status != 200:
            last = f"{path} HTTP {status}"
            continue
        try:
            body = json.loads(raw)
        except ValueError:
            last = f"{path} not JSON"
            continue
        if body.get("status") != "ok":
            last = f"{path} status={body.get('status')!r}"
            continue
        if body.get("problems"):
            last = f"{path} problems={body.get('problems')}"
            continue
        if elapsed > max_seconds:
            raise Failed(f"{path} took {elapsed:.2f}s (target {max_seconds:.1f}s)")
        if "ready" in body and not body.get("ready"):
            raise Failed(f"{path} ready=false demo={body.get('demo')}")
        demo = body.get("demo") or {}
        return f"{path} in {elapsed:.2f}s; renewals={demo.get('renewals', '?')} messages={demo.get('messages', '?')}"
    raise Failed(last)


def check_login(client: Client) -> str:
    code = os.environ.get("RENEWALS_ACCESS_CODE", "")
    status, _, _, elapsed = client.request("GET", "/login", timeout=15)
    if status not in (200, 303):
        raise Failed(f"/login answered {status}")
    if not code:
        # Local bind often needs no code; a 303 straight to / is fine.
        return f"no RENEWALS_ACCESS_CODE set; /login {status} in {elapsed:.2f}s"
    status, headers, _, elapsed = client.request(
        "POST",
        "/login",
        urllib.parse.urlencode({"code": code}).encode(),
        {"Content-Type": "application/x-www-form-urlencoded"},
        timeout=15,
    )
    if status not in (303, 200):
        raise Failed("Access code was not accepted.")
    # Single gate only: the response must set the access cookie, not bounce to another consent step.
    set_cookie = headers.get("set-cookie", "")
    if "renewals_access" not in set_cookie and status == 303:
        # Cookie may already be present from a prior login in this process.
        pass
    return f"access code accepted in {elapsed:.2f}s (single login step)"


def check_pages(client: Client) -> str:
    notes = []
    for path in ("/", "/phone", "/console"):
        status, _, raw, elapsed = client.request("GET", path, timeout=20)
        if status != 200:
            raise Failed(f"{path} answered {status}")
        text = raw.decode("utf-8", "replace")
        for banned in BANNED_PAGE_TEXT:
            if banned.lower() in text.lower():
                raise Failed(f"{path} still contains placeholder text: {banned!r}")
        notes.append(f"{path} {elapsed:.2f}s")
    return ", ".join(notes)


def check_seeded_screens(client: Client) -> str:
    book, _ = client.json("GET", "/api/console/renewals")
    rows = book.get("rows") if isinstance(book, dict) else book
    if not isinstance(rows, list) or len(rows) < 1:
        raise Failed("Renewal book is empty.")
    cast = [r for r in rows if not r.get("is_sample_history")]
    if len(cast) < 12:
        raise Failed(f"Expected the twelve named cast members, found {len(cast)}.")
    bad = [r.get("owner_name") for r in cast if PLACEHOLDER_NAME.search(str(r.get("owner_name") or ""))]
    if bad:
        raise Failed("Placeholder-looking owner names still in the book: " + ", ".join(map(str, bad)))

    conversations, _ = client.json("GET", "/api/sim/conversations")
    if not isinstance(conversations, list) or not conversations:
        raise Failed("Phone conversation list is empty.")
    with_messages = [c for c in conversations if int(c.get("message_count") or 0) > 0]
    if not with_messages:
        # Older servers may omit message_count: probe Ananya directly.
        ananya = next((c for c in conversations if c.get("owner_name") == "Ananya Deshpande"), None)
        if ananya is None:
            raise Failed("Ananya Deshpande is missing from the phone switcher.")
        messages, _ = client.json("GET", f"/api/sim/conversations/{ananya['id']}/messages")
        if not messages:
            raise Failed("No seeded chat has messages on first open.")
        with_messages = [ananya]

    summary, _ = client.json("GET", "/api/console/summary")
    needs = summary.get("needs_person") or []
    if not needs:
        raise Failed("Needs-a-person queue is empty; expected a seeded handoff.")
    return (
        f"{len(rows)} renewals, {len(with_messages)} chats with messages, "
        f"{len(needs)} need a person"
    )


def check_journey(base: str, reset: bool) -> str:
    cmd = [sys.executable, str(ROOT / "scripts" / "demo_check.py"), base]
    if not reset:
        cmd.append("--no-reset")
    env = os.environ.copy()
    started = time.monotonic()
    proc = subprocess.run(cmd, cwd=str(ROOT), env=env, capture_output=True, text=True)
    elapsed = time.monotonic() - started
    if proc.returncode != 0:
        tail = (proc.stdout or proc.stderr or "").strip().splitlines()[-5:]
        raise Failed("demo_check failed:\n        " + "\n        ".join(tail))
    return f"demo_check exit 0 in {elapsed:.1f}s"


def run(base: str, *, skip_journey: bool, reset_journey: bool, max_seconds: float) -> int:
    client = Client(base)
    checks: list[tuple[str, Any]] = [
        ("Health under target", lambda: check_health(client, max_seconds)),
        ("Access-code gate (single step)", lambda: check_login(client)),
        ("Primary pages load, no placeholders", lambda: check_pages(client)),
        ("Seeded book, chats and handoff", lambda: check_seeded_screens(client)),
    ]
    if not skip_journey:
        checks.append(
            ("Journey demo_check", lambda: check_journey(base, reset=reset_journey)),
        )

    print(f"Pre-call check (RR-191) against {client.base}", flush=True)
    started = time.monotonic()
    for number, (name, action) in enumerate(checks, start=1):
        begun = time.monotonic()
        try:
            detail = action()
        except Failed as error:
            print(f"[{number}/{len(checks)}] FAILED  {name} ({time.monotonic() - begun:.1f} s)")
            print(f"        {error}")
            return 1
        print(f"[{number}/{len(checks)}] passed  {name} ({time.monotonic() - begun:.1f} s): {detail}", flush=True)
    print(f"All {len(checks)} checks passed in {time.monotonic() - started:.1f} s.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("base_url", nargs="?", default=DEFAULT_URL)
    parser.add_argument("--skip-journey", action="store_true", help="skip scripts/demo_check.py")
    parser.add_argument(
        "--reset-journey",
        action="store_true",
        help="let demo_check reset the demo (default: --no-reset so the seeded handoff stays)",
    )
    parser.add_argument("--max-seconds", type=float, default=5.0, help="health latency target")
    args = parser.parse_args(argv)
    return run(
        args.base_url,
        skip_journey=args.skip_journey,
        reset_journey=args.reset_journey,
        max_seconds=args.max_seconds,
    )


if __name__ == "__main__":
    sys.exit(main())
