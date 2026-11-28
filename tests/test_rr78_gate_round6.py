"""RR-78 gate round 6: phone masking must run in linear time on long runs of whitespace.

A digit followed by a long run of spaces (plain, ideographic, or spaces mixed with zero-width
characters) and then a non-digit made the separator regex try every way of splitting the run
(roughly n^4). One padded owner message then stalled every review endpoint for its week.

The timing checks run in a child process with a hard timeout, so a regression fails in seconds
instead of hanging the suite. The two observations from the same gate are covered too: up to six
punctuation separators between groups (spaces around them are free), and a combining mark that
floats on a separator space.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from typing import Any

import pytest

from app.config import ROOT
from app.review import masking

LIMIT_SECONDS = 0.5
A, B = "98765", "43210"
TEN = A + B

SHAPES = {
    "spaces": '"1" + " " * 2000 + "x"',
    "space_zwsp": '"1" + " \\u200b" * 1000 + "x"',
    "ideographic": '"12 " + "\\u3000" * 2000',
    "tabs_and_nbsp": '"1" + " \\t\\u00a0\\u2003" * 500 + "x"',
    "space_dot": '"1" + " ." * 1000 + "x"',
    "dashes": '"1" + "-" * 2000 + "x"',
    "mixed_punct": '"1" + " .-/_( " * 300 + "x"',
    "digit_space_pairs": '"1 " * 1000 + "x"',
    "digits_then_spaces": '"98765" + " " * 2000 + "43210" + " " * 2000 + "x"',
    "combining": '"1" + " \\u0301" * 1000 + "x"',
}


def time_in_child(expression: str) -> float:
    """Seconds ``scrub_text(<expression>)`` takes, measured in a child process that is killed after 30 s."""
    code = (
        "import json, time\n"
        "from app.review.masking import scrub_text\n"
        f"text = {expression}\n"
        "start = time.perf_counter()\n"
        "scrub_text(text)\n"
        "print(json.dumps(time.perf_counter() - start))\n"
    )
    env = {**os.environ}
    env.pop("ANTHROPIC_API_KEY", None)
    try:
        result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT, env=env, timeout=30)
    except subprocess.TimeoutExpired:
        pytest.fail(f"scrub_text({expression}) ran for more than 30 s")
    assert result.returncode == 0, result.stderr
    return float(json.loads(result.stdout.strip().splitlines()[-1]))


@pytest.mark.parametrize("name", sorted(SHAPES))
def test_masking_is_fast_on_long_whitespace_and_separator_runs(name: str) -> None:
    elapsed = time_in_child(SHAPES[name])
    assert elapsed < LIMIT_SECONDS, f"{name}: {elapsed:.2f} s"


def test_a_long_run_of_spaces_between_two_groups_is_still_one_separator() -> None:
    out = masking.scrub_text(f"ring {A}{' ' * 50}{B} now")
    assert re.sub(r"\D", "", out) == "10" and "•" in out


@pytest.mark.parametrize("sep", [" . - / ", ".-/_(", " ( - ) ", ". . . . . .", "-–-—-−"])
def test_up_to_six_punctuation_separators_with_free_spaces_still_join_the_groups(sep: str) -> None:
    out = masking.scrub_text(f"ring {A}{sep}{B} now")
    assert re.sub(r"\D", "", out) == "10", ascii(out)


def test_a_combining_mark_floating_on_a_separator_does_not_split_the_number() -> None:
    for mark in ("́", "̀", "̲", "⃝"):
        out = masking.scrub_text(f"ring {A} {mark} {B} now")
        assert re.sub(r"\D", "", out) == "10", ascii(out)


def test_a_combining_mark_on_a_letter_is_left_alone() -> None:
    text = "café café कार done"  # an accent and a Devanagari vowel sign on letters
    assert masking.scrub_text(text) == text


def test_a_padded_owner_message_does_not_stall_the_review_endpoints(client: Any, make_renewal: Any) -> None:
    rid = make_renewal()["id"]
    padded = "Policy no 1" + " " * 1985 + "ok"
    assert len(padded) <= 2000
    assert client.post(f"/api/sim/conversations/{rid}/inbound", json={"kind": "text", "text": padded}).status_code == 200
    mixed = "1" + " ​" * 990 + "x"
    assert client.post(f"/api/sim/conversations/{rid}/inbound", json={"kind": "text", "text": mixed}).status_code == 200
    for url in (f"/api/review/transcripts/{rid}", f"/api/review/transcripts/{rid}?format=csv",
                "/api/review/transcripts?from=2026-11-23&to=2026-11-29", "/api/review/counts?week=2026-W48",
                "/api/review/sample?week=2026-W48&seed=pad&size=20"):
        start = time.perf_counter()
        response = client.get(url)
        elapsed = time.perf_counter() - start
        assert response.status_code == 200, url
        assert elapsed < 2.0, f"{url}: {elapsed:.2f} s"
