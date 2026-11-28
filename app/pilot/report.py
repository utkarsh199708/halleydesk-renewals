"""The weekly pilot report as a dict (JSON) and as markdown. Read only."""

from __future__ import annotations

import sqlite3
from datetime import timedelta
from typing import Any

from app import clock
from app.pilot import config as pcfg
from app.pilot import measures


def week_number(cfg: dict[str, Any]) -> int:
    return max(1, (clock.today() - pcfg.start_date(cfg)).days // 7 + 1)


def build(conn: sqlite3.Connection, cfg: dict[str, Any] | None = None, week: int | None = None) -> dict[str, Any]:
    cfg = cfg if cfg is not None else pcfg.load()
    number = week_number(cfg) if week is None else week
    if number < 1 or number > 52:
        raise ValueError("week must be a number from 1 to 52")
    start = pcfg.start_date(cfg)
    week_end = start + timedelta(days=7 * number - 1)
    groups = measures.compute(conn, cfg, until=week_end)
    return {
        "week": number,
        "through": week_end.isoformat(),
        "generated_at": clock.iso(),
        "sample_baseline": bool(cfg.get("sample_baseline")),
        "sample_label": cfg.get("sample_label", ""),
        "region": cfg.get("pilot_region", ""),
        "holdout_share": cfg["holdout_share"],
        "min_group_size": cfg["min_group_size"],
        "baseline": cfg.get("baseline", {}),
        "synthetic_note": "Counts are cumulative from the pilot start to the end of this week.",
        "treated": groups["treated"],
        "holdout": groups["holdout"],
    }


def _pct(rate: float | None, part: int, whole: int) -> str:
    return "n/a" if rate is None else f"{rate * 100:.1f}% ({part} of {whole})"


def to_markdown(rep: dict[str, Any]) -> str:
    lines = [f"# Pilot report, Week {rep['week']} (through {rep['through']})", ""]
    if rep["sample_baseline"]:
        lines += [f"> **{rep['sample_label']}**", ""]
    lines += [f"Region: {rep['region']}", f"Hold-out share: {rep['holdout_share'] * 100:.0f}% (by hash of renewal id, not by choice)",
              rep["synthetic_note"], ""]
    lines += ["| Measure | Treated | Hold-out |", "|---|---|---|"]
    t, h = rep["treated"], rep["holdout"]

    def row(label, fn):
        lines.append(f"| {label} | {fn(t)} | {fn(h)} |")

    row("Renewals in group", lambda g: str(g["cohort"]))
    row("Completion rate", lambda g: _pct(g["completion_rate"], g["completed"], g["cohort"]))

    def days(g):
        d = g["time_to_renewal_days"]
        return "n/a (0 renewed)" if d["median"] is None else f"median {d['median']} days, p90 {d['p90']} days (n={d['count']})"

    row("First reminder to renewal", days)
    row("Handoff rate", lambda g: _pct(g["handoffs"]["rate"], g["handoffs"]["count"], g["handoffs"]["of"]))
    row("Cost per renewal (PLACEHOLDER inputs)",
        lambda g: "n/a" if g["cost_per_renewal"]["value"] is None else f"{g['cost_per_renewal']['value']} (over {g['cost_per_renewal']['of']} renewed)")
    lines.append("")
    for name, g in (("Treated", t), ("Hold-out", h)):
        if g["too_few_to_read"]:
            lines.append(f"- **{name}: too few to read.** {g['cohort']} renewals, below the minimum of {rep['min_group_size']}. Do not draw conclusions.")
    lines += ["", "## Handoff reasons", ""]
    for name, g in (("Treated", t), ("Hold-out", h)):
        reasons = g["handoffs"]["reasons"]
        lines.append(f"**{name}**: " + ("; ".join(f"{k}: {v}" for k, v in reasons.items()) if reasons else "none"))
    base = rep["baseline"]
    if base:
        lines += ["", "## Baseline" + (" (SAMPLE, fake placeholder figures)" if rep["sample_baseline"] else ""), ""]
        lines += [f"- {k}: {v}" for k, v in base.items()]
    return "\n".join(lines) + "\n"
