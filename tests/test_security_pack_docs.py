"""RR-77: the security pack in docs/security exists, says what it must, and holds no secrets, prices or real names.

Docs only. These checks read Markdown files; they import no app code.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PACK = ROOT / "docs" / "security"

REQUIRED = {
    "README.md": [],
    "dpa-template.md": ["DRAFT", "legal review", "[BROKER NAME]", "[PROCESSOR NAME]"],
    "sub-processors.md": ["TBD", "Meta", "AI model provider", "Hosting"],
    "data-flow.md": ["```mermaid", "Owner", "Channel", "Engine", "AI", "Audit"],
    "incident-response.md": ["1-2 hours", "broker"],
    "vapt-plan.md": ["CERT-In-empanelled", "every 6 months"],
    "iso27001-plan.md": ["target", "not a commitment"],
    "vendor-questionnaire.md": ["Planned", "app/security.py", "app/audit.py"],
    "open-decisions.md": ["OPEN DECISION", "AI", "Hosting"],
}

KEY_PATTERNS = [
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{10,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----"),
    re.compile(r"\b(?:api[_-]?key|secret|password|token)\s*[:=]\s*['\"]?[A-Za-z0-9_\-]{16,}", re.I),
]
EMAIL = re.compile(r"[A-Za-z0-9._+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
MOBILE = re.compile(r"(?<!\d)(?:\+\s?91[\s-]?)?[6-9]\d{9}(?!\d)")
MONEY = re.compile(r"(?:₹|\bINR\b|\bRs\.?\s*\d|\$\s*\d|\bUSD\b|\bper month\b|\bper seat\b|\bsubscription fee\b)", re.I)
# Words that would make a legal claim read as settled fact, or a date read as a promise.
CLAIMS = re.compile(r"\b(?:we are (?:fully )?compliant|is (?:fully )?compliant with|certified to ISO|ISO 27001 certified|"
                    r"guarantee[sd]?|we will be certified by)\b", re.I)
# A few well-known audit and testing firm names that must not be named (placeholders only).
FIRMS = re.compile(r"\b(?:deloitte|kpmg|pwc|ernst|bsi group|tuv|bureau veritas|intertek|dnv)\b", re.I)


def pack_files() -> list[Path]:
    return sorted(PACK.rglob("*.md"))


@pytest.mark.parametrize("name", sorted(REQUIRED))
def test_required_file_exists_and_says_what_it_must(name):
    path = PACK / name
    assert path.is_file(), f"missing docs/security/{name}"
    text = path.read_text(encoding="utf-8")
    for phrase in REQUIRED[name]:
        assert phrase in text, f"docs/security/{name} must contain {phrase!r}"


def test_the_pack_is_markdown_only():
    assert PACK.is_dir()
    others = [p for p in PACK.rglob("*") if p.is_file() and p.suffix != ".md"]
    assert not others, f"docs/security holds non-Markdown files: {others}"


def test_no_secret_shaped_string_in_the_pack():
    for path in pack_files():
        text = path.read_text(encoding="utf-8")
        for pattern in KEY_PATTERNS:
            assert not pattern.search(text), f"{path.name}: secret-shaped text"


def test_no_real_email_or_phone_in_the_pack():
    for path in pack_files():
        text = path.read_text(encoding="utf-8")
        bad = [e for e in EMAIL.findall(text) if not e.lower().endswith("@example.com")]
        assert not bad, f"{path.name}: non-example email {bad}"
        assert not MOBILE.findall(text), f"{path.name}: phone-shaped number"


def test_no_pricing_in_the_pack():
    for path in pack_files():
        found = MONEY.search(path.read_text(encoding="utf-8"))
        assert not found, f"{path.name}: pricing-like text {found.group()!r}"


def test_no_legal_claim_stated_as_fact_and_no_real_firm_named():
    for path in pack_files():
        text = path.read_text(encoding="utf-8")
        claim = CLAIMS.search(text)
        assert not claim, f"{path.name}: claim stated as fact {claim.group()!r}"
        firm = FIRMS.search(text)
        assert not firm, f"{path.name}: real firm named {firm.group()!r}"


def test_iso_dates_are_targets_only():
    text = (PACK / "iso27001-plan.md").read_text(encoding="utf-8")
    for line in text.splitlines():
        if re.search(r"\b20\d\d\b|\bQ[1-4]\b|\bmonth\s*\d", line, re.I):
            assert "target" in line.lower() or "TBD" in line, f"date without 'target': {line!r}"


def test_questionnaire_cites_only_files_that_exist():
    text = (PACK / "vendor-questionnaire.md").read_text(encoding="utf-8")
    cited = set(re.findall(r"`((?:app|web|tests|docs|scripts)/[A-Za-z0-9_./-]+|Dockerfile|requirements\.txt)`", text))
    assert len(cited) >= 5
    missing = [c for c in cited if not (ROOT / c).exists()]
    assert not missing, f"questionnaire cites files that do not exist: {missing}"


def test_questionnaire_answers_are_only_in_place_or_planned():
    text = (PACK / "vendor-questionnaire.md").read_text(encoding="utf-8")
    rows = [r for r in text.splitlines() if r.startswith("| Q")]
    assert len(rows) >= 15
    for row in rows:
        cells = [c.strip() for c in row.strip("|").split("|")]
        assert cells[2] in {"In place", "Planned", "Partly in place", "TBD"}, row
        if cells[2] in {"In place", "Partly in place"}:
            assert "`" in cells[3], f"an 'in place' answer must cite a file: {row}"


def test_open_decisions_are_not_decided():
    text = (PACK / "open-decisions.md").read_text(encoding="utf-8")
    assert text.count("OPEN DECISION") >= 2
    assert not re.search(r"\b(?:Decided|Decision made|Chosen)\s*:", text)
