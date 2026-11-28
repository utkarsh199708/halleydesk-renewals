"""Count the messages sent to the owner, by category, for the demo journey and the golden set (RR-96).

    python scripts/message_count.py                 # the demo journey of scripts/demo_check.py
    python scripts/message_count.py --golden        # also every conversation of tests/golden, if that folder exists
    python scripts/message_count.py --json          # the numbers as JSON, for a before/after comparison

It runs in this process: a temporary database, the clock held at the test time, the simulated
assistant, no network and no key. The demo journey is the fifteen steps of ``demo_check.py``, run
through the web app's own test client, so what is counted is what the owner's phone would show.

Each outbound message is counted once in the table of its kind: a template (named, with the
intended WhatsApp category and the list rate of ``app.channel.templates``) or a session message
(sent inside the 24-hour window: text, buttons, list, link button). A bubble is one message.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))


def _prepare_environment(workdir: str) -> None:
    """Default settings, no key, no network, a database under ``workdir``."""
    for name in list(os.environ):
        if name.startswith("RENEWALS_") or name in ("ANTHROPIC_API_KEY", "PORT"):
            del os.environ[name]
    os.environ["RENEWALS_DB_PATH"] = str(Path(workdir) / "var" / "renewals.db")


def _fix_clock() -> None:
    from datetime import datetime

    from app import clock

    clock.set_fixed(datetime(2026, 11, 25, 10, 0, 0, tzinfo=clock.IST))


def tally(messages: list[dict[str, Any]]) -> Counter[str]:
    """Outbound messages by row label: ``template:<name>`` or ``session:<kind>``."""
    counts: Counter[str] = Counter()
    for message in messages:
        if message["direction"] != "out":
            continue
        if message["category"] == "template":
            counts[f"template:{message['template_name']}"] += 1
        else:
            counts[f"session:{message['kind']}"] += 1
    return counts


def answer_card_pairs(messages: list[dict[str, Any]]) -> tuple[int, int]:
    """``(pairs, fitting)``: an assistant answer directly followed by a card of the system, and how many of
    those would fit one interactive message (1,024 characters). These are the pairs ``send.lead_with`` can merge."""
    from app.channel.limits import MAX_BODY

    pairs = fitting = 0
    for first, second in zip(messages, messages[1:]):  # next to each other: nothing from the owner in between
        if first["direction"] != "out" or second["direction"] != "out":
            continue
        if first["kind"] != "text" or first["answered_by"] not in ("model", "simulated"):
            continue
        if second["kind"] not in ("list", "buttons", "link_button") or second["answered_by"] != "system":
            continue
        pairs += 1
        fitting += len(first["body"].get("text", "")) + 1 + len(second["body"].get("text", "")) <= MAX_BODY
    return pairs, fitting


def saved_by_rr96(messages: list[dict[str, Any]]) -> dict[str, int]:
    """What RR-96 saved in one chat, read from what was sent, so the "before" needs no stored constant.

    ``combined``: each combined payment-and-policy message stood for two messages and two templates.
    ``merged_answers``: a list, buttons or link message written by the assistant is an answer folded into its
    card (a card of the system never carries an assistant's label), one message that used to be two.
    ``long_text``: a plain text over 1,024 characters went out in at least ceil(length / 1,024) pieces before;
    the pieces beyond the first are counted (a lower bound, since a cut may fall short of the limit).
    """
    from app.channel.limits import MAX_BODY

    saved = {"combined": 0, "merged_answers": 0, "long_text": 0}
    for message in messages:
        if message["direction"] != "out":
            continue
        if message["category"] == "template":
            saved["combined"] += message["template_name"] == "payment_received_policy_issued"
        elif message["kind"] in ("list", "buttons", "link_button") and message["answered_by"] in ("model", "simulated"):
            saved["merged_answers"] += 1
        elif message["kind"] == "text":
            length = len(message["body"].get("text", ""))
            saved["long_text"] += max(0, -(-length // MAX_BODY) - 1)
    return saved


def messages_before(messages: list[dict[str, Any]]) -> tuple[int, int]:
    """``(all outbound, template messages)`` this chat would have had before RR-96."""
    counts = tally(messages)
    saved = saved_by_rr96(messages)
    extra = sum(saved.values())
    return sum(counts.values()) + extra, billable(counts) + saved["combined"]


def billable(counts: Counter[str]) -> int:
    """Messages that carry a WhatsApp charge once the free tier is used: templates that are not 'service'."""
    from app.channel import templates

    total = 0
    for label, number in counts.items():
        if label.startswith("template:"):
            name = label.split(":", 1)[1]
            total += number if name in templates.TEMPLATE_META and templates.rate_for(name) > 0 else 0
    return total


def _client() -> Any:
    from fastapi.testclient import TestClient

    from app.main import create_app

    return TestClient(create_app())


def demo_journey() -> tuple[Counter[str], list[dict[str, Any]]]:
    """Run the fifteen steps of demo_check.py in this process and tally Rohan Mehta's chat."""
    import demo_check

    client = _client()

    class InProcessDemo(demo_check.Demo):
        def request(self, method, path, body=None, headers=None, timeout=30):  # type: ignore[override]
            response = client.request(method, path, content=body, headers=headers or {})
            return response.status_code, {k.lower(): v for k, v in response.headers.items()}, response.content

    journey = demo_check.Journey(InProcessDemo("http://testserver"), reset=True)
    for title, step in journey.steps():
        step()
    chat = journey.demo.json("GET", f"/api/sim/conversations/{journey.rohan_id}/messages")
    return tally(chat), chat


def golden_set() -> tuple[Counter[str], int, tuple[int, int], dict[str, int]] | None:
    """Tally every conversation of tests/golden, or None when that folder is not in this checkout."""
    folder = ROOT / "tests" / "golden"
    if not (folder / "runner.py").exists():
        return None
    sys.path.insert(0, str(ROOT / "tests"))
    from golden import loader
    from golden.runner import Driver, run_case

    client = _client()
    driver = Driver(client)
    total: Counter[str] = Counter()
    pairs = [0, 0]
    saved = {"combined": 0, "merged_answers": 0, "long_text": 0}
    cases = loader.load_all()
    for case in cases:
        _fix_clock()
        run_case(driver, case)
        chat = driver.messages(driver.renewal_id)
        total += tally(chat)
        found = answer_card_pairs(chat)
        pairs[0] += found[0]
        pairs[1] += found[1]
        for key, number in saved_by_rr96(chat).items():
            saved[key] += number
    return total, len(cases), (pairs[0], pairs[1]), saved


def format_table(title: str, counts: Counter[str], conversations: int = 1, pairs: tuple[int, int] | None = None) -> str:
    lines = [f"{title}", f"{'message':<38}{'count':>7}"]
    for label in sorted(counts):
        lines.append(f"{label:<38}{counts[label]:>7}")
    templates_sent = billable(counts)
    total = sum(counts.values())
    lines.append(f"{'all outbound messages':<38}{total:>7}")
    lines.append(f"{'template messages (always billed)':<38}{templates_sent:>7}")
    lines.append(f"{'session messages (billed after 1,000/month)':<38}{total - templates_sent:>7}")
    if pairs is not None:
        lines.append(f"{'answer + card pairs / fitting one':<38}{pairs[0]:>3} / {pairs[1]}")
    if conversations > 1:
        lines.append(f"{'per conversation (mean)':<38}{total / conversations:>7.2f}")
    return "\n".join(lines)


def measure(with_golden: bool) -> dict[str, Any]:
    """One full measurement with the current value of RENEWALS_MERGE_ANSWER_CARD."""
    _fix_clock()
    demo, chat = demo_journey()
    pairs = answer_card_pairs(chat)
    result: dict[str, Any] = {
        "demo_journey": dict(demo), "demo_total": sum(demo.values()), "demo_billable": billable(demo),
        "demo_answer_card_pairs": list(pairs), "_demo_counts": demo, "_demo_pairs": pairs,
    }
    before_total, before_templates = messages_before(chat)
    result.update(
        demo_all_outbound_before_rr96=before_total, demo_templates_before_rr96=before_templates,
        demo_saved_messages=before_total - result["demo_total"], demo_saved_templates=before_templates - result["demo_billable"],
        demo_saved_by=saved_by_rr96(chat),
    )
    if with_golden:
        found = golden_set()
        if found is None:
            result["golden"] = None
        else:
            counts, cases, golden_pairs, golden_saved = found
            total, templates_sent = sum(counts.values()), billable(counts)
            result["golden"] = {
                "conversations": cases, "counts": dict(counts), "total": total,
                "billable": templates_sent, "answer_card_pairs": list(golden_pairs), "saved_by": golden_saved,
                "total_before": total + sum(golden_saved.values()),
                "templates_before": templates_sent + golden_saved["combined"],
                "saved_messages": sum(golden_saved.values()), "saved_templates": golden_saved["combined"],
            }
            result["_golden_counts"], result["_golden_pairs"] = counts, golden_pairs
    return result


def render(result: dict[str, Any], flag: str) -> str:
    sections = [format_table(f"Demo journey (Rohan Mehta, 15 steps of demo_check.py), RENEWALS_MERGE_ANSWER_CARD {flag}",
                             result["_demo_counts"], pairs=result["_demo_pairs"])]
    if "golden" in result:
        if result["golden"] is None:
            sections.append("Golden set: tests/golden is not in this checkout, so nothing was counted.")
        else:
            sections.append(format_table(
                f"Golden set ({result['golden']['conversations']} conversations), RENEWALS_MERGE_ANSWER_CARD {flag}",
                result["_golden_counts"], result["golden"]["conversations"], result["_golden_pairs"]))
    return "\n\n".join(sections)


def _public(result: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in result.items() if not key.startswith("_")}


def summary(off: dict[str, Any], on: dict[str, Any]) -> str:
    """The saving against before RR-96, rebuilt from what each run sent: all outbound messages / template messages."""
    lines = ["Saving against before RR-96 (all outbound messages / template messages; the baseline is rebuilt from the run):"]
    lines.append(
        f"  demo journey ({off['demo_all_outbound_before_rr96']} / {off['demo_templates_before_rr96']} before): "
        f"flag off {off['demo_saved_messages']} / {off['demo_saved_templates']}, "
        f"flag on {on['demo_saved_messages']} / {on['demo_saved_templates']}"
    )
    if off.get("golden") and on.get("golden"):
        g_off, g_on = off["golden"], on["golden"]
        lines.append(
            f"  golden set ({g_off['total_before']} / {g_off['templates_before']} before): "
            f"flag off {g_off['saved_messages']} / {g_off['saved_templates']}, "
            f"flag on {g_on['saved_messages']} / {g_on['saved_templates']}"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Count outbound messages for the demo journey and the golden set.")
    parser.add_argument("--golden", action="store_true", help="also count the golden set, when tests/golden exists")
    parser.add_argument("--json", action="store_true", help="print JSON instead of tables")
    args = parser.parse_args(argv)

    # ignore_cleanup_errors: on Windows an open SQLite file cannot be deleted while a connection still holds it.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as workdir:
        _prepare_environment(workdir)
        off = measure(args.golden)  # the product as it ships: the flag is off
        os.environ["RENEWALS_MERGE_ANSWER_CARD"] = "1"
        try:
            on = measure(args.golden)
        finally:
            del os.environ["RENEWALS_MERGE_ANSWER_CARD"]
    if args.json:
        print(json.dumps({**_public(off), "merge_answer_card_on": _public(on)}, indent=2, sort_keys=True))
    else:
        print("\n\n".join([render(off, "off"), render(on, "on"), summary(off, on)]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
