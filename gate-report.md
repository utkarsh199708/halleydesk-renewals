GATE PASSED

# Gate report: rr-bug-claims-checks, round 5 (RR-108, 109, 110, 111, 112, 113, 117, 120)

Tip judged: `6761183` (fix commit of round 4) on `origin/rr-bug-claims-checks`; base `origin/main` at `e6d116f`.
The previous tip, used to compare, is `08cb889`.
Claude-mode demo_check and llm_smoke were **not run here**, because this VM has no Anthropic key. A separate local step runs them.

## Results

| Step | Result |
|---|---|
| 1. Diff scope (`git diff origin/main...HEAD --stat`) | 12 files. All are in the allowed list: `app/ai/binding.py`, `claims.py`, `grounding.py`, and 9 new `tests/test_rr_claims_bugs_*.py`. There are no edits to `test_hygiene.py`, `hygiene_hashes.json`, `docs/**`, `scripts/*smoke*` or `scripts/demo_check.py`. The round-4 commit touches only `binding.py` and the rr117 and rr120 test files. |
| 2. Full no-key pytest (`env -u ANTHROPIC_API_KEY`) | **6329 passed** in 328 s, 0 failed, 0 errors. The real-Chrome ui_smoke tests ran and passed too. |
| 2b. `tests/test_hygiene.py` alone | 35 passed |
| 2c. Branch claim tests + `test_structured_claims.py` | 699 passed |
| 3. Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | **15/15 passed**. The server was stopped afterwards, and nothing is listening on 4651 or 4300. |
| 4a. New tests against a `git archive origin/main` copy | 178 failed, 134 passed: the repros fail on base as they should. The round-4 additions behave as expected on main: 7 new near-sibling cases and 3 new RR-120 cases fail there. The 3 new true named-after sentences pass there. The 2 "not every insurer" sentences fail there, which is the pre-existing bug this round fixes. |
| 4b. Re-probe of the previous findings (`verify()` with Rohan's ledger, `long_conversation`, and Vikram's ledger, current insurer Bajaj Allianz), compared at main / `08cb889` / tip | Findings 1 to 4 are fixed; see below. |
| 4c. Adversarial probes (75 sentences in all) | No regression against main. Three low gaps are listed below. |
| 5. `git merge-tree --write-tree origin/main HEAD` | Clean, no conflicts (tree `fc2fa78`). |
| Port 4300 | Never used. |

## Previous findings: re-probed

1. **Fixed (was medium, blocking).** These now pass, as they do on main; at `08cb889` they were sent back:
   - "If you switch, you lose cashless at your dealer's workshop with SBI General."
   - "If you switch, you stay cashless … only with Bajaj Allianz."
   - "If you switch, you would no longer be cashless … with SBI General."

   Further true forms also pass: "Should you switch, you stay cashless … only with Bajaj Allianz.", "With the cheapest option, SBI General, you are not cashless …" and "Every option on the card except SBI General is cashless …".
2. **Fixed.** Every near sibling listed is now sent back, in both the handwritten and the `{{…cashless_at_dealer_workshop}}` forms:
   - lowest-cost, budget;
   - Should you switch, move to another insurer, Switching to another insurer;
   - Every option on the card, Any insurer you choose, All (the) options on the card.

   Handwritten, they all passed on main and at `08cb889`.
3. **Fixed.** These are now sent back, with the message "The current insurer on the record is Bajaj Allianz, not HDFC ERGO.":
   - "Until your renewal, you're with HDFC ERGO …"
   - "Your policy is currently with HDFC ERGO …"
   - "You've been with HDFC ERGO for three years …"
   - "You have been with HDFC ERGO since 2023."

   "Till the renewal date …" is still caught. The true Bajaj Allianz versions all pass, as do the after-the-choice forms: "Once you pay / After you pay, you're with SBI General from the renewal date", "Until you renew, you're with Bajaj Allianz; once you pay for SBI General, you're with SBI General", and "Until the payment is received, you're with Bajaj Allianz".
4. **Fixed.** These true sentences now pass; on main and at `08cb889` they were sent back:
   - "If you switch, not every insurer is cashless …"
   - "Not every insurer on the card is cashless …"
   - "Not all insurers on the card are cashless …"

   The `not` exception does not open "Not just HDFC ERGO: every insurer on the card is cashless …", which is still sent back.

Nothing was added outside scope.

## Findings

None are blocking. Each sentence below passes on main as well, so none is a regression against the base.

1. **Low. A named insurer anywhere in the sentence turns off the group-cashless rule, even when it is the insurer the owner leaves.**
   - **Cause.** Round 4 changed the skip to `any(not _CURRENT_ALIAS.fullmatch(...) for ... in sentence.named)`.
   - **Effect.** A false group claim that also names the current insurer HDFC ERGO passes. These were sent back at `08cb889`:
     - "HDFC ERGO costs ₹15,508, and if you switch, you stay cashless at your dealer's workshop."
     - "If you switch, you stay cashless at your dealer's workshop, as with HDFC ERGO."
     - "Whichever you pick, you are cashless at your dealer's workshop, same as with HDFC ERGO today."
   - **Also passing, at both `08cb889` and tip:**
     - "If you leave HDFC ERGO and switch, you stay cashless …"
     - "Whichever you pick over HDFC ERGO, you are cashless …"
     - "Every option on the card is cashless …, including HDFC ERGO."
     - "Every insurer on the card, not just HDFC ERGO, is cashless …"
     - "The budget option is cashless …, and so is HDFC ERGO."
     - "Any insurer you choose is cashless …, not only HDFC ERGO."
   - **Already handled.** The same sentence split at `;` is caught.
   - **Suggested follow-up.** Skip only when the named insurer is the subject of the cashless phrase. Do not skip when it is the current insurer in a switch group or a comparison ("as with", "including", "not only", "over", "leave").
2. **Low. RR-120: the "pay" and "payment received" after-the-choice words still mask a false present-tense claim.**
   - These pass:
     - "Until you pay, you're with HDFC ERGO." (Vikram)
     - "Until the payment is received, you are with HDFC ERGO."
   - Round 4 dropped `until` from `_AFTER_THE_CHOICE`. But a leading `until` clause that holds "pay" or "payment … received" still matches through those words, so the present-tense claim is not read.
3. **Pre-existing on main, for a follow-up.**
   - "Compared with HDFC ERGO, the cheapest option is not cashless at your dealer's workshop." is true but is sent back: "cheapest" is given to HDFC ERGO.
   - "You have been with Bajaj Allianz since 2023, and you can stay with them." is sent back on main, at `08cb889` and at tip (the probe recorded no misused figure).

## Doc lines for the orchestrator

- rr-bug-claims-checks round 5: the gate passed. No-key suite 6329/6329, hygiene 35/35, simulated demo_check 15/15, merge-tree clean against main `e6d116f`.
- Still to run locally: Claude-mode demo_check and llm_smoke. They were not run in the cloud gate because the VM has no key.
- Follow-ups (low, not regressions): group-cashless claims that also name the current insurer ("…, as with HDFC ERGO", "pick over HDFC ERGO") pass; "Until you pay, you're with <wrong insurer>" passes; "Compared with X, the cheapest option is not cashless" is falsely sent back (pre-existing).
