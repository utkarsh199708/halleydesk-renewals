GATE PASSED

# Gate report: RR-95 WhatsApp route (`rr-95-whatsapp-route`), round 2

Head judged: `5437346` (fix commit `3084ba1`, then a merge of origin/main). Diff: `git diff origin/main...HEAD`.
Gated by a separate cloud session with no Anthropic key. Claude-mode demo_check and llm_smoke were **not** run here; a separate local step runs them.

## Results

| Check | Result |
|---|---|
| Scope (`git diff origin/main...HEAD --stat`) | 3 files, all on the allowed list: `docs/adr/whatsapp-route.md`, `scripts/whatsapp_cost_model.py`, `tests/test_rr95_cost_model.py`. No edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, scripts/*smoke*, scripts/demo_check.py, docs/KNOWN_ISSUES.md or app/**. The merge commit from main adds nothing to the diff against main. |
| Fix commit scope (`3084ba1`) | Touches only the same 3 files. Nothing outside scope. |
| Finding 1 (negative/NaN/inf traffic flags) | Fixed. All 5 original probes now exit 2 with empty stdout and a one-line stderr message: `--mix utility=1.5,marketing=-0.5,service=0`, `--billable-msgs -5`, `--option bsp_reseller --inbound-msgs -100`, `--billable-msgs nan`, `--option bsp_enterprise --monthly-conversations inf`. |
| Finding 2 (tracebacks) | Fixed. `--billable-msgs inf` and `WA_RATE_UTILITY=1e999999 --option direct` exit 2 with no traceback. Every input goes through a strict parser (ASCII digits, at most one dot, at most 10^9), so the largest allowed inputs give a 26-digit result that stays within Decimal's precision. `compute()` now runs inside the `try`, which also catches `ArithmeticError`. |
| Finding 3 (nit: rate format wording) | Fixed: the parser and the ADR now agree. `1e3`, `1_000`, `٠.١`, `+1` and full-width `０` are refused (exit 2). Surrounding spaces are stripped and accepted. The ADR states "ASCII digits and at most one dot … no exponent, sign, separators or other-script digits; at most 1000000000". |
| Finding 4 (nit: RR-18 hand-off) | Fixed. ADR line 40 names the RR-18 contract items: send template and session messages, refuse session messages outside the 24-hour window, delivery and pricing webhooks, record `pricing.category` and `billable`, template submission and approval status, quality rating. Line 38 names the webhook fields. |
| Other adversarial probes (about 25, through the real CLI) | Missing, extra, empty or malformed `--mix` keys, `.5`, wrong case, a mix that doesn't sum to 1, a count of 10^9+1, empty counts, monthly conversations of `0`, `0.0`, 10^9+1 or `1e-21`, and a rate of `-0` all exit 2 with no traceback. Every rate and count at the 10^9 maximum prints finite numbers, exit 0. Zero counts give the correct 0.00 or plan-fee-only results. |
| `tests/test_rr95_cost_model.py` + `tests/test_hygiene.py` | 67 passed |
| New tests against base | On an `origin/main` copy: 2 failed, 30 errors (the script is absent). On the round-1 commit `a14ed87`: 14 failed, 18 passed, so the fix tests catch the round-1 bugs. |
| Full no-key pytest | Not run. Under the round-2 rule it is only needed when the fix touches files outside the original list, and it didn't. No other test file imports the changed module (grep). |
| Simulated demo_check (127.0.0.1:4651, temp DB, throwaway access code) | 15/15 passed ("All 15 steps passed in 0.3 s"). Server stopped; no `run.py` process left. |
| `git merge-tree --write-tree origin/main HEAD` | Clean (tree `41e7b55`), no conflicts |

## Findings

None blocking.

Non-blocking observations (nits, for the writer's discretion; not required for merge):
- a. If a `--mix` key repeats, the last value wins without a warning. `--mix utility=0.3,marketing=0.1,service=0.4,utility=0.5` is accepted as 0.5/0.1/0.4 and prints numbers (exit 0). A duplicate key could be refused.
- b. The mix sum is checked at Decimal's default 28-digit precision. `utility=0.50000000000000000000000000001,marketing=0.5,service=0` (sum just above 1) is accepted. The effect on the output is far below a cent.

## Doc lines for the orchestrator

- RR-95 gate round 2 passed (no-key). Claude-mode demo_check and llm_smoke still need to run in the separate local step.
- Acceptance item "ADR reviewed by the founder" is still open. The gate does not cover it.
