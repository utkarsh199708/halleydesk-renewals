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


def test_the_demo_journey_saves_one_message_and_its_only_answer_card_pair_does_not_fit() -> None:
    """Finding 1, stated plainly: the demo journey saves 1 message (11 to 10), not the 2 of the ticket.

    The saving is the combined payment+policy template. The only answer directly followed by a card in the
    demo (the answer to "why is SBI General cheaper, what do I lose?", 467 characters, and the price card, 752)
    is 1,220 characters, over the 1,024 of one interactive message, so the answer+card merge cannot save a
    message here with RENEWALS_MERGE_ANSWER_CARD off or on. No other merge keeps docs/demo-script.md, the
    wording and the demo_check steps as they are, so a second saving needs the orchestrator or the founder:
    accept a saving of 1 and restate the criterion, or approve a demo-script change. This test pins the
    measurement so that any change to it is seen.
    """
    import json
    import os
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    env = {k: v for k, v in os.environ.items() if not k.startswith("RENEWALS_") and k != "ANTHROPIC_API_KEY"}
    done = subprocess.run(
        [sys.executable, str(root / "scripts" / "message_count.py"), "--json"],
        cwd=root, env=env, capture_output=True, text=True, timeout=300,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    result = json.loads(done.stdout)
    for run in (result, result["merge_answer_card_on"]):
        assert (run["demo_all_outbound_before_rr96"], run["demo_total"]) == (11, 10)
        assert run["demo_saved_messages"] == 1 and run["demo_saved_by"]["combined"] == 1
        assert run["demo_answer_card_pairs"] == [1, 0]  # one pair, and it does not fit one interactive message


def test_send_py_names_no_private_helper_of_conversation() -> None:
    from pathlib import Path

    source = Path(outbound.__file__).read_text(encoding="utf-8")
    assert "conversation import _" not in source
