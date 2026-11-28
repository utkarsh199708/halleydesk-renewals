GATE FAILED

# Gate report: RR-71 ranking rules + RR-72 neutrality (`rr-71-ranking-neutrality`), round 1

Checked out `origin/rr-71-ranking-neutrality` at `a963b83` (detached, read-only). Diff judged: `git diff origin/rr-13-reprice-hold...HEAD`. The branch is up to date with its base (`ec921ce`, merge-base equals the current `origin/rr-13-reprice-hold`).

No Anthropic key in this VM. Every suite ran with `env -u ANTHROPIC_API_KEY`. **Claude-mode demo_check and llm_smoke were NOT run here**; the separate local step has to run them.

## Results

| # | Check | Result |
|---|---|---|
| 1 | Files changed vs the allowed list | PASS. 10 files, all on the list: `app/api/ranking.py`, `app/audit.py` (one new action name, `neutrality_export_made`), `app/data/ranking_rules.json`, `app/quotes/compare.py` (hooks only), `app/quotes/neutrality.py`, `app/quotes/ranking_rules.py`, `docs/ranking-rules.md`, `scripts/neutrality_export.py`, `tests/test_rr71_neutrality.py`, `tests/test_rr71_ranking_rules.py`. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `docs/KNOWN_ISSUES.md` or any do-not-touch file. |
| 2a | Full no-key pytest | PASS. `3169 passed in 69.68s`, 0 failed, 0 skipped. The real-Chrome ui_smoke tests ran and passed in this VM. |
| 2b | `tests/test_hygiene.py` on its own | PASS. `35 passed` |
| 3 | Simulated demo_check (port 4651, temp DB, throwaway code) | PASS. `All 15 steps passed`. Step 6: "4 insurers to choose from", the same four as before (HDFC_ERGO, SBI_GENERAL, BAJAJ_ALLIANZ, NEW_INDIA). Server stopped. |
| 4a | New tests fail on base | PASS. On a `git archive origin/rr-13-reprice-hold` copy, both new test files fail at import (no `neutrality` or `ranking_rules` module). I then copied in the new modules but kept the base `compare.py`: 19 tests failed and 41 passed. The failures cover every compare-hook test: the rules are applied, the decision is logged, next-best is marked or added, the reason log, the export, and the endpoints. |
| 4b | New tests pass on branch | PASS (inside the full run) |
| 4c | Adversarial probes (HTTP and engine) | **FAIL**: finding 1 (decision log lost after a demo reset). Findings 2 and 3 are lesser. The other probes behaved as specified (listed below). |
| 5 | `git merge-tree --write-tree origin/main HEAD` | PASS. Clean, exit 0, tree `b79dfc3`, no conflicting files. |

### Adversarial probes run (all through a live server: HTTP plus the real demo flow on the phone simulator)
- Access gate: `/api/ranking/{rules,neutrality,log,export}` return 401 with no cookie. With a cookie, POST/PUT/DELETE/PATCH on `/rules` return 405.
- Month input: `2026-13`, `2026-1`, `abcd-ef`, `0000-01`, `9999-12` all give 400. `limit=0` and `limit=100000` give 422, and so does `renewal_id=abc`. `renewal_id=-1` gives an empty list. A month in full-width digits (`２026-11`) is accepted as 2026-11 (a nit, harmless). `export?month=0001-01` and `0001-12` give **500** (finding 2).
- Rule file, edited live with no restart (server on port 4652, `RENEWALS_RANKING_RULES_FILE` pointed at a temp copy):
  - Behaved as specified:
    - A digest taken over a different rules body gives "approval does not match the rules", and v1 stays in force.
    - The author approving under the same name in upper case gives "approved by its own author".
    - An approved v2 with a future `effective_from`, or a future `approved_at`, is not in force.
    - These are refused, and the built-in v0 applies: a draft with `sort_by_commission`, `shortlist_lowest_count` 3.0 or 10, `effective_from` with no offset, the lowercase group code `sbi_general`, warn above the cap, and cap 0.
    - An approved v2 with `shortlist_lowest_count: 2` applies at once.
  - Not as specified: the author's own name with a double space, or with a trailing dot, is accepted as a different approver (finding 3).
