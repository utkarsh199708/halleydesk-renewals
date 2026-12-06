"""Probe /healthz once and print the result as metric lines (RR-23, T-45). Standard library only.

    python deploy/monitoring/probe.py http://127.0.0.1:4601

Prints ``renewals_probe_up``, ``renewals_probe_latency_seconds``, ``renewals_health_problems`` and the assistant
counts in the Prometheus text format, so a scheduler or a node exporter's textfile folder can pick them up.

Exit codes: 0 healthy, 1 unhealthy (not 200, status not ok, or problems listed), 2 refused. Only loopback addresses
are probed unless ``--allow-remote`` is given, redirects are never followed and proxy variables are ignored: tests
and local runs never reach a remote host.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Treat any 30x as the answer: the probe never follows a redirect off the host it was given."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        return None


# No proxy from the environment and no redirects: the request goes to the given host and nowhere else.
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)


def probe(base_url: str, timeout: float = 10.0) -> tuple[bool, dict[str, float]]:
    # Prefer /api/healthz: on Cloud Run, /healthz is answered by Google's front end (RR-191).
    started = time.monotonic()
    body: dict = {}
    code = 0
    for path in ("/api/healthz", "/healthz"):
        try:
            with _OPENER.open(base_url.rstrip("/") + path, timeout=timeout) as resp:
                code = resp.status
                body = json.loads(resp.read().decode("utf-8") or "{}")
                if code == 200:
                    break
        except urllib.error.HTTPError as error:
            code = error.code
        except (urllib.error.URLError, OSError, ValueError):
            code = 0
    latency = time.monotonic() - started
    problems = body.get("problems") or []
    healthy = code == 200 and body.get("status") == "ok" and not problems
    if healthy and "ready" in body and not body.get("ready"):
        healthy = False
    assistant = body.get("assistant") or {}
    demo = body.get("demo") or {}
    metrics = {
        "renewals_probe_up": 1.0 if healthy else 0.0,
        "renewals_probe_latency_seconds": round(latency, 3),
        "renewals_health_problems": float(len(problems)),
        "renewals_assistant_replies": float(assistant.get("replies") or 0),
        "renewals_assistant_fallbacks": float(assistant.get("fallbacks") or 0),
        "renewals_demo_renewals": float(demo.get("renewals") or 0),
        "renewals_demo_messages": float(demo.get("messages") or 0),
    }
    return healthy, metrics


def run(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("base_url", help="for example http://127.0.0.1:4601")
    parser.add_argument("--allow-remote", action="store_true", help="allow a host that is not loopback")
    args = parser.parse_args(argv)
    parts = urlsplit(args.base_url)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        print("probe: refused: give an http(s) base URL", file=sys.stderr)
        return 2
    if not args.allow_remote and not _is_loopback(parts.hostname):
        print("probe: refused: only loopback hosts without --allow-remote", file=sys.stderr)
        return 2
    healthy, metrics = probe(args.base_url)
    for name, value in metrics.items():
        print(f"{name} {value:g}")
    return 0 if healthy else 1


if __name__ == "__main__":
    sys.exit(run())
