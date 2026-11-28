GATE FAILED

# Cloud gate: RR-101 pay token bugs (`rr-bug-pay-tokens`), round 1

Tip judged: `8470559` (detached `origin/rr-bug-pay-tokens`). Diff: `git diff origin/rr-13-reprice-hold...HEAD`. The base `origin/rr-13-reprice-hold` is already an ancestor of the tip, so the branch is up to date with its parent.

The branch implements **RR-101** (reset generation for links) and **RR-125** (on-hold page served with 200). Both work and both have tests that fail first. **RR-104 and RR-105 are not in the branch at all**: there is no code and no test for either, and both still reproduce on the tip. The round-1 brief listed all four tickets, and for RR-105 its scope guidance had already made the decision ("a paid event after the hold ended must not issue at the old price"). There is also a gap in RR-101: a restart that re-seeds the data (the Cloud Run restart path) is not covered.

## Results

| # | Check | Result |
|---|-------|--------|
| 1 | Files changed vs the writer's list | `app/api/demo.py`, `app/api/pay.py`, `app/security.py`, `tests/test_rr_pay_bugs_tokens.py`, `tests/test_rr_pay_bugs_on_hold_page.py`: all in the list. **Outside the list:** `tests/test_verify_fixes.py`, a one-line change of the on-hold GET assertion from 409 to 200. RR-125 needs it, and commit `6cf34a2` says "approved by the orchestrator". Accepted as justified if the orchestrator confirms. There are no edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*` or `scripts/demo_check.py`. |
| 2a | Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`) | **3115 passed**, 0 failed, 0 skipped, in 103 s. The real-Chrome ui_smoke tests ran and passed in this VM. |
| 2b | `tests/test_hygiene.py` on its own | **35 passed** |
| 3 | Simulated demo_check, `127.0.0.1:4651`, temp DB, throwaway access code | **15/15 passed** (also 15/15 on a second walk used for the token probes) |
| 3b | Claude-mode demo_check and llm_smoke | **Not run here** (no Anthropic key in this VM). A separate local step runs them. |
| 4a | New tests against a `git archive origin/rr-13-reprice-hold` copy | 5 of 6 fail on the base, as required: all 4 RR-101 tests and `test_the_on_hold_pay_page_is_served_with_200` (409 ≠ 200). `test_a_press_on_hold_is_still_refused_and_changes_nothing` passes on the base, as it should: it guards the existing 409 on a press. All 6 pass on the branch. |
| 4b | RR-101 adversarial, live HTTP with real `seed.reset` (not the stub) | Pass. See below. |
| 4c | RR-101 restart survival (FR-64), live, same var dir | Pass: a link signed before the restart still opens (200) after it. |
| 4d | RR-101 re-seed on restart with a fixed `RENEWALS_SECRET` and a fresh var dir (the Cloud Run restart or redeploy) | **Fail.** A link from before the restart opens the re-seeded row with the same id (200, payment page with amount). Finding 3. |
| 4e | RR-125 adversarial (engine/HTTP path, in-process TestClient) | Pass. See below. |
| 4f | RR-105 repro on the tip | **Still reproduces.** Finding 2. |
| 4g | RR-104 repro on the tip | **Still reproduces.** Finding 1. |
| 5 | `git merge-tree --write-tree origin/main HEAD` (main at `b9be754`) | Clean, no conflicting files |
| — | Port 4300 | Never used. Servers ran only on 127.0.0.1:4651 and 4653, each with a temp `RENEWALS_DB_PATH` under /tmp and a throwaway code. All stopped; the temp dirs are deleted. |

### Adversarial detail

**RR-101.** Server on 4651. I walked Rohan with demo_check (his payment is id 4, his policy id 3), then signed tokens exactly as the server does (same var dir). After that I ran a real `POST /api/demo/reset` and tried the old links:
- Old pay link for id 4 (Rohan, paid): `GET` gives **400**. Old pay link for id 1 (a pending cast payment that exists again after the reset): `GET` gives **400**.
- `POST /pay/<old id-1 token>/submit outcome=paid` gives **400**. Payment 1 stays `pending`, and the policy count is unchanged (2 → 2).
- Old policy-PDF links for policy 1 (exists after the reset) and policy 3: **403**.
- Links signed after the reset for the same ids: **200** (pay page and PDF).
- Tampered tokens (truncated signature, no dot, one payment's payload with another's signature, empty signature): all **400**.
- The access cookie survives a reset (covered by the writer's test and checked in it).

**RR-125.** Renewal at `payment_pending`, `handled_by=operator`:
- `GET` gives **200** with the hold copy, no `<form>` and `Cache-Control: no-store`.
- `POST` submit with `outcome` = `failed`, `paid`, `bogus` or empty: all give **409** with the hold copy. The payment stays `pending` with `attempts` 0.
- With the `fail_first_payment` scenario added: `POST` gives **409** and `attempts` stays 0.
- After the hand-back (`handled_by=assistant`): `GET` gives **200** with the form.
- Closed and held: **410**. Hold expired and held: **410**. The expiry and closed pages still come before the hold page.
- `HEAD` gives 404. The routes are GET-only on the base as well, so this is not a finding.

## Findings

1. **RR-104 is not implemented: no code and no test.** Repro on the tip, through `POST /api/payments/callback`: a renewal at `payment_pending` is set to `closed`, the clock moves +2 days, and a correctly signed `paid` event is sent. Result: `200 applied`, `handled_by=operator`, no policy, `handoff_raised`. But the `paid_after_close` line is `send_refused` and only the `payment_received` receipt goes out. That is exactly the ticket's symptom.
   - The fix needs a template in `app/channel/templates.py` (not in the writer's list; rr-96 and rr-bug-engine-optout own parts of it) and a change in `app/engine/conversation.py::_on_paid` (engine: "report the exact hook").
   - I can see no hook report from the writer. Either implement it with the orchestrator's approval of the hook lines, or have the orchestrator record RR-104 as deferred to another branch.

2. **RR-105 is not implemented: no code and no test. A paid event after the 7-day hold still issues at the old price.** Repro on the tip: a payment with a 7-day hold, the clock moved +8 days (also +7 days 1 s, and +30 days), then a correctly signed `paid` callback with the stored amount. Each time the result is `200 applied`, state `issued`, and a policy issued (`DEMO-SBI_GENERAL-2026-0001xx`).
   - The brief's scope guidance already settled the founder decision: it must not issue at the old price.
   - `apply_event` in `app/payments/service.py` (in the writer's list) never checks `link_expires_at` or the quote set's `valid_until`.
   - The suggested fix is for the late event to follow the closed-renewal path: the payment stands, a person is brought in, nothing is issued. This needs either a hook in `app/engine/conversation.py::_on_paid` next to the existing `not state.can(current, "paid")` branch (report it as the exact hook), or a flag from `apply_event` that the engine reads.
   - Tests needed: late event at +8 days does not issue; event at the last second of the hold still issues (`store.hold_ended` boundary); a duplicate late event changes nothing.

3. **RR-101 gap: a restart that re-seeds the data reuses the old links.** The generation lives in `<db>.link-generation` beside the database, and a book seeded by `seed.seed_if_empty()` (`app/main.py::_start_data`, line 81) starts no new generation.
   - On Cloud Run the secret comes from Secret Manager (`RENEWALS_SECRET`), while the var dir is lost on every restart or redeploy ("A restart re-seeds the data", `docs/deploy-cloud-run.md`).
   - So the generation goes back to "" and the row ids start again, and a pay or PDF link from before the restart verifies against whichever row now has its id.
   - Reproduced live: server on 4653 with a fixed throwaway secret and var dir X. I signed a pay link for payment 1, stopped the server and started a new one with the same secret and an empty var dir Y. The old link gives **200** with the payment page and amount.
   - The same happens locally if `var/renewals.db` is deleted (the secret and generation files are kept) before any Reset demo has run.
   - The ticket's expected behaviour ("a link made before a reset never opens or pays a row made after it") and its severity note ("high outside synthetic data") apply here, since Cloud Run is the deployment path.
   - Possible fixes:
     - Call `security.new_link_generation()` before `seed.seed_if_empty()` builds an empty book. That is a 1–2 line hook in `app/main.py` or `app/seed.py`, both outside the writer's list, so the orchestrator must approve it.
     - Or keep the generation in the database.
     - Or bind the token to the row's `created_at` as the ticket suggests, checked in `_load` and in the PDF route.
   - Add a test: re-seed into an empty DB with the same secret, and the old token is refused.

## Doc lines for the orchestrator
- Claude-mode demo_check and llm_smoke were not run in this gate (no key in the VM); the separate local step must run them.
- If RR-104 and/or RR-105 are deliberately moved to other branches, record that on the tickets and re-gate this branch on RR-101 and RR-125 only. In that case finding 3 is still open.
- `tests/test_verify_fixes.py` changed outside the file list (one assertion, 409 → 200, for RR-125). The orchestrator should confirm the approval named in commit `6cf34a2`.
