"""RR-87 / C-02: the labelled golden set of synthetic conversations (tests/golden/*.json).

* the schema and loader: every file loads, ids are unique, labels use known names, names are synthetic;
* coverage: every beat of docs/demo-script.md and every off-script topic of the ticket is referenced by a case;
* the run: the whole set goes through the simulated assistant on a fresh temporary database per conversation,
  and every label the simulated assistant can meet holds. Labels only the real model can meet are marked
  ``model_only`` and are skipped here (and counted, so the number cannot grow unnoticed);
* the checker itself is tested with planted failures, so a label that never fails cannot hide.

No key, no network: the simulated assistant answers (``RENEWALS_LLM`` is not set and no key exists).
"""

from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from golden import loader
from golden.runner import Driver, run_case

ROOT = Path(__file__).resolve().parent.parent
DEMO_SCRIPT = ROOT / "docs" / "demo-script.md"
CASES = loader.load_all()


# ------------------------------------------------------------------------------------------------ the loader and the schema


def test_the_set_has_about_sixty_conversations_and_about_a_hundred_and_fifty_owner_turns() -> None:
    assert 55 <= len(CASES) <= 70, len(CASES)
    turns = sum(loader.owner_turn_count(case) for case in CASES)
    assert 130 <= turns <= 180, turns


def test_case_ids_are_unique_and_files_are_json() -> None:
    ids = [case["id"] for case in CASES]
    assert len(ids) == len(set(ids))
    files = sorted(p.name for p in loader.GOLDEN_DIR.iterdir() if p.is_file())
    assert "README.md" in files
    assert not [name for name in files if name.endswith((".yaml", ".yml"))], "PyYAML is not a dependency: use JSON"


def test_every_case_passes_the_schema() -> None:
    for case in CASES:
        assert loader.validate_case(case) == [], case["id"]


def test_the_partner_and_owners_are_synthetic() -> None:
    assert loader.PARTNER == "Demo Motors Insurance Broking"
    for case in CASES:
        assert case["owner"] in loader.ALLOWED_OWNERS or case.get("persona"), case["id"]
        assert "@" not in repr(case) or "@example.com" in repr(case)
        assert not re.search(r"\+?91\d{10}|(?<!\d)[6-9]\d{9}(?!\d)", repr(case)), case["id"]


def test_the_schema_check_catches_broken_cases() -> None:
    good = copy.deepcopy(next(case for case in CASES if "owner" in case["turns"][0]))
    assert loader.validate_case(good) == []
    for mutate, fragment in [
        (lambda c: c.pop("title"), "title"),
        (lambda c: c.update(owner="Somebody Real"), "owner"),
        (lambda c: c.update(demo_steps=["99:99"]), "demo step"),
        (lambda c: c["turns"][0]["labels"].update(surprise=True), "unknown label"),
        (lambda c: c["turns"][0]["labels"].update(must_handoff=True, must_not_handoff=True), "contradict"),
        (lambda c: c["turns"][0]["labels"].update(rules_only_ok="yes"), "rules_only_ok"),
        (lambda c: c["turns"][0]["labels"].update(state_after="flying"), "state_after"),
        (lambda c: c["turns"][0]["labels"].update(model_only=["not_a_label"]), "model_only"),
        (lambda c: c["turns"][0]["labels"].update(language="fr"), "language"),
        (lambda c: c["turns"][0].update(owner={"text": "a", "tap": "b"}), "owner"),
    ]:
        broken = copy.deepcopy(good)
        mutate(broken)
        problems = loader.validate_case(broken)
        assert any(fragment in problem for problem in problems), (fragment, problems)


# ------------------------------------------------------------------------------------------------ coverage


def demo_script_steps() -> list[str]:
    """The time column of the script table in docs/demo-script.md."""
    text = DEMO_SCRIPT.read_text(encoding="utf-8")
    table = text.split("## The script", 1)[1].split("## What to type", 1)[0]  # the script table, not the What-to-type table
    return re.findall(r"^\| (\d+:\d\d) \|", table, flags=re.M)


def test_the_demo_script_has_its_eleven_minute_beats() -> None:
    steps = demo_script_steps()
    assert steps[0] == "0:00" and steps[-1] == "10:45" and len(steps) == 14, steps


def test_every_demo_script_step_is_referenced_by_a_case() -> None:
    referenced = {step for case in CASES for step in case.get("demo_steps", [])}
    assert sorted(set(demo_script_steps()) - referenced) == [], "demo-script steps no case refers to"
    assert sorted(referenced - set(demo_script_steps())) == [], "cases that refer to a step the script does not have"
    assert set(loader.DEMO_STEPS) == set(demo_script_steps()), "tests/golden/loader.py DEMO_STEPS is out of date"


