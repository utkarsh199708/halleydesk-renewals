"""RR-99: docs/dev-sessions.md exists, names every task type with its model/effort, and holds no secrets or pricing."""
import re
from pathlib import Path

DOC = Path(__file__).resolve().parent.parent / "docs" / "dev-sessions.md"


def _text():
    assert DOC.exists(), "docs/dev-sessions.md is missing"
    return DOC.read_text(encoding="utf-8")


def test_doc_exists():
    assert len(_text()) > 500


def test_task_types_with_model_and_effort():
    t = _text()
    for needle in ["haiku or sonnet / low", "sonnet / medium", "opus / high", "fable / high", "opus / medium",
                   "Jira, docs, copy, config", "well-specified code with tests", "agent.py tool loop",
                   "separate-session gate", "review rounds", "RR-25"]:
        assert needle in t, needle


def test_policy_points():
    t = _text().lower()
    for needle in ["--max-turns", "stop and report", "targeted tests", "one full", "venv", "stable brief",
                   "never the writer", "mandatory", "one writer per file set", "model", "effort", "turns",
                   "wall time", "outcome", "sessions.csv", "port 4300", "force-push", "hygiene",
                   "never open", "orchestrator", "two weeks", "reopen"]:
        assert needle in t, needle


def test_no_secrets_pricing_or_local_paths():
    t = _text()
    assert not re.search(r"sk-ant-[A-Za-z0-9_\-]{10,}", t)
    assert not re.search(r"AKIA[0-9A-Z]{16}", t)
    assert not re.search(r"(?:₹|\$|Rs\.?|INR|USD)\s?\d", t)
    assert not re.search(r"(?:/home/|/Users/|C:\\\\)", t)
