# Model challenger bake-off (RR-97 / C-12)

**Status: template. No run has happened. Every result cell is empty on purpose. There is no production switch in this ticket.**

Decision only: the app keeps calling the Anthropic client. Non-Anthropic providers are NOT contacted until the founder says yes
(see the decision template). DeepSeek is excluded (China-hosted; unsuitable for an Indian insurer's data).

## How it is run

* Harness: `scripts/eval_providers.py` (provider-neutral client interface, used only by the eval harness; mocked clients in the tests).
  `python scripts/eval_providers.py --mock` prints a report of a scripted run; it proves the harness, not any model.
* Same prompt files and the same tool schemas for every model; the schemas are translated mechanically (tested).
* The real-run path is off by default: it needs `RENEWALS_BAKEOFF_REAL=1` and `RENEWALS_BAKEOFF_FOUNDER_YES=1` (set only after a
  founder yes) and one key variable per provider, by name only: `RENEWALS_BAKEOFF_KEY_OPENAI`, `RENEWALS_BAKEOFF_KEY_GEMINI`,
  `RENEWALS_BAKEOFF_KEY_SARVAM`. Keys are never printed or written down.
* Measurement is the eval gate (C-05); a separate session reviews the report and confirms no production change.

## Candidates

| Model | Provider | List price in / cached / out, USD per M tokens | Note |
|---|---|---|---|
| claude-haiku-5-5 (baseline) | Anthropic | see `tests/eval/pricing.py` | |
| gpt-6-luna | OpenAI | see `tests/eval/providers.py` | assumed equal to baseline, verify |
| gemini-2.5-flash-lite | Google | see `tests/eval/providers.py` | |
| sarvam-105b | Sarvam | see `tests/eval/providers.py` | introductory price to end-2026; Romanised and code-mixed Hindi |

All prices are list-price assumptions dated 2026-11-03, verify before quoting.

## Results (fill after a founder-approved run)

| Model | Pass % | Hinglish pass % | Rubric (0-1) | Pairwise win % vs baseline | $/conversation | p50 s | p90 s | Data location |
|---|---|---|---|---|---|---|---|---|
| claude-haiku-5-5 (baseline) | | | | n/a | | | | |
| gpt-6-luna | | | | | | | | |
| gemini-2.5-flash-lite | | | | | | | | |
| sarvam-105b | | | | | | | | |

Run date: ____  Golden set revision: ____  Prompt files revision: ____  Eval gate commit: ____

## Decision

Filled using `docs/eval/model-bakeoff-decision-template.md`.

* Recommendation: ____
* Founder decision on testing non-Anthropic providers: ____
* Production change: **none** (a separate ticket, only after this decision and a fresh gate).
