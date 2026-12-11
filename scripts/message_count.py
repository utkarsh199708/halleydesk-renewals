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


def saved_by_rr96(messages: list[dict[str, Any]]) -> dict[str, int]:
    """What RR-96 saved in one chat, read from what was sent, so the "before" needs no stored constant.

    ``combined``: each combined payment-and-policy message stood for two messages and two templates.
    ``long_text``: a plain text over 1,024 characters went out in at least ceil(length / 1,024) pieces before;
    the pieces beyond the first are counted (a lower bound, since a cut may fall short of the limit).
    """
    from app.channel.limits import MAX_BODY

    saved = {"combined": 0, "long_text": 0}
    for message in messages:
        if message["direction"] != "out":
            continue
        if message["category"] == "template":
            saved["combined"] += message["template_name"] == "payment_received_policy_issued"
        elif message["kind"] == "text":
            length = len(message["body"].get("text", ""))
            saved["long_text"] += max(0, -(-length // MAX_BODY) - 1)
    return saved


def messages_before(messages: list[dict[str, Any]]) -> tuple[int, int]:
    """``(all outbound, template messages)`` this chat would have had before RR-96."""
    counts = tally(messages)
    saved = saved_by_rr96(messages)
    return sum(counts.values()) + sum(saved.values()), billable(counts) + saved["combined"]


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

    return TestClient(create_app(), base_url="http://127.0.0.1")  # RR-336: the demo answers only this machine


def demo_journey() -> tuple[Counter[str], list[dict[str, Any]]]:
    """Run the fifteen steps of demo_check.py in this process and tally Rohan Mehta's chat."""
    import demo_check

    client = _client()

    class InProcessDemo(demo_check.Demo):
        def request(self, method, path, body=None, headers=None, timeout=30):  # type: ignore[override]
            response = client.request(method, path, content=body, headers=headers or {})
            return response.status_code, {k.lower(): v for k, v in response.headers.items()}, response.content

    journey = demo_check.Journey(InProcessDemo("http://127.0.0.1"), reset=True)
    for title, step in journey.steps():
        step()
    chat = journey.demo.json("GET", f"/api/sim/conversations/{journey.rohan_id}/messages")
    return tally(chat), chat


def golden_set() -> tuple[Counter[str], int, dict[str, int]] | None:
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
    saved = {"combined": 0, "long_text": 0}
    cases = loader.load_all()
    for case in cases:
        _fix_clock()
        run_case(driver, case)
        chat = driver.messages(driver.renewal_id)
        total += tally(chat)
        for key, number in saved_by_rr96(chat).items():
            saved[key] += number
    return total, len(cases), saved


def format_table(title: str, counts: Counter[str], conversations: int = 1) -> str:
    lines = [f"{title}", f"{'message':<38}{'count':>7}"]
    for label in sorted(counts):
        lines.append(f"{label:<38}{counts[label]:>7}")
    templates_sent = billable(counts)
    total = sum(counts.values())
    lines.append(f"{'all outbound messages':<38}{total:>7}")
    lines.append(f"{'template messages (always billed)':<38}{templates_sent:>7}")
    lines.append(f"{'session messages (billed after 1,000/month)':<38}{total - templates_sent:>7}")
    if conversations > 1:
        lines.append(f"{'per conversation (mean)':<38}{total / conversations:>7.2f}")
    return "\n".join(lines)


def measure(with_golden: bool) -> dict[str, Any]:
    """One full measurement: the demo journey and, when asked and present, the golden set."""
    _fix_clock()
    demo, chat = demo_journey()
    before_total, before_templates = messages_before(chat)
    result: dict[str, Any] = {
        "demo_journey": dict(demo), "demo_total": sum(demo.values()), "demo_billable": billable(demo),
        "demo_all_outbound_before_rr96": before_total, "demo_templates_before_rr96": before_templates,
        "demo_saved_messages": before_total - sum(demo.values()),
        "demo_saved_templates": before_templates - billable(demo), "demo_saved_by": saved_by_rr96(chat),
        "_demo_counts": demo,
    }
    if with_golden:
        found = golden_set()
        if found is None:
            result["golden"] = None
        else:
            counts, cases, saved = found
            total, templates_sent = sum(counts.values()), billable(counts)
            result["golden"] = {
                "conversations": cases, "counts": dict(counts), "total": total, "billable": templates_sent,
                "saved_by": saved, "total_before": total + sum(saved.values()),
                "templates_before": templates_sent + saved["combined"],
                "saved_messages": sum(saved.values()), "saved_templates": saved["combined"],
            }
            result["_golden_counts"] = counts
    return result


def render(result: dict[str, Any]) -> str:
    sections = [format_table("Demo journey (Rohan Mehta, 15 steps of demo_check.py)", result["_demo_counts"])]
    if "golden" in result:
        if result["golden"] is None:
            sections.append("Golden set: tests/golden is not in this checkout, so nothing was counted.")
        else:
            sections.append(format_table(
                f"Golden set ({result['golden']['conversations']} conversations)",
                result["_golden_counts"], result["golden"]["conversations"]))
    return "\n\n".join(sections)


def summary(result: dict[str, Any]) -> str:
    """The saving against before RR-96, rebuilt from what the run sent: all outbound messages / template messages."""
    lines = ["Saving against before RR-96 (all outbound messages / template messages; the baseline is rebuilt from the run):"]
    lines.append(
        f"  demo journey: {result['demo_all_outbound_before_rr96']} / {result['demo_templates_before_rr96']} before, "
        f"{result['demo_total']} / {result['demo_billable']} now, "
        f"saved {result['demo_saved_messages']} / {result['demo_saved_templates']}"
    )
    golden = result.get("golden")
    if golden:
        lines.append(
            f"  golden set: {golden['total_before']} / {golden['templates_before']} before, "
            f"{golden['total']} / {golden['billable']} now, saved {golden['saved_messages']} / {golden['saved_templates']}"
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
        result = measure(args.golden)
    if args.json:
        print(json.dumps({k: v for k, v in result.items() if not k.startswith("_")}, indent=2, sort_keys=True))
    else:
        print("\n\n".join([render(result), summary(result)]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