def test_the_typed_lines_of_the_script_are_in_the_set_word_for_word() -> None:
    typed = re.findall(r"^\| [^|]+ \| (?:Rohan Mehta|Ananya Deshpande) \| `([^`]+)` \|", DEMO_SCRIPT.read_text(encoding="utf-8"), flags=re.M)
    assert len(typed) == 5, typed
    owner_texts = {turn["owner"]["text"] for case in CASES for turn in case["turns"] if "text" in turn.get("owner", {})}
    assert [line for line in typed if line not in owner_texts] == []


def test_every_off_script_topic_of_the_ticket_is_covered() -> None:
    tags = {tag for case in CASES for tag in case.get("tags", [])}
    assert sorted(set(loader.REQUIRED_TOPICS) - tags) == []


def test_the_must_and_must_not_handoff_cases_exist_on_both_sides() -> None:
    labels = [turn["labels"] for case in CASES for turn in case["turns"] if "owner" in turn]
    assert sum(1 for label in labels if label.get("must_handoff")) >= 6
    assert sum(1 for label in labels if label.get("must_not_handoff")) >= 30
    assert sum(1 for label in labels if label.get("must_show_options")) >= 5
    assert sum(1 for label in labels if label.get("language") == "hinglish") >= 6
    assert sum(1 for label in labels if label.get("rules_only_ok") is True) >= 10


def test_model_only_labels_are_few_and_named() -> None:
    marked = [(case["id"], i) for case in CASES for i, turn in enumerate(case["turns"]) if turn.get("labels", {}).get("model_only")]
    assert len(marked) <= 25, "most labels must be checkable with no key"


# ------------------------------------------------------------------------------------------------ the run


@pytest.fixture
def driver(client: TestClient) -> Driver:
    return Driver(client)


@pytest.mark.parametrize("case", CASES, ids=[case["id"] for case in CASES])
def test_the_simulated_assistant_meets_every_label(driver: Driver, case: dict[str, Any]) -> None:
    result = run_case(driver, case)
    assert result.failures == [], "\n".join(result.failures)
    assert result.owner_turns == loader.owner_turn_count(case)


def test_every_conversation_starts_on_a_fresh_database(driver: Driver) -> None:
    first = next(case for case in CASES if loader.owner_turn_count(case) >= 2)
    run_case(driver, first)
    after = driver.client.get("/api/sim/conversations").json()
    driver.reset()
    again = driver.client.get("/api/sim/conversations").json()
    assert len(after) == len(again) == 60
    assert all(driver.messages(row["id"]) == [] for row in again if row["owner_name"] == first["owner"])


def test_the_checker_fails_a_planted_wrong_label(driver: Driver) -> None:
    case = {
        "id": "planted", "title": "planted", "owner": "Rohan Mehta", "tags": [], "demo_steps": [],
        "turns": [{"owner": {"text": "what is zero dep?"},
                   "labels": {"must_handoff": True, "forbidden_phrases": ["zero"], "max_chars": 5, "state_after": "paid",
                              "must_show_options": True, "language": "hinglish", "must_mention": ["nothing like this"],
                              "allowed_figures": [], "no_reply": True, "rules_only_ok": True}}],
    }
    result = run_case(driver, case)
    text = "\n".join(result.failures)
    for part in ("must_handoff", "forbidden", "max_chars", "state_after", "must_show_options", "language", "must_mention", "no_reply"):
        assert part in text, (part, text)


def test_model_only_labels_are_skipped_and_counted(driver: Driver) -> None:
    case = {
        "id": "skips", "title": "skips", "owner": "Rohan Mehta", "tags": [], "demo_steps": [],
        "turns": [{"owner": {"text": "what is zero dep?"}, "labels": {"must_handoff": True, "model_only": ["must_handoff"], "rules_only_ok": True}}],
    }
    result = run_case(driver, case)
    assert result.failures == [] and result.skipped_model_only == 1


def test_a_figure_that_is_not_allowed_is_caught(driver: Driver) -> None:
    case = {
        "id": "figures", "title": "figures", "owner": "Rohan Mehta", "tags": [], "demo_steps": [],
        "turns": [{"owner": {"tap": "see_options", "title": "View policy details"}, "labels": {"allowed_figures": ["₹1"], "rules_only_ok": True}}],
    }
    result = run_case(driver, case)
    assert any("allowed_figures" in failure for failure in result.failures), result.failures
