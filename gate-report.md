GATE PASSED

# Cloud gate: RR-78 transcript audit (`rr-78-transcript-audit`), round 6

Branch head judged: `ed0702e` (merge base with origin/main `7645fc8`; origin/main is now `19882b2`, with rr-93 merged).
Claude-mode demo_check and llm_smoke were **not** run here: this VM has no Anthropic key. A separate local step runs them.

## Results

| # | Check | Result |
|---|-------|--------|
| 0 | Previous findings to re-probe | None listed for round 5, so nothing to reproduce. The fix commits (`377a19b` tests, `ed0702e` code) are about the opt-out stratum and never overwriting a worksheet. They touch only allowed files. |
| 1 | `git diff origin/main...HEAD --stat` scope | 17 files, all in the allowed list (`app/review/*`, `app/api/review.py`, `scripts/transcript_export.py`, `docs/audit-sampling.md`, `tests/test_rr78_*.py`). `app/main.py` is unchanged and needs no change, because routers in `app/api/` are found automatically. No edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, scripts/*smoke*, scripts/demo_check.py, docs/KNOWN_ISSUES.md, app/ai, app/engine, app/db.py, app/models.py, app/audit.py, web/ or app/api/console.py. `sampling.py` imports the constant `OPTED_OUT_REASON` from `app.engine.send`. It only reads it, which is allowed. |
| 2a | Full no-key pytest on the branch | **5030 passed**, 0 failed (exit 0, 160 s). The ui_smoke tests passed too. |
| 2b | Full no-key pytest on the merge with current origin/main (`git merge-tree` tree) | **5316 passed**, 0 failed |
| 2c | tests/test_hygiene.py alone | 35 passed (also passes on the merged tree) |
| 2d | Fix-touched / importing tests (all 10 `tests/test_rr78_*.py`) | 226 passed |
| 3 | Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | **15/15 passed**. Server stopped and temp DB deleted. |
| 4a | New tests against `git archive origin/main` | All 10 rr78 test files fail on base (`ModuleNotFoundError: app.review`) |
| 4b | Round-7 tests against the pre-fix branch commit `df4176c` | 9 failed, 1 passed. The test that passes is the negative case "opt-out after the week does not reach back", which should pass either way. |
| 4c | Adversarial probes, run through the real engine (`handle_inbound`) and the API | 12/12 behave correctly (details below) |
| 4d | Live HTTP probes (port 4651) | All correct (details below) |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean (tree `789190e`), no conflicting files |

### Adversarial probes (engine and TestClient)
Opt-out stratum:
- STOP before the week, then START before the week, then a chat in the week: classed `standard`.
- STOP at 23:59:59 on the week's last Sunday: `opt_out`. STOP at 00:00:00 the next Monday: `standard`.
- Opted out earlier and silent all week: not in the pool (total 0).
- Opt-out beats handoff when a conversation has both.
- `send_refused` rows with non-JSON detail, a JSON list as detail, or another reason: no crash, classed `standard`.
- Stratified size-2 draw always includes the opt-out conversation, the worksheet says `opted out: yes`, and the owner's typed number is masked.

Never overwrite:
- A symlink at the target `.md` path, whether it points at a real file or nowhere, is refused with `WorksheetExists`. The victim file is untouched and no file appears at the dangling target.
- 6 concurrent POSTs to `/api/review/worksheets`: exactly one 201 and five 409s, leaving one `.md` and one `.json`.
- Seeds `a b` and `a_b`, and a different size, all get distinct files (201 each).

Auth: a POST without the access code is refused.

### Live HTTP probes (simulated server, access code set)
- Without the cookie, and with a forged cookie, `/api/review/counts`, `/sample`, `/worksheets` and `/transcripts/60` all return 401.
- After login, counts for 2026-W48 were `opt_out 1, handoff 1, expiry_hold 0, standard 8`. A size-5 sample covered opt_out and handoff, and mobiles came back masked as `+••••••••••NN`.
- The first worksheet POST returned 201 and the second 409. The 409 detail names the file only, never the folder, and the sheet contains `opted out: yes`.
- In the CSV export, the mobile cell starts with `'`, which guards against formula injection. The JSON export has no runs of 8 or more digits, and none of the range export's 0 matches are for `sk-ant`, `system prompt` or `ANTHROPIC`.
- Read-only check: row counts in audit_log, messages and renewals were the same before and after sample, worksheet, range CSV and counts calls (452 / 65 / 60).

### Note
The worker process restarted once during the gate. The full branch suite had already finished (5030 passed). The demo server was gone when I went to stop it, and no `run.py` process remained. Every result above comes from a completed run.

## Findings

(none)

## Doc lines for the orchestrator

- RR-78 part 1 gate round 6 passed: 5030 no-key tests on the branch and 5316 on the merge with current main, demo_check 15/15 simulated, merges cleanly into main. Claude-mode demo_check and llm_smoke are still to be run locally.
- Worksheets are never overwritten. A repeat with the same week, seed and size gets 409 from the API and exit 2 from the script. To draw again, use another seed.
