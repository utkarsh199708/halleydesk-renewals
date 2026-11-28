"""Review of e3bc0cf: with RENEWALS_TATA_FIT on, a bottom place on claims paid is a ranking with no sourced figure (RR-12)."""

from __future__ import annotations

import pytest

from tests.test_rr12_gate_fixes import FLAG, model_reply

BOTTOM = [
    "I can't pick for you. SBI General sits at the bottom on claims paid.",
    "I can't pick for you. HDFC ERGO is last on claims paid.",
]


@pytest.mark.parametrize("words", BOTTOM)
def test_with_the_flag_on_a_bottom_place_on_claims_paid_is_not_sent(conn, make_renewal, monkeypatch, words) -> None:
    monkeypatch.setenv(FLAG, "on")
    reply = model_reply(conn, make_renewal(state="engaged"), words)
    assert not (reply.answered_by == "model" and reply.text == words), reply.text


@pytest.mark.parametrize("words", BOTTOM)
def test_with_the_flag_off_a_false_bottom_place_is_not_sent_either(conn, make_renewal, words) -> None:
    reply = model_reply(conn, make_renewal(state="engaged"), words)
    assert not (reply.answered_by == "model" and reply.text == words), reply.text
