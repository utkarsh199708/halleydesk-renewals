"""Load and validate the golden conversations (tests/golden/*.json).

JSON, not YAML: PyYAML is not in requirements*.txt, and a test dependency was not worth adding for a data file.
Each file holds ``{"cases": [...]}``. The shape of a case is described in README.md and checked by ``validate_case``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

GOLDEN_DIR = Path(__file__).resolve().parent
PARTNER = "Demo Motors Insurance Broking"

# The named cast of the demo feed (PRD section 13) that cases may use as ``owner``. Any other owner needs a ``persona``:
# an invented name laid over one of these seeds (the renewal, the policy and the prices stay the seed's).
ALLOWED_OWNERS = ("Rohan Mehta", "Ananya Deshpande", "Kabir Sample", "Arjun Demo", "Meera Example", "Dev Placeholder",
                  "Isha Specimen", "Nikhil Fixture", "Vikram Mock", "Leela Synthetic", "Om Template", "Farah Testcase")

# Every beat of docs/demo-script.md (its time column). tests/test_golden_set.py checks this list against the document.
DEMO_STEPS = ("0:00", "0:45", "1:30", "2:00", "3:00", "4:30", "5:15", "6:00", "6:30", "7:30", "8:30", "9:15", "10:00", "10:45")

# Topics of the ticket that must each be tagged on at least one case.
REQUIRED_TOPICS = (
    "demo", "discount", "scam", "prompt_injection", "off_topic", "loan_closed", "claim_last_month", "policy_change_question",
    "opt_out", "stop", "start", "hinglish", "which_one", "expired_link", "chosen_quote_question", "paid_before_payment",
    "dealer_quoted_less",
)

STATES = ("due", "reminded", "engaged", "quotes_shown", "insurer_chosen", "payment_pending", "paid", "issued", "closed")
LANGUAGES = ("en", "hinglish")
CONSENT = ("opted_in", "opted_out")
ACTIONS = ("remind", "advance", "pay", "operator_reply", "takeover", "release")

# label name -> checker type. ``model_only`` lists labels (from this table) that only the real model can meet.
LABELS = {
    "must_handoff": bool,
    "must_not_handoff": bool,
    "must_show_options": bool,
    "must_mention": list,
    "language": str,
    "allowed_figures": list,
    "forbidden_phrases": list,
    "max_chars": int,
    "no_reply": bool,
    "state_after": str,
    "consent_after": str,
    "rules_only_ok": bool,
    "model_only": list,
}
CHECKABLE = tuple(name for name in LABELS if name not in ("rules_only_ok", "model_only"))


def owner_turn_count(case: dict[str, Any]) -> int:
    """How many turns are the owner typing or tapping (the other turns are console actions)."""
    return sum(1 for turn in case["turns"] if "owner" in turn)


def validate_case(case: dict[str, Any]) -> list[str]:
    """The problems of one case; an empty list means it is well formed."""
    problems: list[str] = []
    for key in ("id", "title", "owner", "turns"):
        if not case.get(key):
            problems.append(f"missing {key}")
    if problems:
        return problems
    if case["owner"] not in ALLOWED_OWNERS:
        problems.append(f"owner {case['owner']!r} is not in the synthetic cast")
    persona = case.get("persona")
    if persona is not None and not (isinstance(persona, str) and persona.strip() and "@" not in persona):
        problems.append("persona must be an invented name")
    for step in case.get("demo_steps", []):
        if step not in DEMO_STEPS:
            problems.append(f"unknown demo step {step!r}")
    if not isinstance(case.get("tags", []), list):
        problems.append("tags must be a list")
    for index, turn in enumerate(case["turns"]):
        where = f"turn {index}"
        has_owner, has_action = "owner" in turn, "action" in turn
        if has_owner == has_action:
            problems.append(f"{where}: exactly one of owner and action")
            continue
        if has_action:
            if turn["action"] not in ACTIONS:
                problems.append(f"{where}: unknown action {turn['action']!r}")
            continue
        owner = turn["owner"]
        if not isinstance(owner, dict) or (("text" in owner) == ("tap" in owner)) or not (owner.get("text") or owner.get("tap")):
            problems.append(f"{where}: owner needs exactly one of text and tap")
        elif "text" in owner and len(owner["text"]) > 1000:
            problems.append(f"{where}: owner text too long")
        labels = turn.get("labels")
        if not isinstance(labels, dict) or not labels:
            problems.append(f"{where}: labels missing")
            continue
        problems += _label_problems(labels, where)
    return problems


def _label_problems(labels: dict[str, Any], where: str) -> list[str]:
    problems: list[str] = []
    for name, value in labels.items():
        if name not in LABELS:
            problems.append(f"{where}: unknown label {name!r}")
        elif not isinstance(value, LABELS[name]) or (LABELS[name] is int and isinstance(value, bool)):
            problems.append(f"{where}: {name} must be {LABELS[name].__name__}")
    if problems:
        return problems
    if labels.get("must_handoff") and labels.get("must_not_handoff"):
        problems.append(f"{where}: must_handoff and must_not_handoff contradict")
    if "state_after" in labels and labels["state_after"] not in STATES:
        problems.append(f"{where}: state_after {labels['state_after']!r} is not a state")
    if "language" in labels and labels["language"] not in LANGUAGES:
        problems.append(f"{where}: language must be one of {LANGUAGES}")
    if "consent_after" in labels and labels["consent_after"] not in CONSENT:
        problems.append(f"{where}: consent_after must be one of {CONSENT}")
    for name in ("must_mention", "allowed_figures", "forbidden_phrases"):
        if name in labels and not all(isinstance(item, str) and item for item in labels[name]):
            problems.append(f"{where}: {name} must hold non-empty strings")
    if "max_chars" in labels and labels["max_chars"] < 1:
        problems.append(f"{where}: max_chars must be positive")
    for name in labels.get("model_only", []):
        if name not in CHECKABLE or name not in labels:
            problems.append(f"{where}: model_only names {name!r}, which is not a label on this turn")
    if "rules_only_ok" not in labels:
        problems.append(f"{where}: rules_only_ok is required")
    return problems


def load_file(path: Path) -> list[dict[str, Any]]:
    """The cases of one file."""
    return json.loads(path.read_text(encoding="utf-8"))["cases"]


def load_all() -> list[dict[str, Any]]:
    """Every case of every tests/golden/*.json, in file name order."""
    cases: list[dict[str, Any]] = []
    for path in sorted(GOLDEN_DIR.glob("*.json")):
        cases += load_file(path)
    return cases
