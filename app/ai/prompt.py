"""The Claude assistant's prompt (PRD 11.6, FR-18, FR-19, rule R-12).

Three things live here:

* ``SYSTEM_PROMPT``   built once, when this module is first imported, from the partner name in the
  settings. It never changes while the process runs: the model's stored reasoning stays valid only
  while the system prompt and the tool list sent before it are unchanged.
* ``turn_context(ctx)``  the short text that changes every turn (journey state, reply language,
  today's date, what a person said meanwhile, and, where code has read them for this turn, the
  quote the owner has chosen and the comparison of the options on the price card). It is sent as
  a system message placed after the owner's message, so the frozen prompt in front of the
  history is never edited.
* ``history_key()``   the SHA-256 of the model id, the system prompt and the tool list. A stored
  history is replayed only when its key matches the current one.

The prompt text lives in ``app/ai/prompts/system.md`` (this template) and ``turn_context.md`` (the
per-turn lines); they are read once at import, and ``PROMPT_VERSION`` identifies them.

The prompt teaches the model to state every figure by reference (``{{tool.field}}``, filled in by
``app.ai.claims``) and says what code checks around a reference. The braces are doubled in the
template below because it is filled with ``str.format``.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, NamedTuple

from app.ai.tools import TOOL_SCHEMAS
from app.config import get_settings

TURN_CONTEXT_HEADING = "Turn context"
"""Every turn-context message starts with this, so the turns in a stored history can be counted."""

PROMPTS_DIR = Path(__file__).parent / "prompts"
PROMPT_HUMAN_VERSION = "1.0.0"
"""Bump on every wording change to a prompt file. The hash in ``PROMPT_VERSION`` moves by itself."""

_FILES = ("system.md", "turn_context.md")
_TURN_SECTIONS = {
    "heading": {"heading"},
    "state": {"state"},
    "state_note": {"note"},
    "language": {"language"},
    "today": {"today"},
    "operator_note": {"note"},
    "chosen": {"insurer", "quote"},
    "payment": {"link_state", "payment"},
    "comparison": {"comparison"},
}
_FIELD = re.compile(r"(?<!\{)\{(\w+)\}(?!\})")
_SECTION = re.compile(r"^=== (\w+) ===\n", re.M)


class PromptFiles(NamedTuple):
    system: str  # the template: ``{partner}`` and ``{heading}`` still to fill, other braces doubled
    turn: dict[str, str]  # the turn-context line templates by name
    version: str  # ``PROMPT_HUMAN_VERSION`` + the first 12 hex digits of the SHA-256 of both files
    digest: str  # the full SHA-256 of both files, to notice an edit at runtime


def _digest(directory: Path) -> str:
    raw = b"\0".join((directory / name).read_bytes() for name in _FILES)
    return hashlib.sha256(raw).hexdigest()


def load_prompt_files(directory: Path = PROMPTS_DIR) -> PromptFiles:
    """Read and check the prompt files. Raises ``RuntimeError`` at once on a missing or malformed file."""
    texts = {}
    for name in _FILES:
        path = directory / name
        try:
            texts[name] = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise RuntimeError(f"prompt file missing or unreadable: {path} ({exc})") from exc
        if not texts[name].strip():
            raise RuntimeError(f"prompt file is empty: {path}")
    system = texts["system.md"]
    if set(_FIELD.findall(system)) != {"partner", "heading"}:
        raise RuntimeError("system.md must hold exactly the placeholders {partner} and {heading} (other braces doubled)")
    try:
        system.format(partner="x", heading="x")
    except (KeyError, IndexError, ValueError) as exc:
        raise RuntimeError(f"system.md has a malformed placeholder: {exc!r}") from exc
    parts = _SECTION.split(texts["turn_context.md"])
    if parts[0].strip() or len(parts) % 2 != 1:
        raise RuntimeError("turn_context.md must be '=== name ===' sections only")
    turn = {parts[i]: parts[i + 1].rstrip("\n") for i in range(1, len(parts), 2)}
    if len(turn) != len(parts) // 2:
        raise RuntimeError("turn_context.md has a section name more than once")
    if set(turn) != set(_TURN_SECTIONS):
        raise RuntimeError(f"turn_context.md sections are {sorted(turn)}; expected section names {sorted(_TURN_SECTIONS)}")
    for name, template in turn.items():
        if set(_FIELD.findall(template)) != _TURN_SECTIONS[name]:
            raise RuntimeError(f"turn_context.md section {name!r} must use exactly the fields {sorted(_TURN_SECTIONS[name])}")
        try:
            template.format(**{field: "x" for field in _TURN_SECTIONS[name]})
        except (KeyError, IndexError, ValueError) as exc:
            raise RuntimeError(f"turn_context.md section {name!r} is malformed: {exc!r}") from exc
    digest = _digest(directory)
    return PromptFiles(system, turn, f"{PROMPT_HUMAN_VERSION}+{digest[:12]}", digest)


_FILES_LOADED = load_prompt_files()
_PROMPT = _FILES_LOADED.system
_TURN = _FILES_LOADED.turn
PROMPT_VERSION = _FILES_LOADED.version
"""Human version + content hash of the prompt files. Log it with each turn's numbers (never the text)."""


