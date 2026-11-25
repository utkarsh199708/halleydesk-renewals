"""The policy document link (FR-12): ``GET /api/policies/{id}/pdf?t=<signed token>``.

The link is the only way in: it carries a signed, expiring token tied to one policy.
``pdf_link`` is used by the engine (the policy message) and by the platform adapter.
"""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse, Response

from app import db, security
from app.config import get_settings
from app.policy.issue import get_policy
from app.policy.pdf import build_policy_pdf

router = APIRouter()

NO_STORE = {"Cache-Control": "no-store"}
SCOPE = "policy_pdf"
DEFAULT_TTL_SECONDS = 7 * 24 * 3600


def pdf_link(policy_id: int, ttl: int = DEFAULT_TTL_SECONDS) -> str:
    """A signed link to the policy PDF that works for ``ttl`` seconds."""
    token = security.sign_token({"policy_id": int(policy_id), "scope": SCOPE}, ttl)
    return f"{get_settings().base_url}/api/policies/{int(policy_id)}/pdf?t={token}"


def _refuse(status: int, message: str) -> JSONResponse:
    return JSONResponse({"detail": message}, status_code=status, headers=NO_STORE)


@router.get("/api/policies/{policy_id}/pdf")
def policy_pdf(policy_id: int, t: str | None = None) -> Response:
    """The sample policy as a PDF. Needs the signed token made by ``pdf_link``."""
    if not t:
        return _refuse(403, "This document needs its signed link.")
    try:
        payload = security.verify_token(t)
    except security.TokenExpired:
        return _refuse(410, "This link has expired. Ask for a new one in the chat.")
    except security.TokenInvalid:
        return _refuse(403, "This link is not valid.")
    if payload.get("scope") != SCOPE or payload.get("policy_id") != policy_id:
        return _refuse(403, "This link is not valid.")
    conn = db.connect()
    try:
        policy = get_policy(conn, policy_id)
    finally:
        conn.close()
    if policy is None:
        return _refuse(404, "There is no such policy.")
    headers = {**NO_STORE, "Content-Disposition": f'inline; filename="{policy["policy_number"]}.pdf"'}
    return Response(build_policy_pdf(policy), media_type="application/pdf", headers=headers)
