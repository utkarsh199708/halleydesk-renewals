"""RR-136: Meta's WhatsApp Cloud API webhook (docs/whatsapp-go-live.md section 3).

* ``GET  /webhooks/whatsapp``  the subscription check. The challenge as plain text, else 403.
* ``POST /webhooks/whatsapp``  a delivery. The raw bytes go to ``process_webhook`` untouched (it checks
  ``X-Hub-Signature-256`` before it parses anything). A rejected delivery is 403 and audited.

``process_webhook`` commits each owner message id as seen. So ``handle_inbound`` runs for every new owner
message *before* the 200 goes back. If it fails, the ids not yet handled are taken off the seen list and the
answer is 500, so Meta's redelivery is handled and not dropped as a repeat.

Nothing here sends a request to the Cloud API, and nothing here reads or logs a secret.
"""

from __future__ import annotations

import importlib
import logging
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import PlainTextResponse, Response

from app import audit, db
from app.channel import whatsapp_cloud as cloud

log = logging.getLogger("renewals.whatsapp")

router = APIRouter()

NO_STORE = {"Cache-Control": "no-store"}
ENGINE_MODULE = "app.engine.conversation"


def _engine_handler() -> Any:
    """``handle_inbound`` from the engine, imported now rather than at start-up."""
    return getattr(importlib.import_module(ENGINE_MODULE), "handle_inbound")


@router.get("/webhooks/whatsapp")
async def verify(request: Request) -> Response:
    challenge = cloud.verify_subscription(dict(request.query_params))
    if challenge is None:
        return PlainTextResponse("Forbidden", status_code=403, headers=NO_STORE)
    return PlainTextResponse(challenge, headers=NO_STORE)


def _audit_rejection(conn: Any, error: Exception, raw_body: bytes) -> None:
    detail = {"reason": str(error), "bytes": len(raw_body)}
    with db.transaction(conn):
        audit.record(conn, None, "system", "whatsapp_webhook_rejected", detail)


def _forget(conn: Any, events: list[cloud.InboundEvent]) -> None:
    """Take message ids off the seen list so Meta's redelivery is handled, not dropped as a repeat."""
    with db.transaction(conn):
        for event in events:
            conn.execute("DELETE FROM wa_cloud_inbound WHERE wamid = ?", (event.wamid,))


@router.post("/webhooks/whatsapp")
async def deliver(request: Request) -> Response:
    raw_body = await request.body()
    conn = db.connect()
    try:
        try:
            result = cloud.process_webhook(conn, request.headers, raw_body)
        except cloud.WebhookRejected as error:
            _audit_rejection(conn, error, raw_body)
            return PlainTextResponse("Forbidden", status_code=403, headers=NO_STORE)
        pending = [event for event in result.inbound if event.message is not None]
        # A type we do not read (unsupported_type) has no message to hand over; the fixed reply is a follow-up.
        handler = _engine_handler() if pending else None
        for index, event in enumerate(pending):
            try:
                await handler(event.renewal_id, event.message)
            except Exception:
                log.exception("handle_inbound failed for renewal %s; the delivery is answered 500.", event.renewal_id)
                _forget(conn, pending[index:])
                return PlainTextResponse("Try again", status_code=500, headers=NO_STORE)
    finally:
        conn.close()
    return PlainTextResponse("ok", headers=NO_STORE)
