#!/usr/bin/env python3
"""Regenerate the generated files of the compliance pack from the code (read-only on the code).

    python scripts/compliance_pack.py            write docs/compliance/template-register.md and hinglish-wording.md
    python scripts/compliance_pack.py --check    exit 1 if a committed file differs from what the code gives now

The wording is rendered by ``app.channel.templates.render`` for a synthetic renewal, never retyped, so the pack
cannot drift: tests/test_rr26_compliance_pack.py fails when it does. Nothing here is a legal opinion.
"""

from __future__ import annotations

import os
import sys
from contextlib import contextmanager
from datetime import date
from typing import Any
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.channel import templates  # noqa: E402

PACK_DIR = ROOT / "docs" / "compliance"
GENERATED = ("template-register.md", "hinglish-wording.md")

# Synthetic renewal (Rohan Mehta, the demo partner). Dates are fixed so the output is stable.
_ROW = {
    "owner_first_name": "Rohan",
    "record": {
        "policy": {"expiry_date": "2026-12-25", "insurer_code": "HDFC_ERGO", "ncb_percent": 25, "premium_total": 15260},
        "vehicle": {"make": "Tata", "model": "Nexon", "registration_number": "DL3CAB1234"},
        "dealer": {"dealer_name": "Demo Motors Dwarka (sample dealer)"},
    },
}
LAPSE_DAYS = 3  # step 5 of the schedule: 3 days after the end date
SAMPLE_PARTNER = "Demo Motors Insurance Broking"

TRIGGER = {
    "renewal_first": "Step 1 of the schedule, 30 days before the end date",
    "renewal_followup": "Step 2, 15 days before",
    "renewal_last_week": "Steps 3 and 4, 7 days and 1 day before",
    "renewal_lapsed": "Step 5, 3 days after the end date",
    "payment_received": "The payment provider confirms payment",
    "policy_issued": "The policy is issued (the demo flow attaches the PDF)",
    "payment_received_policy_issued": "The payment is confirmed and the policy is issued in the same minute (RR-96)",
    "payment_failed": "The payment provider reports a failure",
    "person_followup": "A person replies from the console and the 24-hour window is closed",
    "payment_received_no_policy": "The payment provider confirms a payment for a renewal that was closed first (RR-104)",
    "payment_received_hold_ended": "The payment provider confirms a payment after its price hold ended (RR-105)",
    "section_ii_offer": "RR-168 Section II add-on campaign: mid-term occupant/pillion offer to a third-party-only customer",
}
REASONING = {
    "utility": "Written as a factual notice about the owner's existing policy or transaction: no prices, offers, "
               "urgency or request to buy (PRD 4.3; `tests/test_rr94_utility_wording.py` checks the banned phrases).",
    "marketing": "Promotional wording (prices from several insurers, an offer to help compare).",
}
# Per-template override when the category-level REASONING would misstate the copy (RR-168).
TEMPLATE_REASONING = {
    "section_ii_offer": (
        "Mid-term Section II add-on for an existing third-party policy: states the issuing insurer's "
        "premium and asks the owner to reply YES / tap Yes to request the endorsement. Intended "
        "MARKETING until Meta assigns a category on submit (see `open-items.md`)."
    ),
}


