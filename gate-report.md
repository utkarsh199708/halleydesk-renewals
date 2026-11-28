GATE PASSED

# Gate report: RR-71 / RR-72 ranking rules and neutrality (`rr-71-ranking-neutrality`), round 2

Branch head checked: `f3a1a52` (detached). Diff judged: `git diff origin/rr-13-reprice-hold...HEAD` (base `61f92c0`, fully merged into the branch).
Fix commits this round: `45d5351` (tests first) and `41bf12b` (fixes). Both touch only `app/quotes/neutrality.py`, `app/quotes/ranking_rules.py`, `docs/ranking-rules.md`, `tests/test_rr71_neutrality.py` and `tests/test_rr71_ranking_rules.py`. All of these are on the writer's list.

## Results

| # | Check | Result |
|---|-------|--------|
| 1 | Scope (`--stat`, 10 files) | PASS: every file is on the writer's list. There are no edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py` or any "do not touch" path. The fix commits added nothing outside scope. |
| 2a | Previous finding 1 (over-cap status used the rounded share): original probe | FIXED. 126 group placements of 503 through `neutrality.running_share` with the cap at 25 now give `count_share_percent 25.0` (display only), `status "over the cap"` and `alert.level "over"`. The message reads "126 of 503 policies issued (25.05%, rolling 12 months), above the 25% cap". |
| 2b | Finding 1 through HTTP and the export | FIXED. `GET /api/ranking/neutrality?month=2026-11` returns `over the cap` for rolling_12_months, financial_year_to_date and month. `GET /api/ranking/export` returns `over the cap` for month_share, rolling_12_months_share and financial_year_share. |
| 2c | Finding 1, warning side | FIXED. 99 of 496 (19.96%) is `within the cap` with alert None. |
| 2d | Finding 1, adversarial `cap_status` inputs (10) | PASS. 2501/10000 and 250001/1e6 are over. 249999/1e6 is near. 199999/1e6 is within. 126/503 with a 25.05 cap is near. 1/3 is over a 33.33 cap. 1/3 is near with a 33.34 cap and a 33.33 warning. 3/10 at a 30.000000000000004 float cap is near. A tiny cap of 0.001 gives near. 100/100 at a 100 cap is near (equal is not over). |
| 3a | Previous finding 2 (invisible or look-alike approver names): original probe | FIXED. The author's name with a trailing ZWSP, with a trailing ZWJ, or with a Greek `Ο` now gives `approved by its own author`, and the active version stays at 1. |
| 3b | Finding 2, adversarial respellings (7 more) | PASS, all refused: thin spaces, mathematical bold `𝐎`, Cyrillic `і`, a leading RLO (U+202E), a tag character (U+E0041), roman numeral `ⅼ`, and uppercase with padding and punctuation. Distinct names still approve: `Zoë`, a Greek name, a Cyrillic name, and `Operations lead 2 (sample)`. |
| 4 | Tests touched or importing changed modules (`test_rr71_neutrality`, `test_rr71_ranking_rules`, `test_compare`, `test_engine`, `test_rr13_reprice`, `test_simulated`) | 357 passed, 0 failed |
| 5 | `tests/test_hygiene.py` alone | 35 passed |
| 6 | Full no-key suite | NOT RUN: round 2, and the fix touched no file outside the original list (per the round-2 instructions) |
| 7 | Simulated demo_check (127.0.0.1:4651, temp DB, throwaway access code) | 15/15 passed. Server stopped afterwards. |
| 8 | New tests fail before the fix | PASS. The branch's rr71 test files against the pre-fix tree (`45d5351`) give 18 failed and 88 passed. The failures are exactly the new boundary and respelling tests. Against `git archive origin/rr-13-reprice-hold` both files fail at collection (the modules do not exist there). On the branch: all pass. |
| 9 | Merge readiness: `git merge-tree --write-tree origin/main HEAD` | Clean: tree `d22ba2f`, no conflicting files |
| 10 | Claude-mode demo_check and llm_smoke | NOT RUN HERE: there is no Anthropic key in this VM. A separate local step runs them. |

## Findings

(none)

## Observations (non-blocking, for the orchestrator's notes only)

1. **Some invisible characters still pass the typo guard.** These are not Cf and not covered by the look-alike table, so they still let the author approve their own version:
   - U+034F combining grapheme joiner and U+FE0F variation selector (both category Mn, invisible);
   - U+3164 Hangul filler (Lo, renders blank);
   - U+04CF Cyrillic palochka standing in for `l`.

   This goes beyond what finding 2 asked for, which was to strip Cf and apply NFKC; both are done. The doc already says this is "a typo guard, not a full confusables check" and that the digest does not prove who approved.
2. **`count_share_percent` is still the rounded figure.** It can read `25.0` next to `status: "over the cap"`. This is intended and documented in `docs/ranking-rules.md`, and the alert text carries the exact counts.
3. **The alert can fall back to a fraction.** When more than 6 decimals are needed to keep the shown figure on the right side of a threshold, `shown_percent` returns the fraction text instead (for example `1/3 x 100` against a 33.333333 cap). This only affects display.

## Doc lines the orchestrator may add

- The neutrality cap status is judged on the exact share (`cap_status`). `count_share_percent` is for display only. Reg 37 (Insurance Brokers Regulations 2018), 25% cap: to confirm with compliance.
- The approver/author comparison folds NFKC, drops Cf characters and maps common Greek and Cyrillic look-alikes. It is a typo guard, not proof of identity.
