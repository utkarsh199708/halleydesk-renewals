"""Read-only ranking and neutrality records for the console (RR-71, RR-72).

* ``GET /api/ranking/rules``: the approval record of the ranking rule file. Every version, its status,
  who drafted it, who approved it (name, role, time, digest) and which version is in force now.

Behind the console's access gate like every ``/api/`` route. No route here changes anything.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from app.quotes import ranking_rules

router = APIRouter(prefix="/api/ranking", tags=["ranking"])


@router.get("/rules")
def rules() -> dict[str, Any]:
    """Who approved which version of the rule file, and which one orders insurers now."""
    return ranking_rules.approval_record()
