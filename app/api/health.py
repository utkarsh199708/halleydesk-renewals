"""GET /healthz: is the app up, and what is real and what is simulated right now.

Reports the six modes of PRD section 6. It never returns a key or a secret:
for the assistant it reports only which assistant answered last (FR-23, FR-60).
"""

from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, Request

from app.config import get_settings

router = APIRouter()

CHANNEL_MODE = "simulated"
PRICES_MODE = "sample rate card (stand-in for v2.0)"
PAYMENTS_MODE = "simulated"
ISSUANCE_MODE = "simulated (stand-in for v2.0)"
ADAPTER_MODE = "mock (file)"

_KEY_SHAPED = re.compile(r"sk-[A-Za-z0-9_\-]+")


def assistant_status() -> dict[str, Any]:
    """Which assistant is answering: ``{mode, last, reason, replies, fallbacks}``.

    Asks ``app.ai.assistant_status()`` when that exists (it knows how the last
    reply went). Until then it can only say whether a key is set.
    """
    try:
        from app.ai import assistant_status as live_status

        status = dict(live_status())
    except Exception:  # the assistant package is not built yet, or failed to load
        status = {}
    settings = get_settings()
    status.setdefault("mode", settings.assistant_mode)
    status.setdefault("last", None)
    status.setdefault("reason", None)
    status.setdefault("replies", 0)
    status.setdefault("fallbacks", 0)
    if status["mode"] == "simulated" and not status["reason"]:
        status["reason"] = "no key" if not settings.has_api_key else "RENEWALS_LLM=simulated"
    if status["reason"] is not None:
        # A reason is a short word such as "timeout". Make sure it can never carry a key.
        status["reason"] = _KEY_SHAPED.sub("[removed]", str(status["reason"]))[:80]
    return status


def assistant_mode_text(status: dict[str, Any] | None = None) -> str:
    """The assistant mode as shown on the console header (PRD section 6)."""
    status = status if status is not None else assistant_status()
    if status.get("mode") != "claude":
        return f"Simulated ({status.get('reason') or 'no key'})"
    last = status.get("last")
    if last is None:
        return "Claude, no replies yet"
    if last == "ok":
        return "Claude, last reply OK"
    reason = status.get("reason") or ("reply replaced by the figure check" if last == "blocked" else "unknown")
    return f"Claude, falling back: {reason} ({status.get('fallbacks', 0)} of {status.get('replies', 0)} replies)"


def modes() -> dict[str, str]:
    """The six modes, by name. The console header shows the same six."""
    return {
        "assistant": assistant_mode_text(),
        "channel": CHANNEL_MODE,
        "prices": PRICES_MODE,
        "payments": PAYMENTS_MODE,
        "issuance": ISSUANCE_MODE,
        "adapter": ADAPTER_MODE,
    }


def _demo_ready() -> dict[str, Any]:
    """Whether the renewal book is seeded enough to show a buyer (RR-191)."""
    try:
        from app import db

        conn = db.connect()
        try:
            renewals = int(conn.execute("SELECT COUNT(*) FROM renewals").fetchone()[0])
            messages = int(conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0])
            needs_person = int(
                conn.execute(
                    "SELECT COUNT(*) FROM renewals WHERE handled_by = 'operator' AND state NOT IN ('issued', 'closed')"
                ).fetchone()[0]
            )
        finally:
            conn.close()
    except Exception:
        return {"seeded": False, "renewals": 0, "messages": 0, "needs_person": 0}
    return {
        "seeded": renewals > 0 and messages > 0,
        "renewals": renewals,
        "messages": messages,
        "needs_person": needs_person,
    }


# Cloud Run's front end answers /healthz itself (a Google 404), so the same body
# is also served at /api/healthz, which reaches the app there.
@router.api_route("/api/healthz", methods=["GET", "HEAD"])
@router.api_route("/healthz", methods=["GET", "HEAD"])
def healthz(request: Request) -> dict[str, Any]:
    """Status and the six modes. Open without an access code.

    Also reports ``demo`` seeding counts so warm-up pings and the pre-call check can
    prove the book is buyer-safe (RR-191) without an access cookie.
    """
    status = assistant_status()
    problems = list(getattr(request.app.state, "problems", []))
    demo = _demo_ready()
    body: dict[str, Any] = {
        "status": "ok",
        "ready": bool(demo.get("seeded")) and not problems,
        "modes": {**modes(), "assistant": assistant_mode_text(status)},
        "assistant": {
            "mode": status["mode"],
            "last": status["last"],
            "reason": status["reason"],
            "replies": status["replies"],
            "fallbacks": status["fallbacks"],
        },
        "partner": get_settings().partner_name,
        "demo": demo,
    }
    if problems:
        body["problems"] = problems
    return body