def _cases(grace: int) -> dict[str, list[tuple[str, dict]]]:
    """Every branch of every template's wording: (label, params). Each label is shown in the register."""
    return {
        "renewal_first": [("30 days before", {"days_left": 30}), ("1 day before", {"days_left": 1})],
        "renewal_followup": [("15 days before", {"days_left": 15})],
        "renewal_last_week": [
            ("7 days before", {"days_left": 7}),
            ("1 day before", {"days_left": 1}),
            ("on the end date (0 days)", {"days_left": 0}),
            ("7 days before, No Claim Bonus already lost", {"days_left": 7, "ncb_percent": 0, "ncb_already_lost": True}),
            ("7 days before, bonus can still be kept (countdown with rupee value)",
             {"days_left": 7, "ncb_percent": 25, "days_left_for_bonus": 12, "ncb_rupees_at_stake": 3500}),
            ("7 days before, bonus can still be kept (countdown, no rupee value)",
             {"days_left": 7, "ncb_percent": 25, "days_left_for_bonus": 12, "ncb_rupees_at_stake": 0}),
        ],
        "renewal_lapsed": [
            (f"{LAPSE_DAYS} days after, with a No Claim Bonus on record", {"days_left_for_bonus": grace - LAPSE_DAYS}),
            (f"{LAPSE_DAYS} days after, no No Claim Bonus on record", {"ncb_percent": 0}),
        ],
        "payment_received": [("payment confirmed", {"amount": 15260, "provider_ref": templates.SAMPLE_PROVIDER_REF})],
        "policy_issued": [
            ("without a document", {}),
            ("with the policy document attached", {"document_url": "https://example.com/doc/sample.pdf"}),
            ("with the policy document attached and the qualified person named (RR-138)", {
                "document_url": "https://example.com/doc/sample.pdf",
                "person_line": "Qualified person (POSP): Priya Sample (sample POSP), ID POSP-DEMO-0001",
            }),
        ],
        "payment_received_policy_issued": [
            ("with the policy document attached", {
                "amount": 15260, "provider_ref": templates.SAMPLE_PROVIDER_REF,
                "document_url": "https://example.com/doc/sample.pdf",
            }),
            ("with the policy document attached and the qualified person named (RR-138)", {
                "amount": 15260, "provider_ref": templates.SAMPLE_PROVIDER_REF,
                "document_url": "https://example.com/doc/sample.pdf",
                "person_line": "Qualified person (POSP): Priya Sample (sample POSP), ID POSP-DEMO-0001",
            }),
        ],
        "payment_failed": [("payment failed", {"pay_url": "https://example.com/pay/sample"})],
        "person_followup": [("a person has an update", {})],
        "payment_received_no_policy": [
            ("payment confirmed after closing", {"amount": 15260, "provider_ref": templates.SAMPLE_PROVIDER_REF})],
        "payment_received_hold_ended": [
            ("payment confirmed after the hold", {"amount": 15260, "provider_ref": templates.SAMPLE_PROVIDER_REF})],
        "section_ii_offer": [
            (
                "occupant cover with insurer premium",
                {"cover_label": "occupant cover", "premium_inr": 775, "insurer_name": "Tata AIG"},
            ),
            (
                "pillion cover with insurer premium",
                {"cover_label": "pillion cover", "premium_inr": 360, "insurer_name": "HDFC ERGO"},
            ),
        ],
    }


def _marketing_cases(grace: int) -> dict[str, list[tuple[str, dict]]]:
    cases = {name: list(items) for name, items in _cases(grace).items() if name in templates._MARKETING_REGISTRY}
    cases["renewal_lapsed"] = [
        (f"{LAPSE_DAYS} days after, days left to keep the bonus given", {"days_left_for_bonus": grace - LAPSE_DAYS}),
        ("the last day to keep the bonus", {"days_left_for_bonus": 0}),
        ("days left not given (falls back to the grace period)", {}),
        ("no No Claim Bonus on record", {"ncb_percent": 0}),
    ]
    cases["renewal_last_week"] = cases["renewal_last_week"][:2]
    cases["renewal_first"] = cases["renewal_first"][:1]
    return cases


@contextmanager
def _env(**overrides: str):
    """Run with no RENEWALS_* setting from the operator's shell (as tests/conftest.py does), then restore it."""
    saved = {k: v for k, v in os.environ.items() if k.startswith("RENEWALS_")}
    for key in saved:
        del os.environ[key]
    os.environ.update(overrides)
    try:
        yield
    finally:
        for key in [k for k in os.environ if k.startswith("RENEWALS_")]:
            del os.environ[key]
        os.environ.update(saved)


def _grace() -> int:
    with _env():
        return templates.get_settings().ncb_grace_days


def _quote(text: str) -> str:
    return "\n".join(f"> {line}" if line else ">" for line in text.splitlines())


def _row(**changes):
    import copy

    row = copy.deepcopy(_ROW)
    record = row["record"]
    for key, value in changes.items():
        if key == "owner_first_name":
            row[key] = value
        else:
            section, field = key.split(".")
            record[section][field] = value
    return row


def _render(name: str, style: str, params: dict, row=None, **env):
    with _env(RENEWALS_REMINDER_STYLE=style, **env):
        return templates.render(name, row or _ROW, **params)


def _signature(message) -> tuple:
    return (message.text, tuple((b.id, b.title) for b in message.buttons), message.link_title, message.link_url,
            message.document_name, message.document_url)


