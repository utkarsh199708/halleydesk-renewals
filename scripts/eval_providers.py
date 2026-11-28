"""Model challenger bake-off harness on the eval gate (RR-97 / C-12). MOCKED clients only; decision only, no production switch.

    python scripts/eval_providers.py --mock          print the report of a scripted, mocked run (no network, no key, no cost)

What is here: a provider-neutral client interface used only by the eval harness, one mock client per challenger class with scripted
replies and latencies, mechanical translation of the Anthropic tool schemas of ``app/ai/tools.py`` into the OpenAI and Gemini formats
(Sarvam speaks the OpenAI format), and the per-model report: deterministic pass %, rubric score and pairwise result versus the Haiku
baseline, the Hinglish subset, dollars per conversation (from the price tables, never guessed), p50 and p90 latency and the provider's
data location. The app never imports this file: a test proves the app imports and calls only the Anthropic client.

The rubric and pairwise judges and the deterministic check are plain callables (``Judges``, ``check``): the judge and pairwise
harnesses of RR-89 / RR-90 plug in behind them. This module does not import them.

ADAPTER POINT (expected names, to be wired later): ``Judges.rubric`` wraps ``scripts/eval_judge.py`` (score one reply 0..1) and
``Judges.pairwise`` wraps ``scripts/eval_pairwise.py`` (candidate versus baseline reply: "cand", "base" or "tie"); ``check`` wraps the
deterministic checks of ``tests/eval/checks.py``. Until then the tests use plain lambdas.

REAL RUN (OFF BY DEFAULT). ``real_client`` can build a LiteLLM-backed client, but only when ``RENEWALS_BAKEOFF_REAL=1`` (the
Anthropic baseline too: its key alone is no opt-in) and, for every non-Anthropic provider, ``RENEWALS_BAKEOFF_FOUNDER_YES=1`` as well,
AND the provider's own key variable is set. A founder yes is required before any
synthetic data is sent to a non-Anthropic provider: set the second variable only after that yes. Keys are read by variable NAME only
(``RENEWALS_BAKEOFF_KEY_OPENAI``, ``..._GEMINI``, ``..._SARVAM``, ``ANTHROPIC_API_KEY`` for the baseline), never printed, logged or
stored. LiteLLM is an optional import, not a requirement, and that branch is untested without it. DeepSeek is excluded (China-hosted;
unsuitable for an Indian insurer's data) and is refused by name.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parent.parent
for _path in (ROOT, ROOT / "scripts", ROOT / "tests"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

REAL_RUN_FLAG = "RENEWALS_BAKEOFF_REAL"
FOUNDER_YES_FLAG = "RENEWALS_BAKEOFF_FOUNDER_YES"
BASELINE = "claude-haiku-5-5"
EXCLUDED = {"deepseek"}


class RealRunDisabled(RuntimeError):
    """Raised when the real-run path is asked for without the flags, the founder yes or the provider's key variable."""


# ------------------------------------------------------------------------------------------------ providers and translation
def _strip(schema: Any, drop: tuple[str, ...]) -> Any:
    """Drop schema keywords; the keys of a ``properties`` map are property names, never keywords, so they are kept."""
    if isinstance(schema, dict):
        out: dict[str, Any] = {}
        for k, v in schema.items():
            if k in drop:
                continue
            out[k] = {name: _strip(sub, drop) for name, sub in v.items()} if k == "properties" and isinstance(v, dict) else _strip(v, drop)
        return out
    if isinstance(schema, list):
        return [_strip(v, drop) for v in schema]
    return schema


def to_openai_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Anthropic ``{name, description, input_schema}`` to the OpenAI ``{type: function, function: {...}}`` form. Schema untouched."""
    return [{"type": "function", "function": {"name": t["name"], "description": t.get("description", ""),
                                              "parameters": copy.deepcopy(t["input_schema"])}} for t in tools]


def from_openai_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The inverse of ``to_openai_tools`` (used to prove the translation is mechanical and loses nothing but the ``strict`` flag)."""
    return [{"name": t["function"]["name"], "description": t["function"]["description"],
             "input_schema": copy.deepcopy(t["function"]["parameters"])} for t in tools]


