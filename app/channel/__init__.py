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
    "get_channel", "opt_out_exception", "opt_out_exception_active", "simulated_only", "validate",
]

_channel: SimulatorChannel | None = None
_simulated_only: ContextVar[bool] = ContextVar("channel_simulated_only", default=False)
_opt_out_exception: ContextVar[bool] = ContextVar("channel_opt_out_exception", default=False)


@contextmanager
def opt_out_exception(active: bool) -> Iterator[None]:
    """Marks a ``send`` that the engine let through for an opted-out owner (PRD 4.8's exceptions).

    A channel that sends later than it is asked to (the Cloud channel queues) keeps the mark, because
    it must check consent again at send time and these few messages are the only ones that may pass.
    """
    token = _opt_out_exception.set(bool(active))
    try:
        yield
    finally:
        _opt_out_exception.reset(token)


def opt_out_exception_active() -> bool:
    """True inside ``opt_out_exception(True)``."""
    return _opt_out_exception.get()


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
