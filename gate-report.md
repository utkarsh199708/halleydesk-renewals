GATE PASSED

# Gate RR-133 fix (rr-fix-133-posp-nits), round 2

Checked out read-only at `origin/rr-fix-133-posp-nits` = `2b69f84`. The base is `origin/main` = `48b30b7`, which is also the merge-base. The parent PR #61 and the round-1 fix PR #92 are already on main. So `git diff origin/main...HEAD` holds only the round-2 fix commit `9a4621d`.

Claude-mode demo_check and llm_smoke were **not run here**: this VM has no Anthropic key. The separate local key step runs them.

## Results

| Step | Result |
|---|---|
| 1. Diff scope: `git diff origin/main...HEAD --stat` | 2 files: `app/policy/posp.py` (on the list) and new `tests/test_rr133_person_types.py` (allowed pattern). Nothing outside the list. No edit to test_hygiene.py, hygiene_hashes.json, docs/demo-script.md, scripts/*smoke* or scripts/demo_check.py. |
| Finding 1 (V1b / F-FAIL-3 stale xfail): re-probe | Fixed, already on main via `ffb9a72` (V1b moved into `test_failure_check_passes`; expected set is `{F-FAIL-1, F-FAIL-2}`). `tests/drills/test_drills_failures.py` + `test_drills_pins.py`: all pass, only C2/C3 xfail. |
| Finding 2 (int qualified-person name accepted): re-probe | Fixed. `name` = 12345 or -1 through `handle_payment_event` now gives `needs a person`, 0 policies, payment stays `paid`. Over HTTP `/api/payments/callback` the answer is 200 `applied` with 0 policies. An int `person_id` (12345, -1) is still issued as text. Docstring corrected. |
| Finding 3a (`_scalar_text(10**5000)` raised) | Fixed: returns None. `clean_person` with that id returns None. |
| Findings 3b, 3c | Listed only. Unchanged, as allowed. |
| Finding 4 (6 pre-existing main failures) | All now pass on this branch: `tests/drills` (whole directory) and `tests/test_rr44_auth_routes.py`. They were fixed on main in the meantime. |
| 2. Targeted no-key pytest: rr133, rr68_posp, engine, hygiene, drills failures/pins | 309 passed, 2 xfailed (C2, C3: known F-FAIL-1/2) |
| 2b. Wider related set: enforcement, engine_more, payments, policy, rr10, v2_adapter, rr73, engine_bugs_optout, tests/drills | 405 passed, 8 xfailed (all known, strict pins) |
| 2c. rr44_auth_routes, rr82_review, rr82_light_imports | 71 passed |
| tests/test_hygiene.py | passed (inside the targeted run) |
| Full no-key suite | Not run to completion. Round 2 and the fix touched only listed files. A started full run was stopped at ~3% with no failures. |
| 3. Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | **15/15 passed**. Server stopped, temp DB removed. |
| 4. New tests vs base code | `tests/test_rr133_person_types.py` on main's `posp.py`: **5 failed, 3 passed**. The 5 that fail are int name 12345 and -1, the huge int, and the engine int-name tests ×2. The 3 that pass on base are name 0 and 3.5 (already refused) and the int id read as text (kept behaviour). On the branch, 8/8 pass. |
| 4b. Adversarial probes through the engine (`handle_payment_event`) | 13 refusals all `needs a person`, 0 policies, payment `paid`: name = 12345, -1, 0, 10**30, 1.0, True, ["Tara"], {"n":..}; person_id = True, 1.5, ["POSP-1"], 10**200; role = 1. Int ids 12345 and -1 were issued. Int id 0 is refused: "0" is in PLACEHOLDERS (fail-closed by design). `_scalar_text` returns None for ±10**5000, NaN, None, bytes and object. |
| 5. `git merge-tree --write-tree origin/main HEAD` | Clean, no conflicts (tree `bffc715`) |

## Findings

None blocking or should-fix.

Observations (no action needed for this gate):
1. `is_empty_block` still runs `str(value)` on block values. So an in-memory `resolve_person({"qualified_person": {"person_id": 10**5000, ...}})` raises `ValueError` before `clean_person` is reached. JSON cannot carry such a number (`json.loads` raises), so no real path reaches it, and the engine would fail closed anyway. This is the same class as nit 3a, one function earlier.
2. Nits 3b (digit-only *string* name such as "42" is accepted, pre-existing `_readable`) and 3c (non-Latin-1 scripts other than Devanagari draw notdef boxes; ~204 KB PDFs with no font subsetting) are still open. Carry them to the pilot list.

## Doc lines for the orchestrator

- `docs/drills/README.md` still lists F-FAIL-3 in the Findings (2026-11-28) table as open ("the owner gets no receipt"). It is fixed by RR-133: drill V1b passes. The writer could not edit this file. Suggest marking it like F-IDEM-1: "Fixed by RR-133 (check V1b now passes)". The V1b row in the pins table can stay: the pin drill still verifies V1b passes.
