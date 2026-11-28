"""The assistant: which one answers, and how the last reply went (PRD 11.4 'Assistant', 11.6, FR-22, FR-60).

* ``get_assistant()`` returns ``app.ai.agent.ClaudeAssistant`` when ``RENEWALS_LLM`` is not
  ``simulated``, ``ANTHROPIC_API_KEY`` is set and that module can be imported; otherwise the
  rule-based ``SimulatedAssistant``. The Claude module is imported lazily, so this package works
  before it exists and with no SDK installed.
* ``record_outcome(kind, reason=None)`` is called once per turn by whoever decides between the
  assistants: ``ok``, ``fallback`` (with a short reason such as ``timeout``) or ``blocked``.
* ``assistant_status()`` is what ``/healthz`` and the console header show:
  ``{mode, last, reason, replies, fallbacks}``.
* ``forget_conversations()`` drops what the assistants keep in memory per renewal. The seeder
  calls it, so **Reset demo** starts every conversation with no remembered miss.
* ``enable_warm_up()`` and ``request_warm_up()`` get the Claude assistant ready before an owner
  is waiting: the SDK is loaded and the prompt cache is written in the background. Only the
  server process turns this on; tests and scripts never do, so they make no network call.

The key itself is never read here: only whether the variable is set (``Settings.has_api_key``).
"""

from __future__ import annotations

import asyncio
import importlib
import importlib.util
import logging
import threading
import time
from typing import Any

from app.config import get_settings

OUTCOMES = ("ok", "fallback", "blocked")
MAX_REASON = 80

_lock = threading.Lock()
_status: dict[str, Any] = {"last": None, "reason": None, "replies": 0, "fallbacks": 0}
_simulated: Any = None

log = logging.getLogger("renewals.assistant")

WARM_UP_EVERY_S = 60.0
"""A warm-up is skipped when the last one started less than this long ago."""

_warm_loop: asyncio.AbstractEventLoop | None = None
_warm_started_at: float | None = None
_warm_running = False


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
    """The assistant to use for the next turn: Claude when it is set up and importable, else the simulated one.

    With ``RENEWALS_RULES_FIRST=on`` the Claude assistant comes with the rules-first router in front of it
    (``app.ai.router``, RR-93); off (the default) it is returned as it is.
    """
    settings = get_settings()
    if settings.assistant_mode == "claude" and _agent_available():
        try:
            module = importlib.import_module("app.ai.agent")
            return _rules_first(module.ClaudeAssistant())
        except Exception:  # the SDK or the module failed to load: the journey still runs
            pass
    return _simulated_assistant()


def _rules_first(model: Any) -> Any:
    """The hook before the model call (RR-93): the router in front of ``model`` when the switch is on, else
    ``model`` itself. A router that cannot load leaves the model in place. Never raises."""
    try:
        from app.ai import router

        if router.enabled():
            return router.RulesFirstAssistant(model)
    except Exception as error:
        log.warning("rules-first router not used: reason=%s", type(error).__name__)
    return model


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


def forget_conversations() -> None:
    """Forget what the assistants keep in memory per renewal (a demo reset, which reuses the renewal ids).

    The rule-based assistant counts a first 'did not understand' per renewal id. There are two of them: the
    one that answers in simulated mode, and the one that stands in when a Claude turn falls back. Without
    this, a miss in a rehearsal made the owner's first unclear message after Reset demo a second miss, and
    the conversation was handed to a person.
    """
    import sys

    global _simulated
    with _lock:
        _simulated = None
        agent = sys.modules.get("app.ai.agent")  # not imported here: this works with no SDK installed
        if agent is not None:
            agent._fallback_assistant = None


def enable_warm_up() -> None:
    """Allow warm-ups on the running event loop. Called once by the server at start-up."""
    global _warm_loop
    _warm_loop = asyncio.get_running_loop()


def disable_warm_up() -> None:
    """Stop warm-ups (server shut-down and tests)."""
    global _warm_loop, _warm_started_at, _warm_running
    _warm_loop = None
    _warm_started_at = None
    _warm_running = False


async def _warm_up() -> None:
    """Load the Claude assistant (the SDK import takes seconds) and write the prompt cache. Never raises."""
    global _warm_running
    try:
        module = await asyncio.to_thread(importlib.import_module, "app.ai.agent")
        await module.warm_up()
    except Exception as error:  # a warm-up is a convenience: the first turn simply does the work itself
        log.warning("assistant warm-up could not run: reason=%s", type(error).__name__)
    finally:
        _warm_running = False


def request_warm_up() -> bool:
    """Ask for a warm-up of the Claude assistant in the background. Safe to call from any thread.

    Does nothing (and returns False) unless the server enabled warm-ups, the Claude assistant is
    the one in use, no warm-up is running and the last one started over a minute ago. The first
    free-text question after a start or a quiet spell is several seconds faster with it.
    """
    global _warm_started_at, _warm_running
    loop = _warm_loop
    if loop is None or loop.is_closed() or _mode_reason() is not None:
        return False
    with _lock:
        now = time.monotonic()
        if _warm_running or (_warm_started_at is not None and now - _warm_started_at < WARM_UP_EVERY_S):
            return False
        _warm_running = True
        _warm_started_at = now
    try:
        asyncio.run_coroutine_threadsafe(_warm_up(), loop)
    except RuntimeError:  # the loop stopped between the check and the call
        _warm_running = False
        return False
    return True
