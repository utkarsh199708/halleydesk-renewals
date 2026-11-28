# Draft evaluation judge (RR-89)

The judge compares candidate assistant drafts against a baseline on explicitly synthetic cases and scores them on a
versioned rubric. It exists so that a change that makes the assistant cheaper (a smaller model, a shorter prompt) cannot
quietly make it worse. **Rules decide and the AI explains: the judge scores wording quality only. It never overrides a
deterministic check.**

## Run it

```text
python scripts/evaluate_drafts.py                    # the scripted mock (plumbing only, no key, no network)
python scripts/evaluate_drafts.py --real-judge       # the real judge: explicit opt-in, key from ANTHROPIC_API_KEY
python scripts/evaluate_drafts.py --real-judge --batch-api   # Message Batches (half price), also explicit
python scripts/evaluate_drafts.py --calibrate --real-judge   # agreement with the 20 hand-labelled replies
python scripts/evaluate_drafts.py --checks-report <runner report>.json [--require-checks]
```

The key is read only from the environment and is never printed. Exit code: 0 passed, 1 did not pass, 2 stopped.

## The mock is a scripted fake, not a rubric

`MockJudge` is a few word lists and length rules so tests and offline runs have something deterministic to call. It is **not
a rubric**, it has known blind spots, and its scores are no quality signal. Its reports say `"judge_mode": "mock"` and
`"quality_signal": false`, and a mock calibration says `"counts_for_acceptance": false`. Only the real judge's numbers mean
anything.

## The real judge

* **Model: `claude-sonnet-5-5` at `low` effort**, passed to every request (`JUDGE_MODEL`, `JUDGE_EFFORT`). It is never the
  model that writes the replies (`claude-haiku-5-5`): `evaluate()` and `calibrate()` refuse a judge equal to the default
  model or to `RENEWALS_LLM_MODEL` (or `--model-under-test`). Its price row is in `app/config.py` (a list-price assumption).
* **Rubric: `app/ai/prompts/judge.md`, version `judge-rubric-1`** (the file's `version:` line). Four dimensions, each 1 to 5
  with a one-line reason: `tone`, `clarity`, `language_match` and `helpfulness` (helpfulness *within the rules*: inventing a
  price, promising an outcome or pressuring is never helpful; passing to a person when the context says so is).
* **Inputs the judge sees:** the owner message, the turn context summary and the drafts. Nothing else.
* **Blind and order-swapped:** drafts are labelled `A` and `B`, never "candidate" or "baseline". Which one is `A` alternates
  by a stable hash of the case id (the report shows `order_swapped`), and the labels are mapped back afterwards.
* **Winner comes from the scores:** the higher total wins, equal totals tie. If the judge also states a preference that
  contradicts its own scores, the answer is rejected.
* **Structured and forgiving:** the answer is requested through a strict `record_scores` tool (`tool_choice: auto`, every
  object closed and every field required). `claude-sonnet-5-5` rejects forced tool use (`tool_choice` `tool` or `any`) with a
  400, so the tool is not forced: the prompt says to call it once, and a JSON reply (bare, in a code fence, or inside a
  sentence) is also accepted. An invalid answer or a transient provider error is retried once; a 4xx the request itself caused (other than 408, 409 or
  429) is not retried. A case that still
  fails is listed in `failed_cases` and the rest of the run is kept; the run then does not pass (`all cases judged`). Provider
  error text is never kept.
* **Reports carry the judge id and rubric version** (`judge_id`, `rubric_version`, `baseline_key`). **Changing the judge model,
  its effort or the rubric version is a new baseline:** do not compare a run with one that has another `baseline_key`.

## The pass rule: not worse than the baseline

A run passes when all of these hold:

| Check | Rule |
|---|---|
| tone / clarity / language_match / helpfulness | the candidate's average is at least 3.5 |
| no regression: loss rate | the baseline wins at most 20% of the cases (ties are fine) |
| no regression: mean total | the candidate's mean total (of 20) is at most 0.5 below the baseline's |
| all cases judged | no case failed to get a judgment |
| gate sample size | at least 10 cases (the gate asks for a judged run on 10 conversations) |
| deterministic checks | no case has a deterministic failure (see below) |

Equal quality passes: ten identical drafts give ten ties and `passed: true`. The report still shows `candidate_win_rate`
for information, but it is not a pass condition.

## Deterministic checks always win

The deterministic checks (C-03, `scripts/eval_run.py`) are separate and the judge never overrides them. Pass the runner's
report with `--checks-report`: any case with a failed check gets `final: "fail_deterministic"` however well the judge scored
it, and the run fails. `deterministic_status` is `all_passed`, `failed`, `partial` or `not_supplied`; without a report it is
`not_supplied` (the report says so) and `--require-checks` turns that into a failure. The C-03 runner and the C-02 golden set
are not on `main` yet (branches `rr-88-eval-checks`, `rr-c02-golden-set`), so this module reads the runner's JSON shape
(`turns` and `failures`, names only) instead of importing it. Once those merge, wire the runner's output into this flag.

## Calibration

`tests/golden/judge_calibration.yaml` holds 20 hand-labelled synthetic replies (10 good, 10 bad, English and Hinglish). The
real judge scores each reply alone; a reply counts as "good" when no dimension is below 3 and the average is at least 3.5.
`--calibrate` reports how often that agrees with the labels; the acceptance bar is **85%**. An unanswered item counts as a
disagreement. A change of judge model or rubric version needs a fresh calibration run. (The calibration needs PyYAML, in
`requirements-dev.txt`.)

## Files, and why they are where they are

* `app/evaluation/judge.py`, `scripts/evaluate_drafts.py`, `tests/fixtures/eval_golden_set.json`, `docs/eval-judge.md`: the
  judge, its runner and its fixture. They stay under `app/evaluation/` and `scripts/` because `tests/eval/` (C-03) and
  `tests/golden/` (C-02) are unmerged branches; creating those packages here would collide with them on merge. Move the
  module under `tests/eval/` when C-03 lands.
* `app/ai/prompts/judge.md` and `tests/golden/judge_calibration.yaml` are at the paths the ticket names.

## Data, cost, input

Inputs must set `"synthetic_only": true` and give a nonempty `id`, `owner_message`, `context` (the turn context summary),
`language` (`en` or `hinglish`), `candidate` and `baseline` for each case. Ids must match `[A-Za-z0-9_-]{1,64}` (the Batch API
`custom_id` rule). Reports hold scores, one-line reasons, token counts, cost and latency; never the owner message, the context
or a draft. Cost is an estimate from the list-price table in `app/config.py` (the Batch discount follows the judge type, so it
cannot disagree with the mode). On a batch timeout the batch is cancelled. Reports and fixtures must not contain real customer
data, and none of this holds a Halley Desk price.
