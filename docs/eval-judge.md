# Draft evaluation judge (RR-89)

The evaluation runner compares candidate assistant drafts against a baseline on explicitly synthetic cases, so a change that
makes the assistant cheaper (a smaller model, a shorter prompt) cannot quietly make it worse. **Rules decide and the AI
explains: the judge scores wording quality only and never overrides a deterministic check.**

## One judge

There is exactly one judge in this repository: `tests/eval/judge.py` (RR-89 / C-04). Everything below reuses it, so a report's
`baseline_key` identifies one judge:

| Part | Where |
|---|---|
| rubric (tone, clarity, language_fit, helpfulness, one-line reasons) and its version | `app/ai/prompts/judge.md`, line `Rubric version: judge-v2` |
| judge model and effort | `app/config.py` `JUDGE_MODEL` (`claude-sonnet-5-5`) and `JUDGE_EFFORT` (`low`); never the model under test |
| mock, real (synchronous and Batch API), retries, key handling | `AnthropicJudge`, `MockJudge` in `tests/eval/judge.py` |
| calibration set, 85% agreement | `tests/golden/judge/judge_calibration.yaml` (YAML written in JSON form; PyYAML is not a dependency) |

`app/evaluation/judge.py` adds only the pairwise part below. It holds no rubric, prompt, model id or calibration data of its own.
Change the judge model, its effort or the rubric version and the report's `baseline_key` changes: that is a new baseline, and
the calibration must be run again.

## Run it

```text
python scripts/evaluate_drafts.py                           # the scripted mock: plumbing only, no key, no network
python scripts/evaluate_drafts.py --real-judge              # the real judge: explicit opt-in, key from ANTHROPIC_API_KEY
python scripts/evaluate_drafts.py --real-judge --batch-api  # Message Batches, also explicit
python scripts/evaluate_drafts.py --calibrate [--real-judge]   # agreement with the 20 hand-labelled replies
python scripts/evaluate_drafts.py --checks-report <scripts/eval_run.py report>.json [--require-checks]
```

Exit code: 0 passed, 1 did not pass, 2 stopped (a broken judge answer or API error stops the run). The key is read only from the
environment and is never printed. The mock gives every reply 4 on each dimension: it reports `judge_mode: mock` and
`quality_signal: false`, and a mock calibration says `counts_for_acceptance: false`. Only the real judge's numbers mean anything.

## How a pair is judged

* **Blind:** the candidate reply and the baseline reply are scored separately by the canonical judge, which sees only the owner
  message, the turn context summary, the reply and the expected language. It never sees the words "candidate" or "baseline" or
  both drafts together, so there is no label or position to be biased by. Identical drafts are judged once and tie.
* **The winner comes from the scores:** the higher mean wins, equal means tie.

## The pass rule: not worse than the baseline

| Check | Rule |
|---|---|
| tone / clarity / language_fit / helpfulness | the candidate's average is at least 3.5 |
| no regression: loss rate | the baseline wins at most 20% of the cases (ties are fine) |
| no regression: mean total | the candidate's mean total (of 20) is at most 0.5 below the baseline's |
| gate sample size | at least 10 cases (the gate asks for a judged run on 10 conversations) |
| deterministic checks | no case has a deterministic failure |

Equal quality passes: ten identical drafts give ten ties and `passed: true`. `candidate_win_rate` is reported for information
only.

## Deterministic checks always win

Pass the report of `scripts/eval_run.py` (C-03) with `--checks-report`: any case with a failed check gets
`final: "fail_deterministic"` however well the judge scored it, and the run fails. `deterministic_status` is `all_passed`,
`failed`, `partial` or `not_supplied`; without a report it is `not_supplied` and says so, and `--require-checks` turns that into
a failure.

## Input and reports

Inputs must set `"synthetic_only": true` and give a nonempty `id`, `owner_message`, `context` (the turn context summary),
`language` (`en` or `hinglish`), `candidate` and `baseline` for each case; the built-in fixture has 12. Reports hold scores, the
judge's redacted one-line reasons, the judge id and rubric version, never the owner message, the context or a reply. No token
counts or cost are reported here (the canonical judge returns none); prices live in `tests/eval/pricing.py`. Fixtures must not
contain real customer data, and none of this holds a Halley Desk price.
