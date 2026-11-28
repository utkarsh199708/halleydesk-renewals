GATE FAILED

# Cloud gate: RR-73 pre-issue checks (`rr-73-preissue-checks`), round 1

Judged: `origin/rr-73-preissue-checks` @ 453d6d1, diff `origin/main...HEAD` (merge base b9be754). Read-only; nothing in the change was edited.
Claude-mode demo_check and llm_smoke were NOT run here (there is no Anthropic key in this VM). A separate local step runs them.

## Results

| # | Step | Result |
|---|------|--------|
| 1 | Diff scope (`--stat`) | PASS. 5 files: `app/policy/checks.py` (new), `app/policy/checks_data.py` (new), `tests/test_rr73_checks_engine.py` (new), `tests/test_rr73_checks_rules.py` (new), `app/engine/handlers.py` (+5 lines: 1 import, 2 hook calls with comments). All are on the allowed list. Nothing touches hygiene files, `docs/demo-script.md`, `scripts/*smoke*` or `scripts/demo_check.py`. `app/data/v2_renewals_due.json` and `scripts/gen_demo_feed.py` are unchanged (allowed, but not used). |
| 2a | Full no-key pytest | PASS. `4136 passed in 109.60s`, 0 failed, 0 errors. ui_smoke tests passed too (Chrome rendered in this VM). |
| 2b | `tests/test_hygiene.py` on its own | PASS. `35 passed`. |
| 3 | Simulated demo_check, flag off (port 4651) | PASS. `All 15 steps passed`. Server stopped. |
| 3b | Extra: simulated demo_check with `RENEWALS_PREISSUE_CHECKS=1` (port 4652) | FAIL. Step 1 fails: `POST /api/demo/reset answered 500`. Traceback in `app/seed.py:297` (`pay`): `TypeError: 'NoneType' object is not iterable`. See finding 2. Server stopped. |
| 4a | New tests on base code (`git archive b9be754` + the two new test files) | PASS. Both files fail at collection (`cannot import name 'checks' from 'app.policy'`). |
| 4b | New engine tests on base + new `app/policy/checks*.py`, without the `handlers.py` hook | PASS. 13 of 24 fail (every flag-on hold test, the break-in link test, the planted-ID test, Hinglish). The 11 flag-off and pure tests pass. So the hook is what the tests check. |
| 4c | Adversarial probes (15 probes, ≥3 per rule, through `handle_inbound` / `confirm_pay` and the pure rules) | 14 behave correctly, 1 defect (finding 1). Details below. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | PASS. Clean, tree 0c010dd, no conflicting files. |

### Adversarial probes (4c)

- **NCB**: a 0% bonus on record with no claim, and no `ncb` block: the renewal is priced with a 20% bonus and the pay link is issued, with no declaration (**DEFECT**, finding 1). These were handled correctly: `verified_percent` given as `"25"`, `25.0`, `True`, `None` or `-25` is not a pass; upper-case `NO_CLAIM`/`MATCH` is not a pass; a `checked_on` date in the future cannot be verified; a claim in the term resets the bonus, so there is nothing to check; an expiry date the rules cannot read still gets checked (not a pass).
- **KYC**: these are all not a pass: method `aadhaar_otp_in_chat`, method `null`, a lower-case insurer code, an insurer code or status given as a list, and a `preissue` block that is not a mapping. A KYC cleared for ICICI does not unlock a switch to SBI. A clearance written to the audit trail by actor `owner` or `assistant` is ignored. An owner typing "I have done the KYC already, my PAN is …" does not unlock the pay link, and the PAN is never echoed in an outbound message.
- **PUC**: all of these cannot be verified: `2026-02-30`, a datetime string, `31/03/2027`, an int, an empty string, `None`, a list. Yesterday's date fails and today's date passes (the boundary). Fuel `ELECTRIC ` and `Electric` pass. `EV`, a hybrid and missing fuel all need a PUC. A PUC that runs out between Choose and Confirm (the clock moved one day) holds the pay link.
- **Break-in**: lapsed by exactly the threshold passes; threshold+1 needs the link; an upper-case `APPROVED` is not a pass; an expiry of `None` cannot be verified. A lapsed policy, tapped through see_options, confirm_pay and view_policy with hand-backs in between, and also after a person's break-in clearance, never gets a payment or a pay link.

