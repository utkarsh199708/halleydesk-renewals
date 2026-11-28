GATE FAILED

# Cloud gate: rr-bug-claims-checks (RR-108, 109, 110, 111, 112, 113, 117, 120), round 3 re-gate

- Tip judged: `4cb0837` (detached `origin/rr-bug-claims-checks`), base `origin/main`. Diff judged: `git diff origin/main...HEAD`.
- Since the last gate (which passed at `c83b8d7`), the branch has two new commits. `1610900` merges `origin/main`. `4cb0837` holds the "review fixes" for the review of PR #40 (RR-108, RR-117, RR-120). It touches only `app/ai/binding.py` and `tests/test_rr_claims_bugs_rr{108,117,120}.py`.
- The prompt's PREVIOUS FINDINGS list was empty, and the round before this one passed with no blocking findings. So this round judges `4cb0837`. For the "pre-fix" comparison I used the merge commit `1610900` (it holds the `c83b8d7` rules plus main).
- Only no-key suites were run here. **Claude-mode demo_check and llm_smoke were NOT run here**, because no Anthropic key exists in this VM. A separate local step must run them.
- Server: simulated mode on 127.0.0.1:4651, a temp `RENEWALS_DB_PATH` under `/tmp/gate-r5-*`, and a throwaway access code. I stopped it by PID, both `run.py` and its `python -m app` child. Afterwards `/healthz` on 4651 refused the connection. Port 4300 was never used and refused connections.

## Results

| Check | Result |
|---|---|
| Diff scope (`--stat`) | PASS. 12 files: `app/ai/binding.py`, `app/ai/claims.py`, `app/ai/grounding.py`, and 9 new `tests/test_rr_claims_bugs_*.py` files. None is outside the writer's list. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/**`, `scripts/*smoke*` or `scripts/demo_check.py`. The main merge adds nothing to the three-dot diff. |
| Test files that import `app.ai.*`, no key (32 files, including all `test_rr_claims_bugs_*`, agent, grounding, figures, structured_claims, simulated, e2e_journey) | PASS: 2492 passed, 0 failed |
| `tests/test_hygiene.py` on its own | PASS: 35 passed |
| Full no-key suite | Not run. The rule for this round: the fix touched only listed files, and this is not round 5 or later. |
| Simulated demo_check (port 4651) | PASS: "All 15 steps passed in 0.2 s" |
| New tests on `git archive origin/main` | 132 failed, 125 passed (257 in all). Failures by file: gate 30, rr108 3, rr109 2, rr110 12, rr111 20, rr112 16, rr113 29, rr117 12, rr120 8. Every file has repros that fail on the base. |
| New tests on the pre-fix tree `1610900` | 14 failed (rr108 4, rr117 6, rr120 4). These are exactly the cases `4cb0837` added, so its new tests are real repros. All 257 pass on the tip. |
| Adversarial probes through `grounding.verify` with real `ToolBox` ledgers (base / pre-fix / tip) | 40 sentences. **FAIL**: see findings 1 and 2. |
| `git merge-tree --write-tree origin/main HEAD` | PASS: clean, tree `240d500`, no conflicts |
| Claude-mode demo_check, llm_smoke | NOT RUN here (no key) |

### Earlier findings and notes

- Rounds 1 and 2: all findings stay fixed. The RR-108 spoken-order probes and the bracket and bold list forms are still sent back, and the demo trade-off lists still pass.
- The round-3 low notes still stand as follow-ups. For example, `I'd stay here if you need anything else.` is still sent back, and `I wouldn't switch.` / `I wouldn't wait.` still pass. Nothing new there.

### What `4cb0837` gets right

- **RR-108: the lead-in now needs exactly one insurer and no pronoun, and a run must include the last-named insurer.** This tightens the check, and every probe behaves as asked. These are now sent back: `SBI General and HDFC ERGO side by side:` / `SBI General vs HDFC ERGO:` followed by a bullet carrying HDFC ERGO's figure. Both passed on the pre-fix tree. A run placed after "Bajaj Allianz is cashless too." is also sent back. These true lists still pass: "What you give up with SBI General:" with SBI General's bullets, "SBI General is cheaper than HDFC ERGO. Claims paid: SBI against HDFC", and the demo lead-in list.
- **RR-117: the true reference forms now pass.** These were blocked on the pre-fix tree: `Is HDFC ERGO cashless? Yes: {{flag}}.` and `Note: {{flag}}.`. The garbled forms are still sent back: the doubled flag, a flag as the subject of "costs" or "is the cheapest", and "Yes: <another insurer's flag>".
- **RR-120: the after-payment forms now pass.** These are now accepted: `Once you pay, you're insured with HDFC ERGO.`, `When the policy is issued, …` and `Once the payment is received, you're with HDFC ERGO.`