def check_prompt_files_unchanged() -> None:
    """Raise ``RuntimeError`` if a prompt file was edited or removed since import (the cached prefix would no longer match)."""
    try:
        now = _digest(PROMPTS_DIR)
    except OSError as exc:
        raise RuntimeError(f"prompt file missing: {exc}") from exc
    if now != _FILES_LOADED.digest:
        raise RuntimeError("prompt files changed since import; restart the process")

_STATE_NOTES = {
    "due": "no reminder has been sent yet",
    "reminded": "a reminder was sent; the price card has not been shown yet",
    "engaged": "the owner has replied; the price card has not been shown yet",
    "quotes_shown": "the price card has been shown; the owner picks with a Choose button",
    "insurer_chosen": "an insurer is chosen; the owner goes on with the Confirm and pay button on the summary above, or changes the choice",
    "payment_pending": "a payment link has been sent; payment happens on the payment page only; the price card is closed",
    "paid": "the payment is confirmed",
    "issued": "the renewed policy has been issued",
    "closed": "this renewal is closed",
}
_LANGUAGE_NOTES = {
    "en": "English",
    "hinglish": "Hinglish (Hindi in Roman letters)",
}
MAX_NOTE = 600


def build_system_prompt(partner_name: str) -> str:
    """The system prompt for a partner name. Pure: the same name always gives the same text."""
    partner = " ".join(str(partner_name or "").split()) or "the insurance broker"
    return _PROMPT.format(partner=partner, heading=TURN_CONTEXT_HEADING)


SYSTEM_PROMPT = build_system_prompt(get_settings().partner_name)
"""The system prompt of this process. Built once; a new partner name needs a restart."""


MAX_FACTS = 6000


def _compact(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)[:MAX_FACTS]


def turn_context(ctx: Any, *, chosen: dict[str, Any] | None = None, comparison: dict[str, Any] | None = None) -> str:
    """The per-turn text for the system message that follows the owner's message.

    Reads ``state``, ``language``, ``now`` and ``operator_note`` from a ``TurnContext``. It never
    carries the owner's mobile number or email.

    ``chosen`` is the ``get_status`` result the assistant read for this turn once the owner has
    chosen an insurer: its ``chosen`` and ``payment`` parts are stated, so that "this" and "it"
    in the owner's message are answered about the chosen quote. ``comparison`` is the
    ``compare_quotes`` result read for "which one should I take?": the options on the price card.
    Both are tool results of this turn, so their figures are in the ledger the reply is checked
    against.
    """
    state = str(getattr(ctx, "state", "") or "")
    language = "hinglish" if getattr(ctx, "language", "en") == "hinglish" else "en"
    now = getattr(ctx, "now", None)
    lines = [
        _TURN["heading"].format(heading=TURN_CONTEXT_HEADING),
        _TURN["state"].format(state=state or "unknown") + (_TURN["state_note"].format(note=_STATE_NOTES[state]) if state in _STATE_NOTES else ""),
        _TURN["language"].format(language=_LANGUAGE_NOTES[language]),
    ]
    if now is not None:
        lines.append(_TURN["today"].format(today=f"{now.day} {now.strftime('%b %Y')}"))
    note = " ".join(str(getattr(ctx, "operator_note", None) or "").split())
    if note:
        lines.append(_TURN["operator_note"].format(note=note[:MAX_NOTE]))
    picked = (chosen or {}).get("chosen")
    if picked:
        payment = (chosen or {}).get("payment") or {}
        lines.append(_TURN["chosen"].format(insurer=picked.get("insurer_name"), quote=_compact(picked)))
        if payment and payment.get("status") != "paid":
            state_of_link = "has expired: the price is no longer held" if payment.get("link_expired") else "is open"
            lines.append(_TURN["payment"].format(link_state=state_of_link, payment=_compact(payment)))
    if comparison:
        lines.append(_TURN["comparison"].format(comparison=_compact(comparison)))
    return "\n".join(lines)


def history_key(model: str | None = None, system_prompt: str | None = None, tools: Any = None) -> str:
    """SHA-256 of the model id, the system prompt and the tool list (the current ones unless given).

    A stored history carries the key it was made under. When the key no longer matches (a new
    partner name, a prompt fix, a tool change, another model) the history is dropped, because the
    model's stored reasoning is valid only after exactly the prompt and tools it was made with.
    """
    payload = [
        model if model is not None else get_settings().llm_model,
        system_prompt if system_prompt is not None else SYSTEM_PROMPT,
        tools if tools is not None else TOOL_SCHEMAS,
    ]
    text = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
