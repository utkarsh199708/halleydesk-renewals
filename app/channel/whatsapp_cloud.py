"""Direct WhatsApp Business Cloud API adapter (no BSP).

The simulated channel remains the default. This adapter is selected only when
``RENEWALS_WHATSAPP_MODE=cloud`` and reads every credential from the process
environment through ``app.config``.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
from typing import Any
from urllib.parse import urljoin

import httpx

from app import audit, clock, db
from app.channel import opt_out_exception_active
from app.channel.limits import validate
from app.channel.simulator import WINDOW_CLOSED_REASON, _window_open
from app.config import ConfigError, Settings, get_settings
from app.db import to_json
from app.interfaces import ChannelRefused
from app.models import OutboundMessage

log = logging.getLogger("renewals.whatsapp")


class WhatsAppDeliveryError(RuntimeError):
    """A Cloud API request failed without exposing request credentials or message content."""


class WhatsAppCloudChannel:
    """Queue messages for the Meta Graph API; ``deliver_pending`` sends them once their step has committed.

    ``send`` runs inside the engine's write transaction, so it makes no network call there: it checks
    the rules, builds the request and stores the message as ``queued``. The message and the request
    stand or fall with the step that wrote them. A step that rolls back sends nothing.
    """

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        if self.settings.whatsapp_mode != "cloud":
            raise ConfigError("Set RENEWALS_WHATSAPP_MODE=cloud before creating this channel.")

    def send(self, conn: sqlite3.Connection, renewal_id: int, message: OutboundMessage) -> int:
        """Enforce the shared channel rules and queue the message. Never commits, never calls the network."""
        validate(message)
        row = conn.execute(
            "SELECT mobile, language, window_expires_at FROM renewals WHERE id = ?", (renewal_id,)
        ).fetchone()
        if row is None:
            raise LookupError(f"There is no renewal {renewal_id}.")
        if message.category == "session" and not _window_open(row["window_expires_at"]):
            raise ChannelRefused(WINDOW_CLOSED_REASON)

        recipient = _digits(row["mobile"])
        if not recipient:
            raise WhatsAppDeliveryError("The renewal has no usable mobile number.")
        payload = build_payload(message, recipient, row["language"] or "en", self.settings)
        meta = message.meta
        cursor = conn.execute(
            "INSERT INTO messages (renewal_id, direction, kind, category, body, answered_by, template_name,"
            " tool_calls, sources, status, at, cloud_payload)"
            " VALUES (?, 'out', ?, ?, ?, ?, ?, ?, ?, 'queued', ?, ?)",
            (
                renewal_id,
                message.kind,
                message.category,
                to_json(message.body()),
                meta.answered_by,
                meta.template_name,
                to_json(meta.tool_calls),
                to_json(meta.sources),
                clock.iso(),
                # The request, and whether the engine let this through for an opted-out owner: both are
                # needed again when the message is sent, which can be after an opt-out.
                to_json({"request": payload, "after_opt_out": opt_out_exception_active()}),
            ),
        )
        return int(cursor.lastrowid)


_dispatch_lock = threading.Lock()
"""One delivery pass at a time, so messages leave in the order they were queued."""
_MAX_PER_PASS = 200


def deliver_pending() -> int:
    """Send every queued message, oldest first, and return how many the Graph API accepted.

    Call it with no transaction open (it uses its own connection). A message is claimed
    (``queued`` -> ``sending``) before the request, so it can never be sent twice. An accepted one becomes
    ``sent`` with Meta's message id; a refused or failed one becomes ``failed`` and is audited as
    ``send_refused`` (the reason carries no credentials and no message text).
    """
    settings = get_settings()
    if settings.whatsapp_mode != "cloud":
        return 0
    accepted = 0
    with _dispatch_lock:
        conn = db.connect()
        try:
            for _ in range(_MAX_PER_PASS):
                row = conn.execute(
                    "SELECT m.id, m.renewal_id, m.kind, m.category, m.template_name, m.cloud_payload,"
                    " r.window_expires_at FROM messages m JOIN renewals r ON r.id = m.renewal_id"
                    " WHERE m.direction = 'out' AND m.status = 'queued' ORDER BY m.id LIMIT 1"
                ).fetchone()
                if row is None:
                    break
                try:
                    queued = json.loads(row["cloud_payload"])
                    request, after_opt_out = queued["request"], bool(queued.get("after_opt_out"))
                except (TypeError, ValueError, KeyError):
                    _fail(conn, row, "The queued request could not be read.")
                    continue
                if row["category"] == "session" and not _window_open(row["window_expires_at"]):
                    _fail(conn, row, WINDOW_CLOSED_REASON)  # the window can close while a message waits
                    continue
                # Claim and consent check in one statement: an opt-out committed after the message was
                # queued stops it, and one committed a moment later cannot slip between check and claim.
                claimed = conn.execute(
                    "UPDATE messages SET status = 'sending' WHERE id = ? AND status = 'queued' AND (? OR NOT EXISTS"
                    " (SELECT 1 FROM renewals r WHERE r.id = messages.renewal_id AND r.opted_out_at IS NOT NULL))",
                    (row["id"], 1 if after_opt_out else 0),
                ).rowcount
                if not claimed:
                    if conn.execute("SELECT status FROM messages WHERE id = ?", (row["id"],)).fetchone()[0] == "queued":
                        from app.engine.send import OPTED_OUT_REASON

                        _fail(conn, row, OPTED_OUT_REASON)
                    continue
                try:
                    provider_id = _post_message(settings, request)
                except Exception as error:
                    log.warning("Cloud message %s was not sent (%s).", row["id"], type(error).__name__)
                    _fail(conn, row, f"The channel failed ({type(error).__name__}).")
                    continue
                conn.execute(
                    "UPDATE messages SET status = 'sent', provider_message_id = ?, cloud_payload = NULL"
                    " WHERE id = ?",
                    (provider_id, row["id"]),
                )
                accepted += 1
        finally:
            conn.close()
    return accepted


def recover_interrupted() -> int:
    """At start-up: a message left ``sending`` by a crash may or may not have reached Meta.

    It is marked ``failed`` and never sent again, so the owner is never messaged twice. Returns how many.
    """
    conn = db.connect()
    try:
        rows = conn.execute(
            "SELECT id, renewal_id, kind, category, template_name FROM messages"
            " WHERE direction = 'out' AND status = 'sending'"
        ).fetchall()
        for row in rows:
            _fail(conn, row, "The send was interrupted before it was confirmed, so it was not repeated.")
        return len(rows)
    finally:
        conn.close()


def _fail(conn: sqlite3.Connection, row: sqlite3.Row, reason: str) -> None:
    """Mark one claimed message failed and audit it, in one transaction."""
    detail: dict[str, Any] = {"reason": reason, "message_id": row["id"], "kind": row["kind"], "category": row["category"]}
    if row["template_name"]:
        detail["template_name"] = row["template_name"]
    with db.transaction(conn):
        conn.execute("UPDATE messages SET status = 'failed', cloud_payload = NULL WHERE id = ?", (row["id"],))
        audit.record(conn, row["renewal_id"], "system", "send_refused", detail)


class Dispatcher:
    """A background thread that delivers whatever other steps queued (reminders, payments, the console)."""

    def __init__(self, interval: float = 1.0) -> None:
        self._interval = interval
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="whatsapp-dispatch", daemon=True)

    def start(self) -> "Dispatcher":
        try:
            recover_interrupted()
        except Exception:
            log.exception("Interrupted Cloud messages could not be cleaned up.")
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=15)

    def _run(self) -> None:
        while not self._stop.wait(self._interval):
            try:
                deliver_pending()
            except Exception:
                log.exception("Delivering queued WhatsApp messages failed.")


def _digits(value: str) -> str:
    """Cloud API recipients use a country code and digits, without a leading plus."""
    return "".join(character for character in str(value) if character.isdigit())


def build_payload(message: OutboundMessage, recipient: str, language: str, settings: Settings) -> dict[str, Any]:
    """Map the channel's message shape to a Cloud API request body."""
    base: dict[str, Any] = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": recipient}
    if message.category == "template":
        name = message.meta.template_name
        from app.channel.templates import TEMPLATE_NAMES

        if name not in TEMPLATE_NAMES:
            raise ChannelRefused("An approved template name is required outside the 24-hour window.")
        return {
            **base,
            "type": "template",
            "template": {
                "name": name,
                "language": {"code": _template_language(language)},
                "components": _template_components(message, settings),
            },
        }

    if message.kind == "buttons":
        return {
            **base,
            "type": "interactive",
            "interactive": {
                "type": "button",
                "body": {"text": message.text},
                "action": {
                    "buttons": [
                        {"type": "reply", "reply": {"id": button.id, "title": button.title}}
                        for button in message.buttons
                    ]
                },
            },
        }
    if message.kind == "list":
        return {
            **base,
            "type": "interactive",
            "interactive": {
                "type": "list",
                "body": {"text": message.text},
                "action": {
                    "button": message.list_button or "Choose",
                    "sections": [
                        {
                            "title": "Options",
                            "rows": [
                                {
                                    "id": row.id,
                                    "title": row.title,
                                    **({"description": row.description} if row.description else {}),
                                }
                                for row in message.rows
                            ],
                        }
                    ],
                },
            },
        }
    if message.kind == "link_button":
        if not message.link_url:
            raise ChannelRefused("A link message needs a destination URL.")
        return {**base, "type": "text", "text": {"body": f"{message.text}\n{_absolute_url(message.link_url, settings)}"}}
    if message.kind == "document":
        if not message.document_url:
            raise ChannelRefused("A document message needs a destination URL.")
        document: dict[str, str] = {"link": _absolute_url(message.document_url or "", settings)}
        if message.document_name:
            document["filename"] = message.document_name
        return {**base, "type": "document", "document": document}
    return {**base, "type": "text", "text": {"body": message.text, "preview_url": False}}


