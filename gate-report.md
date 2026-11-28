GATE FAILED

# Cloud gate: RR-71 ranking neutrality (`rr-71-ranking-neutrality`), round 1

Checked out read-only at `f1c32a9` (detached). Diff judged: `git diff origin/rr-13-reprice-hold...HEAD` (origin/rr-13-reprice-hold is fully merged into the branch). No-key runs only: `env -u ANTHROPIC_API_KEY`. **Claude-mode demo_check and llm_smoke were NOT run here**; a separate local step runs them.

## Results

| # | Step | Result |
|---|------|--------|
| 1 | Diff scope (`--stat`) | PASS. 10 files, +2494/-17, all on the allowed list: `app/api/ranking.py`, `app/audit.py` (one additive action, `neutrality_export_made`), `app/data/ranking_rules.json`, `app/quotes/compare.py` (hooks only), `app/quotes/neutrality.py`, `app/quotes/ranking_rules.py`, `docs/ranking-rules.md`, `scripts/neutrality_export.py`, `tests/test_rr71_neutrality.py`, `tests/test_rr71_ranking_rules.py`. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `docs/KNOWN_ISSUES.md` or any do-not-touch file. |
| 2a | Full no-key pytest | PASS. `4242 passed in 155.96s`, exit 0. No failures and no skips reported; the real-Chrome ui_smoke tests passed in this VM. |
| 2b | `tests/test_hygiene.py` alone | PASS. `35 passed`. |
| 3 | Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | PASS. `All 15 steps passed`. Step 6 still shows 4 insurers; the reason log for Rohan (renewal 60) shows HDFC_ERGO, SBI_GENERAL, BAJAJ_ALLIANZ, NEW_INDIA, rule version 1, approved, and matches the card. Server stopped, temp DB removed. |
| 4a | New tests fail on base | PASS. On a `git archive origin/rr-13-reprice-hold` copy, both new test files fail at import. With the new modules copied in but base `compare.py` (no hooks): 22 failed, 63 passed. Every decision-log, next-best, reason-log, export and endpoint test fails, so the hooks are what the tests exercise. |
| 4b | Adversarial probes (engine and HTTP) | **FAIL**. 1 defect, 1 minor gap; details below. |
| 4c | HTTP: auth gate, methods, params | PASS. All 4 `/api/ranking/*` routes return 401 without a session. POST/PUT/DELETE on `/rules` return 405. Months `2026-13`, `0001-01`, `9999-12`, `abc`, `2026-1`, `2026-11%00`, `2026-11-01`, `-001-01` return 400. `limit` 0/-1/1001/abc returns 422. `renewal_id=abc` returns 422. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | PASS. Clean (tree `53bb772`), no conflicting files. main is 11 commits ahead of the branch. |

### Adversarial probes run (scratch copy of HEAD, not committed)

- **Rule file (RR-71).**
  - These all refuse the file, and the built-in order applies with an unchanged demo shortlist: `commission_weight` key, `order_rest_by: commission_high_to_low`, `next_best_non_group: "yes"`, `shortlist_lowest_count` 3.0 or `true`, `current_insurer_first: 1`, cap `NaN` or `0`, lower-case `sbi_general`, a string instead of a list, `effective_from` with no offset.
  - Digest checks: an all-zero digest voids the approval; an upper-case digest is accepted; reordered keys keep the digest (canonical).
  - A future `approved_at` or `effective_from` is not applied.
  - Self-approval respellings caught: NBSP, upper case, trailing space.
- **Next-best disclosure (RR-72).**
  - Whole panel named as group: nothing added, no duplicate rows.
  - Group fills the card plus `also=TATA_AIG`: 6 rows (owner-named, then the next-best CHOLA_MS), no duplicates. This is the documented known limitation.
  - No current insurer: a group insurer leads and the next-best is marked.
  - A group/non-group tie on the lowest premium: leads is true and the non-group insurer is marked.
  - An empty quote set returns `[]`.
- **Share (RR-72).**
  - Exactly 25% (1 of 4) gives `near the cap`, which is correct.
  - A policy at 2026-10-31T20:00Z counts in November (IST), which is correct.
  - Sample history is left out (covered by the branch tests).
  - Unicode-digit and padded months are normalised to the same month (harmless).

## Findings

1. **The over-cap status uses the rounded share, so a share just over 25% is reported as "near the cap".** `app/quotes/neutrality.py`, `share()`:
   - The status compares `count_share = round(100*g/n, 1)` against `group_share_cap_percent`.
   - Repro through `neutrality.running_share` with the cap at 25: 126 group policies of 503 placements (25.0497%).
   - Result: `count_share_percent: 25.0`, `status: "near the cap"`, `alert.level: "near"` ("close to the 25% cap").
   - Expected: `over the cap` / `over`. `docs/ranking-rules.md` itself says over means "above `group_share_cap_percent`".
   - Any share in (25.00%, 25.05%) is misreported as within the limit. This is the cap control RR-72 adds, and the regulation it monitors (Reg 37) is breached in that window.
   - Fix: compare the unrounded ratio (e.g. `group*100 > cap*total`), and round only for display. Apply the same to the warn threshold: 19.96% currently rounds up to "near".
   - Add a boundary test like the one above.
2. (Minor, non-blocking alone.) **Invisible or look-alike characters still pass the self-approval check.** `ranking_rules._person_key`:
   - The approver `"Operations lead (sample)​"` (zero-width space) or `"...‍"` (zero-width joiner), with the author `"Operations lead (sample)"`, gives status `approved`.
   - A Greek `Ο` homoglyph also passes.
   - The previous gate asked for respellings to be caught. NBSP, case and trailing-space respellings are caught, but format characters are not.
   - Suggest stripping Unicode category `Cf` (and NFKC-normalising) before comparing.
   - The doc is honest that the digest does not prove who approved, so this is a typo-guard gap, not a security hole.

## Observations (not findings)

- A refused file (e.g. a later *draft* with an unknown key) withdraws the approved version 1 as well. Decisions then log `rule_version: 0`, `rules_approved: false` until the draft is fixed. Owner-facing order is unchanged because v0 equals v1. This is documented ("any other key refuses the file"), but compliance should know that a typo in a draft flips the audit trail to the built-in order.
- The `_created` map in `ranking_rules.record_decision` is not size-capped (`_logged` is, at 4096). It grows by one small entry per quote set per process.

## Doc lines for the orchestrator

- docs/KNOWN_ISSUES.md (orchestrator to add, not the gate): "RR-72 cap status: until fixed, a group share in (25.00%, 25.05%) shows `near the cap`; read `group_placements/placements` directly when close to the cap."
- docs/KNOWN_ISSUES.md: "RR-71: a compliance draft that fails validation refuses the whole rule file; decisions log version 0 (built-in, same order) until it is fixed."
- Gate note: Claude-mode demo_check and llm_smoke not run in the cloud gate (no key); the local step must run them.
