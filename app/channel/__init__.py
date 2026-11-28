"""The message channel (PRD 11.4): where messages to the owner go.

The engine sends only through ``get_channel()``. Today that is the simulator;
the real WhatsApp channel will plug in here without a change to the engine.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Iterator

from app.channel.limits import validate
from app.channel.simulator import SimulatorChannel
from app.config import get_settings
from app.interfaces import Channel, ChannelLimitError, ChannelRefused

__all__ = [
    "Channel", "ChannelLimitError", "ChannelRefused", "SimulatorChannel", "WhatsAppCloudChannel",
    "get_channel", "simulated_only", "validate",
]

_channel: SimulatorChannel | None = None
_simulated_only: ContextVar[bool] = ContextVar("channel_simulated_only", default=False)


@contextmanager
def simulated_only() -> Iterator[None]:
    """Inside this block ``get_channel()`` is the simulator even in cloud mode, for this context only.

    The demo seeder drives the real engine with sample owners. Their messages must be stored, never sent
    to Meta. Other requests in the same process keep the Cloud channel.
    """
    token = _simulated_only.set(True)
    try:
        yield
    finally:
        _simulated_only.reset(token)


def get_channel() -> Channel:
    """Use the simulator by default; select direct Cloud API only by explicit configuration."""
    settings = get_settings()
    if settings.whatsapp_mode == "cloud" and not _simulated_only.get():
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