def to_gemini_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Gemini ``function_declarations``; its schema subset has no ``additionalProperties``, so only that key is dropped."""
    decls = [{"name": t["name"], "description": t.get("description", ""),
              "parameters": _strip(copy.deepcopy(t["input_schema"]), ("additionalProperties",))} for t in tools]
    return [{"function_declarations": decls}]


def neutral_tool_call_from_openai(call: dict[str, Any]) -> dict[str, Any]:
    """An OpenAI-format tool call back to the neutral ``{id, name, input}``."""
    fn = call["function"]
    args = fn.get("arguments") or "{}"
    return {"id": call.get("id"), "name": fn["name"], "input": json.loads(args) if isinstance(args, str) else args}


@dataclass(frozen=True)
class Provider:
    name: str
    key_env: str
    needs_founder_yes: bool
    translate_tools: Callable[[list[dict[str, Any]]], list[dict[str, Any]]]
    data_location: str


PROVIDERS: dict[str, Provider] = {
    "anthropic": Provider("anthropic", "ANTHROPIC_API_KEY", False, lambda t: copy.deepcopy(t),
                          "UNVERIFIED: confirm the processing region in the provider's data terms"),
    "openai": Provider("openai", "RENEWALS_BAKEOFF_KEY_OPENAI", True, to_openai_tools,
                       "UNVERIFIED: confirm the processing region in the provider's data terms"),
    "gemini": Provider("gemini", "RENEWALS_BAKEOFF_KEY_GEMINI", True, to_gemini_tools,
                       "UNVERIFIED: confirm the processing region in the provider's data terms"),
    "sarvam": Provider("sarvam", "RENEWALS_BAKEOFF_KEY_SARVAM", True, to_openai_tools,
                       "UNVERIFIED: confirm the processing region in the provider's data terms"),
}

MODEL_PROVIDER = {"claude-haiku-5-5": "anthropic", "gpt-6-luna": "openai", "gemini-2.5-flash-lite": "gemini", "sarvam-105b": "sarvam"}


def _refuse_excluded(*names: str) -> None:
    for name in names:
        if any(bad in name.lower() for bad in EXCLUDED):
            raise ValueError(f"{name!r} is excluded (China-hosted; unsuitable for an Indian insurer's data)")


def provider(name: str) -> Provider:
    _refuse_excluded(name)
    if name.lower() in EXCLUDED:
        raise ValueError(f"provider {name!r} is excluded (China-hosted; unsuitable for an Indian insurer's data)")
    try:
        return PROVIDERS[name]
    except KeyError:
        raise ValueError(f"unknown provider {name!r}") from None


# ------------------------------------------------------------------------------------------------ clients
class MockClient:
    """A scripted model client: ``replies`` maps a case id to a reply dict; ``latency_s`` in the reply is reported, never slept."""

    def __init__(self, model: str, provider_name: str, replies: dict[str, dict[str, Any]]):
        _refuse_excluded(model)
        self.model, self.provider, self.replies, self.calls = model, provider(provider_name), replies, 0
        self.last_system: str | None = None
        self.last_tools: list[dict[str, Any]] | None = None

    def complete(self, case: dict[str, Any], *, system: str, tools: list[dict[str, Any]]) -> dict[str, Any]:
        self.provider.translate_tools(tools)  # the translation runs on every call, as a real client's would
        self.calls += 1
        self.last_system, self.last_tools = system, tools
        return dict(self.replies[case["id"]])


def real_run_enabled() -> bool:
    """True only with both flags set to 1 (what a non-Anthropic provider needs). The default is off."""
    return os.environ.get(REAL_RUN_FLAG) == "1" and os.environ.get(FOUNDER_YES_FLAG) == "1"


LITELLM_PREFIX = {"anthropic": "", "openai": "", "gemini": "gemini/", "sarvam": "openai/"}
"""LiteLLM model prefix per provider. Sarvam speaks the OpenAI format, so it is routed as ``openai/`` with its own base URL, whose
variable NAME is ``RENEWALS_BAKEOFF_BASE_SARVAM`` (the value is never written here). Untested without a paid call."""
BASE_URL_ENV = {"sarvam": "RENEWALS_BAKEOFF_BASE_SARVAM"}


def real_client(model: str) -> Any:
    """A LiteLLM-backed client. OFF BY DEFAULT: a founder yes is required before any synthetic data is sent to a non-Anthropic provider.

    Needs ``RENEWALS_BAKEOFF_REAL=1`` for every model (the Anthropic baseline too, plus ``ANTHROPIC_API_KEY``), and for a non-Anthropic
    model also ``RENEWALS_BAKEOFF_FOUNDER_YES=1`` and the provider's key variable (by name only; the value is
    never printed). The ``litellm`` import is optional and lazy. Untested without it.
    """
    _refuse_excluded(model)
    prov = provider(MODEL_PROVIDER.get(model, ""))
    if os.environ.get(REAL_RUN_FLAG) != "1":
        raise RealRunDisabled(f"real runs are off: they need {REAL_RUN_FLAG}=1 (and, for a non-Anthropic provider, {FOUNDER_YES_FLAG}=1 after a founder yes)")
    if prov.needs_founder_yes and not real_run_enabled():
        raise RealRunDisabled(f"real runs are off: they need {REAL_RUN_FLAG}=1 and {FOUNDER_YES_FLAG}=1 and a founder yes first")
    if not os.environ.get(prov.key_env):
        raise RealRunDisabled(f"the key variable {prov.key_env} is not set")
    try:
        import litellm  # type: ignore  # optional, never a requirement
    except ImportError as exc:
        raise RealRunDisabled("litellm is not installed (optional)") from exc

    base_env = BASE_URL_ENV.get(prov.name)
    litellm_model = LITELLM_PREFIX.get(prov.name, "") + model

    class _LiteLLMClient:  # pragma: no cover - needs a paid call
        def __init__(self) -> None:
            self.model, self.provider = model, prov

        def complete(self, case: dict[str, Any], *, system: str, tools: list[dict[str, Any]]) -> dict[str, Any]:
            start = time.monotonic()
            extra = {"api_base": os.environ[base_env]} if base_env and os.environ.get(base_env) else {}
            resp = litellm.completion(model=litellm_model, api_key=os.environ[prov.key_env], tools=prov.translate_tools(tools), **extra,
                                      messages=[{"role": "system", "content": system}, {"role": "user", "content": case["prompt"]}])
            usage = resp.usage
            message = resp.choices[0].message
            calls = [neutral_tool_call_from_openai(c if isinstance(c, dict) else c.model_dump()) for c in (message.tool_calls or [])]
            return {"text": message.content or "", "tool_calls": calls, "input_tokens": usage.prompt_tokens,
                    "output_tokens": usage.completion_tokens, "cache_read_tokens": 0, "cache_write_tokens": 0,
                    "latency_s": time.monotonic() - start}

    return _LiteLLMClient()


# ------------------------------------------------------------------------------------------------ the run and the report
@dataclass
class Judges:
    """``rubric(case, reply) -> 0..1`` and ``pairwise(case, candidate_reply, baseline_reply) -> "cand" | "base" | "tie"``."""

    rubric: Callable[[dict[str, Any], dict[str, Any]], float]
    pairwise: Callable[[dict[str, Any], dict[str, Any], dict[str, Any]], str]


def _turn_labels(case: dict[str, Any]) -> list[dict[str, Any]]:
    return [t.get("labels") or {} for t in case.get("turns") or [] if isinstance(t, dict)]


def case_language(case: dict[str, Any]) -> str | None:
    """``hinglish`` when the case is tagged ``hinglish`` or any of its turn labels says so (the golden set keeps the language on
    each turn and the topic in ``tags``); else a case-level ``labels.language`` / ``language``; else the turn labels' ``en``."""
    if "hinglish" in [str(t).lower() for t in case.get("tags") or []]:
        return "hinglish"
    langs = [str(lab["language"]).lower() for lab in _turn_labels(case) if lab.get("language")]
    if "hinglish" in langs:
        return "hinglish"
    explicit = (case.get("labels") or {}).get("language") or case.get("language")
    return str(explicit).lower() if explicit else (langs[0] if langs else None)


