GATE FAILED

# Cloud gate: RR-95 WhatsApp route (branch `rr-95-whatsapp-route`), round 1

Change judged: `git diff origin/main...HEAD` at `a14ed87` (merge base `b9be754`; origin/main is at `acd0163`).
Claude-mode demo_check and llm_smoke were NOT run here (there is no Anthropic key in this VM). A separate local step runs them.

## Results

| # | Check | Result |
|---|---|---|
| 1 | Diff scope | PASS. 3 files, all on the allowed list: `docs/adr/whatsapp-route.md`, `scripts/whatsapp_cost_model.py`, `tests/test_rr95_cost_model.py`. The diff does not touch `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `app/**` or `docs/KNOWN_ISSUES.md`. |
| 1b | No prices, vendors, URLs or phone numbers in the diff | PASS. Searched for currency signs, Rs, USD/INR, BSP vendor names, http(s), +91 and 10-digit numbers: nothing found. Every rate defaults to `TBD`. |
| 2 | Full no-key pytest | PASS. `4051 passed in 102.89s`, with 0 failed and 0 skipped. The real-Chrome ui_smoke tests ran and passed in this VM. |
| 2b | `tests/test_hygiene.py` on its own | PASS. 35 passed. |
| 3 | Simulated demo_check on 127.0.0.1:4651 | PASS. 15/15 ("All 15 steps passed in 0.2 s"). Server stopped afterwards and the port is confirmed closed. |
| 4a | New tests fail on base (`git archive origin/main` copy plus the branch test file) | PASS. 1 failed and 14 errors: the script is missing (fixture errors) and the ADR is missing. |
| 4b | New tests pass on branch | PASS (part of the 4051). |
| 4c | Adversarial: rates refused until supplied | PASS. Refused with exit 2 and nothing on stdout: unset, `TBD`, `tbd`, `" TBD "`, `sNaN`, `Infinity`, `nan`, `-1`, `Rs0.1`, `abc` and empty. Per-option needs are honoured: `--option direct` needs only the three Meta rates, and `bsp_reseller` does not need the plan fee. |
| 4d | Adversarial: traffic assumptions | FAIL. See findings 1 and 2. |
| 4e | No network or HTTP path | PASS. The script imports only argparse, os, sys, dataclasses, decimal and typing. It is CLI-only, so there is no HTTP or engine path to exercise. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | PASS. Clean (tree `d790738`), no conflicting files. |

## Findings

1. **The cost model prints negative or NaN costs with exit 0 when the traffic flags are nonsense.** The script checks the `--mix` keys, checks that the mix sums to 1, and checks that `--monthly-conversations` is above 0. It does not check signs or finiteness. Reproduced with all five fake rates set:
   - `--mix utility=1.5,marketing=-0.5,service=0` prints `direct -700.00`, `bsp_enterprise -500.00`, `bsp_reseller -450.00`, exit 0.
   - `--billable-msgs -5` prints `direct -750.00 … bsp_reseller -850.00`, exit 0.
   - `--option bsp_reseller --inbound-msgs -100` prints `bsp_reseller -4600.00`, exit 0.
   - `--billable-msgs nan` prints `NaN` for all three options, exit 0.
   - `--option bsp_enterprise --monthly-conversations inf` prints `300.00`: the plan fee silently disappears.

   This script is the cost basis for a founder decision. It should refuse these inputs the way it refuses bad rates: exit 2 with no number on stdout. Each mix share should be finite and in [0, 1], the message counts finite and non-negative, and monthly conversations finite and above 0. Add tests for these cases.
2. **Some inputs crash the script with a traceback instead of the clean refusal.** `--billable-msgs inf` raises `decimal.InvalidOperation` at `compute()` line 78. `WA_RATE_UTILITY=1e999999 --option direct` raises `decimal.Overflow` at line 69. `compute()` runs outside the `try` in `main()`, so these exit 1 with a stack trace. The script should refuse with exit 2 and a short message. Finding 1's validation fixes the inf case; the overflow case needs `compute()` errors caught, or rates bounded.
3. (nit, not blocking) The ADR says a rate must be a "plain non-negative number", but the parser also accepts `1e3`, `1_000` and Arabic-Indic digits (`٠.١`, read as 0.1). The values are correct, but either the ADR wording or the parser should change so they agree.
4. (nit, not blocking) The ticket's adapter-spec bullet lists "send templates/session messages" and the webhook field `pricing.category`. The ADR's Consequences section covers webhooks, category/billable, quality rating, the 24-hour window and template submission. It does not name sending template and session messages, or the `pricing.category` / `billable` webhook fields, as RR-18 contract items. One line would make the RR-18 hand-off explicit.

## Doc lines for the orchestrator

- RR-95 round 1: the diff scope, no-key pytest (4051 passed), hygiene (35), simulated demo_check 15/15 and merge-tree are all clean. It fails only on input validation of the cost model's traffic flags (findings 1 and 2). The rate-refusal rule is sound.
- Claude-mode demo_check and llm_smoke are still to be run by the separate local step.
