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

REAL RUN (OFF BY DEFAULT). ``real_client`` can build a LiteLLM-backed client, but only when BOTH ``RENEWALS_BAKEOFF_REAL`` and
``RENEWALS_BAKEOFF_FOUNDER_YES`` are set to ``1`` AND the provider's own key variable is set. A founder yes is required before any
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
    if isinstance(schema, dict):
        return {k: _strip(v, drop) for k, v in schema.items() if k not in drop}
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


def provider(name: str) -> Provider:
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
        self.model, self.provider, self.replies, self.calls = model, provider(provider_name), replies, 0

    def complete(self, case: dict[str, Any], *, system: str, tools: list[dict[str, Any]]) -> dict[str, Any]:
        self.provider.translate_tools(tools)  # the translation runs on every call, as a real client's would
        self.calls += 1
        return dict(self.replies[case["id"]])


def real_run_enabled() -> bool:
    """True only with both flags set to 1. The default is off."""
    return os.environ.get(REAL_RUN_FLAG) == "1" and os.environ.get(FOUNDER_YES_FLAG) == "1"


def real_client(model: str) -> Any:
    """A LiteLLM-backed client. OFF BY DEFAULT: a founder yes is required before any synthetic data is sent to a non-Anthropic provider.

    Needs ``RENEWALS_BAKEOFF_REAL=1``, ``RENEWALS_BAKEOFF_FOUNDER_YES=1`` and the provider's key variable (by name only; the value is
    never printed). The ``litellm`` import is optional and lazy. Untested without it.
    """
    prov = provider(MODEL_PROVIDER.get(model, ""))
    if prov.needs_founder_yes and not real_run_enabled():
        raise RealRunDisabled(f"real runs are off: they need {REAL_RUN_FLAG}=1 and {FOUNDER_YES_FLAG}=1 and a founder yes first")
    if not os.environ.get(prov.key_env):
        raise RealRunDisabled(f"the key variable {prov.key_env} is not set")
    try:
        import litellm  # type: ignore  # optional, never a requirement
    except ImportError as exc:
        raise RealRunDisabled("litellm is not installed (optional)") from exc

    class _LiteLLMClient:  # pragma: no cover - needs a paid call
        def __init__(self) -> None:
            self.model, self.provider = model, prov

        def complete(self, case: dict[str, Any], *, system: str, tools: list[dict[str, Any]]) -> dict[str, Any]:
            start = time.monotonic()
            resp = litellm.completion(model=model, api_key=os.environ[prov.key_env], tools=prov.translate_tools(tools),
                                      messages=[{"role": "system", "content": system}, {"role": "user", "content": case["prompt"]}])
            usage = resp.usage
            return {"text": resp.choices[0].message.content or "", "tool_calls": [], "input_tokens": usage.prompt_tokens,
                    "output_tokens": usage.completion_tokens, "cache_read_tokens": 0, "cache_write_tokens": 0,
                    "latency_s": time.monotonic() - start}

    return _LiteLLMClient()


# ------------------------------------------------------------------------------------------------ the run and the report
@dataclass
class Judges:
    """``rubric(case, reply) -> 0..1`` and ``pairwise(case, candidate_reply, baseline_reply) -> "cand" | "base" | "tie"``."""

    rubric: Callable[[dict[str, Any], dict[str, Any]], float]
    pairwise: Callable[[dict[str, Any], dict[str, Any], dict[str, Any]], str]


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
                judges: Judges, system: str = "", tools: list[dict[str, Any]] | None = None, mocked: bool = True) -> dict[str, Any]:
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
        hi = [c["id"] for c in cases if c.get("language") == "hinglish"]
        costs = [_cost(prices, client.model, replies[c["id"]]) for c in cases]
        lat = [float(replies[c["id"]]["latency_s"]) for c in cases]
        pair = None
        if not is_base:
            tally = {"cand": 0, "base": 0, "tie": 0}
            for c in cases:
                tally[judges.pairwise(c, replies[c["id"]], base_replies[c["id"]])] += 1
            pair = {**tally, "cand_win_pct": 100.0 * tally["cand"] / len(cases) if cases else 0.0}
        rows.append({
            "model": client.model, "provider": client.provider.name, "conversations": len(cases),
            "pass_pct": 100.0 * sum(passes.values()) / len(cases) if cases else 0.0,
            "hinglish_conversations": len(hi),
            "hinglish_pass_pct": 100.0 * sum(passes[i] for i in hi) / len(hi) if hi else None,
            "rubric_mean": sum(judges.rubric(c, replies[c["id"]]) for c in cases) / len(cases) if cases else 0.0,
            "pairwise": pair,
            "cost_per_conversation_usd": None if any(x is None for x in costs) or not costs else sum(costs) / len(costs),
            "latency": {"p50_s": _percentile(lat, 50), "p90_s": _percentile(lat, 90)},
            "data_location": client.provider.data_location,
        })
    return {"baseline": baseline.model, "mocked": mocked, "real_run": False, "prices_as_of": tp.pricing.PRICES_AS_OF,
            "price_label": tp.pricing.LABEL, "models": rows}


def _fmt(value: float | None, spec: str) -> str:
    return "n/a" if value is None else format(value, spec)


def render_markdown(result: dict[str, Any]) -> str:
    """The report as Markdown: counts and figures only, never a reply (``docs/`` is scanned by the hygiene test)."""
    lines = ["# Model bake-off report", ""]
    if result["mocked"]:
        lines += ["**MOCKED run: scripted replies, no provider contacted, no spend. These figures are not evidence about any model.**", ""]
    lines += [f"Baseline: `{result['baseline']}`. Prices: {result['price_label']}. No production switch comes from this report.", "",
              "| Model | Pass % | Hinglish pass % | Rubric (0-1) | Pairwise win % vs baseline | $/conversation | p50 s | p90 s | Data location |",
              "|---|---|---|---|---|---|---|---|---|"]
    for r in result["models"]:
        pair = "baseline" if r["pairwise"] is None else _fmt(r["pairwise"]["cand_win_pct"], ".1f")
        lines.append(f"| {r['model']} | {r['pass_pct']:.1f} | {_fmt(r['hinglish_pass_pct'], '.1f')} | {r['rubric_mean']:.2f} | {pair} | "
                     f"{_fmt(r['cost_per_conversation_usd'], '.5f')} | {r['latency']['p50_s']:.2f} | {r['latency']['p90_s']:.2f} | {r['data_location']} |")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--mock", action="store_true", help="run the scripted, mocked bake-off and print the report")
    args = ap.parse_args(argv)
    if not args.mock:
        print("Only --mock is wired: a real run needs the flags and a founder yes (see the module docstring).", file=sys.stderr)
        return 2
    from eval import providers as tp

    cases = tp.synthetic_cases()
    base = MockClient(BASELINE, "anthropic", {c["id"]: tp.good_reply("ok", latency_s=1.0) for c in cases})
    others = [MockClient(m, MODEL_PROVIDER[m], {c["id"]: tp.good_reply("ok", latency_s=1.5) for c in cases})
              for m in ("gpt-6-luna", "gemini-2.5-flash-lite", "sarvam-105b")]
    judges = Judges(rubric=lambda c, r: 1.0, pairwise=lambda c, cand, b: "tie")
    print(render_markdown(run_bakeoff(cases, base, others, check=lambda c, r: True, judges=judges)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
