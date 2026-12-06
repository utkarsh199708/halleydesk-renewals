"""Warm-up ping for the Cloud Run demo (RR-191).

Keeps the single min-instance responsive and records whether the sample book is
seeded. Standard library only. Safe to run from a scheduler every few minutes.

    python scripts/warmup_ping.py https://ria-renewals-xxxxx.a.run.app
    python scripts/warmup_ping.py https://HOST --timeout 5

Exit 0: /api/healthz (or /healthz) answered 200 with status ok within the timeout,
and ``ready`` is true when the field is present. Exit 1: slow, down, or not ready.
Exit 2: bad usage.

Never prints secrets. Prefer /api/healthz on Cloud Run: Google's front end answers
/healthz itself with a 404.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

PATHS = ("/api/healthz", "/healthz")


def ping(base: str, timeout: float) -> tuple[bool, str, float]:
    """(ok, reason, seconds). Tries /api/healthz first, then /healthz."""
    root = base.rstrip("/")
    last_reason = "unreachable"
    started = time.monotonic()
    for path in PATHS:
        url = root + path
        try:
            with urllib.request.urlopen(url, timeout=timeout) as resp:
                elapsed = time.monotonic() - started
                raw = resp.read().decode("utf-8", "replace")
                body = json.loads(raw) if raw else {}
                if resp.status != 200:
                    last_reason = f"{path} HTTP {resp.status}"
                    continue
                if not isinstance(body, dict) or body.get("status") != "ok":
                    last_reason = f"{path} status is not ok"
                    continue
                if body.get("problems"):
                    last_reason = f"{path} reports problems"
                    continue
                if "ready" in body and not body.get("ready"):
                    demo = body.get("demo") or {}
                    last_reason = (
                        f"{path} ready=false "
                        f"(renewals={demo.get('renewals')}, messages={demo.get('messages')})"
                    )
                    return False, last_reason, elapsed
                demo = body.get("demo") or {}
                detail = (
                    f"{path} ok in {elapsed:.2f}s; "
                    f"renewals={demo.get('renewals', '?')}, messages={demo.get('messages', '?')}"
                )
                return True, detail, elapsed
        except urllib.error.HTTPError as exc:
            last_reason = f"{path} HTTP {exc.code}"
        except (urllib.error.URLError, OSError, ValueError) as exc:
            last_reason = f"{path} {type(exc).__name__}"
    return False, last_reason, time.monotonic() - started


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("base_url", help="demo base URL, for example https://HOST")
    parser.add_argument("--timeout", type=float, default=5.0, help="seconds (default 5)")
    parser.add_argument(
        "--max-seconds",
        type=float,
        default=5.0,
        help="fail when the answer took longer than this (default 5, RR-191 target)",
    )
    args = parser.parse_args(argv)
    parts = urllib.parse.urlsplit(args.base_url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        print("FAIL: give an http(s) base URL", file=sys.stderr)
        return 2
    ok, reason, elapsed = ping(args.base_url, args.timeout)
    if ok and elapsed > args.max_seconds:
        print(f"FAIL: answered in {elapsed:.2f}s (target {args.max_seconds:.1f}s): {reason}")
        return 1
    print(("OK: " if ok else "FAIL: ") + reason)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
