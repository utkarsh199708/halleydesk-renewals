GATE PASSED

# Cloud gate: rr-bug-claims-checks (RR-108, 109, 110, 111, 112, 113, 117, 120), round 10 re-gate

Tip judged: `c2a8c93` (detached `origin/rr-bug-claims-checks`). Base: `origin/main` = `10014f4`, which is an ancestor of the
tip (merged in `887ec2d`). The previous gate (report branch `gate-rr-bug-claims-checks-r14`) judged `e3bc0cf` and passed
with low, non-blocking findings. That tip is called "prev" below.

Since prev there is one fix commit, `c2a8c93`. It changes 7 lines in `app/ai/binding.py`, adds 5 cases to
`tests/test_rr_claims_bugs_gate8.py`, and adds the new `tests/test_rr_claims_bugs_gate9.py`. It does two things:
- "any more" now counts as a change of state, like "no longer", when it follows a real switch moment (RR-120).
- With `RENEWALS_TATA_FIT` on, a bottom place on claims paid is held as a ranking with no sourced figure (RR-117 / RR-12).

The `PREVIOUS FINDINGS` list in this round's brief was empty. I replayed the r14 report's low findings instead.

Claude-mode demo_check and llm_smoke were **not** run here, because this VM has no Anthropic key. A separate local step
runs them.

## Results

