GATE PASSED

# Gate report: rr-codexfix-58-pilot-report, round 3 re-gate (RR-24, founder PR #58)

Head judged: `ba6963d` ("Merge remote-tracking branch 'origin/main' into rr-codexfix-58-pilot-report"). It sits on `72f27e5` (round-2 fix), which sits on `3e5133e` (round-1 fix). The base is `origin/codex/rr-24-pilot-report` @ `4fb3212`. The base has not moved since the last gate.
Diff judged: `git diff origin/codex/rr-24-pilot-report...HEAD`. Python 3.13.18. There is no Anthropic key in this VM.
**Claude-mode demo_check and llm_smoke were not run here.** A separate local step runs them.

## What changed since the last gate (round 2 passed at `72f27e5`)

There is one new commit: `ba6963d`, a merge of `origin/main` @ `4d84121`.
- It is a pure merge. `git merge-tree --write-tree 72f27e5 4d84121` gives tree `4cc21d1`, which is exactly the tree of `ba6963d`. No conflicts were resolved by hand, and the merge adds no edits of its own.
- The writer's own change is the same as at round 2. I compared HEAD against the clean merge of base and `main@4d84121` (tree `87c19ce`). The diff is the same 5 files the round-2 gate judged: `app/api/pilot.py`, `app/pilot.py`, `tests/test_pilot_report.py`, `web/console.html`, `web/js/console.js`.
- Merged-in main touches three files that matter for the pilot code. In `app/api/console.py`, `detail` gets a new `taken_over` key; `_audit_export` is unchanged. In `app/audit.py`, a new `neutrality_export_made` action is added. In `web/js/console.js`, the RR-121 clock offset changes. None of these touch the pilot routes, `_audit_export` or `drawWeeklyPilot`.

## Results

| Check | Result |
|---|---|
| Diff scope (`--stat`, three-dot vs base) | 143 files. This is because main was merged in: the base `4fb3212` predates many main merges. Leaving main out, only the same 5 pilot files differ, and all of them were already changed by PR #58. The writer made no edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `docs/KNOWN_ISSUES.md` or `.claude/**`. The three-dot stat does list `docs/KNOWN_ISSUES.md` and `scripts/llm_smoke.py`, but those changes come from main (already merged there), not from the writer. See note A. |
| Previous nit 1: empty `week=` gives 422 | Unchanged and still non-blocking. Live: `week=` returns 422 on all three routes. With no `week`, all three return 200. The console never sends an empty `week`. |
| Previous nit 2: engine accepts `"20261123"` | Unchanged and still non-blocking. `pilot.weekly_report("20261123")` and `"2026-W48-1"` succeed in the engine. Over HTTP they return 422 on all three routes. |
| Round-1 finding (500 on late-9999 weeks), re-probed live | Still fixed. `9999-11-29`, `9999-12-20`, `9999-12-27` and `9999-12-31` return 422 on all three routes. `9999-11-22` and `9999-11-28` return 200. There are 0 tracebacks in the server log. |
| Adversarial `week` values, live (JSON / CSV / HTML) | `20261123`, `2026-W48-1`, `2026-11-23T03:00`, `2026-02-30`, `2026-13-01`, full-width digit, trailing `%0A`, `%00`, `-001-01-01` and `+2026-11-2` all return 422 on all three routes. `0001-01-01`, `2026-11-23` and `2026-11-25` (mid-week) return 200. |
| Round-0 findings, re-checked | All still fixed. **Ratio:** `HOLDOUT_SHARE = 0.2`, so 24 of 120 participants are hold-out. **No built-in lift:** over 52 weeks from 2026-01-05, the assistant group has the shorter median Engaged TAT in 24/52 weeks and the higher completion in 25/52. **Notice:** reads "Synthetic illustration, not a measurement ... size of a real lift is set in week 0". **Audit:** each successful CSV or HTML download adds one `export_downloaded` row (actor `operator`, `pilot_weekly_csv` / `pilot_weekly_html`): the count went from 12 to 14 after 2 good downloads, and a refused (422) download added none. **401:** all three routes return 401 without the cookie; login returns 303. **PRD measures:** median and P90 Engaged TAT, median and P90 Renewal TAT, and renewed before expiry are all present. |
| Targeted: `tests/test_pilot_report.py` + `tests/test_hygiene.py` | **53 passed** |
| `tests/test_hygiene.py` alone | **35 passed** |
| Full no-key suite `env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider` | **5333 passed, 0 failed, 0 skipped, 0 errors** in 219.8 s. Run because the merge brought in files outside the original list. No ui_smoke failures. |
| Branch tests against base (`git archive origin/codex/rr-24-pilot-report`) | 14 failed, 4 passed. The failures cover ratio, same rules, no lift, metrics parity, PRD measures, format vs range, audited downloads and late-9999 weeks. |
| Branch tests against round-1 head `3e5133e` | 2 failed (the late-9999 500, with its traceback), 16 passed |
| Simulated demo_check (127.0.0.1:4651, `RENEWALS_LLM=simulated`, temp DB under /tmp, throwaway access code) | **15/15 passed**. The server was stopped: `run.py` re-runs itself as `python -m app`, so I stopped that process too. There is no listener on 4650-4699 and `/healthz` no longer answers. |
| Claude-mode demo_check and llm_smoke | **Not run here** (no key). A separate local step runs them. |
| `git merge-tree --write-tree origin/main HEAD` (main is now `7e22b31`) | Clean, no conflicting files |

## Findings

None blocking or should-fix.

Notes (non-blocking):

A. **Scope of the PR diff after the main merge.** The writer was told to merge `origin/codex/rr-24-pilot-report` if it moved. It did not move. The writer merged `origin/main` instead. The merge is clean and mechanical and adds no edits. But a PR from `rr-codexfix-58-pilot-report` into `codex/rr-24-pilot-report` will now show about 143 files instead of 5, and merging it would bring main into the founder's branch. For PR #58 into main this changes nothing, because those commits are already on main. The orchestrator should know about it when reviewing the fix PR. The reviewable part is `git diff $(git merge-tree --write-tree origin/codex/rr-24-pilot-report 4d84121) HEAD`, which is 5 files.

B. The two round-2 nits still stand as recorded: an empty `week=` returns 422, and the engine accepts the `"20261123"` text form while HTTP refuses it.

## Doc lines for the orchestrator

- None required. Optional, as before: "The pilot weekly report refuses weeks whose synthetic journeys or expiry dates would run past 9999-12-31 (from week 9999-11-29 on) with 422; `week` must be `YYYY-MM-DD`."
- Still to run locally: Claude-mode demo_check and llm_smoke.
