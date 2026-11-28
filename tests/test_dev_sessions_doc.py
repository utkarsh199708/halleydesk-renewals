"""RR-99: docs/dev-sessions.md exists, pins model/effort per task type, states the guardrails, holds no secrets, pricing or local paths."""
import re
from pathlib import Path

DOC = Path(__file__).resolve().parent.parent / "docs" / "dev-sessions.md"

TABLE = {
    "Jira, docs, copy, config": "haiku or sonnet / low",
    "well-specified code with tests": "sonnet / medium",
    "agent.py tool loop, grounding, cross-cutting design": "opus / high (fable / high where accepted)",
    "separate-session gate": "opus / high, never the writer",
    "review rounds (RR-25 checkers)": "opus / medium, three in parallel",
}

SENTENCES = [
    "Separate-session gate is mandatory",
    "No task skips the gate to save cost",
    "never the writer",
    "Writers never open PRs",
    "The orchestrator opens the PR after the gate passes",
    "never disabled",
    "not after every edit",
    "stop and report",
    "Only one writing session owns a given set of files at a time",
    "Raise the tier for any task type whose gate fails twice",
]

SECRET = [re.compile(r"sk-ant-[A-Za-z0-9_\-]{10,}"), re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
          re.compile(r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----")]
PRICE = [re.compile(r"(?:₹|\$|€|£|Rs\.?|INR|USD|EUR|GBP)\s*\d"),
         re.compile(r"\d[\d,.]*\s*(?:rupees|INR|USD|EUR|GBP|/-)", re.I)]
PATH = [re.compile(r"/workspace/"), re.compile(r"/home/"), re.compile(r"/Users/"), re.compile(r"(?<![\w.])~/"),
        re.compile(r"/tmp/"), re.compile(r"\bsecrets/"), re.compile(r"[A-Za-z]:\\"), re.compile(r"\.env\b")]


def _text():
    assert DOC.exists(), "docs/dev-sessions.md is missing"
    return DOC.read_text(encoding="utf-8")


def _table(t):
    rows = {}
    for line in t.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if line.startswith("|") and len(cells) == 2 and not set(cells[0]) <= set("-"):
            rows[cells[0]] = cells[1]
    return rows


def _hits(patterns, t):
    return [p.pattern for p in patterns if p.search(t)]


def test_task_type_model_effort_pairs():
    rows = _table(_text())
    for task, value in TABLE.items():
        assert rows.get(task) == value, (task, rows.get(task))


def test_guardrail_sentences_and_tracking():
    t = _text()
    for s in SENTENCES:
        assert s in t, s
    low = t.lower()
    for n in ["--max-turns", "targeted tests", "one full", "venv", "stable brief", "model, effort, turns, wall time, outcome",
              "sessions.csv", "port 4300", "force-push", "hygiene", "reopen"]:
        assert n in low, n
    # "skip the gate" may only appear in the negative form
    assert len(re.findall(r"skip the gate", t, re.I)) == len(re.findall(r"No task skips the gate", t))
    assert not re.search(r"\boptional\b|may skip|may be disabled|full suite after every", t, re.I)


def test_no_secrets_pricing_or_local_paths():
    t = _text()
    assert not _hits(SECRET, t) and not _hits(PRICE, t) and not _hits(PATH, t)


def test_scans_fire_on_planted_input():
    assert _hits(SECRET, "key sk-ant-" + "a" * 24)
    assert _hits(SECRET, "AKIA" + "A" * 16)
    for p in ["1499 rupees", "500 INR", "€50", "Rs.  999", "$ 5", "10,000/-"]:
        assert _hits(PRICE, p), p
    for p in ["/workspace/x", "~/x", "/tmp/x", "secrets/a.env", "C:" + "\\" + "x", "/home/u"]:
        assert _hits(PATH, p), p
