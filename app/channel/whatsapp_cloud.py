"""Direct WhatsApp Business Cloud API adapter (no BSP).

The simulated channel remains the default. This adapter is selected only when
``RENEWALS_WHATSAPP_MODE=cloud`` and reads every credential from the process
environment through ``app.config``.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from typing import Any
from urllib.parse import urljoin

import httpx

from app import clock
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
    """Send messages directly to the Meta Graph API and store the provider message id."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        if self.settings.whatsapp_mode != "cloud":
            raise ConfigError("Set RENEWALS_WHATSAPP_MODE=cloud before creating this channel.")

    def send(self, conn: sqlite3.Connection, renewal_id: int, message: OutboundMessage) -> int:
        """Enforce the shared channel rules, send once, and store the accepted Meta message."""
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
        provider_id = _post_message(self.settings, payload)
        meta = message.meta
        cursor = conn.execute(
            "INSERT INTO messages (renewal_id, direction, kind, category, body, answered_by, template_name,"
            " tool_calls, sources, status, at, provider_message_id)"
            " VALUES (?, 'out', ?, ?, ?, ?, ?, ?, ?, 'sent', ?, ?)",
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
                provider_id,
            ),
        )
        return int(cursor.lastrowid)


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
