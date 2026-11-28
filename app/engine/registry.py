"""Where tap handlers are registered (PRD 11.4).

A tap carries the id of the button or list row the owner tapped. A handler is
registered for one exact id, or for every id that starts with a prefix ending
in a colon::

    @on_tap("see_options")
    def see_options(conn, renewal_id, tap_id): ...

    @on_tap("choose:")
    def choose(conn, renewal_id, tap_id): ...   # tap_id is "choose:q-12-SBI_GENERAL"

A handler takes ``(conn, renewal_id, tap_id)``, runs inside the engine's open
transaction, sends its replies through ``app.engine.send.send`` and returns nothing.
``dispatch`` finds the handler: an exact match first, then the longest prefix.
Registering an id again replaces the earlier handler.
"""

from __future__ import annotations

import sqlite3
from typing import Callable

TapHandler = Callable[[sqlite3.Connection, int, str], None]

_exact: dict[str, TapHandler] = {}
_prefix: dict[str, TapHandler] = {}


_pinned: set[str] = set()  # ids registered with pin=True: a later plain registration leaves them as they are


def on_tap(tap_id: str, *, pin: bool = False) -> Callable[[TapHandler], TapHandler]:
    """Register the decorated function for ``tap_id`` (an exact id, or a prefix that ends with ':').

    ``pin=True`` keeps this handler when a module loaded later registers the same id without ``pin``.
    """
    if not tap_id or not isinstance(tap_id, str):
        raise ValueError("A tap handler needs an id.")

    def register(handler: TapHandler) -> TapHandler:
        if tap_id in _pinned and not pin:
            return handler
        if pin:
            _pinned.add(tap_id)
        if tap_id.endswith(":"):
            _prefix[tap_id] = handler
        else:
            _exact[tap_id] = handler
        return handler

    return register


def dispatch(tap_id: str | None) -> TapHandler | None:
    """The handler for a tapped id, or None when nothing is registered for it."""
    if not tap_id:
        return None
    _load_choose_taps()
    handler = _exact.get(tap_id)
    if handler is None:
        matches = [prefix for prefix in _prefix if tap_id.startswith(prefix)]
        if not matches:
            return None
        handler = _prefix[max(matches, key=len)]
    from app.engine import cards_tata  # RR-12: with RENEWALS_TATA_FIT on, two taps use quotes with no sample figure

    return cards_tata.tap_handler(tap_id, handler)


def is_registered(tap_id: str) -> bool:
    """True when a tap with this id would find a handler."""
    return dispatch(tap_id) is not None


def registered_ids() -> list[str]:
    """Every registered id and prefix, sorted (for tests and for the hand-off note)."""
    _load_choose_taps()
    return sorted([*_exact, *_prefix])


_choose_loaded = False


def _load_choose_taps() -> None:
    """RR-15: register the 'Help me choose' question and its three sorts, once, when taps are first looked up.

    Done lazily because ``cards_choose`` imports the handlers, which import this file.
    """
    global _choose_loaded
    if _choose_loaded:
        return
    _choose_loaded = True
    import importlib
    import logging

    try:
        importlib.import_module("app.engine.cards_choose")
    except Exception:
        logging.getLogger("renewals.engine").exception("app/engine/cards_choose.py could not be loaded.")
