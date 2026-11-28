# Draft evaluation judge

The evaluation runner compares candidate assistant drafts against a baseline on
explicitly synthetic cases. The built-in fixture is a small starter golden set;
the runner accepts the same JSON shape from a future generation/check runner.

Run the local, deterministic mock by default:

```text
python scripts/evaluate_drafts.py
```

It scores tone, clarity, and whether the draft matches English or Roman-script
Hinglish. It also compares each candidate to its baseline. A run passes when the
candidate averages at least 3.5 on each rubric dimension and wins at least 60%
of the pairwise comparisons. Ties count as neither a win nor a loss.

The report includes per-case scores, total estimated judge cost, token counts,
and run latency. It does not include prompt or response text. Cost uses the
versioned list-price table in `app/config.py`; it is an estimate, not a bill.

Real judging sends the synthetic prompt and draft text to the pinned
`claude-haiku-5-5` model only when explicitly requested:

```text
python scripts/evaluate_drafts.py --real-judge
```

The runner reads `ANTHROPIC_API_KEY` only from the environment and never prints
it. The Messages Batch API is off by default and requires both explicit flags:

```text
python scripts/evaluate_drafts.py --real-judge --batch-api
```

Input files must set `"synthetic_only": true` and provide nonempty `id`,
`prompt`, `language`, `candidate`, and `baseline` fields for each case. Language
is `en` or `hinglish`. Reports and fixtures must not contain real customer data.
