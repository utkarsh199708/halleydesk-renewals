GATE FAILED

# Gate report: rr-bug-claims-checks, round 4 (RR-108, 109, 110, 111, 112, 113, 117, 120)

Tip judged: `f02bae9` (the round-3 fix commit on top of merge `6e4cf59`). Diff: `git diff origin/main...HEAD`. Previous round tip: `4cb0837`.
No Anthropic key in this VM: Claude-mode demo_check and llm_smoke were **not run here**. A separate local step runs them.

## Results

| Step | Result |
|---|---|
| 1. Files changed vs origin/main | Only `app/ai/binding.py`, `app/ai/claims.py`, `app/ai/grounding.py` and new `tests/test_rr_claims_bugs_*.py` (9 files). All are in the allowed list. No edit to test_hygiene.py, hygiene_hashes.json, docs/**, scripts/*smoke*, scripts/demo_check.py. The round-3 commit touches only `binding.py`, `test_rr_claims_bugs_rr117.py` and `test_rr_claims_bugs_rr120.py`. Nothing out of scope. |
| Prior finding 1 (RR-120 trailing `until`/`from`/`pay`) | **Fixed.** All 7 sentences are now sent back at the tip. They are in `FALSE_CURRENT` and those cases fail at `4cb0837`. The ticket repro and the `TRUE_CURRENT` payment and after-the-choice cases still pass. |
| Prior finding 2 (RR-117 nameless flag of a ranking or a switch) | **Fixed for the ten listed forms**, by reference and by hand (20 cases). They fail at `4cb0837` and pass at the tip. Near-sibling gaps remain (finding 2 below). |
| 2. Targeted no-key pytest (round 4: no file outside the list, so the full suite was not run) | Every test file that imports binding, grounding, claims, figures or agent, plus tests/test_hygiene.py: **2745 passed**, 0 failed (28 files). |
| tests/test_hygiene.py | Passed (in the run above). |
| 3. Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | **15/15 passed**. Server stopped. Nothing listening on 4650-4699 or 4300 afterwards. |
| 4. New tests vs base | Branch tests copied onto a `git archive origin/main` copy: **159 failed, 131 passed** (each of the 9 files has failures on main). Round-3 additions copied onto `4cb0837`: **27 failed** (the 20 RR-117 nameless cases and the 7 RR-120 cases), 56 passed. All pass at the tip. |
| 4. Adversarial probes (verify() with Vikram's and Rohan's ledgers, compared on main, 4cb0837 and tip) | 18 current-insurer probes and 25 cashless probes, plus 7 true-sentence probes. One new false block on true text (finding 1). Low gaps (findings 2 to 4). |
| 5. `git merge-tree --write-tree origin/main HEAD` | Clean: tree `b9ecfd0`, no conflicts. |
| Claude-mode demo_check, llm_smoke | Not run (no key in this VM); local step. |

## Findings

1. **Medium, blocking: the new `_cashless_of_a_group` (round 3) sends back true trade-off sentences that name the insurer after the cashless phrase.**
   - **Cause.** In `app/ai/binding.py`, `_cashless_of_a_group` skips a phrase only when an insurer is named *before* it: `any(start < phrase.start() ...)`.
   - **Effect.** With an insurer named later in the same clause, the "switch" group is read as every non-current option on the card. A true sentence is then sent back.
   - **Examples (Rohan's ledger).** Each passes on main and at `4cb0837`, and is sent back at the tip:
     - `If you switch, you lose cashless at your dealer's workshop with SBI General.` (true. The note says Bajaj Allianz is cashless.)
     - `If you switch, you stay cashless at your dealer's workshop only with Bajaj Allianz.` (true)
     - `If you switch, you would no longer be cashless at your dealer's workshop with SBI General.` (true)
   - **Why it matters.** This is the answer to the demo's first scripted question ("what do I lose?"). RR-108's point is that true trade-off wording must not cost retries that chain into a handoff. This rule adds a new false block on exactly that wording, and it is a regression against main.
   - **Suggested fix.** When an insurer is named anywhere in the phrase's clause, after it as well as before, let the named-insurer rules read it, or read the claim against that insurer only. Add the three sentences to the true list in `test_rr_claims_bugs_rr117.py`.

2. **Low, not blocking: near siblings of the round-3 group forms still pass, in both forms.**
   - With Rohan's ledger, all of these pass on main, at `4cb0837` and at the tip. None is a regression.
     - `The lowest-cost option is {{compare_quotes[HDFC ERGO].cashless_at_dealer_workshop}}.` and the handwritten form.
     - `The budget option is {…}.`
     - `Should you switch, you stay {…}.` / `Should you switch, you stay cashless at your dealer's workshop.`
     - `Even if you move to another insurer, you remain {…}.`
     - `Every option on the card is {…}.` / `Every option on the card is cashless at your dealer's workshop.`
     - `Any insurer you choose is {…}.`
     - `Switching to another insurer, you stay cashless at your dealer's workshop.`
   - **Suggested fix.** Widen `_GROUPS`: `lowest-cost` and `budget` under lowest; `every option`, `any insurer you choose` and `all options on the card` under each; `should you switch`, `move to another insurer` and a bare `switching to another` under switch. Do this alongside finding 1.

3. **Low, not blocking: RR-120 gaps beside the fixed forms.**
   - With Vikram's ledger (current insurer Bajaj Allianz), all three pass on main, at `4cb0837` and at the tip:
     - `Until your renewal, you're with HDFC ERGO, so it stays on the card.` A leading `until` is taken as "after the choice", but here it describes the present policy. `Till the renewal date you're with HDFC ERGO …` *is* caught, which is inconsistent.
     - `Your policy is currently with HDFC ERGO, so it stays on the card.` `_POLICY_IS_WITH` allows `today`, `now` and `abhi` between "policy" and "is", but not `currently`.
     - `You've been with HDFC ERGO for three years, so it stays on the card.` This form is not read at all.
   - **Also seen.** `Once you pay, you're currently insured with HDFC ERGO from the renewal date.` passes, because "currently" overrides "Once you pay". The sentence is odd but true-intent, so passing is the safer outcome. Noted only.

4. **Pre-existing on main (not this branch), for a follow-up.**
   - `If you switch, not every insurer is cashless at your dealer's workshop.` and `Not every insurer on the card is cashless at your dealer's workshop.` are true, but the count rule sends them back with "5 of the insurers are cashless …, not all".
   - The same wording with "option" (`not every option`) passes. This is the same on main, `4cb0837` and the tip.

## Doc lines for the orchestrator
- KNOWN_ISSUES (claims check), if not fixed before merge: "A cashless claim tied to switching that names the insurer after the phrase ('If you switch, you lose cashless at your dealer's workshop with SBI General') is sent back though true (costs a retry)."
- KNOWN_ISSUES (claims check): "Nameless cashless claims in other ranking or switch words ('the lowest-cost option', 'should you switch', 'every option on the card', 'any insurer you choose') are not read against the insurers they mean."
- KNOWN_ISSUES (RR-120): "'Until your renewal, you're with X', 'Your policy is currently with X' and 'You've been with X' are not checked against the current insurer."
- KNOWN_ISSUES (pre-existing): "'Not every insurer is cashless at your dealer's workshop' is sent back by the count rule though true."
- Gate note: Claude-mode demo_check and llm_smoke for this tip must be run by the local step (no key in the cloud VM).
