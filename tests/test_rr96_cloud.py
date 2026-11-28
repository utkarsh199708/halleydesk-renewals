"""RR-96 on the WhatsApp Cloud channel (RR-18): the combined message and the text limit.

* ``payment_received_policy_issued`` has its own Cloud template, word for word the receipt and then the policy
  message, so the saving reaches the real channel once Meta approves it. Like the two templates it replaces,
  a demo line in it is refused, never sent to a real owner.
* A plain text may be up to 4,096 characters (WhatsApp's text limit, ``limits.MAX_TEXT``) on the Cloud channel
  too; one character more is refused and nothing is sent. Every message with buttons, a list or a link stays at
  1,024, so the limit for interactive messages is unchanged.
"""

from __future__ import annotations

import re

import pytest

from app.channel import whatsapp_cloud as wc
from app.channel.limits import MAX_BODY, MAX_TEXT
from app.channel.templates import TEMPLATE_NAMES, render
from app.interfaces import ChannelLimitError, ChannelRefused
from app.models import Button, OutboundMessage
from tests.test_rr18_cloud_send import _count, _open, _posts, _row, _send, _text, cloud_env, mock  # noqa: F401

COMBINED = "payment_received_policy_issued"
PARAMS = dict(
    amount=14948, provider_ref="DEMO-PAY-00A0B0", insurer="SBI_GENERAL", policy_number="DEMO-SBI_GENERAL-2026-000101",
    period_start="2026-12-26", period_end="2027-12-25",
)


def without_demo_lines(message: OutboundMessage) -> OutboundMessage:
    """The pilot wording: the message with its "(Demo: ...)" parts taken out, as a real owner would get it."""
    text = re.sub(r" ?\(Demo:[^)]*\)", "", message.text)
    lines = [line for line in text.split("\n") if line.strip()]
    return message.model_copy(update={"text": "\n".join(lines)})


def test_the_combined_template_is_known_to_the_cloud_adapter() -> None:
    assert COMBINED in TEMPLATE_NAMES and COMBINED in wc.TEMPLATE_SPECS


@pytest.mark.parametrize("document", [True, False])
def test_the_combined_message_matches_its_cloud_wording_word_for_word(conn, make_renewal, document) -> None:
    renewal = make_renewal()
    extra = {"document_url": "https://renewals.example.com/api/policies/3/pdf?t=T", "document_name": "p.pdf"} if document else {}
    message = without_demo_lines(render(COMBINED, _row(conn, renewal["id"]), **PARAMS, **extra))
    spec, values = wc.match_template(message)
    assert spec.document_header is document and spec.fill(values) == message.text
    assert spec.quick_replies == (("report_claim", "Report a claim"),)
    # The combined Cloud wording is the receipt's, then the policy message's, as approved for each alone.
    receipt = wc.template_spec("payment_received").body
    assert spec.fill(values).startswith(receipt.replace("{{1}}", values[0]).replace("{{2}}", values[1]))


def test_the_combined_message_with_a_demo_line_is_refused_rather_than_sent_to_a_real_owner(conn, make_renewal) -> None:
    renewal = make_renewal()
    message = render(COMBINED, _row(conn, renewal["id"]), **PARAMS)
    assert "(Demo:" in message.text
    with pytest.raises(ChannelRefused, match="approved template"):
        wc.match_template(message)


def test_a_plain_text_up_to_the_whatsapp_text_limit_goes_as_one_cloud_text(conn, make_renewal, cloud_env) -> None:  # noqa: F811
    renewal = make_renewal(**_open())
    _send(conn, renewal["id"], _text("z" * MAX_TEXT))
    [request] = _posts(cloud_env)
    assert request.body["type"] == "text" and len(request.body["text"]["body"]) == MAX_TEXT


def test_a_plain_text_over_the_whatsapp_text_limit_is_refused_and_nothing_is_sent(conn, make_renewal, cloud_env) -> None:  # noqa: F811
    renewal = make_renewal(**_open())
    with pytest.raises(ChannelLimitError):
        _send(conn, renewal["id"], _text("z" * (MAX_TEXT + 1)))
    assert _posts(cloud_env) == [] and _count(conn) == 0


def test_an_interactive_body_over_1024_is_still_refused_on_the_cloud_channel(conn, make_renewal, cloud_env) -> None:  # noqa: F811
    renewal = make_renewal(**_open())
    message = OutboundMessage(kind="buttons", category="session", text="z" * (MAX_BODY + 1),
                              buttons=[Button(id="check_again", title="Check again")])
    with pytest.raises(ChannelLimitError):
        _send(conn, renewal["id"], message)
    assert _posts(cloud_env) == [] and _count(conn) == 0
