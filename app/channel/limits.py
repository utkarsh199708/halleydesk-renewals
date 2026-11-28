"""The size limits of the message channel (PRD 4.4, rule R-10).

The limits are those of WhatsApp reply buttons and lists. The last two (button
and row title lengths) are to confirm against Meta's current documentation
before the pilot. A message over a limit is refused, never cut short.
"""

from __future__ import annotations

from app.interfaces import ChannelLimitError
from app.models import OutboundMessage

MAX_BUTTONS = 3
MAX_BUTTON_TITLE = 20
MAX_LIST_ROWS = 10
MAX_ROW_TITLE = 24
MAX_BODY = 1024
MAX_TEXT = 4096
"""A plain text message (no buttons, no list) may be this long; every message with controls, and a template, stays at ``MAX_BODY``."""


def validate(message: OutboundMessage) -> None:
    """Raise ChannelLimitError, in plain words, when the message breaks a limit."""
    if len(message.buttons) > MAX_BUTTONS:
        raise ChannelLimitError(
            f"A message can have at most {MAX_BUTTONS} reply buttons; this one has {len(message.buttons)}."
        )
    for button in message.buttons:
        if len(button.title) > MAX_BUTTON_TITLE:
            raise ChannelLimitError(
                f"A button title can be at most {MAX_BUTTON_TITLE} characters; "
                f"'{button.title}' has {len(button.title)}."
            )
    if len(message.rows) > MAX_LIST_ROWS:
        raise ChannelLimitError(f"A list can have at most {MAX_LIST_ROWS} rows; this one has {len(message.rows)}.")
    for row in message.rows:
        if len(row.title) > MAX_ROW_TITLE:
            raise ChannelLimitError(
                f"A list row title can be at most {MAX_ROW_TITLE} characters; '{row.title}' has {len(row.title)}."
            )
    limit = MAX_TEXT if message.kind == "text" else MAX_BODY
    if len(message.text) > limit:
        raise ChannelLimitError(f"Message text can be at most {limit} characters; this one has {len(message.text)}.")
