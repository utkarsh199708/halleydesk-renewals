"""RR-77: the security pack in docs/security exists, says what it must, and holds no secrets, prices or real names.

Docs only. These checks read Markdown files and, for citations, the cited Python source as text; they import no app code.
Each check is a function over text, and each has a test that plants a bad case and sees the check catch it.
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
# A 10-digit Indian mobile, optionally with +91, with optional single spaces or hyphens between digits.
MOBILE = re.compile(r"(?<![\d+])(?:\+\s?91[\s-]?)?[6-9](?:[\s-]?\d){9}(?![\d])")
MONEY = re.compile(r"(?:₹|\bINR\b|\bRs\.?\s*\d|\$\s*\d|\bUSD\b|\bper month\b|\bper seat\b|\bsubscription fee\b)", re.I)
# Words that would make a legal claim read as settled fact, or a date read as a promise.
CLAIMS = re.compile(r"\b(?:we are (?:fully )?compliant|is (?:fully )?compliant with|certified to ISO|"
                    r"ISO(?:/IEC)?\s*27001(?::\d{4})?[\s-]certified|guarantee[sd]?|we will be certified by)\b", re.I)
# A few well-known audit and testing firm names that must not be named (placeholders only).
FIRMS = re.compile(r"\b(?:deloitte|kpmg|pwc|ernst|bsi group|tuv|bureau veritas|intertek|dnv)\b", re.I)
# What counts as a date in the ISO plan: a year, a quarter, "month N", or the plan's own "M0 + N".
DATE = re.compile(r"\b20\d\d\b|\bQ[1-4]\b|\bmonth\s*\d|\bM0\s*\+\s*\d", re.I)

ANSWERS = {"In place", "Planned", "Partly in place", "TBD"}
BACKTICK = re.compile(r"`([^`]+)`")
IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def pack_files() -> list[Path]:
    return sorted(PACK.rglob("*.md"))


# ------------------------------------------------------------------------------------------------- checks over text

def text_problems(text: str) -> list[str]:
    """Secrets, non-example emails, phone numbers, pricing, legal claims and firm names found in ``text``."""
    problems = [f"secret-shaped {p.pattern}" for p in KEY_PATTERNS if p.search(text)]
    problems += [f"email {e}" for e in EMAIL.findall(text) if not e.lower().endswith("@example.com")]
    problems += [f"phone {m.group()!r}" for m in MOBILE.finditer(text)]
    problems += [f"pricing {m.group()!r}" for m in MONEY.finditer(text)]
    problems += [f"claim {m.group()!r}" for m in CLAIMS.finditer(text)]
    problems += [f"firm {m.group()!r}" for m in FIRMS.finditer(text)]
    return problems


def resolve(cited: str) -> Path | None:
    """The file or folder a backticked citation names, from the repository root or this folder; None if neither."""
    for base in (ROOT, PACK):
        if (base / cited).exists():
            return base / cited
    return None


def looks_like_path(cited: str) -> bool:
    return "/" in cited or cited in {"Dockerfile"} or bool(re.match(r"^[\w.-]+\.(?:py|md|txt|json)$", cited))


def questionnaire_row_problems(row: str) -> list[str]:
    """One '| Qnn | question | answer | detail |' row: answer value, cited paths exist, cited names are defined there.

    Each cited name is checked against its own file from the row: the file cited just before it, or, when the name
    comes first, the file cited just after it. A row that swaps a file and a name pair is caught.
    """
    cells = [c.strip() for c in row.strip().strip("|").split("|")]
    if len(cells) != 4:
        return [f"row does not have 4 cells: {row}"]
    answer, detail = cells[2], cells[3]
    problems = [] if answer in ANSWERS else [f"answer {answer!r} is not one of {sorted(ANSWERS)}"]
    cited = BACKTICK.findall(detail)
    paths = [c for c in cited if looks_like_path(c)]
    names = [c for c in cited if IDENT.match(c) and not looks_like_path(c)]
    others = [c for c in cited if c not in paths and c not in names]
    problems += [f"backticked text is neither a path nor a name: {c!r}" for c in others]
    resolved = {}
    existing = []
    for path in paths:
        found = resolve(path)
        if found is None:
            problems.append(f"cited path does not exist: {path}")
        else:
            existing.append(found)
        resolved[path] = found
    if answer in {"In place", "Partly in place"} and not existing:
        problems.append("an 'in place' answer must cite at least one file that exists")
    for idx, token in enumerate(cited):
        if token not in names:
            continue
        file = next((resolved[other] for other in reversed(cited[:idx]) if other in paths), None)
        if file is None:
            file = next((resolved[other] for other in cited[idx + 1:] if other in paths), None)
        if file is None:
            problems.append(f"{token!r} is cited with no file near it")
        elif not (file.is_file() and file.suffix == ".py"):
            problems.append(f"{token!r} is cited against {file.name}, which is not a Python file")
        else:
            pattern = re.compile(rf"^\s*(?:async\s+)?(?:def|class)\s+{re.escape(token)}\b", re.M)
            if not pattern.search(file.read_text(encoding="utf-8")):
                problems.append(f"{token!r} is not a def or class in {file.name}")
    return problems


def questionnaire_rows(text: str) -> list[str]:
    return [r for r in text.splitlines() if r.startswith("| Q")]


def iso_date_problems(text: str) -> list[str]:
    """Every line that carries a date must call it a target; 'TBD' does not excuse a concrete date."""
    return [line for line in text.splitlines() if DATE.search(line) and "target" not in line.lower()]


DECIDED = re.compile(r"\b(?:Decided|Decision made|Chosen)\s*:")


def open_decision_problems(text: str) -> list[str]:
    """Every '## OPEN DECISION' section has a '**Status.**' line, every such line starts with 'Open', and no
    'Decided:', 'Decision made:' or 'Chosen:' is recorded anywhere in the file."""
    sections = re.split(r"^## (?=OPEN DECISION)", text, flags=re.M)[1:]
    problems = [] if len(sections) >= 2 else ["fewer than two OPEN DECISION sections"]
    for section in sections:
        title = section.splitlines()[0]
        statuses = re.findall(r"^\s*-?\s*\*\*Status\.\*\*\s*(.*)$", section, flags=re.M)
        if not statuses:
            problems.append(f"{title}: no **Status.** line")
        problems += [f"{title}: status {s!r} does not start with Open" for s in statuses if not s.startswith("Open")]
    if DECIDED.search(text):
        problems.append("a decision is recorded (a 'Decided:', 'Decision made:' or 'Chosen:' line)")
    return problems


# ----------------------------------------------------------------------------------------------- checks on the pack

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


def test_no_secret_contact_pricing_claim_or_firm_in_the_pack():
    for path in pack_files():
        problems = text_problems(path.read_text(encoding="utf-8"))
        assert not problems, f"{path.name}: {problems}"


def test_iso_dates_are_targets_only():
    problems = iso_date_problems((PACK / "iso27001-plan.md").read_text(encoding="utf-8"))
    assert not problems, f"dates not marked target: {problems}"


def test_questionnaire_rows_cite_real_files_and_real_names():
    rows = questionnaire_rows((PACK / "vendor-questionnaire.md").read_text(encoding="utf-8"))
    assert len(rows) >= 15
    problems = {row.split("|")[1].strip(): questionnaire_row_problems(row) for row in rows}
    problems = {k: v for k, v in problems.items() if v}
    assert not problems, problems


def test_open_decisions_are_not_decided():
    problems = open_decision_problems((PACK / "open-decisions.md").read_text(encoding="utf-8"))
    assert not problems, problems


def test_the_data_sent_to_the_ai_is_described_as_it_is():
    """Step 4 must say tool results carry the first name and full registration number, and must not claim masking."""
    rows = [r for r in (PACK / "data-flow.md").read_text(encoding="utf-8").splitlines() if r.startswith("| 4 |")]
    assert len(rows) == 1
    row = rows[0].lower()
    assert "mask" not in row
    for phrase in ("first name", "full registration number", "never the mobile number or email", "app/ai/tools.py"):
        assert phrase in row, f"step 4 must say {phrase!r}"


# ------------------------------------------------------------------------- the checks catch planted bad cases

@pytest.mark.parametrize("planted", [
    "Call +91 98765 43210 for help.",
    "Call 98765-43210.",
    "Call 9876543210.",
    "Call +919876543210.",
    "Write to someone@realmail.in",
    "The fee is ₹999 per month.",
    "We are ISO/IEC 27001 certified.",
    "We are ISO 27001 certified.",
    "We are ISO/IEC 27001:2022 certified.",
    "The product is fully compliant with the law.",
    "Tested by Deloitte.",
    "api_key = abcdefghijklmnopqrstuvwxyz",
])
def test_text_check_catches(planted):
    assert text_problems(planted), planted


@pytest.mark.parametrize("clean", [
    "Every 6 months, within 1-2 hours, ISO/IEC 27001 plan, uid 10001, 64 KB, rohan.mehta@example.com",
    "Phones are shaped +9100000001NN in the demo.",
])
def test_text_check_passes_clean_text(clean):
    assert not text_problems(clean), text_problems(clean)


@pytest.mark.parametrize("row", [
    "| Q99 | Is it? | In place | Yes (`app/audit.py`, `delete_everything`) |",       # real file, invented function
    "| Q99 | Is it? | In place | `yes` |",                                             # no file cited
    "| Q99 | Is it? | In place | (`app/engine/consent.py`, `can_send`) |",             # function lives elsewhere
    "| Q99 | Is it? | In place | (`app/nowhere.py`) |",                                # file does not exist
    "| Q99 | Is it? | Done | (`app/audit.py`) |",                                      # not an allowed answer
    "| Q99 | Is it? | Partly in place | see `RENEWALS_SECRET` |",                      # name without a file
])
def test_questionnaire_row_check_catches(row):
    assert questionnaire_row_problems(row), row


def test_questionnaire_row_check_passes_a_good_row():
    row = "| Q99 | Gate? | In place | (`app/engine/reminders.py`, `can_send`; `app/audit.py`, `record`) |"
    assert not questionnaire_row_problems(row), questionnaire_row_problems(row)


def test_questionnaire_row_check_catches_swapped_file_name_pairs():
    # Each name is checked against the file cited just before it, so a swapped pair fails.
    row = "| Q99 | Gate? | In place | (`app/engine/reminders.py`, `record`; `app/audit.py`, `can_send`) |"
    problems = questionnaire_row_problems(row)
    assert problems, row
    assert any("record" in p for p in problems)
    assert any("can_send" in p for p in problems)


@pytest.mark.parametrize("line", [
    "| 1. Gap assessment | Compare | M0 + 1 month |",
    "| 6. Stage 1 audit | Review | TBD, M0 + 7 months |",
    "Certification in Q3 2027 (TBD).",
])
def test_iso_date_check_catches(line):
    assert iso_date_problems(line), line


def test_open_decision_check_catches_a_decided_status():
    text = ("## OPEN DECISION 1: AI\n\n- **Status.** Decided, provider API in another country.\n\n"
            "## OPEN DECISION 2: Hosting\n\n- **Status.** Open.\n")
    assert open_decision_problems(text)
    missing = "## OPEN DECISION 1: AI\n\nNo status here.\n\n## OPEN DECISION 2: Hosting\n\n- **Status.** Open.\n"
    assert open_decision_problems(missing)
    good = "## OPEN DECISION 1: AI\n\n- **Status.** Open.\n\n## OPEN DECISION 2: Hosting\n\n- **Status.** Open.\n"
    assert not open_decision_problems(good)


def test_open_decision_check_catches_a_free_text_decision():
    # A 'Decided: ...' line anywhere in a section must fail even when every **Status.** line reads 'Open'.
    text = ("## OPEN DECISION 1: AI\n\n- **Status.** Open.\n\n"
            "Decided: Anthropic, US region.\n\n"
            "## OPEN DECISION 2: Hosting\n\n- **Status.** Open.\n")
    problems = open_decision_problems(text)
    assert problems, problems
    assert any("decision" in p for p in problems)
