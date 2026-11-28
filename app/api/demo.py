"""POST /api/demo/reset: put the demo back to its starting state (FR-47).

Empties every table and builds the sixty renewals again, with the twelve cast chats made by the
real engine. It takes a few seconds, so the route is a plain function that runs in a worker thread.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter
from fastapi.responses import JSONResponse

log = logging.getLogger("renewals.demo")

router = APIRouter()

NO_STORE = {"Cache-Control": "no-store"}


@router.post("/api/demo/reset")
def reset_demo() -> JSONResponse:
    """Reset the demo. Returns the counts of renewals built."""
    from app import seed
    from app.config import get_settings

    if get_settings().whatsapp_mode == "cloud":
        # A reset empties every table, and a live deployment holds real conversations and provider ids.
        return JSONResponse(
            {"detail": "The demo reset is switched off while WhatsApp runs in cloud mode."},
            status_code=409,
            headers=NO_STORE,
        )
    try:
        summary = seed.reset()
    except Exception:
        log.exception("The demo reset failed.")
        return JSONResponse(
            {"detail": "The demo could not be reset. See the server log."}, status_code=500, headers=NO_STORE
        )
    from app import ai

    ai.request_warm_up()  # the founder resets right before a call: have the assistant ready
    return JSONResponse({"ok": True, **summary}, headers=NO_STORE)
