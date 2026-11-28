GATE PASSED

RR-78 transcript audit, round 6 re-gate. Branch `rr-78-transcript-audit` at `ed0702e`; base `origin/main` `4d84121` (merge-base `7645fc8`, because main has moved since the branch last merged it). Checked out detached and read-only. No product code or tests were edited.

## Results

| Check | Result |
|---|---|
| Previous findings to reproduce | None were listed. This round's fix commits (`377a19b` tests, `ed0702e` fix) cover the opt-out stratum and never overwriting a worksheet; both were verified below |
| 1. Diff scope (`git diff origin/main...HEAD --stat`) | 17 files, all in the allowed list (`app/review/*`, `app/api/review.py`, `scripts/transcript_export.py`, `docs/audit-sampling.md`, `tests/test_rr78_*.py`). `app/main.py` is untouched: routers in `app/api/` are found automatically, so the one-line include was not needed. No edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, scripts/*smoke*, scripts/demo_check.py, docs/KNOWN_ISSUES.md or any do-not-touch file. `sampling.py` now imports `OPTED_OUT_REASON` from `app.engine.send`; it only reads that constant, so this is allowed |
| 2. Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`) | **5030 passed, 0 failed, 0 skipped** in 212 s. No ui_smoke failures |
| 2b. tests/test_hygiene.py alone | 35 passed |
| RR-78 files (`tests/test_rr78_*.py`) | 226 passed |
| 3. Simulated demo_check (port 4651, temp DB, throwaway code) | **15/15 passed**. Server stopped. A second run on port 4652 for HTTP probes also gave 15/15 and that server was stopped too |
| 4a. New tests against pre-fix code (HEAD~1 code + new round7 test file) | 9 failed, 1 passed. The test that passes is the negative case (an opt-out after the week does not reach back), which should pass either way |
| 4b. Branch tests against a `git archive origin/main` copy | All RR-78 test files fail: `app.review` does not exist on main |
| 4c. Adversarial probes (11 in-process probes, all pass; live HTTP probes below) | See list below |
| 5. `git merge-tree --write-tree origin/main HEAD` | Clean, tree `29341bf`, no conflicting files. On the merged tree, RR-78 tests plus hygiene: 261 passed |
| Claude-mode demo_check and llm_smoke | NOT run here: this VM has no Anthropic key. A separate local step runs them |

### Adversarial probes (real engine path, with the clock moved in-process, plus the real HTTP server)
Opt-out stratum:
1. HTTP `/api/review/counts`: an owner who typed STOP in W46 and writes again in W47 is counted as `opt_out` = 1. Pass.
2. STOP and START both in W46, then a chat in W47: the conversation is `standard`. The earlier opt-out does not leak into the next week. Pass.
3. Opted out earlier with no chat in the week: total 0. The opt-out flag alone does not add a conversation. Pass.
4. A `send_refused` row with a different reason does not mark the week. Pass.
5. Broken audit details (`opted_in` detail that is not JSON; `send_refused` detail that is a JSON list): no crash, counted `standard`. Pass.
6. Opt-out in W46, only a chat in W48: W47 total is 0 and W48 counts `opt_out` = 1. Pass.
7. Live demo worksheet: Isha (opted out in demo step 15) appears as `Flags: opt_out; opted out: yes`, and other owners show `opted out: no`. Mobiles are masked as `+••••••••••07`.

Worksheets are never overwritten:
1. Same week and seed with a different size, or a different seed: three separate files, each 201. Pass.
2. A dangling symlink at the `.md` path: the write is refused with WorksheetExists, the symlink target is not created, and no `.json` is written. Pass.
3. Eight threads writing the same sample at once: exactly 1 succeeds, 7 are refused, and the folder holds exactly 2 files. Pass.
4. Live server, 4 parallel POST `/api/review/worksheets` requests: one 201 and three 409. The 409 detail names only the file, never the folder path. Pass.
5. The POST with an access code set and no cookie gets 401, and nothing is written. Pass.

## Findings

(none)

## Doc lines for the orchestrator

- Release notes, RR-78: the `opt_out` review stratum now also covers owners who opted out earlier and are still opted out, START (`opted_in`), declined opt-out confirmations, and sends refused because the owner opted out. Each worksheet entry says `opted out: yes/no`.
- Release notes, RR-78: a worksheet for the same week, seed and size is never overwritten. The API answers 409 and the script exits with code 2. Draw again with another seed or move the old files away first.
