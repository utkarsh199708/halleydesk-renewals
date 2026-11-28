"""RR-132 review fixes: hidden rows must not stay selected, and the polled bulk table must not
rebuild (and drop keyboard focus) when nothing changed. Runs the real functions under node."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.test_rr17_console_bulk import js_function

SOURCE = (Path(__file__).resolve().parents[1] / "web" / "js" / "console-tools.js").read_text(encoding="utf-8")


def run_node(script: str):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    result = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=60, check=True)
    return json.loads(result.stdout)


def test_switching_dealer_drops_picks_that_are_no_longer_shown() -> None:
    script = (
        "const picked = new Set([1, 2]);\n"
        + js_function(SOURCE, "function prunePicked(")
        + "\nconst removed = prunePicked([{ id: 2 }, { id: 3 }]);\n"
        "process.stdout.write(JSON.stringify({ removed, picked: [...picked] }));"
    )
    out = run_node(script)
    assert out == {"removed": 1, "picked": [2]}


def test_render_bulk_prunes_before_counting_and_sending() -> None:
    body = js_function(SOURCE, "function renderBulk(")
    assert body.index("prunePicked(") < body.index("bulkRedrawNeeded(")


def test_bulk_table_is_not_rebuilt_when_nothing_changed_or_a_checkbox_has_focus() -> None:
    script = (
        "const sortState = { book: { sort: 'owner_name', order: 'asc' } };\n"
        "let drawnKey = '';\n"
        "let focused = false;\n"
        "const document = { activeElement: { matches: () => focused, closest: () => ({}) } };\n"
        + js_function(SOURCE, "function bulkRedrawNeeded(")
        + "\nconst a = [{ id: 1, state: 'open' }];\nconst b = [{ id: 1, state: 'sent' }];\n"
        "const r = [];\n"
        "r.push(bulkRedrawNeeded(a, 0));\n"      # first draw
        "r.push(bulkRedrawNeeded(a, 0));\n"      # identical poll: skip
        "focused = true;\n"
        "r.push(bulkRedrawNeeded(b, 0));\n"      # changed but a checkbox has focus: wait
        "focused = false;\n"
        "r.push(bulkRedrawNeeded(b, 0));\n"      # focus left: redraw
        "focused = true;\n"
        "r.push(bulkRedrawNeeded(a, 1));\n"      # something was pruned: redraw even with focus
        "process.stdout.write(JSON.stringify(r));"
    )
    assert run_node(script) == [True, False, False, True, True]
