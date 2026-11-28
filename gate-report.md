GATE FAILED

# Cloud gate: RR-133 fix-up of the local-agent POSP nits (PR #61), round 1

Branch `rr-fix-133-posp-nits` at `1974879`, judged against `origin/rr-133-posp-nits` (`94ec5b7`). The writer merged `origin/main` (`10014f4`) twice. Both merges had conflicts in `conversation.py`, `posp.py`, `v2-adapter-contract.md` and `test_rr68_posp.py`. Model: opus, effort: high. No Anthropic key in this VM: **the Claude-mode demo_check and llm_smoke were not run here.** The separate local key step runs them.

## Results

| # | Step | Result |
|---|---|---|
| 1 | Scope (`git diff origin/rr-133-posp-nits...HEAD --stat`) | 444 files, but nearly all of that is the `origin/main` merge. Compared with main, HEAD changes only the 13 allowed files. Compared with a plain merge of main and the parent, the writer's own edits are in `conversation.py`, `pdf.py`, `posp.py`, `docs/v2-adapter-contract.md` and `tests/test_rr68_posp.py`, all allowed. `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `docs/KNOWN_ISSUES.md`, `docs/PRD.md`, `scripts/` and `.claude/` are identical to main. **OK** |
| 2a | Full no-key pytest | **8 failed**, 8346 passed, 2 skipped, 8 xfailed (387 s). 2 failures are caused by the branch (finding 1). The other 6 fail the same way on an `origin/main` archive, so they are pre-existing (finding 4). Real-Chrome ui_smoke ran and passed (21/21). **FAIL** |
| 2b | `tests/test_hygiene.py` alone | 35 passed. **OK** |
| 3 | Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | **15/15 passed**: Policy PDF 2828 bytes. Server stopped. **OK** |
| 4a | The writer's new or changed tests against a `git archive origin/rr-133-posp-nits` copy | All 4 fail on the parent and pass on the branch: the no-person handoff reason (`REASON_NO_PERSON` missing), the Devanagari CIDToGIDMap/W check (`/W` was empty, so glyphs were unmapped), latin-only PDF without the font (parent always embedded 435 KB), and the deflated font under 250 KB. **OK** |
| 4b | Adversarial probes through the engine and HTTP paths (39 probes, scratch copy only, nothing committed) | **Length cap:** these were refused through `handle_payment_event`, with the renewal left at `paid`, an operator holding it, `REASON_NO_PERSON`, no policy and no write-back: an id over 128, a name over 200, an id with 120 visible and 140 raw characters (invisible padding), a 201-character Devanagari name, and a 200-digit int id. **Type checks:** float, None, False, 0, dict and tuple were refused for both id and name. **Int `-1` (and `12345`) as the name was ISSUED** (finding 2). **Write-back:** a record changed after issue does not change the write-back; a tampered placeholder person on the policy gives null; an old policy at an unknown dealer gives null. **Hand-back:** handing back unfixed stays at `paid`/operator with no policy; after the fix the hand-back issues exactly one policy and exactly one `paid` status push. A replayed paid event was rejected. **PDF:** Devanagari conjuncts, mixed Latin and Devanagari, Tamil and emoji all give a well-formed PDF and the font stream inflates to `/Length1`; Latin-1 names do not embed the font. **Mostly OK, see finding 2** |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean, no conflicting files. **OK** |
| – | Claude-mode demo_check and llm_smoke | **Not run here (no key in this VM).** The local key step runs them. |

## Findings

1. **Blocking: a drill that used to pass on main now fails, because the branch fixed its known defect (F-FAIL-3) but left the strict-xfail pin in place.**
   - **What fails:** `tests/drills/test_drills_failures.py::test_failure_known_defect[V1b]` reports `[XPASS(strict)] F-FAIL-3`. `::test_every_failure_is_explained` expects `{F-FAIL-1, F-FAIL-2, F-FAIL-3}` but gets `{F-FAIL-1, F-FAIL-2}`. Both pass on `origin/main`.
   - **Why:** the new `_on_paid` refusal path now sends the receipt. Its reason still contains "could not be issued", which is what `1974879` kept. So drill V1b now passes and the strict xfail turns red.
   - **The behaviour is right; the pin is stale.** Fix: move `V1b` from `known_defect(...)` into `test_failure_check_passes`, and drop `F-FAIL-3` from the expected set in `test_every_failure_is_explained`. Then re-check `tests/drills/test_drills_pins.py` (it lists V1b) and the F-FAIL-3 rows in `docs/drills/README.md`.
   - **Scope:** this is a minimal pinned-list edit outside the writer's list, which the orchestrator rules allow. It must be listed in the writer's report.
2. **Should-fix: an integer qualified-person *name* is accepted and printed on the policy.**
   - **The problem:** in the conflict resolution, `clean_person` took main's `_scalar_text`, which turns any int into text, for both `person_id` and `name`. The docstring still says "The id and name must be strings (a non-string value is never str()-coerced into an id or name)".
   - **Reproduced:** a record with `"name": -1` or `"name": 12345` was issued through `handle_payment_event` (outcome `issued`). The policy names the qualified person "-1".
   - **What should hold:** the contract only says "a number for the **id** is read as text". The parent's own type-check fix (the RR-133 "type checks" nit) had refused every non-string.
   - **Fix:** accept an int only for `person_id`, correct the docstring, and add a test in `tests/test_rr133_*.py` for an int name (for example 12345 and -1) through the engine.
3. **Nits and observations (fix if trivial, else list):**
   - (a) `_scalar_text(10**5000)` raises `ValueError` (Python's int-to-str digit limit) instead of returning None. JSON can't carry such a number (`json.loads` raises too), and the engine fails closed with the generic reason. Wrapping `str()` would make it total.
   - (b) A digit-only *string* name ("1", "42", "---1") is accepted. This is pre-existing main behaviour of `_readable`; listed only.
   - (c) A non-Latin-1 name the font doesn't cover (Tamil, emoji) embeds the ~200 KB Mukta font but draws notdef boxes. Devanagari policy PDFs are ~204 KB each because there is no subsetting. Listed for the pilot.
4. **Pre-existing on `origin/main`, not caused by this branch:** 6 failures reproduce identically on a `git archive origin/main` copy:
   - `tests/drills/test_drills_harness.py::test_run_all_writes_one_report_and_explains_every_failure`
   - `tests/drills/test_drills_idempotency.py::test_idempotency_known_defect[I8]`
   - `tests/drills/test_drills_security.py::test_security_check_passes[S1]` ("63 routes, 70 method entries; 4 problems")
   - `tests/drills/test_drills_security.py::test_no_route_answers_without_the_cookie`
   - `tests/drills/test_drills_security.py::test_every_failure_is_explained`
   - `tests/test_rr44_auth_routes.py::test_every_served_api_route_has_a_minimum_role`

   They look like the RR-22 console-auth merge (#77) against the drills and RR-44 route pins. They need their own ticket.

## Doc lines for the orchestrator

- `docs/drills/README.md`: once finding 1 is fixed, mark F-FAIL-3 ("no receipt when the policy cannot be issued after payment") as fixed by RR-133. The receipt now goes out on the refused-issue path of `_on_paid`.
- PR body: Claude-mode demo_check and llm_smoke were not run in the cloud gate (no key). The local key step runs them.
