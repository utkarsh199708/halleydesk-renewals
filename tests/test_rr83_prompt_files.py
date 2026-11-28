"""RR-83: the assistant prompts live in versioned files; the text sent to the model is unchanged.

The golden hashes below were taken from the Python-string prompt before it was moved (partner
"Demo Motors Insurance Broking"). If one fails, the text the model sees (and so the cache prefix and
every stored history key) has changed: that is a wording change and must be made on purpose.
"""
from __future__ import annotations

import datetime
import hashlib
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.ai import prompt
from app.ai.tools import TOOL_SCHEMAS

PARTNER = "Demo Motors Insurance Broking"
GOLDEN_SYSTEM_SHA = "05f18f2f52081c39ee956e7b06c7e50321c6cbd7016259585e1758a4dcc8c73f"
GOLDEN_SYSTEM_LEN = 17684
# The pin changed on purpose: RR-15 changed the compare_quotes tool schema (a new description and the
# ``sort`` property), and the history key hashes the tool schemas. The system prompt is unchanged (its
# pin above still holds). Stored assistant histories are dropped once under the new key, as intended.
# Before RR-15 the key was 4aae04035f3defb36989c8408ef2f87944fae6656cb39f0fcf8341105fd7648e.
GOLDEN_HISTORY_KEY = "69b20e17e4cdb27993bc9eb395bf4bbd36673af61583d61797f9006bc32743d4"  # model "model-x", demo partner prompt
GOLDEN_TURN = {
    "min": "c90631e076b43328796af2d560ec2616f07f738944a7b9f8a71c79b1235c893c",
    "full": "42a1e62bf8be587a2652a51fe8bd0b0e11942e831d33eba3723501cedf62f961",
    "open": "eab913a65ad7b56e803cf191dd72436b314ab80be55d11ea3e1f9d819c8c65ca",
}
PROMPTS = Path(prompt.__file__).parent / "prompts"


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_system_prompt_from_files_matches_golden():
    text = prompt.build_system_prompt(PARTNER)
    assert len(text) == GOLDEN_SYSTEM_LEN
    assert sha(text) == GOLDEN_SYSTEM_SHA


def test_history_key_unchanged():
    assert prompt.history_key("model-x", prompt.build_system_prompt(PARTNER)) == GOLDEN_HISTORY_KEY


def test_turn_context_text_matches_golden():
    ctx = SimpleNamespace(state="insurer_chosen", language="hinglish", now=datetime.datetime(2026, 11, 5),
                          operator_note="  call  you  ")
    chosen = {"chosen": {"insurer_name": "X", "premium": 1}, "payment": {"status": "open", "link_expired": True}}
    assert sha(prompt.turn_context(SimpleNamespace())) == GOLDEN_TURN["min"]
    assert sha(prompt.turn_context(ctx, chosen=chosen, comparison={"a": 1})) == GOLDEN_TURN["full"]
    due = SimpleNamespace(state="due", language="en", now=datetime.date(2026, 1, 2))
    assert sha(prompt.turn_context(due, chosen={"chosen": {"insurer_name": "Y"}, "payment": {"status": "open"}})) == GOLDEN_TURN["open"]


def test_files_exist_and_system_has_only_the_two_placeholders():
    system = (PROMPTS / "system.md").read_text(encoding="utf-8")
    assert (PROMPTS / "turn_context.md").is_file()
    assert set(re.findall(r"(?<!\{)\{(\w+)\}(?!\})", system)) == {"partner", "heading"}


def test_cache_prefix_is_the_same_objects_on_every_request():
    assert prompt.SYSTEM_PROMPT is prompt.SYSTEM_PROMPT
    first = (prompt.SYSTEM_PROMPT, TOOL_SCHEMAS, prompt.history_key())
    prompt.turn_context(SimpleNamespace(state="due"))  # a turn must not touch the prefix
    second = (prompt.SYSTEM_PROMPT, TOOL_SCHEMAS, prompt.history_key())
    assert first[0] is second[0] and first[1] is second[1] and first[2] == second[2]


def test_prompt_version_is_hash_plus_human_version():
    assert re.fullmatch(r"\d+\.\d+\.\d+\+[0-9a-f]{12}", prompt.PROMPT_VERSION)
    assert prompt.PROMPT_VERSION.startswith(prompt.PROMPT_HUMAN_VERSION + "+")
    files = (PROMPTS / "system.md").read_bytes() + b"\0" + (PROMPTS / "turn_context.md").read_bytes()
    assert prompt.PROMPT_VERSION.endswith(hashlib.sha256(files).hexdigest()[:12])


def _copy(tmp_path):
    for name in ("system.md", "turn_context.md"):
        (tmp_path / name).write_bytes((PROMPTS / name).read_bytes())
    return tmp_path


def test_loader_accepts_the_shipped_files(tmp_path):
    assert prompt.load_prompt_files(_copy(tmp_path)).version == prompt.PROMPT_VERSION


def test_loader_fails_fast_on_missing_file(tmp_path):
    d = _copy(tmp_path)
    (d / "turn_context.md").unlink()
    with pytest.raises(RuntimeError, match="turn_context.md"):
        prompt.load_prompt_files(d)


def test_loader_fails_fast_on_malformed_files(tmp_path):
    d = _copy(tmp_path)
    (d / "system.md").write_text("You are Ria of {partner}. {oops}", encoding="utf-8")
    with pytest.raises(RuntimeError):
        prompt.load_prompt_files(d)
    d = _copy(tmp_path)
    (d / "turn_context.md").write_text("=== heading_line ===\nonly one section\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="section"):
        prompt.load_prompt_files(d)
    (d / "system.md").write_text("", encoding="utf-8")
    with pytest.raises(RuntimeError):
        prompt.load_prompt_files(d)


def test_files_edited_at_runtime_fail_fast(monkeypatch, tmp_path):
    d = _copy(tmp_path)
    monkeypatch.setattr(prompt, "PROMPTS_DIR", d)
    prompt.check_prompt_files_unchanged()
    (d / "system.md").write_text((d / "system.md").read_text(encoding="utf-8") + "\nextra", encoding="utf-8")
    with pytest.raises(RuntimeError, match="changed"):
        prompt.check_prompt_files_unchanged()


def test_loader_rejects_a_duplicate_turn_section(tmp_path):
    d = _copy(tmp_path)
    with (d / "turn_context.md").open("a", encoding="utf-8") as fh:
        fh.write("=== state ===\nSTATE OVERRIDDEN: {state}\n")
    with pytest.raises(RuntimeError, match="more than once"):
        prompt.load_prompt_files(d)


def test_loader_rejects_a_stray_brace_in_a_turn_section(tmp_path):
    d = _copy(tmp_path)
    text = (d / "turn_context.md").read_text(encoding="utf-8").replace("{quote}", "{quote} {")
    (d / "turn_context.md").write_text(text, encoding="utf-8")
    with pytest.raises(RuntimeError, match="malformed"):
        prompt.load_prompt_files(d)