def _absolute_url(url: str, settings: Settings) -> str:
    """Turn an app-relative document or payment link into its configured public URL."""
    if url.startswith(("http://", "https://")):
        return url
    if not settings.public_base_url:
        raise ChannelRefused("Set RENEWALS_PUBLIC_BASE_URL before sending app-relative links to Cloud API.")
    return urljoin(f"{settings.public_base_url}/", url.lstrip("/"))


def _template_language(language: str) -> str:
    """Translate the demo's short language labels to API locale codes."""
    return {"en": "en_US", "hi": "hi"}.get(language.lower(), language)


def _template_components(message: OutboundMessage, settings: Settings) -> list[dict[str, Any]]:
    """Build body, document-header and dynamic URL-button components for one approved template."""
    components: list[dict[str, Any]] = []
    if message.template_params:
        components.append(
            {
                "type": "body",
                "parameters": [{"type": "text", "text": parameter} for parameter in message.template_params],
            }
        )
    if message.document_url:
        document: dict[str, str] = {"link": _absolute_url(message.document_url, settings)}
        if message.document_name:
            document["filename"] = message.document_name
        components.append({"type": "header", "parameters": [{"type": "document", "document": document}]})
    if message.link_url:
        prefix = settings.whatsapp_template_url_prefix
        absolute = _absolute_url(message.link_url, settings)
        if not prefix or not absolute.startswith(prefix):
            raise ChannelRefused("The approved template URL prefix is not configured for this link.")
        parameter = absolute[len(prefix):]
        if not parameter:
            raise ChannelRefused("The approved template URL has no dynamic value.")
        components.append(
            {
                "type": "button",
                "sub_type": "url",
                "index": "0",
                "parameters": [{"type": "text", "text": parameter}],
            }
        )
    return components


