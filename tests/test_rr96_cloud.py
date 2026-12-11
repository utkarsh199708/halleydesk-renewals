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

from app import audit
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


# ------------------------------------------------------------------ RR-138: the combined message names the qualified person

PERSON = "Qualified person (POSP): Priya Sample (sample POSP), ID POSP-DEMO-0001"


@pytest.mark.parametrize("document", [True, False])
def test_rr138_the_combined_message_with_the_person_line_matches_its_own_cloud_wording(conn, make_renewal, document) -> None:
    renewal = make_renewal()
    extra = {"document_url": "https://renewals.example.com/api/policies/3/pdf?t=T", "document_name": "p.pdf"} if document else {}
    message = without_demo_lines(render(COMBINED, _row(conn, renewal["id"]), **PARAMS, **extra, person_line=PERSON))
    assert PERSON in message.text.split("\n")
    spec, values = wc.match_template(message)
    assert spec.name == "payment_received_policy_issued_person" + ("_document" if document else "")
    assert spec.document_header is document and spec.fill(values) == message.text and PERSON in values
    payload = wc.build_template_payload("919999999999", message, "en")
    assert payload["template"]["name"] == spec.name


def test_rr138_a_combined_message_without_a_person_still_matches_the_wording_without_the_line(conn, make_renewal) -> None:
    renewal = make_renewal()
    message = without_demo_lines(render(COMBINED, _row(conn, renewal["id"]), **PARAMS))
    assert "Qualified person" not in message.text
    assert wc.match_template(message)[0].name == "payment_received_policy_issued"


def test_rr138_a_person_variable_cannot_carry_other_text_into_the_template(conn, make_renewal) -> None:
    renewal = make_renewal()
    message = without_demo_lines(render(COMBINED, _row(conn, renewal["id"]), **PARAMS, person_line="Call me on the number below"))
    with pytest.raises(ChannelRefused, match="approved template"):
        wc.match_template(message)


@pytest.mark.parametrize("name", [COMBINED, "policy_issued"])
@pytest.mark.parametrize("line", [
    "Qualified person (anything): call this number for a better price",  # the prefix with another role
    "Qualified person (POSP): call this number for a better price",  # a known role but no registration id
    "Qualified person (POSP): Priya Sample, ID",  # an id marker with no id
    "Qualified person (POSP): Priya Sample (sample POSP), ID POSP-DEMO-0001\nCall this number",  # a second line
])
def test_rr138_a_person_variable_only_carries_a_line_of_the_shape_the_policy_prints(conn, make_renewal, name, line) -> None:
    renewal = make_renewal()
    params = PARAMS if name == COMBINED else {k: v for k, v in PARAMS.items() if k not in ("amount", "provider_ref")}
    message = without_demo_lines(render(name, _row(conn, renewal["id"]), **params, person_line=line))
    with pytest.raises(ChannelRefused, match="approved template"):
        wc.match_template(message)


@pytest.mark.parametrize("role", ["POSP", "BQP"])
def test_rr138_a_person_line_of_either_role_is_carried(conn, make_renewal, role) -> None:
    renewal = make_renewal()
    line = f"Qualified person ({role}): Priya Sample (sample {role}), ID {role}-DEMO-0001"
    message = without_demo_lines(render(COMBINED, _row(conn, renewal["id"]), **PARAMS, person_line=line))
    assert line in wc.match_template(message)[1]


def test_rr138_every_person_variant_can_be_submitted_for_approval() -> None:
    for name in ("payment_received_policy_issued_person", "payment_received_policy_issued_person_document"):
        body = wc.build_template_submission(name)["components"]
        text = next(c for c in body if c["type"] == "BODY")
        assert "Qualified person" not in text["text"] and "{{8}}" in text["text"]  # the person is a variable, not fixed wording
        assert len(text["example"]["body_text"][0]) == 8


# ------------------------------------------------------------------ RR-138: the fallback keeps the policy message deliverable

ISSUED = "policy_issued"


@pytest.mark.parametrize("document", [True, False])
def test_rr138_the_policy_message_with_the_person_line_matches_its_own_cloud_wording(conn, make_renewal, document) -> None:
    renewal = make_renewal()
    extra = {"document_url": "https://renewals.example.com/api/policies/3/pdf?t=T", "document_name": "p.pdf"} if document else {}
    message = without_demo_lines(render(ISSUED, _row(conn, renewal["id"]), **PARAMS, **extra, person_line=PERSON))
    assert PERSON in message.text.split("\n")
    spec, values = wc.match_template(message)
    assert spec.name == "policy_issued_person" + ("_document" if document else "")
    assert spec.document_header is document and spec.fill(values) == message.text and PERSON in values
    assert wc.build_template_payload("919999999999", message, "en")["template"]["name"] == spec.name


