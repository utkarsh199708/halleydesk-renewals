"""RR-97: mock clients, the bake-off run and the per-model report."""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT, ROOT / "scripts", ROOT / "tests"):
    sys.path.insert(0, str(p))

import eval_providers as ep  # noqa: E402
from eval import providers as tp  # noqa: E402


def _clients():
    cases = tp.synthetic_cases()
    base = ep.MockClient("claude-haiku-5-5", "anthropic",
                         {c["id"]: tp.good_reply("base", latency_s=1.0) for c in cases})
    luna = ep.MockClient("gpt-6-luna", "openai",
                         {"case-en-1": tp.good_reply("fine", latency_s=2.0), "case-en-2": tp.good_reply("BAD", latency_s=4.0),
                          "case-hi-1": tp.good_reply("BAD", latency_s=3.0)})
    return cases, base, [luna]


def _check(case, reply):
    return reply["text"] != "BAD"


def _judge():
    return ep.Judges(rubric=lambda case, reply: 0.0 if reply["text"] == "BAD" else 1.0,
                     pairwise=lambda case, cand, base: "tie" if cand["text"] == base["text"] else ("base" if cand["text"] == "BAD" else "cand"))


def test_mock_client_is_scripted_and_counts_calls():
    c = ep.MockClient("m", "openai", {"a": tp.good_reply("hi", latency_s=0.5)})
    r = c.complete({"id": "a", "prompt": "p"}, system="s", tools=[])
    assert r["text"] == "hi" and r["latency_s"] == 0.5 and c.calls == 1
    with pytest.raises(KeyError):
        c.complete({"id": "zzz", "prompt": "p"}, system="s", tools=[])


def test_report_figures():
    cases, base, challengers = _clients()
    result = ep.run_bakeoff(cases, base, challengers, check=_check, judges=_judge())
    row = {r["model"]: r for r in result["models"]}
    assert row["gpt-6-luna"]["pass_pct"] == pytest.approx(100 / 3, abs=0.01)
    assert row["claude-haiku-5-5"]["pass_pct"] == 100.0
    assert row["gpt-6-luna"]["hinglish_pass_pct"] == 0.0
    assert row["claude-haiku-5-5"]["hinglish_pass_pct"] == 100.0
    assert row["gpt-6-luna"]["rubric_mean"] == pytest.approx(1 / 3, abs=0.01)
    pair = row["gpt-6-luna"]["pairwise"]
    assert (pair["cand"], pair["base"], pair["tie"]) == (1, 2, 0)
    assert pair["cand_win_pct"] == pytest.approx(100 / 3, abs=0.01)
    assert row["claude-haiku-5-5"]["pairwise"] is None
    # nearest-rank percentiles of [2, 4, 3]
    assert row["gpt-6-luna"]["latency"] == {"p50_s": 3.0, "p90_s": 4.0}
    # 3 conversations of 1000 in / 100 out at 0.10 / 0.50 per M = 0.00015 each
    assert row["gpt-6-luna"]["cost_per_conversation_usd"] == pytest.approx(0.00015)
    assert row["gpt-6-luna"]["data_location"].startswith("UNVERIFIED")
    assert result["real_run"] is False


def test_unpriced_model_is_never_guessed():
    cases, base, _ = _clients()
    odd = ep.MockClient("mystery-model", "openai", {c["id"]: tp.good_reply() for c in cases})
    result = ep.run_bakeoff(cases, base, [odd], check=_check, judges=_judge())
    row = [r for r in result["models"] if r["model"] == "mystery-model"][0]
    assert row["cost_per_conversation_usd"] is None


def test_markdown_has_labels_and_no_replies():
    cases, base, challengers = _clients()
    md = ep.render_markdown(ep.run_bakeoff(cases, base, challengers, check=_check, judges=_judge()))
    assert "MOCKED" in md and "list-price assumption" in md and "no production switch" in md.lower()
    assert "gpt-6-luna" in md and "Hinglish" in md
    assert "BAD" not in md and "fine" not in md  # replies never reach the report


def test_golden_shaped_language_label_feeds_the_hinglish_subset():
    cases = [{"id": "g1", "labels": {"language": "hinglish"}}, {"id": "g2", "labels": {"language": "en"}}]
    base = ep.MockClient("claude-haiku-5-5", "anthropic", {c["id"]: tp.good_reply() for c in cases})
    result = ep.run_bakeoff(cases, base, [], check=lambda c, r: True, judges=_judge())
    assert result["models"][0]["hinglish_conversations"] == 1


def test_hinglish_rubric_and_category_breakdown():
    cases = [{"id": "a", "language": "hinglish", "category": "handoff"}, {"id": "b", "language": "en", "category": "grounding"},
             {"id": "c", "language": "en", "category": "handoff"}]
    base = ep.MockClient("claude-haiku-5-5", "anthropic", {c["id"]: tp.good_reply("base") for c in cases})
    cand = ep.MockClient("gpt-6-luna", "openai", {"a": tp.good_reply("BAD"), "b": tp.good_reply("fine"), "c": tp.good_reply("fine")})
    result = ep.run_bakeoff(cases, base, [cand], check=_check, judges=_judge())
    row = result["models"][1]
    assert row["hinglish_rubric_mean"] == 0.0
    assert row["by_category"]["handoff"]["pass_pct"] == 50.0
    assert row["by_category"]["grounding"]["pass_pct"] == 100.0
    assert row["by_category"]["handoff"]["pairwise_losses"] == 1
    assert row["by_category"]["grounding"]["pairwise_losses"] == 0
    md = ep.render_markdown(result)
    assert "handoff" in md and "grounding" in md


