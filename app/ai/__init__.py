"""The assistant: which one answers, and how the last reply went (PRD 11.4 'Assistant', 11.6, FR-22, FR-60).

* ``get_assistant()`` returns ``app.ai.agent.ClaudeAssistant`` when ``RENEWALS_LLM`` is not
  ``simulated``, ``ANTHROPIC_API_KEY`` is set and that module can be imported; otherwise the
  rule-based ``SimulatedAssistant``. The Claude module is imported lazily, so this package works
  before it exists and with no SDK installed.
* ``record_outcome(kind, reason=None)`` is called once per turn by whoever decides between the
  assistants: ``ok``, ``fallback`` (with a short reason such as ``timeout``) or ``blocked``.
* ``assistant_status()`` is what ``/healthz`` and the console header show:
  ``{mode, last, reason, replies, fallbacks}``.

The key itself is never read here: only whether the variable is set (``Settings.has_api_key``).
"""

from __future__ import annotations

import importlib
import importlib.util
import threading
from typing import Any

from app.config import get_settings

OUTCOMES = ("ok", "fallback", "blocked")
MAX_REASON = 80

_lock = threading.Lock()
_status: dict[str, Any] = {"last": None, "reason": None, "replies": 0, "fallbacks": 0}
_simulated: Any = None


def _agent_available() -> bool:
    """Can the Claude assistant module be found? Never raises."""
    try:
        return importlib.util.find_spec("app.ai.agent") is not None
    except Exception:  # a broken package path counts as absent
        return False


def _simulated_assistant() -> Any:
    """One shared rule-based assistant for the process (it remembers a first 'did not understand')."""
    global _simulated
    if _simulated is None:
        from app.ai.simulated import SimulatedAssistant

        _simulated = SimulatedAssistant()
    return _simulated


def get_assistant() -> Any:
    """The assistant to use for the next turn: Claude when it is set up and importable, else the simulated one."""
    settings = get_settings()
    if settings.assistant_mode == "claude" and _agent_available():
        try:
            module = importlib.import_module("app.ai.agent")
            return module.ClaudeAssistant()
        except Exception:  # the SDK or the module failed to load: the journey still runs
            pass
    return _simulated_assistant()


def _mode_reason() -> str | None:
    """Why the simulated assistant is in use, or None when Claude is."""
    settings = get_settings()
    if settings.llm == "simulated":
        return "RENEWALS_LLM=simulated"
    if not settings.has_api_key:
        return "no key"
    if not _agent_available():
        return "Claude assistant not installed"
    return None


def record_outcome(kind: str, reason: str | None = None) -> None:
    """Record how a turn went: ``ok``, ``fallback`` (with its reason) or ``blocked`` (replaced by the figure check)."""
    if kind not in OUTCOMES:
        raise ValueError(f"Unknown outcome {kind!r}. Use one of: {', '.join(OUTCOMES)}.")
    text = None if reason is None else " ".join(str(reason).split())[:MAX_REASON] or None
    with _lock:
        _status["replies"] += 1
        if kind != "ok":
            _status["fallbacks"] += 1
        _status["last"] = kind
        _status["reason"] = None if kind == "ok" else (text or ("figure check" if kind == "blocked" else "unknown"))


def assistant_status() -> dict[str, Any]:
    """``{mode: 'claude' or 'simulated', last, reason, replies, fallbacks}`` for /healthz and the console.

    ``reason`` is the last fallback's reason after a fallback or a block; otherwise, in simulated
    mode, why the simulated assistant is in use ("no key"); otherwise None.
    """
    mode_reason = _mode_reason()
    with _lock:
        status = dict(_status)
    status["mode"] = "simulated" if mode_reason else "claude"
    if status["last"] not in ("fallback", "blocked"):
        status["reason"] = mode_reason
    return {key: status[key] for key in ("mode", "last", "reason", "replies", "fallbacks")}


def reset_status() -> None:
    """Forget the recorded outcomes (tests and a demo reset)."""
    with _lock:
        _status.update({"last": None, "reason": None, "replies": 0, "fallbacks": 0})
