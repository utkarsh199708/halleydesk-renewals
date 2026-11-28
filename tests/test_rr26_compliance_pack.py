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


FORBIDDEN = re.compile(r"\b(?:is|are|be|fully|legally)\s+(?:compliant|approved)\b|\bapproved by\b", re.I)


def test_pack_makes_no_legal_claim_and_has_the_open_items_list():
    files = sorted(PACK.glob("*.md"))
    names = {p.name for p in files}
    assert {"README.md", "template-register.md", "assistant-wording-rules.md", "consent-and-opt-out.md",
            "data-handling.md", "open-items.md", "hinglish-wording.md"} <= names
    for path in files:
        assert not FORBIDDEN.search(path.read_text(encoding="utf-8")), path.name
    assert "Open items for an insurance professional and the customer's compliance team" in (PACK / "open-items.md").read_text(encoding="utf-8")


def test_pack_has_no_price_or_commercial_terms():
    for path in PACK.glob("*.md"):
        text = path.read_text(encoding="utf-8").lower()
        for word in ("per delivered message", "our price", "our fee", "rate_inr", "mark-up"):
            assert word not in text, (path.name, word)
