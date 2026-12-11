"""Is a refused send worth another try in a few minutes, or is it the answer? (RR-334)

``classify(reason)`` reads the reason a refused send carries, exactly as the one send path gives it back
(``SendOutcome.reason``, ``app.engine.send``) and writes it in the ``send_refused`` audit row
(``detail.reason``). So it works on a refusal the moment it happens and on one read back from the audit
trail later. The scheduler uses it for reminders (``app.scheduler.tick``); it is the one place this is
decided, for any other message that is owed (the receipts and policy messages of RR-335 included).

**Transient** (``TRANSIENT``): the message did not leave, and nothing about the owner, the number or
the message said no. The same message may well go through a few minutes later:

* the channel raised instead of answering (``app.engine.send``: "The channel failed (ConnectionError).");
* the WhatsApp Cloud API could not be reached: the request never went (``NOT_REACHED_REASON``);
* the WhatsApp Cloud API rate limit (``RATE_LIMIT_REASON``).

**By rule** (``BY_RULE``): everything else. Trying again would get the same answer, or must not be
done: the 24-hour window is closed, a size limit (``ChannelLimitError``), the owner opted out or the
number stopped messages, no approved template or a template paused at Meta, a number not in
international form, the access token refused, a synthetic number on the real service, a missing
setting, a stop condition. A reason this function does not know is by rule too: a send is never
tried again on a guess.

An unknown outcome (a timeout after the request went, a 5xx, no message id in the answer) is not a
refusal at all: the Cloud channel keeps the message as ``unknown`` and the send path counts it as
sent, so it never reaches this function and is never sent again.
"""

from __future__ import annotations

from app.channel.whatsapp_cloud import NOT_REACHED_REASON, RATE_LIMIT_REASON

__all__ = ["BY_RULE", "CHANNEL_FAILED_PREFIX", "TRANSIENT", "channel_failed_reason", "classify", "is_transient"]

TRANSIENT = "transient"
BY_RULE = "by_rule"

CHANNEL_FAILED_PREFIX = "The channel failed ("
"""How the send path's reason for a channel that raised begins; ``channel_failed_reason`` writes it."""


def _words(reason: object) -> str:
    """The reason with its spaces folded, as ``app.scheduler.queue`` stores it."""
    return " ".join(str(reason or "").split())


_TRANSIENT_REASONS = frozenset(_words(reason) for reason in (NOT_REACHED_REASON, RATE_LIMIT_REASON))


def channel_failed_reason(error: BaseException) -> str:
    """The reason the send path gives when the channel raised: the error's type, never its text."""
    return f"{CHANNEL_FAILED_PREFIX}{type(error).__name__})."


def classify(reason: object) -> str:
    """``TRANSIENT`` or ``BY_RULE`` for the reason of one refused send. Pure; never raises."""
    words = _words(reason)
    if words.startswith(CHANNEL_FAILED_PREFIX) or words in _TRANSIENT_REASONS:
        return TRANSIENT
    return BY_RULE


def is_transient(reason: object) -> bool:
    """True when the refusal may go through on a later try (see ``classify``)."""
    return classify(reason) == TRANSIENT
