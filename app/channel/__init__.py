"""The message channel (PRD 11.4): where messages to the owner go.

The engine sends only through ``get_channel()``. Today that is the simulator;
the real WhatsApp channel will plug in here without a change to the engine.
"""

from __future__ import annotations

from app.channel.limits import validate
from app.channel.simulator import SimulatorChannel
from app.config import get_settings
from app.interfaces import Channel, ChannelLimitError, ChannelRefused

__all__ = [
    "Channel", "ChannelLimitError", "ChannelRefused", "SimulatorChannel", "WhatsAppCloudChannel",
    "get_channel", "validate",
]

_channel: SimulatorChannel | None = None


def get_channel() -> Channel:
    """Use the simulator by default; select direct Cloud API only by explicit configuration."""
    settings = get_settings()
    if settings.whatsapp_mode == "cloud":
        from app.channel.whatsapp_cloud import WhatsAppCloudChannel

        return WhatsAppCloudChannel(settings)

    global _channel
    if _channel is None:
        _channel = SimulatorChannel()
    return _channel


def __getattr__(name: str):
    """Load the optional live channel without pulling its HTTP client into demo startup."""
    if name == "WhatsAppCloudChannel":
        from app.channel.whatsapp_cloud import WhatsAppCloudChannel

        return WhatsAppCloudChannel
    raise AttributeError(name)
