"""The platform adapter (PRD section 7): three calls to the customer's own platform (v2.0).

``get_adapter()`` is the one way to get the adapter. The demo ships a mock that
reads a sample file and records what it is sent in the ``v2_outbox`` table.
"""

from __future__ import annotations

from app.interfaces import PlatformAdapter


def get_adapter() -> PlatformAdapter:
    """The adapter in use. In the demo that is always the mock."""
    from app.v2.mock import MockAdapter

    return MockAdapter()


__all__ = ["get_adapter"]
