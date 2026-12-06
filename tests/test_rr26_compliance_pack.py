"""RR-26: the compliance pack's generated files match the code, and the pack makes no legal claims."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest

from app.channel import templates

ROOT = Path(__file__).resolve().parent.parent
PACK = ROOT / "docs" / "compliance"


def _load():
    spec = importlib.util.spec_from_file_location("compliance_pack", ROOT / "scripts" / "compliance_pack.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def pack():
    return _load()


def test_register_matches_the_code(pack):
    """The committed register is exactly what the generator makes from the code now."""
    assert (PACK / "template-register.md").read_text(encoding="utf-8") == pack.build_register()


def test_hinglish_file_matches_the_code(pack):
    assert (PACK / "hinglish-wording.md").read_text(encoding="utf-8") == pack.build_hinglish()


def test_every_template_is_registered_with_its_code_category(pack):
    text = pack.build_register()
    for name in templates.TEMPLATE_NAMES:
        assert f"## `{name}`" in text
        assert f"Meta category (intended): {templates.TEMPLATE_META[name]['category'].upper()}" in text


def test_wording_is_verbatim_from_code(pack):
    text = pack.build_register()
    assert templates.STOP_LINE in text
    for _, title in templates.REMINDER_BUTTONS:
        assert title in text


def test_a_drift_is_caught(pack, monkeypatch):
    before = pack.build_register()
    monkeypatch.setattr(templates, "STOP_LINE", "Reply STOP to stop.")
    assert pack.build_register() != before


def test_check_mode_reports_drift(pack, tmp_path):
    assert pack.check(PACK) == []
    (tmp_path / "template-register.md").write_text("old", encoding="utf-8")
    assert "template-register.md" in pack.check(tmp_path)


def test_hinglish_lines_are_marked_pending_review(pack):
    assert "pending native-speaker review" in pack.build_hinglish()


BRANCH_SENTENCES = (
    "ends tomorrow at midnight, on 25 Dec 2026",
    "ends today at midnight, on 25 Dec 2026",
    "The policy document is attached.",
    "If you renew within 90 days of the end date",
    "If you renew today",
    "in the next 87 days",
    # RR-169 utility countdown (replaces the old semicolon grace line on the lapsed path).
    "You have 87 days left to keep your 25% No Claim Bonus",
)


@pytest.mark.parametrize("sentence", BRANCH_SENTENCES)
def test_every_branch_of_the_wording_is_in_the_register(pack, sentence):
    assert sentence in pack.build_register()


def test_every_declared_case_is_shown(pack):
    text = pack.build_register()
    grace = pack._grace()
    for cases in (pack._cases(grace), pack._marketing_cases(grace)):
        for name, items in cases.items():
            for label, _ in items:
                assert f"**Case: {label}**" in text, (name, label)


def test_lapsed_sample_days_follow_the_engine(pack):
    """The engine gives grace minus days since expiry (app/engine/reminders.py); 3 days after, 90 -> 87."""
    assert pack._cases(90)["renewal_lapsed"][0][1] == {"days_left_for_bonus": 87}
    assert "in the next 60 days" not in pack.build_register()


def test_variables_are_found_from_the_code(pack):
    grace = pack._grace()
    default = pack.variables_of("renewal_lapsed", "utility", pack._cases(grace)["renewal_lapsed"])
    # RR-169: the countdown prints the percent and the days left.
    assert "No Claim Bonus percent (printed)" in default
    assert "days left to keep the bonus" in default
    marketing = pack.variables_of("renewal_first", "marketing", pack._marketing_cases(grace)["renewal_first"])
    assert "number of insurers on the panel" in marketing
    lapsed_m = pack.variables_of("renewal_lapsed", "marketing", pack._marketing_cases(grace)["renewal_lapsed"])
    assert "days left to keep the bonus" in lapsed_m
    assert "No Claim Bonus percent (printed)" in lapsed_m


def test_generator_ignores_the_operator_shell(pack, monkeypatch):
    before = pack.build_all()
    monkeypatch.setenv("RENEWALS_PARTNER_NAME", "Some Real Partner")
    monkeypatch.setenv("RENEWALS_NCB_GRACE_DAYS", "30")
    monkeypatch.setenv("RENEWALS_REMINDER_STYLE", "marketing")
    assert pack.build_all() == before
    import os

    assert os.environ["RENEWALS_PARTNER_NAME"] == "Some Real Partner"  # restored afterwards


FORBIDDEN = re.compile(r"\bcompliant\b|\bapproved\b|\bcompliance-approved\b", re.I)
COMMERCIAL = re.compile(
    r"\bfees?\b|\bpricing\b|\bsubscription\b|\bmark-?up\b|\bper (?:message|seat|month|year)\b|\brate card\b"
    r"|\binvoice\b|rate_inr|CATEGORY_RATE|per delivered|\bour price\b",
    re.I,
)
MONEY = re.compile(r"₹|\bRs\.?\s?\d|\bINR\s?\d")
GENERATED = ("template-register.md", "hinglish-wording.md")


def test_pack_makes_no_legal_claim_and_has_the_open_items_list():
    files = sorted(PACK.glob("*.md"))
    names = {p.name for p in files}
    assert {"README.md", "template-register.md", "assistant-wording-rules.md", "consent-and-opt-out.md",
            "data-handling.md", "open-items.md", "hinglish-wording.md"} <= names
    for path in files:
        match = FORBIDDEN.search(path.read_text(encoding="utf-8"))
        assert not match, (path.name, match and match.group(0))
    assert "Open items for an insurance professional and the customer's compliance team" in (PACK / "open-items.md").read_text(encoding="utf-8")


def test_pack_has_no_price_or_commercial_terms():
    for path in PACK.glob("*.md"):
        text = path.read_text(encoding="utf-8")
        assert not COMMERCIAL.search(text), (path.name, COMMERCIAL.search(text).group(0))
        if path.name not in GENERATED:  # generated files show the demo's synthetic sample amounts
            assert not MONEY.search(text), (path.name, MONEY.search(text).group(0))


def test_the_guards_catch_what_they_should():
    assert FORBIDDEN.search("IRDAI compliant") and FORBIDDEN.search("approved for production")
    assert COMMERCIAL.search("a platform fee of 5") and MONEY.search("₹500")


def test_person_followup_category_has_an_open_item():
    text = (PACK / "open-items.md").read_text(encoding="utf-8")
    assert "person_followup" in text


def test_panel_count_is_not_listed_where_it_is_not_printed(pack):
    """policy_issued only looks an insurer's display name up in the panel; it never prints the panel size."""
    grace = pack._grace()
    issued = pack.variables_of("policy_issued", "utility", pack._cases(grace)["policy_issued"])
    assert "number of insurers on the panel" not in issued
    assert "insurer display name (panel file)" in issued
    first = pack.variables_of("renewal_first", "marketing", pack._marketing_cases(grace)["renewal_first"])
    assert "number of insurers on the panel" in first
    assert "number of insurers on the panel" not in (PACK / "template-register.md").read_text(encoding="utf-8").split("## `policy_issued`")[1].split("## `payment_failed`")[0]