- Neutrality through the full demo flow (demo_check 15/15 in every case):
  - `group=[SBI_GENERAL]` (the cheapest): BAJAJ is marked `next_best_non_group`. The card is unchanged.
  - `group=[HDFC_ERGO]` (the current insurer): SBI is marked. The card is unchanged.
  - Every insurer but CHOLA_MS in the group: CHOLA_MS is added as the 5th row (`added: true`).
  - `next_best_non_group:false`: nothing is marked.
  - A group insurer on the card that does not lead: nothing is marked.
  - The rolling share counts policies, gives 33.3% "over the cap" with an alert, and the card stays unchanged.
- Export script: `--month 2026-11` writes the JSON and the CSV. The only hits for my name and mobile-number pattern were hex digests, so there is no PII. `--month 0001-01` crashes with a traceback (finding 2).

## Findings

1. **(Important, blocks the gate) The decision log stops writing after a demo reset, so showings lose their rule version and reasons.**
   - **Cause.** `ranking_rules.record_decision` dedupes against an in-process cache (`_logged`). Its key is (log path, renewal_id, quote_set_id, purpose, rule_version, rule_sha256, rows) and leaves out `quote_set_created_at`. A demo reset rebuilds the database in the same process and reuses quote-set ids 1..N, so the new decision matches the old key and is never written. `neutrality.reason_log` then correctly refuses the old line, because `quote_set_created_at` differs. The result is `decision_logged: false`.
   - **Reproduced on one server (port 4651).**
     - Start-up seeding wrote 5 lines.
     - The first demo_check reset at once rebuilt those 5 seeded showings (renewals 15, 19, 28, 32, 34). All of them then read `decision_logged: false`, although their cards were readable.
     - A second demo_check run wrote **no** new lines: `ranking_log.jsonl` stayed at 7 lines.
     - Rohan's two showings (renewal 60, quote set 6, via tap and assistant) both read `decision_logged: false, rule_version: null`.
   - **Why it blocks.** "Every comparison logs the rule version and the reason each insurer was shown" (RR-71), and "log of which insurers were shown and why" (RR-72), fail on every demo after the first reset of a running server. The monthly export inherits the gap.
   - **Tests miss it.** `test_the_same_decision_is_logged_once` and `test_a_logged_decision_for_a_reused_quote_set_id_is_not_matched` do not cover a reused id being *written* again.
   - **Suggested fix (writer's call).** Add `quote_set_created_at` to the dedup key, or clear the cache on reset. Add a test where the same id and the same rows come with a new `created_at`, and check that the line is written and matched.
2. **(Minor) `GET /api/ranking/export?month=0001-01` (and `0001-12`) returns HTTP 500, and `scripts/neutrality_export.py --month 0001-01` crashes with a traceback.**
   - **Cause.** `_a_year_before` raises `ValueError: year 0 is out of range`. The month is accepted by `parse_month`, then fails inside `running_share` (`neutrality.py:231-242`).
   - **Expected.** A 400 from the endpoint, and exit code 2 from the script, as documented.
3. **(Minor) The approval controls are weaker than they read.**
   - **Name check.** The self-approval check is a case-insensitive exact name match (`ranking_rules.py:254`). An approver of `"Operations  lead (sample)"` (double space) or `"Operations lead (sample)."` is accepted as approved over a draft by `"Operations lead (sample)"`.
   - **Digest.** `rules_sha256` is an unkeyed hash that anyone who edits the file can compute. It shows the rules changed after sign-off; it does not prove who signed.
   - **Suggested fix.** At least normalise whitespace and punctuation in the name check. Have docs/ranking-rules.md say plainly what the digest does and does not prove (see the doc lines below).

## Doc lines for the orchestrator to add
- docs/ranking-rules.md, under "Approval": "The digest proves the rules were not edited after sign-off. It does not prove who signed: anyone who can edit the file can write an approval. Keep the file under change control (reviewed commits) so the approval record means something."
- docs/ranking-rules.md, under "Approval": "One refused version (even a draft) refuses the whole file, and the built-in order (version 0, not approved) applies until it is fixed."
- Release or demo notes: "Claude-mode demo_check and llm_smoke for RR-71/72 must be run in the local keyed step; the cloud gate ran no-key suites only."
