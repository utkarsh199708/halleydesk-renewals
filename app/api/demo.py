"""POST /api/demo/reset: put the demo back to its starting state (FR-47).

Empties every table and builds the sixty renewals again, with the twelve cast chats made by the
real engine. It takes a few seconds, so the route is a plain function that runs in a worker thread.

First it starts a new link generation (``app.security.new_link_generation``): the reset restarts the row
ids, so a pay or document link made before it would otherwise open whichever row now has its id (RR-101).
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
    from app import security, seed

    try:
        security.new_link_generation()  # before the build: the links the cast chats get are of the new one
        summary = seed.reset()
    except Exception:
        log.exception("The demo reset failed.")
        return JSONResponse(
            {"detail": "The demo could not be reset. See the server log."}, status_code=500, headers=NO_STORE
        )
    from app import ai

    ai.request_warm_up()  # the founder resets right before a call: have the assistant ready
    return JSONResponse({"ok": True, **summary}, headers=NO_STORE)