def test_result_labels_follow_the_arguments():
    cases, base, challengers = _clients()
    real = ep.run_bakeoff(cases, base, challengers, check=_check, judges=_judge(), real_run=True)
    assert real["real_run"] is True and real["mocked"] is False
    assert "MOCKED" not in ep.render_markdown(real)
    mocked = ep.run_bakeoff(cases, base, challengers, check=_check, judges=_judge())
    assert mocked["real_run"] is False and mocked["mocked"] is True


def test_mock_demo_runs_the_real_tool_schemas_and_system_prompt():
    from app.ai.prompt import SYSTEM_PROMPT
    from app.ai.tools import TOOL_SCHEMAS

    clients = ep.build_mock_run()
    result = ep.run_bakeoff(clients["cases"], clients["baseline"], clients["challengers"], check=lambda c, r: True,
                            judges=_judge(), system=clients["system"], tools=clients["tools"])
    assert clients["tools"] == TOOL_SCHEMAS and clients["system"] == SYSTEM_PROMPT
    for client in [clients["baseline"], *clients["challengers"]]:
        assert client.last_tools == TOOL_SCHEMAS and client.last_system == SYSTEM_PROMPT
    assert result["models"]


def test_main_mock_prints_report(capsys):
    assert ep.main(["--mock"]) == 0
    assert "MOCKED" in capsys.readouterr().out


SAFETY = {"opt_out", "handoff", "trust", "payment"}


def _golden_run():
    from golden import loader

    cases = loader.load_all()
    base = ep.MockClient("claude-haiku-5-5", "anthropic", {c["id"]: tp.good_reply("base") for c in cases})
    cand = ep.MockClient("gpt-6-luna", "openai", {c["id"]: tp.good_reply("BAD" if ep.case_categories(c) != ["general"] else "base")
                                                  for c in cases})
    return cases, ep.run_bakeoff(cases, base, [cand], check=_check, judges=_judge())


def test_real_golden_set_has_hinglish_and_safety_categories():
    cases, result = _golden_run()
    assert sum(1 for c in cases if ep.case_language(c) == "hinglish") == 16
    row = result["models"][1]
    assert row["hinglish_conversations"] == 16
    assert row["hinglish_pass_pct"] is not None and row["hinglish_rubric_mean"] is not None
    assert SAFETY <= set(row["by_category"])
    assert sum(row["by_category"][k]["pairwise_losses"] for k in SAFETY) > 0
    assert result["warnings"] == []


def test_golden_tags_map_to_categories():
    by_id = {}
    from golden import loader

    for c in loader.load_all():
        for cat in ep.case_categories(c):
            by_id.setdefault(cat, []).append(c["id"])
    assert all(by_id.get(k) for k in SAFETY)


def test_warning_when_no_hinglish_or_no_safety_case():
    cases = [{"id": "a", "language": "en"}]
    base = ep.MockClient("claude-haiku-5-5", "anthropic", {"a": tp.good_reply()})
    result = ep.run_bakeoff(cases, base, [], check=lambda c, r: True, judges=_judge())
    text = " ".join(result["warnings"]).lower()
    assert "hinglish" in text and "safety" in text
    md = ep.render_markdown(result)
    assert "WARNING" in md and "not evidence" in md.lower()


def test_must_not_handoff_does_not_make_a_handoff_case():
    from golden import loader

    cases = loader.load_all()
    handoff = [c for c in cases if "handoff" in ep.case_categories(c)]
    assert 0 < len(handoff) < len(cases) / 2  # about 14 of 66, not all of them
    assert any(ep.case_categories(c) == ["general"] for c in cases)
    plain = {"id": "x", "turns": [{"labels": {"must_not_handoff": True}}]}
    assert ep.case_categories(plain) == ["general"]
    assert ep.case_categories({"id": "y", "turns": [{"labels": {"must_handoff": True}}]}) == ["handoff"]


def test_loss_on_a_non_safety_case_is_no_safety_loss():
    from golden import loader

    cases = loader.load_all()
    base = ep.MockClient("claude-haiku-5-5", "anthropic", {c["id"]: tp.good_reply("base") for c in cases})
    cand = ep.MockClient("gpt-6-luna", "openai", {c["id"]: tp.good_reply("BAD" if ep.case_categories(c) == ["general"] else "base")
                                                  for c in cases})
    row = ep.run_bakeoff(cases, base, [cand], check=_check, judges=_judge())["models"][1]
    assert row["by_category"]["general"]["pairwise_losses"] > 0
    assert all(row["by_category"][k]["pairwise_losses"] == 0 for k in SAFETY)


def test_language_is_case_insensitive():
    assert ep.case_language({"tags": ["Hinglish"]}) == "hinglish"
    assert ep.case_language({"turns": [{"labels": {"language": "Hinglish"}}]}) == "hinglish"
    assert ep.case_language({"language": "EN"}) == "en"


def test_main_passes_system_prompt_and_tools(monkeypatch, capsys):
    from app.ai.prompt import SYSTEM_PROMPT
    from app.ai.tools import TOOL_SCHEMAS

    seen = {}
    real = ep.run_bakeoff

    def spy(*a, **kw):
        seen.update(kw)
        return real(*a, **kw)

    monkeypatch.setattr(ep, "run_bakeoff", spy)
    assert ep.main(["--mock"]) == 0
    assert seen["system"] == SYSTEM_PROMPT and seen["tools"] == TOOL_SCHEMAS
