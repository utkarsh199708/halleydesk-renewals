"""RR-24: the pinned strip's clock must not jump when the elapsed time gains a digit.

Before the fix the live tick read "0 min 9 s" then "0 min 10 s": one character wider, in a
right-aligned, wrapping line with no reserved width, so the numbers slid left and the sentence
after it could wrap onto a new line, making the pinned strip taller. The fixed detail panel's top
was only re-measured on scroll and resize, so it was then left sitting under the taller strip.

Runs with no key and no network. The formatter checks run the real function in Node when Node is
installed (it is on CI runners) and are skipped otherwise.
"""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DETAIL_JS = ROOT / "web" / "js" / "console-detail.js"
CONSOLE_JS = ROOT / "web" / "js" / "console.js"
CSS = ROOT / "web" / "css" / "console.css"

# The widest under-an-hour reading, "59 min 59 s"; the tick reserves this many character widths.
WIDEST_TICK_CH = 11


def _function_source(text, name):
    """The source of one top-level `export function name(...) {...}` (brace matched)."""
    start = text.index(f"export function {name}(")
    depth = 0
    for pos in range(text.index("{", start), len(text)):
        depth += {"{": 1, "}": -1}.get(text[pos], 0)
        if depth == 0:
            return text[start:pos + 1].replace("export ", "", 1)
    raise AssertionError(f"unbalanced braces in {name}")


def _format_all(seconds):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    source = DETAIL_JS.read_text(encoding="utf-8")
    script = (
        _function_source(source, "formatDays") + "\n"
        + _function_source(source, "formatDuration") + "\n"
        + f"process.stdout.write(JSON.stringify({json.dumps(seconds)}.map(formatDuration)));"
    )
    out = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=60, check=True)
    return json.loads(out.stdout)


def _css_rule(selector):
    match = re.search(rf"(?m)^{re.escape(selector)}\s*\{{([^}}]*)\}}", CSS.read_text(encoding="utf-8"))
    assert match, selector
    return match.group(1)


def test_tick_keeps_its_width_when_the_seconds_gain_a_digit():
    readings = _format_all([9, 10, 59, 60, 69, 70, 3599])
    assert readings[0] == "0 min 09 s" and readings[1] == "0 min 10 s"
    assert len(readings[0]) == len(readings[1])          # the 9 -> 10 second jump
    assert len(readings[2]) == len(readings[3])          # 59 s -> 1 min must not shrink
    assert len(readings[4]) == len(readings[5])
    assert readings[6] == "59 min 59 s"


def test_tick_never_shrinks_and_fits_its_reserved_width_under_an_hour():
    readings = _format_all(list(range(0, 3600)))
    lengths = [len(text) for text in readings]
    assert all(later >= earlier for earlier, later in zip(lengths, lengths[1:]))
    assert max(lengths) <= WIDEST_TICK_CH
    # inside any one minute the reading is a constant width (seconds always two digits)
    for minute in range(60):
        assert len(set(lengths[minute * 60:(minute + 1) * 60])) == 1, minute


def test_tick_reserves_a_fixed_width_and_does_not_wrap():
    rule = _css_rule(".strip-tick")
    assert re.search(r"white-space:\s*nowrap", rule)
    assert re.search(r"font-variant-numeric:\s*tabular-nums", rule)
    assert re.search(r"display:\s*inline-block", rule)
    assert re.search(rf"min-width:\s*{WIDEST_TICK_CH}ch", rule)


def test_ticking_re_measures_the_strip_for_the_detail_panel():
    text = CONSOLE_JS.read_text(encoding="utf-8")
    body = text[text.index("function tickClock()"):text.index("function placeDetail()")]
    assert "placeDetail()" in body
