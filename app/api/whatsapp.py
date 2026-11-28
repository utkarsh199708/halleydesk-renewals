"""Direct WhatsApp Cloud API webhook: verified inbound messages and delivery status."""

from __future__ import annotations

import hashlib
import hmac
import importlib
import json
import logging
import sqlite3
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import ValidationError

from app import db
from app.config import ConfigError, get_settings
from app.models import InboundMessage

log = logging.getLogger("renewals.whatsapp")
router = APIRouter()

_STATUS_RANK = {"sent": 1, "delivered": 2, "read": 3, "failed": 4}


def _settings():
    """Return cloud settings without disclosing configuration failures to the public route."""
    try:
        settings = get_settings()
    except ConfigError:
        raise HTTPException(status_code=503, detail="Cloud WhatsApp is not configured.") from None
    if settings.whatsapp_mode != "cloud":
        raise HTTPException(status_code=404, detail="Cloud WhatsApp is not enabled.")
    return settings


def _verify_signature(secret: str, raw_body: bytes, signature: str | None) -> bool:
    """Validate Meta's SHA-256 HMAC over the exact body bytes."""
    if not signature or not signature.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


@router.get("/webhooks/whatsapp")
def verify_webhook(request: Request) -> PlainTextResponse:
    """Complete Meta's webhook subscription challenge using the configured verify token."""
    settings = _settings()
    mode = request.query_params.get("hub.mode", "")
    token = request.query_params.get("hub.verify_token", "")
    challenge = request.query_params.get("hub.challenge", "")
    if mode != "subscribe" or not hmac.compare_digest(token, settings.whatsapp_verify_token or ""):
        raise HTTPException(status_code=403, detail="Webhook verification failed.")
    return PlainTextResponse(challenge)


@router.post("/webhooks/whatsapp")
async def receive_webhook(request: Request) -> JSONResponse:
    """Verify the raw payload, apply status changes and pass supported owner messages to the engine."""
    settings = _settings()
    raw_body = await request.body()
    if not _verify_signature(settings.whatsapp_app_secret or "", raw_body, request.headers.get("x-hub-signature-256")):
        raise HTTPException(status_code=401, detail="Webhook signature is invalid.")
    try:
        payload = json.loads(raw_body)
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise HTTPException(status_code=400, detail="Webhook body must be valid JSON.") from None
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Webhook body must be an object.")

    conn = db.connect()
    processed = duplicates = status_updates = ignored = 0
    try:
        for change in _changes(payload):
            value = change.get("value")
            if not isinstance(value, dict):
                continue
            metadata = value.get("metadata") or {}
            configured_phone_id = settings.whatsapp_phone_number_id
            webhook_phone_id = metadata.get("phone_number_id") if isinstance(metadata, dict) else None
            if webhook_phone_id != configured_phone_id:
                ignored += 1
                continue
            for status in value.get("statuses") or []:
                if isinstance(status, dict) and _apply_status(conn, status):
                    status_updates += 1
            for message in value.get("messages") or []:
                if not isinstance(message, dict):
                    ignored += 1
                    continue
                result = await _handle_inbound(conn, message)
                if result == "processed":
                    processed += 1
                elif result == "duplicate":
                    duplicates += 1
                else:
                    ignored += 1
    finally:
        conn.close()
    return JSONResponse(
        {"processed": processed, "duplicates": duplicates, "status_updates": status_updates, "ignored": ignored}
    )


