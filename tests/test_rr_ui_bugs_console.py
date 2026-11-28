"""RR-118/121/122/126: console and phone UI bugs. Static checks plus Node logic; no key, no network."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CONSOLE = (ROOT / "web/js/console.js").read_text(encoding="utf-8")
DETAIL = (ROOT / "web/js/console-detail.js").read_text(encoding="utf-8")
PHONE = (ROOT / "web/js/phone.js").read_text(encoding="utf-8")


def _fn(text, name):
    start = re.search(rf"^(export )?function {name}\(", text, re.M).start()
    depth = 0
    for pos in range(text.index("{", start), len(text)):
        depth += {"{": 1, "}": -1}.get(text[pos], 0)
        if depth == 0:
            return text[start:pos + 1].replace("export ", "", 1)
    raise AssertionError(name)


def test_rr118_needs_key_includes_taken_over():
    body = _fn(CONSOLE, "drawNeeds")
    shape = re.search(r"const shape = list\.map\(.*\);", body).group(0)
    assert "row.taken_over" in shape


def test_rr121_offset_is_stable_across_polls():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    assert "function nextOffset(" in CONSOLE
    # Server "now" has whole-second resolution: simulate polls every 2 s with a fixed true offset.
    script = _fn(CONSOLE, "nextOffset") + """
let off = 0, shown = [];
const trueOffset = 1234;
let prev = null;
for (let t = 0; t < 60000; t += 2000) {
  const received = 1000000 + t + Math.floor(Math.random() * 60);
  const serverNow = Math.floor((received + trueOffset) / 1000) * 1000;
  off = nextOffset(prev, serverNow, received);
  prev = off;
  shown.push(off);
}
process.stdout.write(JSON.stringify(shown));
"""
    out = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=60, check=True)
    offsets = json.loads(out.stdout)
    assert max(offsets) - min(offsets) < 1, "offset must not wander between polls"


def test_rr121_clock_ticks_faster_than_once_a_second():
    assert re.search(r"setInterval\(tickClock, (\d+)\)", CONSOLE)
    assert int(re.search(r"setInterval\(tickClock, (\d+)\)", CONSOLE).group(1)) <= 250


def test_rr122_take_over_in_detail_after_handoff():
    draw = _fn(DETAIL, "draw")
    assert "taken_over" in draw
    assert "handled_by === \"operator\"\n  if (!withPerson)" not in draw


def test_rr122_note_sits_under_the_button():
    assert re.search(r"root\.append\(head, badges, actions, note,", DETAIL)


def test_rr122_api_detail_has_taken_over():
    from fastapi.testclient import TestClient  # noqa: F401
    src = (ROOT / "app/api/console.py").read_text(encoding="utf-8")
    assert '"taken_over"' in src


def test_rr126_busy_enter_gives_a_cue_and_keeps_text():
    block = re.search(r'el\.composer\.addEventListener\("submit".*?\n\}\);', PHONE, re.S).group(0)
    assert "state.sending" in block and "showNotice" in block
    assert block.index("showNotice") < block.index('el.input.value = ""')
    assert 'clearNotice("busy")' in PHONE
