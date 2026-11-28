"""Uptime check for GET /healthz (RR-98). Standard library only; no secrets.

    python scripts/healthz_check.py https://HOST/healthz [--timeout 5]

Exit 0: HTTP 200, JSON body with status "ok" and no "problems". Exit 1: anything else (down, slow, bad body). Exit 2: bad usage.
Run it from a scheduler or an external monitor every minute; alert after three failures in a row.
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.parse
import urllib.request


def check(url: str, timeout: float) -> tuple[bool, str]:
    """(ok, one-line reason)."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:  # noqa: S310 - scheme checked in main()
            code = resp.status
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return False, f"HTTP {exc.code}"
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return False, f"unreachable or unreadable: {type(exc).__name__}"
    if code != 200:
        return False, f"HTTP {code}"
    if not isinstance(body, dict) or body.get("status") != "ok":
        return False, "status is not ok"
    if body.get("problems"):
        return False, f"{len(body['problems'])} startup problem(s) reported"
    return True, "status ok"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("url")
    parser.add_argument("--timeout", type=float, default=5.0)
    args = parser.parse_args(argv)
    if urllib.parse.urlsplit(args.url).scheme not in ("http", "https"):
        print("FAIL: the URL must start with http:// or https://", file=sys.stderr)
        return 2
    ok, reason = check(args.url, args.timeout)
    print(("OK: " if ok else "FAIL: ") + reason)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
