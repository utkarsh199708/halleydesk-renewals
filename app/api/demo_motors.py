"""``GET /api/demo-motors/policies``: the read-only "Demo Motors policies" list (RR-160).

Behind the same access gate as the console read routes (every ``/api/`` path). A tenant whose registry
entry has no ``demo_motors_policies`` file gets 404. No route here writes anything.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from app import db
from app.policy import demo_motors

router = APIRouter(prefix="/api/demo-motors", tags=["demo-motors"])


@router.get("/policies")
def policies() -> dict[str, Any]:
    """The sample policies of the shared Demo Motors set that this app holds, joined to their renewals."""
    if not demo_motors.enabled():
        raise HTTPException(status_code=404, detail="There is no Demo Motors list for this tenant.")
    conn = db.connect()
    try:
        items = demo_motors.load(conn)
    finally:
        conn.close()
    return {"label": "Demo Motors policies (sample data)", "count": len(items), "items": items}
