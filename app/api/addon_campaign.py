"""RR-168 console API for the Section II WhatsApp add-on campaign.

* ``GET  /api/console/section-ii/targets``   third-party-only customers, routed by insurer
* ``POST /api/console/section-ii/send``      send offers (simulator / mock until WhatsApp is live)
* ``GET  /api/console/section-ii/inbox``     SolutionAI endorsement cases with timestamps
* ``GET  /api/console/section-ii/rules``     configurable mid-term rules (IRDAI confirmation pending)
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from app import db
from app.api.console import _scrub, mask_mobile
from app.engine import addon_campaign
from app.solutionai import list_inbox, whatsapp_in_mock_mode

router = APIRouter(prefix="/api/console/section-ii", tags=["section-ii-campaign"])

NO_STORE = {"Cache-Control": "no-store"}


class SendBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    insurer_code: str | None = None
    renewal_ids: list[int] | None = None
    limit: int = Field(default=25, ge=1, le=25)


def _public_target(row: dict[str, Any]) -> dict[str, Any]:
    """Viewer-safe target row: mask mobiles like the rest of the console book."""
    public = dict(row)
    public["mobile"] = mask_mobile(public.get("mobile"))
    return public


@router.get("/targets")
def targets(insurer_code: str | None = None) -> JSONResponse:
    conn = db.connect()
    try:
        with db.transaction(conn):
            # Demo TP-only rows live outside the 60-renewal feed; import once when the panel opens.
            seeded = addon_campaign.import_demo_targets(conn)
        rows = [_public_target(row) for row in addon_campaign.list_targets(conn, insurer_code=insurer_code or None)]
    finally:
        conn.close()
    return JSONResponse(
        {
            "whatsapp_mock_mode": whatsapp_in_mock_mode(),
            "insurer_code": insurer_code,
            "count": len(rows),
            "targets": rows,
            "demo_targets_added": seeded,
        },
        headers=NO_STORE,
    )


@router.post("/send")
def send(body: SendBody) -> JSONResponse:
    conn = db.connect()
    try:
        with db.transaction(conn):
            addon_campaign.import_demo_targets(conn)
            result = addon_campaign.send_campaign(
                conn,
                insurer_code=body.insurer_code,
                renewal_ids=body.renewal_ids,
                actor="operator",
                limit=body.limit,
            )
    finally:
        conn.close()
    return JSONResponse(result, headers=NO_STORE)


@router.get("/inbox")
def inbox(limit: int = 50) -> JSONResponse:
    conn = db.connect()
    try:
        rows = _scrub(list_inbox(conn, limit=limit))
    finally:
        conn.close()
    return JSONResponse(
        {
            "whatsapp_mock_mode": whatsapp_in_mock_mode(),
            "count": len(rows),
            "cases": rows,
        },
        headers=NO_STORE,
    )


@router.get("/rules")
def rules() -> dict[str, Any]:
    return addon_campaign.rules_summary()