def _post_message(settings: Settings, payload: dict[str, Any]) -> str:
    """Call the direct Graph API endpoint. Never include credentials in an error or log."""
    assert settings.whatsapp_phone_number_id and settings.whatsapp_access_token
    url = (
        f"{settings.whatsapp_api_base_url}/{settings.whatsapp_graph_api_version}/"
        f"{settings.whatsapp_phone_number_id}/messages"
    )
    try:
        response = httpx.post(
            url,
            headers={"Authorization": f"Bearer {settings.whatsapp_access_token}"},
            json=payload,
            timeout=10.0,
        )
        if response.status_code < 200 or response.status_code >= 300:
            raise WhatsAppDeliveryError(f"Cloud API returned HTTP {response.status_code}.")
        result = response.json()
        provider_id = result.get("messages", [{}])[0].get("id")
        if not isinstance(provider_id, str) or not provider_id:
            raise WhatsAppDeliveryError("Cloud API response did not include a message id.")
        return provider_id
    except WhatsAppDeliveryError:
        raise
    except (httpx.HTTPError, ValueError, TypeError, KeyError, IndexError, json.JSONDecodeError) as error:
        log.warning("Direct Cloud API request failed (%s).", type(error).__name__)
        raise WhatsAppDeliveryError("Direct Cloud API request failed.") from None
