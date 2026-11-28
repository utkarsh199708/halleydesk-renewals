"""The 'choose language' card (RR-74): English, Hindi or Marathi, picked once and remembered on the renewal.

``choose_language`` (a tap id) sends the card; a tap on one of its three rows (``lang:en``, ``lang:hi``, ``lang:mr``) stores the
choice and confirms it in that language. Nothing offers the card by itself yet: a row or a menu entry that carries the id
``choose_language`` is the way in (see the report). The lines are pending native-speaker review.
"""
from __future__ import annotations

import sqlite3

from app import i18n
from app.channel.limits import MAX_BUTTON_TITLE, MAX_ROW_TITLE
from app.engine import registry, send
from app.models import ListRow, OutboundMessage

CHOOSE_TAP_ID = "choose_language"
TAP_PREFIX = "lang:"


def choose_language_card(lang: str = "en") -> list[OutboundMessage]:
    """The list of the three languages. Each row names its language in its own words, whatever language the card is in."""
    from app.engine import cards
    rows = [ListRow(id=f"{TAP_PREFIX}{code}", title=i18n.t(f"row.lang_{code}", lang)[:MAX_ROW_TITLE]) for code in i18n.CHOICES]
    return cards._messages([i18n.t("lang.ask", lang)], rows=rows, list_button=i18n.t("lang.button", lang)[:MAX_BUTTON_TITLE])


def language_set_message(code: str) -> OutboundMessage:
    from app.engine import cards
    return cards._messages([i18n.t("lang.set", code)])[0]


@registry.on_tap(CHOOSE_TAP_ID)
def choose_language(conn: sqlite3.Connection, renewal_id: int, tap_id: str) -> None:
    send.send_all(conn, renewal_id, choose_language_card(i18n.get_language(conn, renewal_id)))


@registry.on_tap(TAP_PREFIX)
def language_chosen(conn: sqlite3.Connection, renewal_id: int, tap_id: str) -> None:
    code = tap_id[len(TAP_PREFIX):]
    if code not in i18n.CHOICES:
        return
    i18n.set_language(conn, renewal_id, code)
    send.send(conn, renewal_id, language_set_message(code))


def handle_typed_request(conn: sqlite3.Connection, renewal_id: int, text: str) -> bool:
    """A short typed request for a language ('hindi', 'marathi', 'language', 'bhasha', 'भाषा') shows the choose-language card.
    Returns True when it did, so the engine does not call the assistant. This is the only way in: no button offers the card."""
    from app.ai.language import asks_for_language_choice
    if not asks_for_language_choice(text):
        return False
    return all(o.ok for o in send.send_all(conn, renewal_id, choose_language_card(i18n.get_language(conn, renewal_id))))