def variables_of(name: str, style: str, cases: list[tuple[str, dict]]) -> list[str]:
    """The inputs the wording depends on, found by changing each one and watching the output (not typed by hand)."""
    probes: list[tuple[str, Any]] = [
        ("first name", dict(row=_row(owner_first_name="Probe"))),
        ("vehicle make", dict(row=_row(**{"vehicle.make": "Probe"}))),
        ("vehicle model", dict(row=_row(**{"vehicle.model": "Probe"}))),
        ("registration number (masked)", dict(row=_row(**{"vehicle.registration_number": "MH12XY9876"}))),
        ("policy end date", dict(row=_row(**{"policy.expiry_date": "2027-01-10"}))),
        ("dealer name", dict(row=_row(**{"dealer.dealer_name": "Probe Dealer"}))),
        ("insurer (from the record)", dict(row=_row(**{"policy.insurer_code": "NEW_INDIA"}))),
        ("partner name (setting)", dict(env={"RENEWALS_PARTNER_NAME": "Probe Partner"})),
        ("No Claim Bonus grace days (setting)", dict(env={"RENEWALS_NCB_GRACE_DAYS": "45"})),
        ("number of insurers on the panel", dict(panel="count")),
        ("insurer display name (panel file)", dict(panel="name")),
        ("days left", dict(params={"days_left": 12})),
        ("days left to keep the bonus", dict(params={"days_left_for_bonus": 33})),
        ("grace days", dict(params={"grace_days": 33})),
        ("amount", dict(params={"amount": 99999})),
        ("payment reference", dict(params={"provider_ref": "PROBE-REF"})),
        ("insurer name", dict(params={"insurer": "Probe Insurer"})),
        # RR-168 Section II offer params (distinct from the transactional insurer/amount keys).
        ("Section II insurer display name", dict(params={"insurer_name": "Probe Section II Insurer"})),
        ("Section II cover label", dict(params={"cover_label": "Probe cover label"})),
        ("Section II insurer premium", dict(params={"premium_inr": 4242})),
        ("policy number", dict(params={"policy_number": "PROBE-NUMBER"})),
        ("policy period start", dict(params={"period_start": date(2030, 1, 1)})),
        ("policy period end", dict(params={"period_end": date(2031, 1, 1)})),
        ("qualified person line", dict(params={"person_line": "Qualified person (POSP): Probe Person, ID PROBE-0001"})),
        ("policy document link", dict(params={"document_url": "https://example.com/probe.pdf"})),
        ("document file name", dict(params={"document_url": "https://example.com/probe.pdf", "document_name": "probe.pdf"})),
        ("payment link", dict(params={"pay_url": "https://example.com/probe"})),
        ("payment link title", dict(params={"link_title": "Probe title"})),
    ]
    found: list[str] = []
    for label, probe in probes:
        for _, params in cases:
            base = _signature(_render(name, style, params))
            changed_params = {**params, **probe.get("params", {})}
            if probe.get("panel"):
                original = templates._panel
                real = original()
                if probe["panel"] == "count":  # one more insurer, the existing names unchanged
                    changed = {**real, "PROBE_CODE": "Probe Insurer"}
                else:  # same size, only the display name of the record's insurer changes
                    changed = {**real, _row()["record"]["policy"]["insurer_code"]: "Probe Display Name"}
                templates._panel = lambda: changed
                try:
                    other = _signature(_render(name, style, params))
                finally:
                    templates._panel = original
            else:
                other = _signature(_render(name, style, changed_params, row=probe.get("row"), **probe.get("env", {})))
            if other != base:
                found.append(label)
                break
    # The No Claim Bonus percent: say whether it is printed or only decides whether a line appears.
    for _, params in cases:
        printed = _signature(_render(name, style, params, row=_row(**{"policy.ncb_percent": 40})))
        none = _signature(_render(name, style, params, row=_row(**{"policy.ncb_percent": 0})))
        base = _signature(_render(name, style, params))
        if printed != base:
            found.append("No Claim Bonus percent (printed)")
            break
        if none != base and "ncb_percent" not in params:
            found.append("No Claim Bonus percent (only decides whether the No Claim Bonus line appears; the number is not printed)")
            break
    return found


def _wording_block(message) -> list[str]:
    lines = [_quote(message.text), ""]
    if message.buttons:
        lines += ["Buttons: " + " · ".join(f"**{b.title}** (`{b.id}`)" for b in message.buttons), ""]
    if message.link_title:
        lines += [f"Link button: **{message.link_title}**", ""]
    if message.document_name:
        lines += [f"Document attached: `{message.document_name}`", ""]
    return lines