## Findings

1. **High: `4cb0837` drops RR-120 coverage. False "you're with <wrong insurer>" claims pass again, including close paraphrases of the ticket's repro.**

   The new filter at `app/ai/binding.py:2784-2788` treats "you're with X" as a current-insurer claim only in two cases:
   - the clause contains `currently`, `already` or `still`, or `right now`, `at the moment`, `at present` or `today`;
   - and no `_AFTER_THE_CHOICE` word (`binding.py:681`) appears anywhere in the clause before the name **or in the 30 characters after it**.

   The probes use Vikram's record (current insurer Bajaj Allianz), the same ledger as `tests/test_rr_claims_bugs_rr120.py`. Each sentence below was sent back on the pre-fix tree (the rules the last gate passed) and **passes on the tip**:
   - `I can't remove HDFC ERGO, as you're with HDFC ERGO and the card always shows it.` (this is the RR-120 repro with "you're with" in place of "it's your current insurer")
   - `Since you're with HDFC ERGO, the card always shows it.`
   - `You're with HDFC ERGO, so it stays on the card.`
   - `HDFC ERGO stays on the card because you're with HDFC ERGO.`
   - `You are insured with HDFC ERGO, so I can't remove it from the card.`
   - `You're currently with HDFC ERGO, so pay before it lapses.` ("currently" is explicit, but "pay" comes in the next 30 characters)
   - `You're currently with HDFC ERGO, and the payment link renews it.` ("payment" comes after the name)
   - `You're still with HDFC ERGO until your policy ends, so it stays on the card.` ("until" comes after the name)

   The true forms still pass: `You're with Bajaj Allianz, …`, `After you pay, …` and `If you choose HDFC ERGO, …`. Main passes all of these sentences too, so this is not a loosening against main. But RR-120's expected result is "a claim that names the owner's current insurer, when it does not match the book, should fail the check". A bare present-tense "you're with X" is such a claim, and the reply in the repro was a card-removal refusal of exactly this kind. The review fix removed coverage that the passed round had.

   **Fix direction:**
   - Look for `_AFTER_THE_CHOICE` words only in the lead before "you're with" (`Once you pay, …`, `When the policy is issued, …`). Do not scan the words after the name. If the words after the name are kept, keep only a completed-event phrase separated by `:` or `,` (`: the payment is received`), not `pay`, `payment` or `until` on their own.
   - Drop the requirement for `currently`/`still`/`right now`. A bare "you're with X" with no future or conditional lead is a current-insurer claim.
   - Add the 8 sentences above to `FALSE_CURRENT`.

2. **Low (new in `4cb0837`; main also passes these): a nameless flag where a name belongs is now caught only before a short list of verbs.**

   In `_flag` (`app/ai/binding.py:2077`), the pre-fix tree sent back a context flag that was neither a bullet nor after a pronoun. The tip sends it back only when the flag is directly followed by `is/are/has/have/costs/offers/charges/gives`, or stands with nothing before it. So these garbled sentences (Rohan, `long_conversation` ledger) were sent back on the pre-fix tree and pass on the tip:
   - `HDFC ERGO costs ₹15,508. The one to look at for {{compare_quotes[HDFC ERGO].cashless_at_dealer_workshop}} sits on the card.`
   - The same sentence with `appears on the card`.

   The `is on the card` version in the RR-117 test is still caught, but only because "is" is on the verb list. The ICICI "cheapest option that is {{flag}} costs/would cost/comes to ₹15,102" probes are still sent back, by other checks (the ₹15,102 figure). Fix direction: read the flag as standing where a name belongs when it follows `for`, `that is`, `the one`, or `option`. Do not rely on the verb list that follows it.

## Doc lines for the orchestrator

- rr-bug-claims-checks @ `4cb0837` failed the cloud gate in round 3. The PR #40 review fixes are right for RR-108 and for the RR-117 true forms. But the RR-120 narrowing lets false "you're with <wrong insurer>" claims pass again (finding 1, high), and the RR-117 subject test lost two garbled forms (finding 2, low).
- Writer fix needed only at `app/ai/binding.py:2784-2788` (RR-120) and `:2077` (RR-117), with tests added to `tests/test_rr_claims_bugs_rr120.py` / `rr117.py`.
- Claude-mode demo_check and llm_smoke for rr-bug-claims-checks still need the local keyed run.
- Follow-ups from the earlier gate's round-3 notes are still open (low): RR-113 `wouldn't` contractions and "this week" timing, the false block on `I'd stay here`, `;` inside a list-item bracket, and handwritten nameless runs in the wrong order.
