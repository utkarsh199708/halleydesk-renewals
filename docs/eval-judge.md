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

## Deterministic checks always win, and they run here

Before the judge is asked, the text-only checks of C-03 (`tests/eval/checks.py`) run on every **candidate** reply:

| Check | What fails it |
|---|---|
| `grounding` | a figure that is in no tool result (give the case `tool_results` to ground one), banned wording ("last chance", "hurry", "guaranteed", and the Hinglish forms), a field name |
| `hygiene` | a retired name, a mobile-shaped number, an e-mail address or phone outside the synthetic shapes, a key-shaped string, an unknown titled person |
| `language` | the reply is not in the case's `language` |
| `length`, `forbidden_phrases` | the case's optional `labels` (`max_chars`, `forbidden_phrases`) |
| `options_wording` | "the card is just below" when the case does not say `card_sent: true` |

A failure gives the case `final: "fail_deterministic"` however well the judge scored it, and the run fails. The state-dependent
checks (R-1, hand-off, opt-out, state labels) need a conversation: run `scripts/eval_run.py`, key a case to its golden
conversation with `golden_case` and `golden_turn`, and pass the report with `--checks-report`. A report that shares no case with
the cases is an error (exit 2), not a silent skip. `deterministic_status` is `failed`, `all_passed` (every case has a runner
result) or `text_only`; `--require-checks` fails the run unless it is `all_passed`.

## When the judge cannot score a case

The canonical judge keeps what worked. A malformed answer is asked again once; an API error that is transient (429, 5xx, 529)
fails that item only; a failed batch item goes into one more batch with only the failed items (so only they are paid for twice).
A case that still fails is listed in `failed_cases`, scored `final: "not_judged"`, and the rest of the run is kept; the run does
not pass (`all cases judged`). A batch that does not end in time is cancelled before the timeout is raised, so it is not billed on.
A bad key or a client error (4xx other than 408, 409, 429) stops the run (exit 2). An answer with a sentence around the JSON or
its code fence is read; what is inside the JSON is still checked strictly.

`final` is per case: `pass`, `lost` (the baseline scored higher on this case; whether that fails the run is the loss-rate rule
above), `fail_deterministic` or `not_judged`.

## Input and reports

Inputs must set `"synthetic_only": true` and give a nonempty `id`, `owner_message`, `context` (the turn context summary),
`language` (`en` or `hinglish`), `candidate` and `baseline` for each case, and optionally `labels`, `tool_results`, `card_sent`,
`golden_case` and `golden_turn` (see above); the built-in fixture has 12. Reports hold scores, the
judge's redacted one-line reasons, the judge id and rubric version, never the owner message, the context or a reply. No token
counts or cost are reported here (the canonical judge returns none); prices live in `tests/eval/pricing.py`. Fixtures must not
contain real customer data, and none of this holds a Halley Desk price.
