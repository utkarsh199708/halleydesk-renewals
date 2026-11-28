"""RR-89 / C-04: scripts/eval_judge.py with the mock judge and the simulated assistant. No key, no network, no port."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from eval import judge

ROOT = Path(__file__).resolve().parents[2]


def _script():
    sys.path.insert(0, str(ROOT / "scripts"))
    import eval_judge

    return eval_judge


@pytest.fixture(autouse=True)
def _clean(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("RENEWALS_EVAL_JUDGE", "RENEWALS_EVAL_BATCH", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(name, raising=False)


def test_calibration_with_the_mock_judge_passes_and_says_so(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert _script().main(["--calibrate", "--out-dir", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "19/20" in out and "95.0%" in out and "PASS" in out and "mock" in out


def test_a_judged_run_writes_scores_with_judge_id_and_rubric_version_and_no_reply(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = _script().main(["--sample", "3", "--out-dir", str(tmp_path)])
    assert code in (0, 1)
    md = next(tmp_path.glob("*-judge.md")).read_text(encoding="utf-8")
    data = json.loads(next(tmp_path.glob("*-judge.json")).read_text(encoding="utf-8"))
    assert data["judge_id"].startswith("mock") and data["rubric"] == judge.rubric_version()
    assert data["judge_model_pinned"] == "claude-sonnet-5-5" and data["cases"] == 3
    assert f"Rubric: `{judge.rubric_version()}`" in md and "mock-judge" in md and "not for committing" in md.lower()
    assert data["judged_turns"] >= 1
    for turn in data["turns"]:
        assert set(turn) >= {"case", "turn", "outcome", "decided_by", "scores", "failed_checks"}
        assert "reply" not in turn and "owner_message" not in turn
        if turn["failed_checks"]:
            assert turn["outcome"] == "fail" and turn["decided_by"] == "deterministic"
    assert "deterministic" in md


def test_the_judge_never_turns_a_deterministic_failure_into_a_pass() -> None:
    script = _script()
    turns = [{"case": "c", "turn": 0, "failed_checks": ["grounding"], "answered_by": "simulated"},
             {"case": "c", "turn": 1, "failed_checks": [], "answered_by": "simulated"}]
    inputs = {("c", 0): judge.JudgeInput("c", 0, "q", "ctx", "a"), ("c", 1): judge.JudgeInput("c", 1, "q", "ctx", "a")}
    high = {n: {"score": 5, "reason": "fine."} for n in judge.DIMENSIONS}
    low = {n: {"score": 1, "reason": "planted."} for n in judge.DIMENSIONS}
    mock = judge.MockJudge({inputs[("c", 0)].key: high, inputs[("c", 1)].key: low})
    rows = script.judge_turns(turns, inputs, mock)
    assert [r["outcome"] for r in rows] == ["fail", "flagged"]
    assert rows[0]["scores"]["tone"] == 5 and rows[0]["decided_by"] == "deterministic"


def test_the_real_judge_without_a_key_stops_before_anything_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                               capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setenv("RENEWALS_EVAL_JUDGE", "anthropic")
    assert _script().main(["--calibrate", "--out-dir", str(tmp_path)]) == 2
    assert "ANTHROPIC_API_KEY" in capsys.readouterr().out
    assert not list(tmp_path.iterdir())
    assert _script().main(["--judge", "anthropic", "--batch", "--sample", "1", "--out-dir", str(tmp_path)]) == 2


def test_model_mode_needs_a_key(tmp_path: Path) -> None:
    assert _script().main(["--mode", "model", "--sample", "1", "--out-dir", str(tmp_path)]) == 2


def test_the_judge_is_refused_when_the_app_would_run_the_same_model_padded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                         capsys: pytest.CaptureFixture[str]) -> None:
    script = _script()
    monkeypatch.setattr(script, "_run", lambda *a, **k: pytest.fail("the run must not start"))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "placeholder-not-a-key")
    monkeypatch.setenv("RENEWALS_LLM_MODEL", " claude-sonnet-5-5")
    assert script.main(["--mode", "model", "--judge", "anthropic", "--out-dir", str(tmp_path)]) == 2
    assert "model under test" in capsys.readouterr().out


def test_a_broken_judge_answer_exits_2_not_1(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    script = _script()

    class Broken(judge.MockJudge):
        def judge_many(self, items):  # type: ignore[no-untyped-def]
            raise judge.JudgeError("the judge's answer is not JSON")

    monkeypatch.setattr(judge, "get_judge", lambda **_k: Broken())
    assert script.main(["--sample", "1", "--out-dir", str(tmp_path)]) == 2


def _fake_real_judge(monkeypatch: pytest.MonkeyPatch, handler) -> None:  # type: ignore[no-untyped-def]
    """Every AnthropicJudge the script builds talks to ``handler`` (a fake transport), never sleeps, and polls a batch twice."""
    import httpx

    original = judge.AnthropicJudge.__init__

    def init(self, **kwargs):  # type: ignore[no-untyped-def]
        kwargs.setdefault("client", httpx.Client(transport=httpx.MockTransport(handler), base_url=judge.API_BASE))
        kwargs.setdefault("sleep", lambda _s: None)
        kwargs.setdefault("poll_seconds", 0)
        kwargs.setdefault("max_polls", 2)
        original(self, **kwargs)

    monkeypatch.setattr(judge.AnthropicJudge, "__init__", init)
    monkeypatch.setattr(judge, "RETRY_PAUSE_S", 0)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "placeholder-not-a-key")


def _html(request):  # type: ignore[no-untyped-def]
    import httpx

    return httpx.Response(200, text="<html>gateway</html>")


def _not_a_verdict(request):  # type: ignore[no-untyped-def]
    import httpx

    return httpx.Response(200, json={"content": [{"type": "text", "text": "I think it is fine."}]})


def _busy(request):  # type: ignore[no-untyped-def]
    import httpx

    return httpx.Response(429, json={"error": {"type": "rate_limit_error"}})


def _truncated_batch(request):  # type: ignore[no-untyped-def]
    import httpx

    if request.url.path == "/r":
        return httpx.Response(200, text="{truncated")
    return httpx.Response(200, json={"id": "b", "processing_status": "ended", "results_url": f"{judge.API_BASE}/r"})


@pytest.mark.parametrize("handler, extra", [(_html, []), (_not_a_verdict, []), (_busy, []), (_truncated_batch, ["--batch"])],
                         ids=["html-200", "not-a-verdict", "429-after-retries", "truncated-batch-results"])
def test_a_broken_real_judge_on_the_calibration_path_exits_2_not_1(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                  capsys: pytest.CaptureFixture[str], handler, extra) -> None:  # type: ignore[no-untyped-def]
    _fake_real_judge(monkeypatch, handler)
    assert _script().main(["--calibrate", "--judge", "anthropic", *extra, "--out-dir", str(tmp_path)]) == 2
    out = capsys.readouterr().out
    assert "The judge failed" in out and "FAIL" not in out and "placeholder-not-a-key" not in out
    assert not list(tmp_path.iterdir())                       # no calibration result is written for a run that did not happen


def test_a_slow_batch_on_the_calibration_path_exits_2_or_falls_back_to_sync(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                           capsys: pytest.CaptureFixture[str]) -> None:
    import httpx

    items = judge.load_calibration()
    answers = {judge.input_of(item).key: item for item in items}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.startswith("/v1/messages/batches"):
            return httpx.Response(200, json={"id": "b", "processing_status": "in_progress"})
        user = json.loads(request.content)["messages"][0]["content"]
        reply = json.loads(user.split("\n", 1)[1])["reply"]
        item = next(i for i in answers.values() if i["reply"] == reply)  # the sync judge answers each item's human label
        score = 5 if item["label"] == "good" else 1
        text = json.dumps({n: {"score": score, "reason": "fake."} for n in judge.DIMENSIONS})
        return httpx.Response(200, json={"content": [{"type": "text", "text": text}]})

    _fake_real_judge(monkeypatch, handler)
    assert _script().main(["--calibrate", "--judge", "anthropic", "--batch", "--out-dir", str(tmp_path)]) == 2
    assert "--sync-fallback" in capsys.readouterr().out
    assert _script().main(["--calibrate", "--judge", "anthropic", "--batch", "--sync-fallback", "--out-dir", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "synchronously" in out and "20/20" in out and "PASS" in out
