"""The message channel (PRD 11.4): where messages to the owner go.

The engine sends only through ``get_channel()``. By default that is the simulator. The WhatsApp Cloud
API channel (``app.channel.whatsapp_cloud``) is used only when ``RENEWALS_CHANNEL=whatsapp_cloud``.
"""

from __future__ import annotations

import os

from app.channel.limits import validate
from app.channel.simulator import SimulatorChannel
from app.interfaces import Channel, ChannelLimitError, ChannelRefused

__all__ = ["CHANNEL_ENV", "Channel", "ChannelLimitError", "ChannelRefused", "SimulatorChannel", "get_channel", "validate"]

CHANNEL_ENV = "RENEWALS_CHANNEL"
"""Which channel: ``simulator`` (the default, also when unset) or ``whatsapp_cloud``. Read on every call."""

_channel: SimulatorChannel | None = None


def get_channel() -> Channel:
    """The channel in use. Neither holds state, so one shared simulator is enough."""
    global _channel
    choice = os.environ.get(CHANNEL_ENV, "").strip().lower() or "simulator"
    if choice == "whatsapp_cloud":
        from app.channel.whatsapp_cloud import WhatsAppCloudChannel

        return WhatsAppCloudChannel()
    if choice != "simulator":
        raise ValueError(f"{CHANNEL_ENV} must be simulator or whatsapp_cloud, not {choice!r}.")
    if _channel is None:
        _channel = SimulatorChannel()
    return _channel
