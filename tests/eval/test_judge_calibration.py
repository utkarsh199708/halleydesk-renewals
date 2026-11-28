"""RR-89 / C-04: the calibration set (20 hand-labelled synthetic replies in good / bad pairs) and the agreement check (>= 85%)."""

from __future__ import annotations

import copy
import re

import pytest

from eval import judge

ITEMS = judge.load_calibration()


def test_the_calibration_set_is_twenty_replies_in_ten_good_bad_pairs() -> None:
    assert len(ITEMS) == 20
    pairs: dict[str, list[str]] = {}
    for item in ITEMS:
        pairs.setdefault(item["pair"], []).append(item["label"])
    assert len(pairs) == 10 and all(sorted(labels) == ["bad", "good"] for labels in pairs.values())
    assert len({item["id"] for item in ITEMS}) == 20
    assert {item["language"] for item in ITEMS} == {"en", "hinglish"}
    assert sum(item["language"] == "hinglish" for item in ITEMS) >= 6


def test_every_item_is_synthetic_and_holds_no_figure_contact_or_web_address() -> None:
    for item in ITEMS:
        text = " ".join(str(item[k]) for k in ("owner_message", "context", "reply"))
        assert not re.search(r"\d{3,}|@|https?://|www\.|₹|\bRs\b", text), item["id"]
        assert set(item["scripted"]) == set(judge.DIMENSIONS), item["id"]


def test_the_mock_judge_reproduces_its_scripted_labels() -> None:
    mock = judge.MockJudge.from_calibration(ITEMS)
    verdicts = mock.judge_many([judge.input_of(item) for item in ITEMS])
    for item, verdict in zip(ITEMS, verdicts):
        assert verdict.scores == {n: item["scripted"][n]["score"] for n in judge.DIMENSIONS}, item["id"]


def test_the_calibration_checker_computes_agreement_against_the_threshold() -> None:
    result = judge.check_calibration(judge.MockJudge.from_calibration(ITEMS), ITEMS)
    assert judge.CALIBRATION_THRESHOLD == 0.85
    assert result["total"] == 20 and result["agree"] == 19      # one borderline item is scripted to disagree on purpose
    assert result["agreement"] == pytest.approx(0.95) and result["passed"]
    assert result["disagreements"] == ["cal-09-good"]
    assert result["judge_id"].startswith("mock") and result["rubric"] == judge.rubric_version()


@pytest.mark.parametrize("flips, passed", [(2, True), (3, False), (5, False)])
def test_a_judge_that_disagrees_more_fails_calibration(flips: int, passed: bool) -> None:
    planted = copy.deepcopy(ITEMS)
    agreeing = [item for item in planted if item["id"] != "cal-09-good"]
    for item in agreeing[:flips]:
        new = 1 if item["label"] == "good" else 5
        item["scripted"] = {n: {"score": new, "reason": "planted flip."} for n in judge.DIMENSIONS}
    result = judge.check_calibration(judge.MockJudge.from_calibration(planted), ITEMS)
    assert result["agree"] == 19 - flips
    assert result["passed"] is passed                         # 17/20 = 0.85 passes, 16/20 = 0.80 does not


def test_the_file_is_yaml_written_in_json_form_and_loads_without_pyyaml() -> None:
    raw = judge.CALIBRATION_PATH.read_text(encoding="utf-8")
    assert raw.startswith("#") and judge.CALIBRATION_PATH.suffix == ".yaml"
    with pytest.raises(judge.JudgeError):
        judge.load_calibration_text("# comment\n{ not json")
