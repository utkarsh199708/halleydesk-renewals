"""The message channel (PRD 11.4): where messages to the owner go.

The engine sends only through ``get_channel()``. By default that is the simulator. The WhatsApp Cloud
API channel (``app.channel.whatsapp_cloud``) is used only when ``RENEWALS_CHANNEL=whatsapp_cloud``.
"""

from __future__ import annotations

import os
import threading
from contextlib import contextmanager
from typing import Iterator

from app.channel.limits import validate
from app.channel.simulator import SimulatorChannel
from app.interfaces import Channel, ChannelLimitError, ChannelRefused

__all__ = ["CHANNEL_ENV", "Channel", "ChannelLimitError", "ChannelRefused", "SimulatorChannel", "get_channel", "simulator_only", "validate"]

CHANNEL_ENV = "RENEWALS_CHANNEL"
"""Which channel: ``simulator`` (the default, also when unset) or ``whatsapp_cloud``. Read on every call."""

_channel: SimulatorChannel | None = None
_pin_lock = threading.Lock()
_pinned = 0


@contextmanager
def simulator_only() -> Iterator[None]:
    """While open, ``get_channel()`` returns the simulator in every thread, whatever ``RENEWALS_CHANNEL`` says.

    The demo seeder drives the real engine with synthetic owners; it must never reach a real channel, just as
    it never reaches Claude. Process-wide on purpose: the seeder may run its journeys on a worker thread.
    """
    global _pinned
    with _pin_lock:
        _pinned += 1
    try:
        yield
    finally:
        with _pin_lock:
            _pinned -= 1


def get_channel() -> Channel:
    """The channel in use. Neither holds state, so one shared simulator is enough."""
    global _channel
    choice = os.environ.get(CHANNEL_ENV, "").strip().lower() or "simulator"
    if not _pinned:
        if choice == "whatsapp_cloud":
            from app.channel.whatsapp_cloud import WhatsAppCloudChannel

            return WhatsAppCloudChannel()
        if choice != "simulator":
            raise ValueError(f"{CHANNEL_ENV} must be simulator or whatsapp_cloud, not {choice!r}.")
    if _channel is None:
        _channel = SimulatorChannel()
    return _channel
