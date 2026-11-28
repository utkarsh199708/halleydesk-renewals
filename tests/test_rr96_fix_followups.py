"""RR-96 fix branch: the follow-ups of the gate's findings that a writer may close.

* ``send.py`` makes the policy document link itself, with the same public helper as the rest of the app
  (``app.api.policy.pdf_link``), and no longer reaches into ``conversation._document_link``, a private name
  of another module (finding 2, smaller point). The combined message keeps working if that private helper
  changes or breaks.
"""

from __future__ import annotations

from app.engine import conversation
from app.engine import send as outbound
from app.engine.conversation import handle_payment_event
from tests.test_rr96_fewer_messages import COMBINED, drive_to_payment_pending, out_messages, paid_event


def _broken(policy_id: int) -> str | None:
    raise AssertionError("send.py must not use conversation._document_link")


async def test_the_combined_message_does_not_depend_on_a_private_helper_of_conversation(conn, make_renewal, monkeypatch) -> None:
    renewal_id = await drive_to_payment_pending(conn, make_renewal)
    sent_before = len(out_messages(conn, renewal_id))
    monkeypatch.setattr(conversation, "_document_link", _broken)

    # The policy message of conversation.py still uses its own helper, so it would fail here; the combined
    # message that replaces the receipt must not.
    await handle_payment_event(paid_event(conn, renewal_id))

    sent = out_messages(conn, renewal_id)[sent_before:]
    assert sent and sent[0]["template_name"] == COMBINED
    assert "/api/policies/" in sent[0]["body"]["document_url"]


def test_send_py_names_no_private_helper_of_conversation() -> None:
    from pathlib import Path

    source = Path(outbound.__file__).read_text(encoding="utf-8")
    assert "conversation import _" not in source
