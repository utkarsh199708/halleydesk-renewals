GATE FAILED

# Cloud gate: RR-101/104/105/125 pay token bugs (`rr-bug-pay-tokens`), round 5

Tip judged: `8f921ee` (Merge origin/main into rr-bug-pay-tokens). Diff: `git diff origin/main...HEAD`. The parent branch `rr-13-reprice-hold` is already in origin/main, so the diff is this branch's work only (22 non-merge commits, `7a5b019`..`c2d4afe`).

No Anthropic key in this VM. Only no-key suites were run. **Claude-mode demo_check and llm_smoke were NOT run here**: a separate local step runs them.

## Results

| # | Check | Result |
|---|-------|--------|
| 0 | Previous findings to re-probe | None were listed in the round-5 prompt (the list was empty). The round-4 items the writer addressed (`tests/test_rr_pay_bugs_round4.py`, `tests/test_rr_pay_bugs_odd_structure.py`: a late payer's own link shows "already paid", typed turns after hand-back get the template, out-of-range ids, nested/oversized unsigned tokens) all pass on the branch and fail on main |
| 1 | Diff stat / scope | 29 files. Out-of-list files are listed below. All are justified by the tickets or by a pinned test, except where the commit says the orchestrator approved them, which this gate cannot verify. No edit to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `docs/KNOWN_ISSUES.md` |
| 2 | Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`) | **FAIL: 1 failed, 6077 passed** (300 s). Failing test: `tests/test_rr18_cloud_send.py::test_template_names_are_all_known_to_the_adapter` (Finding 1). It passes on an origin/main copy (49/49 in that file). No ui_smoke/Chrome failures |
| 2b | `tests/test_hygiene.py` alone | PASS 35/35 |
| 3 | Simulated demo_check (port 4651, temp DB, throwaway access code) | PASS 15/15. Server stopped, no process left. Nothing on port 4300 |
| 4a | New tests fail on base (branch's `tests/test_rr_pay_bugs_*.py` copied into a `git archive origin/main` tree) | 44 failed, 15 passed on base. Every key test fails on base: reset tokens, PDF, on-hold 200, late paid, closed paid, reseed, round 4. The 15 that pass on base are guard tests (for example "press on hold still 409", "last second still issues") |
| 4b | New tests pass on branch | PASS (inside the full suite) |
| 4c | RR-101 ticket repro with the REAL seed reset, through HTTP (TestClient) | PASS. Reset, walk Rohan to pay (payment id 4, HDFC_ERGO ₹15,508), pay, keep the PDF link (policy id 3). Reset again, walk Ananya (payment id 4, ICICI_LOMBARD ₹34,501). Rohan's old pay link: GET 400, submit 400, Ananya's payment stays `pending`. Ananya pays and gets policy id 3. Rohan's old PDF link: 403. Ananya's own link: 200 |
| 4d | Adversarial probes (20, outside the repo, through HTTP routes and the engine) | PASS 20/20 (listed below) |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean (`307706c`), no conflicts |

### Adversarial probes run (all passed)
- RR-101: forged ids `"1"`, `1.0`, `true`, `[1]`, `{}`, `null`, `"1 OR 1=1"` on GET /pay, POST /pay/…/submit and the PDF route: 400/400/403, never 500. A pay token on the PDF route: 403. A document token on /pay: 400. A truncated token and an extra-dot token: 400. A paid payment's link 30 days past its time: submit `failed` or `paid` shows "Already paid" and changes nothing (status stays paid, 1 policy).
- RR-105: after a late paid event and the hand-back, taps `see_options`, `confirm_pay`, `change`, `new_prices`, `reprice`, `get_new_prices` and a stale Choose row plus Confirm get "not available", with no second payment and no new pay link. `check_again` repeats the hold-ended template. A signed `failed` event after the late paid: rejected `already_paid`, no policy.
- RR-104: closed renewal, +2 days (window closed), paid event and then a duplicate. Exactly one `payment_received_no_policy`, status `sent`. The duplicate is rejected `already_paid`. No policy.
- RR-125: on-hold GET 200 with the hold copy and no form. Press 409 and the payment stays `pending`. On-hold plus expired: 410.

### Out-of-list files (scope)
- `app/engine/conversation.py`, `app/engine/handlers.py`, `app/engine/send.py`: the RR-105 `_on_paid` hold check, the RR-104 template in the closed branch, late-payer answers, and `PAYMENT_TEMPLATES` for opted-out payers. The tickets need these (RR-105 names `_on_paid`). The task said "do not touch app/engine/*, report the hook", so the orchestrator must confirm it accepted these hooks (about 50 lines).
- `app/channel/templates.py`: two new templates (RR-104 asks for a template). Commit `29088ea` says the orchestrator approved it.
- `app/api/policy.py`: the PDF route's row-bound check (RR-101 PDF binding; the route lives here, not in `app/policy/pdf.py`). `app/main.py`: one start-up hook line.
- `docs/compliance/template-register.md`, `scripts/compliance_pack.py`: needed by `tests/test_rr26_compliance_pack.py` once templates are added.
- Pinned tests edited, one line each: `tests/test_channel.py`, `test_engine.py`, `test_payments.py`, `test_seed.py`, `test_verify_fixes.py`, and `test_review_fixes.py` (a few lines). Commits `29088ea`, `6cf34a2` and `df8eb35` say the orchestrator approved them.

## Findings

1. **[important] The two new templates are unknown to the WhatsApp Cloud adapter that came in with the latest main merge, so the full suite fails and on the Cloud channel RR-104/RR-105 owners get no message at all.**
   The merge `8f921ee` brought in PR #67 (`rr-18-whatsapp-cloud`). `app/channel/whatsapp_cloud.py` `TEMPLATE_SPECS` has no entry for `payment_received_no_policy` or `payment_received_hold_ended`. Two results:
   - (a) `tests/test_rr18_cloud_send.py::test_template_names_are_all_known_to_the_adapter` fails: `set(wc.TEMPLATE_SPECS) != set(TEMPLATE_NAMES)`. It passes on origin/main.
   - (b) `wc.match_template(...)` on either new message raises `ChannelRefused: There is no approved template for payment_received_no_policy, so it is not sent` (the same for `_hold_ended`). On the Cloud channel, the closed-renewal late payer (RR-104) and the after-hold payer (RR-105) therefore get nothing. That is worse than main for RR-104, where at least `payment_received` went out.

   Fix: add Cloud specs for both templates. This needs `app/channel/whatsapp_cloud.py` and maybe its tests or fixtures, which are outside the writer's file list, so the orchestrator must approve it. Then re-run the full no-key suite.

## Doc lines for the orchestrator
- Not run in this VM (no key): Claude-mode demo_check and llm_smoke. Run them locally.
- Template register: the two new UTILITY templates (`payment_received_no_policy`, `payment_received_hold_ended`) also need WhatsApp Cloud template submission and approval before a Cloud pilot. They are not in the Cloud adapter's spec list yet (Finding 1).
- RR-105 founder decision as built: a paid event at or after `link_expires_at` is recorded, issues nothing and brings in a person, and the payer gets `payment_received_hold_ended`.