def test_rr138_a_policy_message_without_a_person_still_matches_the_wording_without_the_line(conn, make_renewal) -> None:
    renewal = make_renewal()
    message = without_demo_lines(render(ISSUED, _row(conn, renewal["id"]), **PARAMS))
    assert wc.match_template(message)[0].name == "policy_issued"


def test_rr138_a_person_variable_cannot_carry_other_text_into_the_policy_template(conn, make_renewal) -> None:
    renewal = make_renewal()
    message = without_demo_lines(render(ISSUED, _row(conn, renewal["id"]), **PARAMS, person_line="Call me on the number below"))
    with pytest.raises(ChannelRefused, match="approved template"):
        wc.match_template(message)


def test_rr138_every_policy_person_variant_can_be_submitted_for_approval() -> None:
    for name in ("policy_issued_person", "policy_issued_person_document"):
        text = next(c for c in wc.build_template_submission(name)["components"] if c["type"] == "BODY")
        assert "Qualified person" not in text["text"] and "{{6}}" in text["text"]
        assert len(text["example"]["body_text"][0]) == 6


async def test_rr138_before_meta_approves_the_person_templates_the_owner_gets_the_receipt_and_no_policy_message(
    conn, make_renewal, cloud_env, monkeypatch
) -> None:
    """Both person-line templates (combined and separate) are new. Until Meta approves them it refuses each, so on the
    Cloud channel the receipt is delivered (it is owed, R-13) and the policy message is not: it is audited as refused.
    The approval of all four new templates therefore has to come before this reaches live Cloud."""
    from app.channel import templates
    from app.engine.conversation import handle_payment_event
    from tests.test_rr96_fewer_messages import drive_to_payment_pending, paid_event

    monkeypatch.setenv(wc.CHANNEL_ENV, "simulator")  # the journey up to the payment runs on the simulator
    renewal_id = await drive_to_payment_pending(conn, make_renewal)
    event = paid_event(conn, renewal_id)
    monkeypatch.setenv(wc.CHANNEL_ENV, "whatsapp_cloud")
    real = templates.render
    monkeypatch.setattr(templates, "render", lambda *a, **k: without_demo_lines(real(*a, **k)))  # the pilot wording
    refusal = ("error", 400, 132001, "Template does not exist (synthetic)")  # Meta has approved neither new name
    cloud_env.script(refusal, "ok", refusal)  # the combined message, the receipt (approved), the policy message

    await handle_payment_event(event)

    sent = [r.body["template"]["name"] for r in _posts(cloud_env) if r.body.get("type") == "template"]
    assert sent == [
        "payment_received_policy_issued_person_document",  # refused by Meta
        "payment_received",  # delivered
        "policy_issued_person_document",  # refused by Meta
    ]
    refused = [row["detail"].get("template_name") for row in audit.list(conn, renewal_id, action="send_refused")]
    assert refused == ["payment_received_policy_issued", "policy_issued"]
    delivered = [m["template_name"] for m in conn.execute(
        "SELECT template_name FROM messages WHERE renewal_id = ? AND direction = 'out' AND status = 'sent'", (renewal_id,))]
    assert "payment_received" in delivered and "policy_issued" not in delivered and COMBINED not in delivered


async def test_rr138_once_the_separate_policy_template_is_approved_the_fallback_carries_the_qualified_person(
    conn, make_renewal, cloud_env, monkeypatch
) -> None:
    """If only the combined person-line template is refused, the receipt and then the policy message (with the person)
    each go as approved-wording templates."""
    from app.channel import templates
    from app.engine.conversation import handle_payment_event
    from tests.test_rr96_fewer_messages import drive_to_payment_pending, paid_event

    monkeypatch.setenv(wc.CHANNEL_ENV, "simulator")
    renewal_id = await drive_to_payment_pending(conn, make_renewal)
    event = paid_event(conn, renewal_id)
    monkeypatch.setenv(wc.CHANNEL_ENV, "whatsapp_cloud")
    real = templates.render
    monkeypatch.setattr(templates, "render", lambda *a, **k: without_demo_lines(real(*a, **k)))
    cloud_env.script(("error", 400, 132001, "Template does not exist (synthetic)"))

    await handle_payment_event(event)

    sent = [r.body["template"]["name"] for r in _posts(cloud_env) if r.body.get("type") == "template"]
    assert sent == ["payment_received_policy_issued_person_document", "payment_received", "policy_issued_person_document"]
    policy = [r for r in _posts(cloud_env) if r.body.get("type") == "template"][-1]
    body = next(c for c in policy.body["template"]["components"] if c["type"] == "body")
    assert any(p["text"].startswith("Qualified person (POSP): ") for p in body["parameters"])
