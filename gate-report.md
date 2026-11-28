GATE PASSED

# Gate: RR-73 pre-issue checks (`rr-73-preissue-checks`), round 2

Head under test: `46688c7` (fix commits `13ab6d2` failing tests first, `46688c7` fix; `d8edc5b` is a merge of origin/main). Diff judged: `git diff origin/main...HEAD` (merge-base `acd0163`).

Claude-mode demo_check and llm_smoke were NOT run here (no Anthropic key in this VM). A separate local step runs them.

## Results

| # | Check | Result |
|---|-------|--------|
| 1 | Files changed vs origin/main (8): `app/policy/checks.py` (new), `app/policy/checks_data.py` (new), `app/data/v2_renewals_due.json`, `scripts/gen_demo_feed.py`, `app/engine/handlers.py` (5 hook lines), `tests/test_rr73_checks_engine.py`, `tests/test_rr73_checks_rules.py`, `tests/test_rr73_gate_fixes.py` | All on the writer's list. No edit to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, docs/KNOWN_ISSUES.md, docs/PRD.md, scripts/*smoke*, scripts/demo_check.py, app/ai/*, app/payments/* |
| 2 | Fix-round commits (`d8edc5b..46688c7`) | Touch only checks.py, checks_data.py, handlers.py (1 hook line: passes `quote.cover_type`), feed JSON, gen_demo_feed.py, rr73 tests. Nothing outside scope |
| 3 | Finding 1 re-probe (engine path, flag on, `ncb_percent: 0`, `claims_in_term: 0`, no NCB block, Confirm and pay) | FIXED: state `insurer_chosen`, `handled_by` operator, reason "Pre-issue check: No-claim bonus: the declaration or the verification is missing or out of date. …", 0 payments |
| 4 | Finding 2 re-probe (`RENEWALS_PREISSUE_CHECKS=1`, `POST /api/demo/reset` twice) | FIXED: 200 both times, 60 renewals, no seeded journey held by a check, 0 HTTP 500 in the flag-on server log |
| 5 | rr73 tests + tests/test_hygiene.py | 151 passed. tests/test_hygiene.py on its own: 35 passed |
| 6 | Full no-key pytest (run because the feed change reaches every seeded test) | 4170 passed in 112 s, 0 failed, 0 skipped (the real-Chrome ui_smoke tests passed too) |
| 7 | Simulated demo_check, flag off (port 4651) | 15/15 passed |
| 8 | Simulated demo_check, flag on (port 4652/4653), extra information only | Reset OK. Stops at step 9 "Confirm and pay" **by design**: the hero switches HDFC ERGO to SBI General, so KYC-on-switch holds the pay link. Reason "KYC: switching to SBI General, whose own KYC is not done yet. Insurer KYC link sent.", a stub link to 127.0.0.1:4650, 0 payments. Not a defect (see note B) |
| 9 | Fail-first: `test_rr73_gate_fixes.py` against `git archive d8edc5b` (pre-fix) | 11 failed / 5 passed. Every test for finding 1 or 2 fails. The 5 that pass check behaviour that was already correct (long-gap NCB, a real block wins, mock block ignored off-mock, flag-on first bonus with a good block). Against `git archive origin/main`: collection error (no `app.policy.checks`) |
| 10 | Feed reproducible | `scripts/gen_demo_feed.py --out <tmp>` is byte-identical to `app/data/v2_renewals_due.json` |
| 11 | Adversarial NCB, engine path, flag on (7 cases) | Held: 50% top of the ladder with no declaration; `verified_percent` sent as string "25"; `verified_percent` sent as bool; verified at the new bonus (20) instead of the 0% on record (mismatch); `checked_on` in 2099. Pay link: a claim in the term with no block (no bonus to check); first bonus with a good 0% verification. All as expected |
| 12 | Adversarial NCB rules (cover type, grace boundary, unreadable record) | Third-party: pass. Own-damage and comprehensive: checked. Gap of 90 days (= `ncb_grace_days`): checked. Gap of 91 days: pass. Unreadable expiry: checked (fails closed) |
| 13 | Adversarial `_demo.preissue` block | A declared claim still fails. `valid_for_days: "180"` (string): unverifiable. A KYC entry in the demo block does not cover a switch. An empty top-level `preissue: {}` takes priority over the demo block (unverifiable). With a non-mock adapter the demo block is ignored |
| 14 | `git merge-tree --write-tree origin/main HEAD` (origin/main at `5bd4fba`) | Clean, tree `199bd1a`, no conflicts |
| 15 | Servers | All bound to 127.0.0.1 (4651, 4652, 4653), temp DB under /tmp, throwaway access code. All stopped (no listeners on 4650-4699 afterwards) |

## Findings

None blocking. Both round-1 blocking findings are fixed and covered by tests that fail on the pre-fix code.

## Notes for the orchestrator (not blocking)

A. The mock-only `_demo.preissue` block is trusted only when `isinstance(v2.get_adapter(), MockAdapter)`. Today `app/v2.get_adapter()` always returns `MockAdapter`, so the guard only means something once a real adapter exists. When rr-19-v2-adapter lands, its real adapter must not subclass `MockAdapter`, and `_demo` must never be passed through from a live feed. Worth one line in rr-19's gate checklist.

B. With the flag on, the scripted demo (demo_check, and the demo script) cannot get past "Confirm and pay": the hero's insurer switch needs the new insurer's KYC, and no product path lets a person clear it (round-1 note 3). The rule is working as intended. A flag-on demo needs the follow-up console "clear a pre-issue check" action, plus a demo_check variant.

C. Round-1 non-blocking items 3 and 4 still stand, unchanged: no console or API action calls `record_clearance`, and inbound text with an ID-shaped string is stored unredacted.

## Doc lines to add

- KNOWN_ISSUES (orchestrator to add): "RR-73: with RENEWALS_PREISSUE_CHECKS=1 the scripted demo stops at Confirm and pay (KYC on switch), and a person has no console action to clear a pre-issue check yet (follow-up ticket)."
- KNOWN_ISSUES (orchestrator to add): "Inbound owner text is stored as typed; ID-shaped strings are not redacted (follow-up ticket)."
- rr-19 gate checklist: "The real v2 adapter is not a MockAdapter subclass and drops `_demo` (RR-73 trusts `_demo.preissue` under the mock only)."