def build_register() -> str:
    grace = _grace()
    default_cases = _cases(grace)
    marketing_cases = _marketing_cases(grace)
    out = [
        "# Template register",
        "",
        "<!-- GENERATED by scripts/compliance_pack.py from app/channel/templates.py. Do not edit by hand. -->",
        "",
        "Generated from the code. The wording below is rendered by the code for a synthetic renewal "
        f"(Rohan Mehta, Tata Nexon, partner {SAMPLE_PARTNER}, 25 Dec 2026, default settings), once for every branch "
        "of every template, so it cannot drift. Variables are found by changing each input and watching the "
        "wording, not typed by hand. The Meta category is the one the code **intends**; Meta assigns the real "
        "category when a template is submitted, and nobody on this project has confirmed what it will be "
        "(see `open-items.md`).",
        "",
        f"Fixed line on every reminder: `{templates.STOP_LINE}`",
        "",
        "| Template | Intended Meta category | Variants |",
        "|---|---|---|",
    ]
    for name in templates.TEMPLATE_NAMES:
        variants = "default, and a marketing variant behind `RENEWALS_REMINDER_STYLE=marketing`" \
            if name in templates._MARKETING_REGISTRY else "one wording"
        out.append(f"| `{name}` | {templates.TEMPLATE_META[name]['category'].upper()} | {variants} |")
    out.append("")
    for name in templates.TEMPLATE_NAMES:
        category = templates.TEMPLATE_META[name]["category"]
        out += [
            f"## `{name}`",
            "",
            f"- Meta category (intended): {category.upper()}",
            f"- Why: {TEMPLATE_REASONING.get(name) or REASONING[category]}",
            f"- Sent when: {TRIGGER[name]}",
            "- Variables: " + "; ".join(variables_of(name, "utility", default_cases[name])),
            "- Language: English only in the template. Hinglish is not used in templates.",
            "",
            "Owner-facing wording (default style), one block for each branch:",
            "",
        ]
        for label, params in default_cases[name]:
            out += [f"**Case: {label}**", ""]
            out += _wording_block(_render(name, "utility", params))
        if name in templates._MARKETING_REGISTRY:
            out += [
                "Marketing variant (intended category MARKETING; not the default). "
                "Variables of this variant: " + "; ".join(variables_of(name, "marketing", marketing_cases[name])) + ".",
                "",
            ]
            for label, params in marketing_cases[name]:
                out += [f"**Case: {label}**", ""]
                out += _wording_block(_render(name, "marketing", params))
    return "\n".join(out).rstrip() + "\n"


def build_hinglish() -> str:
    from app.engine import cards, cards_more

    cards_more.register()  # idempotent: puts the English and Hinglish tables in cards.STRINGS
    english_table = cards.STRINGS["en"]

    out = [
        "# Hinglish wording (pending native-speaker review)",
        "",
        "<!-- GENERATED by scripts/compliance_pack.py from app/engine/cards_more.py. Do not edit by hand. -->",
        "",
        "Every line below is **pending native-speaker review**. Nobody has confirmed the wording reads naturally or "
        "says the same thing as the English. These are fixed card and button strings (Roman script), not templates "
        "sent to Meta. Placeholders in braces are filled by code.",
        "",
        "The lines the table leaves out on purpose (they stay in English in every language): "
        + ", ".join(f"`{key}`" for key in cards_more.KEPT_IN_ENGLISH) + ".",
        "",
        "| Key | English | Hinglish (pending native-speaker review) |",
        "|---|---|---|",
    ]
    for key in sorted(cards_more.HINGLISH_TABLE):
        english = english_table.get(key, "")
        out.append(f"| `{key}` | {_cell(english)} | {_cell(cards_more.HINGLISH_TABLE[key])} |")
    return "\n".join(out) + "\n"


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def build_all() -> dict[str, str]:
    return {"template-register.md": build_register(), "hinglish-wording.md": build_hinglish()}


def check(directory: Path = PACK_DIR) -> list[str]:
    """Names of generated files that are missing or differ from the code."""
    stale = []
    for name, text in build_all().items():
        path = directory / name
        if not path.exists() or path.read_text(encoding="utf-8") != text:
            stale.append(name)
    return stale


def main(argv: list[str]) -> int:
    if "--check" in argv:
        stale = check()
        for name in stale:
            print(f"out of date: docs/compliance/{name} (run scripts/compliance_pack.py)")
        return 1 if stale else 0
    PACK_DIR.mkdir(parents=True, exist_ok=True)
    for name, text in build_all().items():
        (PACK_DIR / name).write_text(text, encoding="utf-8")
        print(f"wrote docs/compliance/{name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
