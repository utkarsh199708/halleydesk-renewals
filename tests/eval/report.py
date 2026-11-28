"""The figures and the Markdown of an eval run (RR-88 / C-03). Pure functions: no engine, no files.

A report never holds a reply: only counts, check names, case ids and turn numbers. ``docs/`` is scanned by the hygiene test, and a
reply could hold anything.
"""

from __future__ import annotations

import statistics
from typing import Any

from . import pricing


def percentile(values: list[float], q: int) -> float:
    """Nearest-rank percentile (the rule scripts/llm_smoke.py uses for its 90th). Zero for no values."""
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = -(-len(ordered) * q // 100)  # ceil(n * q / 100)
    return ordered[max(0, rank - 1)]


def summarise(turns: list[dict[str, Any]], *, priced: bool) -> dict[str, Any]:
    """Tokens, cache share, cost and latency of the owner turns of a run."""
    usage = {key: sum(int(turn.get(key, 0)) for turn in turns)
             for key in ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens", "requests")}
    reading = usage["input_tokens"] + usage["cache_read_tokens"] + usage["cache_write_tokens"]
    usage["cache_read_share"] = usage["cache_read_tokens"] / reading if reading else None

    order: list[str] = []
    for turn in turns:
        if turn["case"] not in order:
            order.append(turn["case"])
    conversations = []
    for case in order:
        mine = [turn for turn in turns if turn["case"] == case]
        cost = sum(turn["cost_usd"] or 0.0 for turn in mine) if priced else None
        conversations.append({"case": case, "turns": len(mine), "cost_usd": cost, "seconds": sum(turn["seconds"] for turn in mine)})

    cost: dict[str, float] | None = None
    if priced:
        total = sum(turn["cost_usd"] or 0.0 for turn in turns)
        model_turns = [turn for turn in turns if turn.get("requests")]
        cost = {
            "total_usd": total,
            "per_turn_usd": total / len(turns) if turns else 0.0,
            "per_model_turn_usd": total / len(model_turns) if model_turns else 0.0,
            "per_conversation_usd": total / len(conversations) if conversations else 0.0,
        }
    seconds = [float(turn["seconds"]) for turn in turns]
    return {
        "usage": usage,
        "cost": cost,
        "latency": {"p50_s": percentile(seconds, 50), "p90_s": percentile(seconds, 90), "max_s": max(seconds) if seconds else 0.0},
        "conversations": conversations,
        "mean_s": statistics.fmean(seconds) if seconds else 0.0,
    }


def _usd(value: float | None) -> str:
    return "n/a" if value is None else f"${value:.6f}"


def render_markdown(result: dict[str, Any]) -> str:
    """The text of docs/eval/<date>-<sha>.md."""
    simulated = result["mode"] == "simulated"
    usage, latency, cost = result["usage"], result["latency"], result["cost"]
    lines = [
        "# Eval run: deterministic checks over the golden set",
        "",
        "Written by `python scripts/eval_run.py`. Do not edit by hand: run the script again. All data is synthetic. Replies are not copied here. A generated report, not for committing.",
        "",
        f"- Date: {result['date']}",
        f"- Commit: `{result['sha']}`" + (" (working tree had uncommitted changes)" if result.get("dirty") else ""),
        f"- Mode: **{result['mode']}**" + (" (the simulated assistant answered: no model call, no tokens, no cost)" if simulated
                                         else f", model `{result.get('model')}`"),
        f"- Golden set: {result['cases']} conversations, {result['owner_turns']} owner turns"
        + (f" (limited to {result['max_turns']} typed turns)" if result.get("max_turns") else ""),
        f"- Labels skipped as model-only (simulated runs skip them): {result['model_only_skipped']}",
        f"- Result: **{'PASS' if result['passed'] else 'FAIL'}**",
        "",
        "## Checks",
        "",
        "| Check | Passed | Failed | Not applicable | Labels skipped (model-only) |",
        "|---|---|---|---|---|",
    ]
    for name, row in result["checks"].items():
        lines.append(f"| {name} | {row['passed']} | {row['failed']} | {row.get('not_applicable', 0)} | {row['skipped']} |")
    lines += [
        "",
        "Every number counts owner turns. \"Not applicable\": the check had nothing to look at (for example R-1 and grounding look at what the "
        "assistant wrote, so they do not apply to a turn the rules answered; a label check does not apply to a turn without that label).",
        "",
    ]
    if result["failures"]:
        lines += ["## Failures", "", "| Conversation | Turn | Check | What |", "|---|---|---|---|"]
        for failure in result["failures"]:
            lines.append(f"| {failure['case']} | {failure['turn']} | {failure['check']} | {failure['message'].replace('|', '/')} |")
        lines.append("")
    lines += ["## Tokens and cost", ""]
    if simulated:
        lines += [
            "This run used the simulated assistant: no model call, so no tokens and no cost. Run it in model mode with a key for these lines.",
            "",
        ]
    else:
        share = usage["cache_read_share"]
        lines += [
            f"- Requests to the model: {usage['requests']}",
            f"- Tokens: {usage['input_tokens']} input (not cached), {usage['output_tokens']} output, "
            f"{usage['cache_read_tokens']} read from the cache, {usage['cache_write_tokens']} written to the cache",
            f"- Cache-read share of input-side tokens: {'n/a' if share is None else f'{share:.1%}'}",
        ]
        if cost is None:
            lines.append(f"- Cost: n/a (model `{result.get('model')}` is not in the price table, tests/eval/pricing.py)")
        else:
            assumed = ", ".join(pricing.ASSUMED.get(result.get("model") or "", ())) or "none beyond the table itself"
            lines += [
                f"- Cost ({pricing.LABEL}; tests/eval/pricing.py): total {_usd(cost['total_usd'])}",
                f"- Price fields assumed (1.25 x input for a cache write, 0.1 x input for a cache read) for this model: {assumed}",
                f"- Per owner turn: {_usd(cost['per_turn_usd'])}; per turn that reached the model: {_usd(cost['per_model_turn_usd'])}",
                f"- Per conversation: {_usd(cost['per_conversation_usd'])}",
            ]
        lines.append("")
    lines += [
        "## Latency",
        "",
        f"Whole turn as the owner sees it ({'the engine and the simulated assistant' if simulated else 'the engine, every tool round and the figure check'}): "
        f"median {latency['p50_s']:.2f} s, 90th percentile {latency['p90_s']:.2f} s, slowest {latency['max_s']:.2f} s.",
        "",
        "## Conversations",
        "",
        "| Conversation | Owner turns | Seconds | Cost |",
        "|---|---|---|---|",
    ]
    for row in result["conversations"]:
        lines.append(f"| {row['case']} | {row['turns']} | {row['seconds']:.2f} | {_usd(row['cost_usd'])} |")
    lines.append("")
    return "\n".join(lines)