| Check | Result |
|---|---|
| Scope (`git diff origin/main...HEAD --stat`) | 17 files: `app/ai/binding.py`, `app/ai/claims.py`, `app/ai/grounding.py` and 14 new `tests/test_rr_claims_bugs_*.py`. All are in the writer's list. There are no edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/**`, `docs/demo-script.md`, `scripts/*smoke*` or `scripts/demo_check.py`. `tests/test_rr25a_findings.py` is untouched. Fix commit `c2a8c93` stays inside `binding.py` and the two test files. Nothing is outside scope. |
| Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 pytest -q -p no:cacheprovider`) | **8753 passed, 6 failed**, 2 skipped, 9 xfailed (356 s). The **same 6 tests fail on a `git archive origin/main` copy** (6 failed, 89 passed in those files). They are not caused by this branch; see Note A. The real-Chrome ui_smoke tests ran and passed. |
| `tests/test_hygiene.py` on its own | 35 passed |
| Changed-module tests on the branch (`tests/test_rr_claims_bugs_*.py`, `test_structured_claims.py`, `test_rr12_gate_fixes.py`, `test_rr12_tata_fit.py`) | 932 passed |
| New tests against a `git archive origin/main` copy | 239 failed, 179 passed. Every file has failures on base: gate 30, gate5 19, gate6 12, gate7 3, gate8 22, gate9 4, rr108 3, rr109 2, rr110 12, rr111 20, rr112 16, rr113 29, rr117 48, rr120 19. The cases that pass on base are the true controls. |
| New cases against prev (`e3bc0cf`) | 5 of the 40 gate8 + gate9 tests fail on prev: the 3 new true "any more" cases and the 2 flag-on bottom cases. All pass on the tip. |
| Simulated demo_check (127.0.0.1:4683, temp DB under /tmp, throwaway access code) | **15/15 passed** (0.6 s). Server stopped; see Note B. |
| Port 4300 | Not used. Afterwards nothing answered on 4300 or 4683. |
| `git merge-tree --write-tree origin/main HEAD` | Clean (tree `6dc5b42`), no conflicts |
| Claude-mode demo_check and llm_smoke | **NOT run here** (no key); the local step must run them |

## r14 findings replayed through `grounding.verify` (Rohan's long-conversation ledger; Rohan's insurer is HDFC ERGO)

| r14 # | Probe | base | prev | now |
|---|---|---|---|---|
| 1 | 4 false cashless asides ("…, like HDFC ERGO, is in your dealer's cashless network.", "…, just as HDFC ERGO, also is cashless…", "(similar to HDFC ERGO) supports cashless claims…", "…, like HDFC ERGO, comes with cashless…") | pass | pass | still pass (low, pre-existing, not targeted this round) |
| 2 | Switch moment that names the current insurer ("Once you renew with HDFC ERGO, HDFC ERGO is no longer your current insurer.", and 2 siblings) | pass | pass | still pass (low, contrived, pre-existing) |
| 3 | "Your car isn't insured with HDFC ERGO." | pass | pass | still passes (low, pre-existing) |
| 4 / 7 | True "If you renew with SBI General, your current insurer isn't HDFC ERGO any more." | blocked | blocked | still blocked: "If" is not a `_SWITCH_MOMENT` (low; costs a retry only) |
| 6 | "SBI General is a steeper ₹560 than HDFC ERGO." | pass | pass | still passes (low, contrived) |
| keep | Round-8 fixes: "Thanks, / From the record, … not your current insurer / not with HDFC ERGO", "HDFC ERGO is not your insurer.", bare "no longer" forms, false "SBI General sits at the bottom on claims paid." | pass | blocked | **blocked** ✔ |
| keep | True: "Once you pay SBI General, HDFC ERGO is no longer your current insurer.", "After the switch, you're no longer with HDFC ERGO.", "New India sits at the bottom on claims paid." (flag off) | pass | pass | pass ✔ |

## Adversarial probes on the two new rules

**"any more" after a switch moment (RR-120).** I ran 25 probes on all three trees.
- Each of these false sentences, with no real switch moment, is **blocked**: "HDFC ERGO isn't your insurer any more.",
  "… anymore.", "Thanks, …", "From today, …", "As per the record, …", "Before you pay, …", "You're not with HDFC ERGO any
  more.", "From what I see, you're not with HDFC ERGO anymore.", "Currently, your insurer isn't HDFC ERGO any more." and
  "HDFC ERGO isn't your current insurer any more, once you pay SBI General.".
- These 6 true sentences now pass, where prev blocked them: "Once you pay SBI General, HDFC ERGO isn't your insurer any
  more.", "After you switch to SBI General, … anymore.", "When you pay SBI General, you're not with HDFC ERGO any more.",
  "As soon as you switch, …", "Once the policy is issued, …" and "Once you pay SBI General, your insurer today isn't HDFC
  ERGO any more.".
- The false positive forms ("SBI General is your current insurer.") are still blocked. The true "HDFC ERGO is your current
  insurer." still passes.
- Two sentences that prev blocked now pass. Both are low; see finding 1.

**Bottom on claims paid with `RENEWALS_TATA_FIT` on (RR-117 / RR-12).** I ran these through the real model-reply path
(`ClaudeAssistant` with a stub client, `model_reply`):
- Flag **on**: all 7 claims-paid rankings are held. Those are bottom / last / comes last / at the bottom for claims settled /
  on the share of claims paid, plus lowest and highest share. True and false ones are both held, because there is no
  sourced figure.
- On prev with the flag on, the false "SBI General is at the bottom for claims settled." and "Bajaj Allianz is at the
  bottom on the share of claims paid." **were sent**. That gap is closed now.
- Flag **off**: behaviour is the same as prev. True New India bottom/last sentences are sent and false ones are held.
- Control "SBI General is the cheapest." is sent in both modes.

## Findings

None block. Both are low, and neither is a practical loosening.

1. **RR-120 (low): the "any more" match is not tied to the denial clause.** It is searched in the whole rest of the sentence
   after the insurer's name (`binding.py:2967`, `re.search(r"\bany\s?more\b", text[end:])`), while "no longer" must sit
   inside the denial itself. Two sentences that prev blocked now pass:
   - "Once you pay, HDFC ERGO isn't your current insurer, so you need not send any more documents."
   - "Once you pay, remember HDFC ERGO is not your current insurer any more."

   Both still need a `_SWITCH_MOMENT` lead. With "no longer", the same meaning already passed on prev ("Once you pay,
   remember HDFC ERGO is no longer your current insurer.", r14 finding 2 note). So the exposure is limited to sentences
   about the time after a switch. A tighter form would require "any more" right after the denial (`_IS_NOT_CURRENT` /
   `_NOT_WITH` match plus an optional "any more").
2. **Carried over, low, pre-existing (no change this round):** these all also pass or block on base.
   - r14 findings 1-3 and 6 still pass, as listed in the table above.
   - "If you wait, HDFC ERGO isn't your insurer any more." passes on all three trees.
   - The true "If you renew with SBI General, … isn't HDFC ERGO any more." is still sent back once.

## Notes for the orchestrator (not findings against this branch)

- **A. `origin/main` is red in 6 tests.** These fail identically on a clean `git archive origin/main` (`10014f4`):
  - `tests/test_rr44_auth_routes.py::test_every_served_api_route_has_a_minimum_role`: no minimum role for
    `GET /api/console/rm-notifications` or `POST /webhooks/whatsapp`.
  - `tests/drills/test_drills_security.py`: `[S1]`, `test_no_route_answers_without_the_cookie` and
    `test_every_failure_is_explained` (S1 reports 4 problems, including `/webhooks/whatsapp`, which the gate treats as
    open while the pinned rule says closed).
  - `tests/drills/test_drills_harness.py::test_run_all_writes_one_report_and_explains_every_failure`.
  - `tests/drills/test_drills_idempotency.py::test_idempotency_known_defect[I8]` (`F-IDEM-1` missing from the report).

  This branch touches none of the files involved. The routes look like they came from the RR-80 / RR-136 merges to main.
  Main needs its own fix ticket.
- **B. Server stop:** `kill <run.py pid>` stopped the launcher but left its child `python -m app` serving on 4683. I had to
  stop the child separately. This is pre-existing launcher behaviour, not part of this branch. Gates that start the server
  with `run.py &` should check that the port is down afterwards.

## Doc lines for the orchestrator

- Known-issues candidate (low): a cashless aside with "is in your dealer's cashless network", "comes with" or "supports
  cashless claims" in brackets can still carry a false cashless claim. A switch moment that names the current insurer
  ("Once you renew with HDFC ERGO, HDFC ERGO is no longer …") is not read.
- Gate note: Claude-mode demo_check and llm_smoke were not run in the cloud gate (no key); the local step must run them
  before merge.
- Main health: 6 route-role / drill tests fail on `origin/main` `10014f4` (see Note A); open a ticket on main.
