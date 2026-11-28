"""RR-97: the real-run path is off by default; keys by env var name only; the app calls only Anthropic."""

import ast
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT, ROOT / "scripts", ROOT / "tests"):
    sys.path.insert(0, str(p))

import eval_providers as ep  # noqa: E402

FOREIGN = ("openai", "litellm", "google.generativeai", "google.genai", "vertexai", "sarvamai", "mistralai", "cohere", "deepseek",
           "eval_providers", "eval.providers")


def test_real_run_is_off_by_default(monkeypatch):
    for name in (ep.REAL_RUN_FLAG, ep.FOUNDER_YES_FLAG):
        monkeypatch.delenv(name, raising=False)
    assert ep.real_run_enabled() is False
    with pytest.raises(ep.RealRunDisabled) as exc:
        ep.real_client("gpt-6-luna")
    assert "founder" in str(exc.value).lower()


def test_flag_alone_is_not_enough(monkeypatch):
    monkeypatch.setenv(ep.REAL_RUN_FLAG, "1")
    monkeypatch.delenv(ep.FOUNDER_YES_FLAG, raising=False)
    assert ep.real_run_enabled() is False


def test_missing_key_error_names_the_variable_not_a_value(monkeypatch):
    monkeypatch.setenv(ep.REAL_RUN_FLAG, "1")
    monkeypatch.setenv(ep.FOUNDER_YES_FLAG, "1")
    monkeypatch.setenv("RENEWALS_BAKEOFF_KEY_OPENAI", "sk-should-never-print-123")
    monkeypatch.delenv("RENEWALS_BAKEOFF_KEY_GEMINI", raising=False)
    with pytest.raises(ep.RealRunDisabled) as exc:
        ep.real_client("gemini-2.5-flash-lite")
    assert "RENEWALS_BAKEOFF_KEY_GEMINI" in str(exc.value)
    assert "sk-should-never-print" not in str(exc.value)


def test_anthropic_baseline_needs_no_founder_yes_names_its_own_key():
    assert ep.provider("anthropic").key_env == "ANTHROPIC_API_KEY"
    assert ep.provider("anthropic").needs_founder_yes is False
    for name in ("openai", "gemini", "sarvam"):
        assert ep.provider(name).needs_founder_yes is True
        assert ep.provider(name).key_env.startswith("RENEWALS_BAKEOFF_KEY_")


def test_no_secret_value_in_module_source():
    src = (ROOT / "scripts" / "eval_providers.py").read_text()
    assert "sk-" not in src and "AIza" not in src


def test_app_imports_only_the_anthropic_client():
    imported: set[str] = set()
    for path in (ROOT / "app").rglob("*.py"):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported |= {a.name for a in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module)
    bad = sorted(m for m in imported if any(m == f or m.startswith(f + ".") for f in FOREIGN))
    assert bad == []
    assert "anthropic" in imported


def test_app_has_no_provider_endpoint_strings():
    for path in (ROOT / "app").rglob("*.py"):
        text = path.read_text().lower()
        for marker in ("api.openai.com", "generativelanguage.googleapis.com", "api.sarvam.ai", "deepseek"):
            assert marker not in text, (path, marker)


def test_baseline_real_client_also_needs_the_flag(monkeypatch):
    for name in (ep.REAL_RUN_FLAG, ep.FOUNDER_YES_FLAG):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy-not-a-key")
    with pytest.raises(ep.RealRunDisabled) as exc:
        ep.real_client("claude-haiku-5-5")
    assert ep.REAL_RUN_FLAG in str(exc.value)


def test_baseline_needs_only_the_real_flag_not_founder_yes(monkeypatch):
    monkeypatch.setenv(ep.REAL_RUN_FLAG, "1")
    monkeypatch.delenv(ep.FOUNDER_YES_FLAG, raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(ep.RealRunDisabled) as exc:  # passes the flag gate, stops at the missing key
        ep.real_client("claude-haiku-5-5")
    assert "ANTHROPIC_API_KEY" in str(exc.value)


def test_deepseek_model_names_are_refused_whatever_the_provider():
    with pytest.raises(ValueError):
        ep.MockClient("deepseek-chat", "openai", {})
    with pytest.raises(ValueError):
        ep.real_client("deepseek-chat")
