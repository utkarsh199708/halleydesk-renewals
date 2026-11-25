"""The message channel (PRD 11.4): where messages to the owner go.

The engine sends only through ``get_channel()``. Today that is the simulator;
the real WhatsApp channel will plug in here without a change to the engine.
"""

from __future__ import annotations

from app.channel.limits import validate
from app.channel.simulator import SimulatorChannel
from app.interfaces import Channel, ChannelLimitError, ChannelRefused

__all__ = ["Channel", "ChannelLimitError", "ChannelRefused", "SimulatorChannel", "get_channel", "validate"]

_channel: SimulatorChannel | None = None


def get_channel() -> Channel:
    """The channel in use. It holds no state, so one shared copy is enough."""
    global _channel
    if _channel is None:
        _channel = SimulatorChannel()
    return _channel
