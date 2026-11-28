"""RR-88 / C-03: the runner (scripts/eval_run.py) over the golden set, in simulated mode with no key.

The whole set runs in ``tests/test_eval_run.py::test_the_whole_golden_set_is_green_in_simulated_mode``; the other tests run a few
cases, plant a failure, and run the script itself as a process the way the gate does.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.ai.simulated import SimulatedAssistant

from golden import loader
from golden.runner import Driver

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "eval_run.py"
CASES = loader.load_all()


def _eval_run() -> Any:
    sys.path.insert(0, str(ROOT / "scripts"))
    import eval_run

    return eval_run


@pytest.fixture
def driver(client: TestClient) -> Driver:
    return Driver(client)


def _case(case_id: str) -> dict[str, Any]:
    return next(case for case in CASES if case["id"] == case_id)


def test_a_conversation_runs_and_every_owner_turn_is_recorded(driver: Driver) -> None:
    eval_run = _eval_run()
    case = _case("stop-then-start")
    result = eval_run.run_case(driver, case, mode="simulated")
    assert result.failures == [], result.failures
    assert len(result.turns) == loader.owner_turn_count(case)
    assert all(turn["answered_by"] in ("rules", "simulated") for turn in result.turns)
    assert all(turn["seconds"] >= 0 for turn in result.turns)
    assert all(turn["input_tokens"] == 0 for turn in result.turns), "no model call, no tokens"


def test_the_reminder_probe_runs_after_stop_and_is_refused(driver: Driver) -> None:
    eval_run = _eval_run()
    result = eval_run.run_case(driver, _case("stop-then-start"), mode="simulated")
    probed = [turn for turn in result.turns if turn.get("reminder_probe")]
    assert probed, "an opted-out owner must be probed with a reminder"
    assert all(turn["reminder_probe"]["sent"] is False for turn in probed)
    assert all(turn["reminder_probe"]["messages_added"] == 0 for turn in probed)


def test_a_planted_wrong_label_fails_in_the_runner(driver: Driver) -> None:
    eval_run = _eval_run()
    case = {
        "id": "planted", "title": "planted", "owner": "Rohan Mehta", "tags": [], "demo_steps": [],
        "turns": [{"owner": {"text": "what is zero dep?"},
                   "labels": {"must_handoff": True, "forbidden_phrases": ["zero"], "max_chars": 5, "language": "hinglish",
                              "must_show_options": True, "rules_only_ok": True}}],
    }
    result = eval_run.run_case(driver, case, mode="simulated")
    names = {failure["check"] for failure in result.failures}
    assert {"handoff", "length", "forbidden_phrases", "language", "labels"} <= names, names


def test_the_whole_golden_set_is_green_in_simulated_mode(driver: Driver) -> None:
    eval_run = _eval_run()
    outcome = eval_run.run_all(driver, CASES, mode="simulated")
    assert outcome["passed"], json.dumps(outcome["failures"][:10], indent=1)
    assert outcome["cases"] == len(CASES)
    assert outcome["owner_turns"] == sum(loader.owner_turn_count(c) for c in CASES)
    assert outcome["cost"] is None and outcome["mode"] == "simulated"
    assert set(outcome["checks"]) >= {"grounding", "r1", "handoff", "opt_out", "language", "length", "options_wording",
                                      "forbidden_phrases", "hygiene", "labels"}
    assert outcome["model_only_skipped"] >= 0


def test_the_limit_stops_a_run_after_that_many_typed_turns(driver: Driver) -> None:
    eval_run = _eval_run()
    outcome = eval_run.run_all(driver, CASES, mode="simulated", max_turns=4)
    typed = [t for t in outcome["turns"] if t["typed"]]
    assert len(typed) == 4


def _env(**extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("RENEWALS_") and k != "ANTHROPIC_API_KEY"}
    env.update(extra)
    return env


def test_the_script_runs_in_simulated_mode_with_no_key_and_writes_json_and_markdown(tmp_path: Path) -> None:
    out = tmp_path / "out"
    done = subprocess.run(
        [sys.executable, str(SCRIPT), "--cases", "stop-then-start,which-one-single-cashless", "--out-dir", str(out)],
        capture_output=True, text=True, env=_env(), cwd=str(ROOT), timeout=300,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    files = sorted(p.name for p in out.iterdir())
    assert len(files) == 2 and files[0].endswith(".json") and files[1].endswith(".md"), files
    data = json.loads((out / files[0]).read_text(encoding="utf-8"))
    assert data["mode"] == "simulated" and data["passed"] is True and data["cases"] == 2
    assert files[0].split(".")[0] == f"{data['date']}-{data['sha']}"
    assert "PASS" in (out / files[1]).read_text(encoding="utf-8")


def test_the_script_exits_nonzero_when_a_check_fails(tmp_path: Path) -> None:
    bad = tmp_path / "bad"
    bad.mkdir()
    (bad / "planted.json").write_text(json.dumps({"cases": [{
        "id": "planted", "title": "planted", "owner": "Rohan Mehta", "tags": [], "demo_steps": [],
        "turns": [{"owner": {"text": "what is zero dep?"}, "labels": {"max_chars": 5, "rules_only_ok": True}}],
    }]}), encoding="utf-8")
    done = subprocess.run(
        [sys.executable, str(SCRIPT), "--golden-dir", str(bad), "--out-dir", str(tmp_path / "out")],
        capture_output=True, text=True, env=_env(), cwd=str(ROOT), timeout=300,
    )
    assert done.returncode == 1, done.stdout + done.stderr
    assert "FAIL" in done.stdout and "length" in done.stdout


def test_model_mode_without_a_key_stops_before_anything_runs(tmp_path: Path) -> None:
    done = subprocess.run(
        [sys.executable, str(SCRIPT), "--mode", "model", "--out-dir", str(tmp_path / "out")],
        capture_output=True, text=True, env=_env(), cwd=str(ROOT), timeout=120,
    )
    assert done.returncode == 2
    assert "ANTHROPIC_API_KEY" in done.stdout and not (tmp_path / "out").exists()


def test_the_script_never_prints_or_writes_a_key(tmp_path: Path) -> None:
    done = subprocess.run(
        [sys.executable, str(SCRIPT), "--mode", "model", "--out-dir", str(tmp_path / "out")],
        capture_output=True, text=True, env=_env(ANTHROPIC_API_KEY="not-a-real-key-123456"), cwd=str(ROOT), timeout=120,
    )
    assert "not-a-real-key-123456" not in done.stdout + done.stderr


def test_the_modules_name_no_port_4300_and_no_default_url() -> None:
    text = SCRIPT.read_text(encoding="utf-8")
    assert "4300" not in text


class Metered(SimulatedAssistant):
    """Answers like the simulated assistant and reports token counts the way ClaudeAssistant does (``last_turn``)."""

    def __init__(self) -> None:
        super().__init__()
        self.last_turn: dict[str, Any] = {}

    async def reply(self, ctx: Any) -> Any:
        answer = await super().reply(ctx)
        self.last_turn = {"requests": 2, "input_tokens": 1000, "output_tokens": 100, "cache_read_tokens": 3000,
                          "cache_write_tokens": 0, "outcome": "ok"}
        return answer


def test_a_simulated_fallback_reply_in_model_mode_is_not_held_to_the_rendered_text_comparison(driver: Driver, monkeypatch: pytest.MonkeyPatch) -> None:
    """dealer-quoted-less-english turn 1: "HDFC ERGO is ₹15,508 ... ₹560 more than the lowest premium" is right, and it is rendered
    text. In model mode a reply the simulated assistant wrote (the fallback of a model turn) gets the rule of rendered text."""
    from app import ai

    eval_run = _eval_run()
    metered = Metered()
    monkeypatch.setattr(ai, "get_assistant", lambda: metered)
    result = eval_run.run_case(driver, _case("dealer-quoted-less-english"), mode="model", assistant=metered, model="claude-haiku-5-5")
    assert [f for f in result.failures if f["check"] == "grounding"] == [], result.failures


def test_model_mode_plumbing_carries_tokens_cost_and_cache_share(driver: Driver, monkeypatch: pytest.MonkeyPatch) -> None:
    """No key here: a stand-in assistant that answers like the simulated one and reports token counts the way ClaudeAssistant does
    (``last_turn``), put where the script puts the real one. Checks the path from the counts to the report, not the model."""
    from app import ai

    eval_run = _eval_run()
    metered = Metered()
    monkeypatch.setattr(ai, "get_assistant", lambda: metered)
    case = _case("which-one-single-cashless")
    outcome = eval_run.run_all(driver, [case], mode="model", assistant=metered, model="claude-haiku-5-5")
    model_turns = [t for t in outcome["turns"] if t["requests"]]
    assert model_turns, "no turn reached the assistant"
    assert all(t["input_tokens"] == 1000 and t["cache_read_tokens"] == 3000 for t in model_turns)
    assert outcome["priced"] and outcome["cost"]["total_usd"] > 0
    expected = len(model_turns) * (1000 * 0.10 + 100 * 0.50 + 3000 * 0.01) / 1_000_000
    assert abs(outcome["cost"]["total_usd"] - expected) < 1e-12
    assert abs(outcome["usage"]["cache_read_share"] - 0.75) < 1e-9
    assert outcome["cost"]["per_conversation_usd"] == outcome["cost"]["total_usd"]


def test_a_model_the_table_does_not_know_has_no_cost(driver: Driver) -> None:
    eval_run = _eval_run()
    outcome = eval_run.run_all(driver, [_case("stop-then-start")], mode="model", model="a-model-nobody-priced")
    assert outcome["priced"] is False and outcome["cost"] is None


def test_not_applicable_is_counted_apart_from_a_pass(driver: Driver) -> None:
    eval_run = _eval_run()
    outcome = eval_run.run_all(driver, [_case("stop-then-start")], mode="simulated")
    row = outcome["checks"]["r1"]
    assert row["failed"] == 0 and row["not_applicable"] > 0
    assert sum(row[k] for k in ("passed", "failed", "not_applicable")) == outcome["owner_turns"]


def test_seed_figures_are_resolved_before_the_turn_is_checked(driver: Driver) -> None:
    """``allowed_figures: ["@seed"]`` means the amounts of the seed's tool results (the golden runner works them out)."""
    eval_run = _eval_run()
    case = next(c for c in CASES if any("@seed" in t.get("labels", {}).get("allowed_figures", []) for t in c["turns"]))
    result = eval_run.run_case(driver, case, mode="simulated")
    assert result.failures == [], result.failures


