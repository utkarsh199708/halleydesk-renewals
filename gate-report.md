GATE PASSED

# Cloud gate: RR-71 / RR-72 ranking neutrality, round 2

Branch `rr-71-ranking-neutrality` at `b9632c5`, checked out detached. Diff judged: `origin/rr-13-reprice-hold...HEAD` (base `0d155a9`, an ancestor of HEAD).
Fix commits: `49cb921` (tests first) and `1d8025f` (fixes). `b9632c5` merges the parent branch.
Every run was no-key (`env -u ANTHROPIC_API_KEY`). **The Claude-mode demo_check and llm_smoke were not run here.** A separate local step runs them.

## Results

| # | Check | Result |
|---|-------|--------|
| 1 | Scope: `git diff origin/rr-13-reprice-hold...HEAD --stat` | PASS. All 10 files are on the allowed list: `app/api/ranking.py`, `app/audit.py` (one additive action, `neutrality_export_made`), `app/data/ranking_rules.json`, `app/quotes/compare.py`, `app/quotes/neutrality.py`, `app/quotes/ranking_rules.py`, `docs/ranking-rules.md`, `scripts/neutrality_export.py`, `tests/test_rr71_neutrality.py`, `tests/test_rr71_ranking_rules.py`. The fix commits touched only `neutrality.py`, `ranking_rules.py`, `docs/ranking-rules.md` and the two rr71 test files. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py` or `docs/KNOWN_ISSUES.md`. Nothing out of scope was added. |
| 2 | Finding 1 re-probe (decision log after a demo reset) | FIXED. Simulated server on 127.0.0.1:4651 with a temp DB. Start-up wrote 5 lines. Four demo_check runs grew `ranking_log.jsonl` 5 → 12 → 12 → 19 → 26. Run 2 added none because both resets fell in the same second, so `created_at` matched and the old lines still matched. After every run, all 7 real showings in `/api/ranking/log` read `decision_logged: true` and `rule_version: 1`. That includes Rohan's renewal 60 / quote set 6, via both tap and assistant. |
| 3 | Finding 2 re-probe (out-of-range month) | FIXED. `/api/ranking/{export,neutrality,log}` return 400 for `0001-01`, `0001-03`, `0001-12`, `0000-01`, `9999-12`, `2026-13`, `2026-00`, `2026-1`, `+202-11` and an empty month. They return 200 for `0002-01`, `0002-03`, `9999-11` and `2026-11`. No traceback in the server log. `scripts/neutrality_export.py --month` exits 2 with a one-line "Refused: ..." and no traceback for `0001-01`, `0001-12`, `9999-12`, `0000-01`, `2026-13` and `abc`; `2026-11` exits 0. |
| 4 | Finding 3 re-probe (respelled self-approval, digest wording) | FIXED as suggested. Through `load()`/`active()` with a temp rule file (`RENEWALS_RANKING_RULES_FILE`), these approvers now read "approved by its own author" and v1 stays in force: double space, trailing `.`, NBSP, wrapping quotes, plus the 5 respellings in the tests. A distinct approver is still approved. `docs/ranking-rules.md` now has "What `rules_sha256` proves, and what it does not" and says plainly that the digest does not prove who approved. Residual: see note 1. |
| 5 | Full no-key pytest | PASS: `3196 passed in 109.60s`, exit 0, none skipped or failed. The real-Chrome ui_smoke tests ran and passed. |
| 6 | `tests/test_hygiene.py` alone | PASS: 35 passed |
| 7 | Tests that import changed modules (test_compare, test_engine, test_engine_more, test_quotes, test_rr13_gate, test_rr13_reprice, test_rr71_neutrality, test_rr71_ranking_rules, test_simulated, test_tools) | PASS: 407 passed |
| 8 | Simulated demo_check, port 4651 | PASS: "All 15 steps passed", 4 runs in a row on one server. Server stopped afterwards. |
| 9 | New tests fail without the change | PASS. On a `git archive origin/rr-13-reprice-hold` copy, both rr71 test files fail at import (`ranking_rules` missing). On a copy of the pre-fix commit `a963b83`: 12 failed, 63 passed. The 12 are exactly the new gate-finding tests (two demo resets, three out-of-range months, reused id / cache clear / `forget_logged`, four respellings, digest doc). |
| 10 | Merge-readiness: `git merge-tree --write-tree origin/main HEAD` | ONE CONFLICT, trivial: `app/audit.py`. main added `bulk_reminder_requested`, `export_downloaded` and `assistant_turn_cost`; this branch adds `neutrality_export_made` at the same end of `OTHER_ACTIONS`. Keep all four. The parent branch on its own merges cleanly into main. |

## Findings

None blocking. The three previous findings are fixed.

## Notes (non-blocking, for the orchestrator's judgement)

1. **The name check is still a name check.** Some approvers are still accepted as distinct from the author `Operations lead (sample)` and put v2 in force:
   - a zero-width space: `Operations​ lead (sample)`
   - a Cyrillic `О`
   - a full-width `Ｏ`
   - inner punctuation or none: `Operations-lead (sample)`, `Operations lead sample`

   NFKC normalisation and stripping all non-alphanumerics would close the cheap cases. However, anyone who can edit the file can type any other name. The doc now says so, and says proof of approval must come from change control.
2. **`_created` in `ranking_rules.py` grows without bound.** It holds one entry per (log path, quote set id) ever logged in the process. `_logged` is capped at 4096, but `_created` is only cleared when a database rebuild is detected or `forget_logged()` is called. The memory is small per entry, but a long-running server keeps growing.
3. **`parse_month` accepts full-width digits.** `str.isdigit()` is true for them, so `２026-11` gives 200 and is treated as 2026-11. This is harmless.
4. **Seeded sample-history showings appear in `/api/ranking/log`.** There are 30 of them (`quote_set_id: 0`), all `decision_logged: false`. This is as documented (docs/ranking-rules.md: "sample history written before RR-71").

## Doc lines the orchestrator may add

- KNOWN_ISSUES (orchestrator's file, not touched here): "RR-71 self-approval check folds case, whitespace and edge punctuation only; Unicode look-alikes, zero-width characters and inner punctuation are not folded. Names in the rule file are not proof of who approved; rely on reviewed change control of `app/data/ranking_rules.json`."
- PR note: "Merging into main conflicts in `app/audit.py` (`OTHER_ACTIONS` tail): keep `neutrality_export_made` alongside main's `bulk_reminder_requested`, `export_downloaded` and `assistant_turn_cost`."
- Report note: "Claude-mode demo_check and llm_smoke for this branch are run by the separate local step, not by this cloud gate."
