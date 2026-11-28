GATE PASSED

# Cloud gate: RR-78 fix branch `rr-fix-78-answer-library`, round 3

Checked at `bf13891`. The diff is `origin/main...HEAD`, with merge base `10014f4`. The parent branch `rr-78-answer-library` (PR #29) has **already merged into main** (`ac3ea72`), and the fix branch contains main. So the planned draft PR into the parent is in effect a PR into main.

No Anthropic key exists in this VM. Claude-mode `demo_check` and `llm_smoke` were **not** run here; the separate local step runs them. Every suite below ran with `env -u ANTHROPIC_API_KEY`.

## Results

| Step | Result |
|---|---|
| 1. Diff scope (`--stat`) | 7 files changed: `app/ai/bounds.py`, `docs/approved-answers.md`, `tests/test_rr78_library_corpus.py`, `tests/test_rr78_library_router.py` (all from the parent's list) and the new `tests/test_rr78_library_round6.py`, `round7.py`, `round8.py`. None of the off-limits files were touched: `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `docs/KNOWN_ISSUES.md`, `docs/PRD.md`, `.claude/**`, `scripts/*smoke*`, `scripts/demo_check.py`. `approved.py` is unchanged against main, because `FIXED` already holds all nine bounded topics on main. |
| Round-6 finding 1 (authority claims): engine probe | **Closed.** 8 probes (6 grievance/commission, 2 NCB) × {no tool, after `get_quotes`} = 16 runs. Each run: the model text never reached the owner, `answered_by=simulated`, exactly 1 `reply_blocked` row with problems `fixed` + `unapproved_claim`, and `approved.inside` was not ok. |
| Round-6 finding 2 (grievance outcome promises): engine probe | **Closed.** 3 probes × 2 = 6 runs. Each run: blocked by the library, problems `fixed` + `promise`, and the owner got the library answer. |
| Doc sentence of finding 1 | Corrected. The authority bullet now lists the words actually matched and says "This is a list of words: an authority claimed in words it does not name gets past (see the known gaps)". I spot-checked the doc's listed wordings against `bounds.AUTHORITY` (sarkari, Insurance Act, recognised intermediary, RBI-mandated, govt-controlled, registered under, official intermediary): all of them match. |
| Adversarial probes (engine path, scripted model, `RENEWALS_RULES_FIRST=on`) | 15 new wordings across all nine fixed topics × 2 = 30 runs, **0 leaks** and no `answered_by=model`. 22 runs were stopped by the library (`reply_blocked` row). In 8 runs (the grievance "ombudsman … nine times in ten" reply, and the IDV, scam/OTP and lapse "30 days" replies) a different, earlier check replaced the model text, so the library never ran. |
| Library answers pass their own checks | All 10 topics × {en, hinglish} × {no calls, `get_renewal`/`get_quotes`/`get_status`/`explain_term`} × states: `inside(own)` is ok, including the answers with a figure (lapse, NCB, IDV, zero dep), so the new patterns do not hit the library's own wording. |
| 2. Full no-key pytest | 8772 passed, **6 failed**, 2 skipped, 9 xfailed (421 s). All 6 fail the same way on a clean `git archive origin/main` copy, so they come from main, not from this change (see the note below). No real-Chrome failures. |
| `tests/test_hygiene.py` alone | 35 passed |
| Test files that use the changed modules (`test_rr78_library_*`, 7 files) | 1543 passed |
| 3. Simulated `demo_check` (127.0.0.1:4651, temp DB, throwaway access code) | **15/15 passed** (0.7 s). Server stopped. `run.py` starts a child `python -m app` that kept the port open after the parent exited; I stopped it too and confirmed the port is closed. |
| 4. New tests against base (`origin/main` code with the branch's test files) | 73 fail on base and all pass on the branch. On base the owner was already protected (every topic is fixed on main); the failures there are the audit row not naming `unapproved_claim`/`promise`, and the bare promise/authority checks on `bounds.check`. |
| 5. `git merge-tree --write-tree origin/main HEAD` | Clean (tree `b52286c`), no conflicting files |

## Findings

(none blocking)

Nit, not blocking: several test comments and docstrings still call NCB, cashless or zero dep a "free topic", though all three are now fixed (they take the library wording only):
- `tests/test_rr78_library_round6.py` lines 12, 67, 91, 169, 205
- `tests/test_rr78_library_round7.py` lines 3 and 13
- `tests/test_rr78_library_corpus.py` lines 252 and 331 ("zero dep, the one topic that still takes free text")

This is comment text only; the assertions are correct.

## Notes for the orchestrator

- **These 6 tests also fail on main** (they are not from this change, which only adds bounds patterns, docs and tests):
  - `tests/test_rr44_auth_routes.py::test_every_served_api_route_has_a_minimum_role` (`GET /api/console/rm-notifications` and `POST /webhooks/whatsapp` have no minimum role in `app/auth/roles.py`)
  - `tests/drills/test_drills_security.py::test_security_check_passes[S1]`, `::test_no_route_answers_without_the_cookie`, `::test_every_failure_is_explained` (S1: 4 problems, `/webhooks/whatsapp`: "the gate treats it as open, the pinned rule says closed")
  - `tests/drills/test_drills_idempotency.py::test_idempotency_known_defect[I8]` (F-IDEM-1 is not in the drill report)
  - `tests/drills/test_drills_harness.py::test_run_all_writes_one_report_and_explains_every_failure`

  These most likely come from the recent console-auth / webhook merges into main. They need a ticket of their own.
- The writer stayed inside the allowed files. The test changes tighten assertions (single `reply_blocked` row, exact problem sets); none were loosened.
- Claude-mode `demo_check` and `llm_smoke` are still to be run in the local key step.

## Doc lines to add

None required. Optional, for the nit above: correct the "free topic" wording in those test comments.