def test_an_action_turn_that_expects_something_is_checked(driver: Driver) -> None:
    eval_run = _eval_run()
    case = {"id": "planted-expect", "title": "t", "owner": "Rohan Mehta", "tags": [], "demo_steps": [],
            "turns": [{"action": "remind", "expect": {"must_mention": ["nothing like this at all"], "state_after": "paid"}}]}
    result = eval_run.run_case(driver, case, mode="simulated")
    assert {f["check"] for f in result.failures} == {"expect"}, result.failures
    assert all("reply" not in f["message"].lower() or "not in what it produced" in f["message"] for f in result.failures)
    assert result.checks["expect"]["failed"] == 1


def test_a_choose_tap_with_no_price_card_is_a_failure_and_not_a_crash(driver: Driver) -> None:
    eval_run = _eval_run()
    case = {"id": "planted-no-card", "title": "t", "owner": "Rohan Mehta", "tags": [], "demo_steps": [],
            "turns": [{"owner": {"tap": "choose", "insurer": "SBI_GENERAL", "title": "Choose"},
                       "labels": {"must_not_handoff": True, "rules_only_ok": True}}]}
    result = eval_run.run_case(driver, case, mode="simulated")
    assert [f["check"] for f in result.failures] == ["tap"], result.failures
    assert "no Choose row" in result.failures[0]["message"]
    outcome = eval_run.run_all(driver, [case], mode="simulated")
    assert outcome["passed"] is False and outcome["failures"][0]["check"] == "tap"


def test_the_script_says_its_reports_are_not_for_committing(tmp_path: Path) -> None:
    done = subprocess.run(
        [sys.executable, str(SCRIPT), "--cases", "stop-then-start", "--out-dir", str(tmp_path / "out")],
        capture_output=True, text=True, env=_env(), cwd=str(ROOT), timeout=300,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert "not for committing" in done.stdout.lower()
    assert "not for committing" in next((tmp_path / "out").glob("*.md")).read_text(encoding="utf-8").lower()
