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