def _changes(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Flatten the entry/change envelope while ignoring unrelated webhook fields."""
    changes: list[dict[str, Any]] = []
    for entry in payload.get("entry") or []:
        if not isinstance(entry, dict):
            continue
        for change in entry.get("changes") or []:
            if isinstance(change, dict):
                changes.append(change)
    return changes


def _apply_status(conn: sqlite3.Connection, status: dict[str, Any]) -> bool:
    """Apply an idempotent delivered/read/failed update to its outgoing message only."""
    provider_id = status.get("id")
    new_status = status.get("status")
    if not isinstance(provider_id, str) or new_status not in _STATUS_RANK:
        return False
    with db.transaction(conn):
        row = conn.execute(
            "SELECT id, status FROM messages WHERE provider_message_id = ? AND direction = 'out'",
            (provider_id,),
        ).fetchone()
        if row is None:
            return False
        old_status = row["status"]
        # Callbacks may be repeated or arrive out of order. Never move a sent/read
        # message backwards when a delayed status is delivered.
        if old_status in _STATUS_RANK and _STATUS_RANK[old_status] >= _STATUS_RANK[new_status]:
            return True
        if old_status in ("delivered", "read") and new_status == "failed":
            return True
        conn.execute("UPDATE messages SET status = ? WHERE id = ?", (new_status, row["id"]))
    return True


def _inbound_message(payload: dict[str, Any]) -> InboundMessage | None:
    """Map only actual text or interactive replies; never infer a tap from typed words."""
    text = payload.get("text")
    if isinstance(text, dict) and isinstance(text.get("body"), str):
        return InboundMessage(kind="text", text=text["body"])
    interactive = payload.get("interactive")
    if isinstance(interactive, dict):
        reply = interactive.get("button_reply")
        if isinstance(reply, dict) and isinstance(reply.get("id"), str):
            return InboundMessage(kind="button", id=reply["id"], text=str(reply.get("title") or ""))
        reply = interactive.get("list_reply")
        if isinstance(reply, dict) and isinstance(reply.get("id"), str):
            return InboundMessage(kind="list", id=reply["id"], text=str(reply.get("title") or ""))
    legacy_button = payload.get("button")
    if isinstance(legacy_button, dict) and isinstance(legacy_button.get("payload"), str):
        return InboundMessage(
            kind="button", id=legacy_button["payload"], text=str(legacy_button.get("text") or "")
        )
    return None


def _normalized_phone(value: Any) -> str:
    """Compare Meta's digit-only sender id with the renewal's E.164 mobile."""
    return "".join(character for character in str(value or "") if character.isdigit())


def _renewal_for_sender(conn: sqlite3.Connection, sender: Any) -> int | None:
    """Resolve a sender only when exactly one synthetic/production record matches."""
    normalized = _normalized_phone(sender)
    if not normalized:
        return None
    matches = [
        int(row["id"])
        for row in conn.execute("SELECT id, mobile FROM renewals WHERE mobile <> ''").fetchall()
        if _normalized_phone(row["mobile"]) == normalized
    ]
    if len(matches) > 1:
        log.warning("Webhook sender maps to multiple renewals; message ignored.")
        return None
    return matches[0] if matches else None


async def _handle_inbound(conn: sqlite3.Connection, payload: dict[str, Any]) -> str:
    """De-duplicate a Cloud message and send it through the existing consent/24h engine."""
    provider_id = payload.get("id")
    if not isinstance(provider_id, str) or not provider_id or len(provider_id) > 512:
        return "ignored"
    try:
        message = _inbound_message(payload)
    except ValidationError:
        return "ignored"
    if message is None:
        return "ignored"
    renewal_id = _renewal_for_sender(conn, payload.get("from"))
    if renewal_id is None:
        return "ignored"
    if conn.execute("SELECT 1 FROM messages WHERE provider_message_id = ?", (provider_id,)).fetchone():
        return "duplicate"

    try:
        conversation = importlib.import_module("app.engine.conversation")
    except ModuleNotFoundError as error:
        if error.name and "app.engine.conversation".startswith(error.name):
            raise HTTPException(status_code=503, detail="Conversation engine is not available.") from None
        raise
    try:
        await conversation.handle_cloud_inbound(renewal_id, message, provider_id)
    except sqlite3.IntegrityError:
        # A concurrent retry can pass the read check before the first delivery
        # commits. The unique provider-id index lets only one copy reach the engine.
        if conn.execute("SELECT 1 FROM messages WHERE provider_message_id = ?", (provider_id,)).fetchone():
            return "duplicate"
        raise
    return "processed"