## Findings

1. **NCB rule skips the no-claim declaration when the bonus is earned for the first time (correctness, blocking).** `app/policy/checks.py:153` `_carried_ncb` returns `rules.renewal_ncb(...) and policy.ncb_percent`. For a claim-free policy with `ncb_percent: 0`, `renewal_ncb` is 20 (`app/quotes/rules.py:31` next_ncb), and the price applies it (`app/quotes/pricing.py:121`). But `_carried_ncb` returns 0, so `check_ncb` passes with no declaration and no verification. Probe: `to_summary(preissue=<good block without ncb>, policy={"ncb_percent": 0, "claims_in_term": 0})` then Confirm and pay, flag on. Result: the pay link is issued and `handoff_reason` is `None`. The ticket asks for "no-claim declaration and NCB check" before payment. A bonus the owner earns on the claim-free declaration is exactly what that declaration covers. The writer's test `test_ncb_is_not_checked_when_no_bonus_is_carried` (first half, `ncb_percent = 0`) writes this gap down as the expected behaviour. Expected: the check runs whenever the renewal is priced with a bonus (`renewal_ncb > 0`, cover not third-party). The verified percent should be compared with the bonus on the expiring policy. Add a test for 0% on record with a claim-free year.
2. **With the flag on, the demo reset crashes with HTTP 500 (robustness, blocking).** `RENEWALS_PREISSUE_CHECKS=1` plus a simulated server: `POST /api/demo/reset` gives 500, and demo_check stops at step 1. Cause: no seeded record carries a `preissue` block, so `hold_pay_link` hands off every seeded journey. The seed then expects a payment row and crashes (`app/seed.py:297`, `TypeError: 'NoneType' object is not iterable`). The writer was allowed to add optional synthetic `preissue` fields to `app/data/v2_renewals_due.json` / `scripts/gen_demo_feed.py` and did not. The flag is off by default, so the default demo is not affected. But turning the flag on (the way anyone would try the feature) breaks the demo with a crash instead of a handoff. Expected: synthetic passing `preissue` blocks for the seeded cast, so the flag-on demo resets and the journeys complete. Or, if the seed should not see the checks, a guard in the allowed files. Add a test that resets the demo with the flag on.

Not blocking (for the orchestrator to record):

3. No product path lets a person clear a check. `record_clearance` exists and is audited, but no console or API endpoint calls it (no API module was on the writer's file list). With the flag on, a held renewal stays held until code writes the clearance. Follow-up ticket: a console action to clear a pre-issue check.
4. An ID number the owner types (for example "my PAN is …") is never echoed, but it is stored as-is in the inbound `messages` row. This was already true before this change: no inbound redaction exists anywhere in `app/`. The ticket's planted-ID test covers record data and outbound and tool rows only. Follow-up ticket: redact ID-shaped strings from stored inbound text.

## Doc lines for the orchestrator

- RR-73 r1: flag `RENEWALS_PREISSUE_CHECKS` (default off). Link bases come from the env var names `RENEWALS_PREISSUE_KYC_LINK_BASE` and `RENEWALS_PREISSUE_INSPECTION_LINK_BASE` (defaults are local stubs on 127.0.0.1:4650). Thresholds in `app/policy/checks_data.py` are FAKE placeholders "to confirm with the insurer": break-in 2 days, PUC 0 days, NCB verification age 30 days.
- Known gap (follow-up): no console action to clear a pre-issue check (finding 3).
- Known gap (follow-up, pre-existing): ID numbers the owner types are stored unredacted in inbound messages (finding 4).
