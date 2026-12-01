"""The seams between the parts of the product (PRD 11.4).

Each Protocol is the whole surface another part may use. The simulator, the
simulated payment provider and the mock platform adapter implement them now;
the real WhatsApp channel, payment provider and platform plug in later
without a change to the engine.
"""

from __future__ import annotations

import sqlite3
from datetime import date
from typing import Any, Mapping, Protocol, runtime_checkable

from app.models import (
    Ack,
    AssistantReply,
    OutboundMessage,
    PaymentEvent,
    RenewedPolicy,
    StatusUpdate,
    TurnContext,
)


class ChannelLimitError(Exception):
    """The message breaks a channel limit (too many buttons, text too long). Nothing was stored."""


class ChannelRefused(Exception):
    """The channel will not take the message now (the 24-hour window is closed). Nothing was stored."""

    def __init__(self, reason: str = "The 24-hour window is closed.") -> None:
        super().__init__(reason)
        self.reason = reason


@runtime_checkable
class Channel(Protocol):
    """Where messages to the owner go. Factory: ``app.channel.get_channel()``."""

    def send(self, conn: sqlite3.Connection, renewal_id: int, message: OutboundMessage) -> int:
        """Store and deliver one message; return its message id.

        Raises ChannelLimitError or ChannelRefused and stores nothing. Takes
        ``conn`` and never commits. The meta block (answered_by, template_name,
        tool_calls, sources) is stored in the matching columns of ``messages``.
        """
        ...


@runtime_checkable
class Assistant(Protocol):
    """Answers the owner's free text. Factory: ``app.ai.get_assistant()``."""

    async def reply(self, ctx: TurnContext) -> AssistantReply:
        """One reply for one owner message. Called with no transaction open."""
        ...


@runtime_checkable
class PaymentProvider(Protocol):
    """The payment provider. Factory: ``app.payments.get_provider()``."""

    def create_link(self, payment_id: int) -> str:
        """The address of the payment page for this payment, with a signed, expiring token."""
        ...

    def verify_callback(self, headers: Mapping[str, str], raw_body: bytes) -> PaymentEvent:
        """Check the signature and age of a callback and return the event; raise when it does not verify."""
        ...

    def build_event(self, payment_row: Mapping[str, Any], outcome: str) -> tuple[dict[str, str], bytes]:
        """Build a signed event (headers, raw body) for ``outcome`` 'paid' or 'failed'. Simulator only."""
        ...


@runtime_checkable
class PlatformAdapter(Protocol):
    """The three calls of the contract with the customer's platform (PRD section 7).

    Factory: ``app.v2.get_adapter()``. On the wire the two pushes carry only the
    payload; inside this process they also take ``conn`` and never commit, like
    every other building block.

    A fourth, read-only lookup, ``qualified_person_for(dealer_code)``, is used by
    ``app.policy.posp`` when a renewal item carries no ``qualified_person`` block. It is
    deliberately not part of this Protocol: an adapter that does not implement it simply
    fails closed there (the record is refused, never guessed). See docs/v2-adapter-contract.md.
    """

    def fetch_renewals_due(
        self, due_from: date, due_to: date, cursor: str | None = None, limit: int = 200
    ) -> dict[str, Any]:
        """Renewals due in the window: ``{"items": [RenewalDue, ...], "next_cursor": str or None}``."""
        ...

    def push_status(self, conn: sqlite3.Connection, update: StatusUpdate) -> Ack:
        """Send one status. A repeated idempotency key is acknowledged as DUPLICATE."""
        ...

    def push_renewed_policy(self, conn: sqlite3.Connection, policy: RenewedPolicy) -> Ack:
        """Send the renewed policy with the dealer code and the journey times."""
        ...
