"""RR-97: mechanical tool-schema translation between provider formats, and the interface."""

import copy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT, ROOT / "scripts", ROOT / "tests"):
    sys.path.insert(0, str(p))

import eval_providers as ep  # noqa: E402

from app.ai.tools import TOOL_SCHEMAS  # noqa: E402


def test_openai_translation_is_mechanical_and_reversible():
    before = copy.deepcopy(TOOL_SCHEMAS)
    out = ep.to_openai_tools(TOOL_SCHEMAS)
    assert TOOL_SCHEMAS == before  # input not mutated
    assert len(out) == len(TOOL_SCHEMAS)
    for src, dst in zip(TOOL_SCHEMAS, out):
        assert dst["type"] == "function"
        assert dst["function"]["name"] == src["name"]
        assert dst["function"]["description"] == src["description"]
        assert dst["function"]["parameters"] == src["input_schema"]
    assert ep.from_openai_tools(out) == [{k: v for k, v in t.items() if k != "strict"} for t in TOOL_SCHEMAS]


def test_gemini_translation_drops_unsupported_keys_keeps_the_rest():
    tool = {"name": "t", "description": "d", "input_schema": {
        "type": "object", "additionalProperties": False, "required": ["a"],
        "properties": {"a": {"type": "string", "enum": ["x", "y"]}, "b": {"type": "array", "items": {"type": "integer"}}}}}
    out = ep.to_gemini_tools([tool])
    decl = out[0]["function_declarations"][0]
    assert decl["name"] == "t" and decl["description"] == "d"
    params = decl["parameters"]
    assert "additionalProperties" not in params
    assert params["required"] == ["a"]
    assert params["properties"]["a"]["enum"] == ["x", "y"]
    assert params["properties"]["b"]["items"] == {"type": "integer"}


def test_every_real_tool_translates_for_every_provider():
    for provider in ep.PROVIDERS.values():
        out = provider.translate_tools(TOOL_SCHEMAS)
        assert len(out) >= 1


def test_translate_tool_call_reply_back_to_neutral():
    call = ep.neutral_tool_call_from_openai({"id": "c1", "function": {"name": "get_quotes", "arguments": '{"x": 1}'}})
    assert call == {"id": "c1", "name": "get_quotes", "input": {"x": 1}}


def test_deepseek_is_excluded():
    assert "deepseek" not in ep.PROVIDERS
    try:
        ep.provider("deepseek")
    except ValueError as exc:
        assert "excluded" in str(exc)
    else:
        raise AssertionError("deepseek must be refused")


def test_gemini_translation_keeps_a_property_named_additional_properties():
    tool = {"name": "t", "description": "", "input_schema": {
        "type": "object", "additionalProperties": False,
        "properties": {"additionalProperties": {"type": "string"}}}}
    params = ep.to_gemini_tools([tool])[0]["function_declarations"][0]["parameters"]
    assert "additionalProperties" in params["properties"] and params["properties"]["additionalProperties"] == {"type": "string"}
    assert params.get("additionalProperties") is None
