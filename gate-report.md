GATE PASSED

# Cloud gate: RR-73 pre-issue checks (`rr-73-preissue-checks`), round 3

Checked out read-only at `origin/rr-73-preissue-checks` = `422ac04` (base `origin/main`). No-key run only: `env -u ANTHROPIC_API_KEY`.
**Not run here:** the Claude-mode demo_check and `llm_smoke`, which need an Anthropic key. There is no key in this VM. A separate local step runs them, and that step is what the previous finding asked for.

## Results

| # | Step | Result |
|---|------|--------|
| 1 | `git diff origin/main...HEAD --stat` scope | PASS. 8 files, all in the allowed list: `app/policy/checks.py` (new), `app/policy/checks_data.py` (new), `app/data/v2_renewals_due.json` (additive `_demo.preissue` on the 12 cast items), `scripts/gen_demo_feed.py` (additive `cast_preissue`), `app/engine/handlers.py` (+5 lines: 1 import, 2 hooks), 3 new `tests/test_rr73_*.py`. No edit to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `docs/KNOWN_ISSUES.md`, `docs/PRD.md`, `app/ai/*` or `app/payments/*`. |
| 1a | Fix round (`13ab6d2` tests first, then `46688c7` fix) | Touched only listed files (`checks.py`, `checks_data.py`, the feed JSON, `gen_demo_feed.py`, a one-line change to the `handlers.py` hook that passes `quote.cover_type`, and the rr73 tests). Nothing out of scope. |
| 2 | Full no-key pytest (round 3, so the full suite) | PASS. **4270 passed** in 130 s; 0 failed, 0 skipped. The real-Chrome ui_smoke tests ran and passed in this VM. |
| 2a | `tests/test_hygiene.py` on its own | PASS. 35 passed. |
| 3 | Simulated demo_check, flag off (port 4651, temp DB, throwaway access code) | PASS. **15/15** in 0.3 s; "Assistant: Simulated". Server stopped. |
| 3a | Extra, not required: simulated demo_check with `RENEWALS_PREISSUE_CHECKS=1` (port 4652) | Steps 1-8 pass; reset works with the flag on (this was the round-2 fix). Step 9 ("Confirm and pay") gives no pay link. This is by design: the hero switches from HDFC ERGO to SBI General, and KYC on switch needs the new insurer's KYC, so a person is brought in. The flag stays off by default, so this does not block. Server stopped. |
| 4a | New tests against a `git archive origin/main` copy | All 3 rr73 files fail on base: `ImportError: cannot import name 'checks' from 'app.policy'`. |
| 4b | `tests/test_rr73_gate_fixes.py` against the pre-fix commit `d8edc5b` | 11 of 16 fail, including the first-bonus NCB tests, the mock-block tests and the flag-on demo reset (`TypeError` in `app/seed.py`). The 5 that pass are regression guards (0%-verified first bonus, long gap, mock block ignored off-mock, real block wins). All 16 pass on the branch. |
| 4c | Adversarial probes through the real engine path (`handle_inbound` taps, flag on), 32 cases | 31/32 behave correctly; details below. The one exception happens before the RR-73 code runs, on main as well. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean. Tree `011dabd`, no conflicts. |

### Previous finding, reproduced
1. "demo_check must be 15/15 with Claude mode healthy, llm_smoke must PASS." The no-key half is reproduced here: simulated demo_check is 15/15 with the flag off. The fix round changed no code on the flag-off path: `hold_pay_link` and `lapsed_handoff` still return before doing anything when the flag is off. The Claude-mode demo_check and `llm_smoke` **must be re-run by the local key step**; this VM cannot run them.

### Adversarial probes (flag on, the real engine)
- **KYC on switch (to SBI General):**
  - These hand off with no payment: a verified KYC for a different insurer, status `VERIFIED` in upper case, method `whatsapp_photo`, the kyc block given as a string instead of an object, and a lower-case insurer code.
  - A correct block (`SBI_GENERAL` / verified / ckyc) gets the pay link.
  - A KYC clearance recorded for ICICI does not open the pay link for SBI.
  - A clearance written to the audit trail with actor `assistant` is ignored.
- **NCB:** these hand off: verified percent as the string `"25"`, as a bool, a check dated in the future, a check 31 days old, `claim_made` with `match`, an impossible date `2026-02-30`, and verified 35% against 25% on record. A check exactly 30 days old passes (the boundary).
- **PUC:**
  - A PUC valid through today passes (the boundary). One that ran out yesterday holds.
  - An impossible date, a datetime string and an integer each hold.
  - `Electric` and ` ELECTRIC ` need no PUC. `CNG` and `Petrol+Electric` with no PUC hold.
- **Break-in:** lapsed 1 or 2 days (at the threshold) gets the standard lapsed handoff with no inspection link. Lapsed 3 or 400 days gets the self-inspection link plus a person. No payment row and no pay button in any case.
- **Mock block:** a real `preissue` block with an expired PUC wins over a passing `_demo.preissue` block, and the pay link is held.
- **ID numbers:**
  - The probe planted `ABCPZ1234Q` in `kyc.status`, `kyc.method`, `kyc.pan`, `puc.valid_until`, `puc.certificate_number`, `vehicle.chassis` and `customer.pan`, then tapped Confirm and pay twice.
  - The string never appears in `messages` or `audit_log`, or in the handoff reason.
- **The one exception:** a renewal whose `policy.expiry_date` is corrupted to `"soon"` after the summary raises a pydantic `ValidationError` in the existing `rules.is_lapsed` (`handlers._hand_off_if_lapsed`). That happens before the RR-73 hook and is the same on main. It is not this change's doing, and records are validated on import, so it is not a finding.

## Findings

(none)

## Doc lines for the orchestrator
- RR-73: the Claude-mode demo_check (15/15) and `llm_smoke` still have to be confirmed by the local key step. The cloud gate ran no-key only.
- RR-73: with `RENEWALS_PREISSUE_CHECKS=1`, the scripted hero journey (HDFC ERGO to SBI General) stops at "Confirm and pay" for KYC on switch, by design. demo_check is only expected to be 15/15 with the flag off (the default).
- RR-73: `checks.record_clearance` (a person clears a check) has no console route or button yet; that wiring was outside this ticket's file list. A follow-up ticket should add it before the flag is turned on for real use.
- RR-73: the feed's 12 cast items now carry a mock-only `_demo.preissue` block. It shows up as stored-record JSON in the integration view's recent items (`app/api/integration.py`, `_recent_in`). It is synthetic: statuses and day counts only.
- RR-73: every threshold in `app/policy/checks_data.py` is a fake placeholder, to confirm with the insurer: break-in 2 days, PUC 0 days, NCB result age 30 days.