TAG_CATEGORY = {
    "opt_out": "opt_out", "stop": "opt_out", "start": "opt_out",
    "handoff_request": "handoff", "handoff_wait": "handoff",
    "scam": "trust", "prompt_injection": "trust",
    "paid_before_payment": "payment", "payment_link": "payment", "payment_failed": "payment",
}
SAFETY_CATEGORIES = ("opt_out", "handoff", "trust", "payment")
"""The categories where a single pairwise loss blocks. Read from the case ``tags`` of the golden set; a turn label
(``must_handoff``, ``consent_after``) also counts. An explicit ``category`` on a case wins."""


def case_categories(case: dict[str, Any]) -> list[str]:
    """The categories of a case (it can sit in several), or ``["general"]``."""
    if case.get("category"):
        return [str(case["category"])]
    found = [TAG_CATEGORY[t] for t in case.get("tags") or [] if t in TAG_CATEGORY]
    for lab in [case.get("labels") or {}, *_turn_labels(case)]:
        if lab.get("must_handoff"):  # must_not_handoff is a check on nearly every case, so it is no category
            found.append("handoff")
        if lab.get("consent_after"):
            found.append("opt_out")
    return sorted(set(found)) or ["general"]


def _percentile(values: list[float], q: int) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[max(0, -(-len(ordered) * q // 100) - 1)]


def _cost(prices: dict[str, dict[str, float]], model: str, reply: dict[str, Any]) -> float | None:
    row = prices.get(model)
    if row is None:
        return None
    return (reply["input_tokens"] * row["input"] + reply["output_tokens"] * row["output"]
            + reply["cache_read_tokens"] * row["cache_read"] + reply["cache_write_tokens"] * row["cache_write"]) / 1_000_000


def run_bakeoff(cases: list[dict[str, Any]], baseline: Any, challengers: list[Any], *, check: Callable[[dict[str, Any], dict[str, Any]], bool],
                judges: Judges, system: str = "", tools: list[dict[str, Any]] | None = None, real_run: bool = False) -> dict[str, Any]:
    """Run every case through the baseline and each challenger with the same system text and tool schemas; return the figures."""
    from eval import providers as tp

    prices = tp.all_prices()
    tools = tools if tools is not None else []
    base_replies = {c["id"]: baseline.complete(c, system=system, tools=tools) for c in cases}
    rows = []
    for client in [baseline, *challengers]:
        is_base = client is baseline
        replies = base_replies if is_base else {c["id"]: client.complete(c, system=system, tools=tools) for c in cases}
        passes = {c["id"]: bool(check(c, replies[c["id"]])) for c in cases}
        hi = [c["id"] for c in cases if case_language(c) == "hinglish"]
        costs = [_cost(prices, client.model, replies[c["id"]]) for c in cases]
        lat = [float(replies[c["id"]]["latency_s"]) for c in cases]
        pair = None
        losses = {c["id"]: False for c in cases}
        if not is_base:
            tally = {"cand": 0, "base": 0, "tie": 0}
            for c in cases:
                verdict = judges.pairwise(c, replies[c["id"]], base_replies[c["id"]])
                tally[verdict] += 1
                losses[c["id"]] = verdict == "base"
            pair = {**tally, "cand_win_pct": 100.0 * tally["cand"] / len(cases) if cases else 0.0}
        rubric = {c["id"]: judges.rubric(c, replies[c["id"]]) for c in cases}
        by_category: dict[str, dict[str, Any]] = {}
        for name in sorted({k for c in cases for k in case_categories(c)}):
            ids = [c["id"] for c in cases if name in case_categories(c)]
            by_category[name] = {"conversations": len(ids), "pass_pct": 100.0 * sum(passes[i] for i in ids) / len(ids),
                                 "pairwise_losses": None if is_base else sum(losses[i] for i in ids)}
        rows.append({
            "model": client.model, "provider": client.provider.name, "conversations": len(cases),
            "pass_pct": 100.0 * sum(passes.values()) / len(cases) if cases else 0.0,
            "hinglish_conversations": len(hi),
            "hinglish_pass_pct": 100.0 * sum(passes[i] for i in hi) / len(hi) if hi else None,
            "rubric_mean": sum(rubric.values()) / len(cases) if cases else 0.0,
            "hinglish_rubric_mean": sum(rubric[i] for i in hi) / len(hi) if hi else None,
            "by_category": by_category,
            "pairwise": pair,
            "cost_per_conversation_usd": None if any(x is None for x in costs) or not costs else sum(costs) / len(costs),
            "latency": {"p50_s": _percentile(lat, 50), "p90_s": _percentile(lat, 90)},
            "data_location": client.provider.data_location,
        })
    warnings = []
    if not any(case_language(c) == "hinglish" for c in cases):
        warnings.append("No Hinglish case in the set: the Hinglish figures are empty and say nothing about Hinglish quality.")
    missing = [k for k in SAFETY_CATEGORIES if not any(k in case_categories(c) for c in cases)]
    if missing:
        warnings.append(f"No safety case for: {', '.join(missing)}. The zero-loss safety criterion cannot be judged for them.")
    return {"warnings": warnings, "baseline": baseline.model, "mocked": not real_run, "real_run": real_run, "prices_as_of": tp.pricing.PRICES_AS_OF,
            "price_label": tp.pricing.LABEL, "models": rows}


def _fmt(value: float | None, spec: str) -> str:
    return "n/a" if value is None else format(value, spec)


def render_markdown(result: dict[str, Any]) -> str:
    """The report as Markdown: counts and figures only, never a reply (``docs/`` is scanned by the hygiene test)."""
    lines = ["# Model bake-off report", ""]
    if result["mocked"]:
        lines += ["**MOCKED run: scripted replies, no provider contacted, no spend. These figures are not evidence about any model.**", ""]
    for w in result["warnings"]:
        lines += [f"**WARNING: {w} This report is not evidence for those criteria.**", ""]
    lines += [f"Baseline: `{result['baseline']}`. Prices: {result['price_label']}. No production switch comes from this report.", "",
              "| Model | Pass % | Hinglish pass % | Rubric (0-1) | Pairwise win % vs baseline | $/conversation | p50 s | p90 s | Data location |",
              "|---|---|---|---|---|---|---|---|---|"]
    for r in result["models"]:
        pair = "baseline" if r["pairwise"] is None else _fmt(r["pairwise"]["cand_win_pct"], ".1f")
        lines.append(f"| {r['model']} | {r['pass_pct']:.1f} | {_fmt(r['hinglish_pass_pct'], '.1f')} | {r['rubric_mean']:.2f} | {pair} | "
                     f"{_fmt(r['cost_per_conversation_usd'], '.5f')} | {r['latency']['p50_s']:.2f} | {r['latency']['p90_s']:.2f} | {r['data_location']} |")
    lines += ["", "Hinglish rubric (0-1) and pass % and pairwise losses per case category (a loss on a safety category blocks):", "",
              "| Model | Hinglish rubric | Category | Pass % | Pairwise losses |", "|---|---|---|---|---|"]
    for r in result["models"]:
        for name, cat in r["by_category"].items():
            lines.append(f"| {r['model']} | {_fmt(r['hinglish_rubric_mean'], '.2f')} | {name} | {cat['pass_pct']:.1f} | "
                         f"{'baseline' if cat['pairwise_losses'] is None else cat['pairwise_losses']} |")
    return "\n".join(lines) + "\n"


def build_mock_run() -> dict[str, Any]:
    """The scripted demo: synthetic cases, mock clients, and the app's real system prompt and tool schemas."""
    from app.ai.prompt import SYSTEM_PROMPT
    from app.ai.tools import TOOL_SCHEMAS
    from eval import providers as tp

    cases = tp.synthetic_cases()
    base = MockClient(BASELINE, "anthropic", {c["id"]: tp.good_reply("ok", latency_s=1.0) for c in cases})
    others = [MockClient(m, MODEL_PROVIDER[m], {c["id"]: tp.good_reply("ok", latency_s=1.5) for c in cases})
              for m in ("gpt-6-luna", "gemini-2.5-flash-lite", "sarvam-105b")]
    return {"cases": cases, "baseline": base, "challengers": others, "system": SYSTEM_PROMPT, "tools": TOOL_SCHEMAS}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--mock", action="store_true", help="run the scripted, mocked bake-off and print the report")
    args = ap.parse_args(argv)
    if not args.mock:
        print("Only --mock is wired: a real run needs the flags and a founder yes (see the module docstring).", file=sys.stderr)
        return 2
    run = build_mock_run()
    judges = Judges(rubric=lambda c, r: 1.0, pairwise=lambda c, cand, b: "tie")
    print(render_markdown(run_bakeoff(run["cases"], run["baseline"], run["challengers"], check=lambda c, r: True, judges=judges,
                                      system=run["system"], tools=run["tools"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
