"""RR-334: one small function decides whether a refused send is transient or the answer (app.channel.refusals).

The reasons are taken from the code that writes them wherever it can, so a reworded refusal cannot slip
from one kind to the other unnoticed. No key, no network.
"""

from __future__ import annotations

import pytest

from app.channel import refusals
from app.channel import whatsapp_cloud as wc
from app.channel.limits import MAX_BUTTONS
from app.channel.simulator import WINDOW_CLOSED_REASON
from app.engine import reminders
from app.engine import send as outbound
from app.scheduler import queue

# ------------------------------------------------------------------ transient: a later try may go through


@pytest.mark.parametrize("reason", [
    refusals.channel_failed_reason(ConnectionError("refused")),
    refusals.channel_failed_reason(TimeoutError()),
    refusals.channel_failed_reason(OSError("network is unreachable")),
    "The channel failed (ConnectionError).",  # word for word as the send path wrote it before RR-334
    wc.NOT_REACHED_REASON,
    wc.RATE_LIMIT_REASON,
    wc._refusal_reason(429, None),
    wc._refusal_reason(400, 130429),
    wc._refusal_reason(400, 131056),
    wc._refusal_reason(400, 80007),
])
def test_a_transient_refusal_is_not_the_answer(reason: str) -> None:
    assert refusals.classify(reason) == refusals.TRANSIENT
    assert refusals.is_transient(reason) is True


def test_a_transient_reason_read_back_from_the_queue_is_still_transient() -> None:
    """The queue folds spaces and cuts a reason at 300 characters; the short transient reasons survive both."""
    for reason in (wc.NOT_REACHED_REASON, wc.RATE_LIMIT_REASON, refusals.channel_failed_reason(ConnectionError())):
        stored = " ".join(f"  {reason}\n".split())[:300]
        assert refusals.is_transient(stored)


def test_the_channel_failed_reason_names_the_error_type_never_its_text() -> None:
    reason = refusals.channel_failed_reason(ConnectionError("token=placeholder-secret host=10.0.0.1"))
    assert reason == "The channel failed (ConnectionError)."
    assert "placeholder-secret" not in reason


# ------------------------------------------------------------------ by rule: the refusal is the answer


BY_RULE = [
    pytest.param(WINDOW_CLOSED_REASON, id="closed 24-hour window"),
    pytest.param(f"A message can have at most {MAX_BUTTONS} reply buttons; this one has 4.", id="ChannelLimitError"),
    pytest.param("Message text can be at most 1024 characters; this one has 2000.", id="ChannelLimitError text"),
    pytest.param(outbound.OPTED_OUT_REASON, id="opt-out (send path)"),
    pytest.param(wc.OPTED_OUT_REASON, id="opt-out (Cloud)"),
    pytest.param(wc.SUPPRESSED_REASON, id="number stopped messages at Meta"),
    pytest.param(wc._refusal_reason(400, 131050), id="Meta opt-out code"),
    pytest.param(wc._refusal_reason(400, 131047), id="Meta window code"),
    pytest.param("There is no approved template for renewal_first, so it is not sent.", id="missing template"),
    pytest.param(wc.MISMATCH_REASON.format(name="renewal_first"), id="template wording differs"),
    pytest.param("The template renewal_first (en) is PAUSED at Meta, so it is not sent.", id="paused template"),
    pytest.param(wc._refusal_reason(400, 132001), id="template refused by Meta"),
    pytest.param("The owner's mobile number is not in international form, so no message is sent.", id="bad number format"),
    pytest.param(wc._refusal_reason(401, 190), id="refused token"),
    pytest.param(wc._refusal_reason(403, None), id="refused token 403"),
    pytest.param(wc.SYNTHETIC_REASON, id="synthetic number on the real service"),
    pytest.param("The Cloud API channel is not configured: set RENEWALS_WA_ACCESS_TOKEN.", id="missing setting"),
    pytest.param(wc._refusal_reason(400, 100), id="any other 4xx"),
    pytest.param("Sending is paused by a stop condition", id="stop condition"),
    pytest.param(reminders.OPTED_OUT, id="gate: opted out"),
    pytest.param(reminders.NO_CONSENT, id="gate: no consent"),
    pytest.param(queue.REPLIED_SINCE, id="queue: owner replied"),
    pytest.param("There is no such renewal.", id="no renewal"),
    pytest.param("The message was refused", id="the tick's fallback words"),
    pytest.param("The channel is not taking messages.", id="an unknown reason"),
    pytest.param("", id="empty"),
    pytest.param(None, id="none"),
]


@pytest.mark.parametrize("reason", BY_RULE)
def test_a_refusal_by_rule_stays_the_answer(reason) -> None:
    assert refusals.classify(reason) == refusals.BY_RULE
    assert refusals.is_transient(reason) is False


def test_a_reason_that_only_mentions_a_channel_failure_is_not_transient() -> None:
    """Only the send path's own words count, from their start: a sentence that quotes them is not one."""
    assert not refusals.is_transient("A person noted: The channel failed (ConnectionError).")
    assert not refusals.is_transient(f"{wc.RATE_LIMIT_REASON} Also the window is closed.")


def test_the_send_path_writes_the_channel_failure_with_the_shared_words(conn, make_renewal, monkeypatch) -> None:
    """The send path and the classifier share one spelling, so the two cannot drift apart."""
    from app import db
    from app.channel.simulator import SimulatorChannel
    from app.models import OutboundMessage

    renewal = make_renewal(window_expires_at="2099-01-01T00:00:00+05:30")

    def broken(self, connection, renewal_id, message):
        raise ConnectionError("down")

    monkeypatch.setattr(SimulatorChannel, "send", broken)
    with db.transaction(conn):
        outcome = outbound.send(conn, renewal["id"], OutboundMessage(kind="text", category="session", text="Hello"))
    assert not outcome.ok and outcome.reason == refusals.channel_failed_reason(ConnectionError())
    assert refusals.is_transient(outcome.reason)


def test_the_rate_limit_wording_no_longer_promises_no_retry() -> None:
    assert "not retried" not in wc.RATE_LIMIT_REASON
    assert "rate limit" in wc.RATE_LIMIT_REASON
