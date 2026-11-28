GATE FAILED

# Cloud gate: rr-bug-claims-checks (RR-108, 109, 110, 111, 112, 113, 117, 120), round 3 (re-gate)

Tip judged: `4cb0837` (`origin/rr-bug-claims-checks`). Diff judged: `git diff origin/main...HEAD` (merge base `7645fc8`; `origin/main` is now `4d84121`).
Fix commit for this round: `4cb0837` ("review fixes"). It follows a merge of main (`1610900`) and changes only `app/ai/binding.py` and three test files (`test_rr_claims_bugs_rr108.py`, `rr117.py`, `rr120.py`).

**Previous findings.** The orchestrator's prompt had an empty "PREVIOUS FINDINGS" list. The last gate report (branch `gate-rr-bug-claims-checks-r4`, labelled r3, tip `c83b8d7`) was **GATE PASSED** with no blocking findings. `4cb0837` answers a PR #40 review, not a gate finding. So I re-checked that review's three changes against `c83b8d7` (the last gated tip) and against main.

## Results

| Check | Result |
|---|---|
| Files changed vs writer's list | All in scope: `app/ai/binding.py`, `app/ai/claims.py`, `app/ai/grounding.py`, and 9 new `tests/test_rr_claims_bugs_*.py` files. `app/ai/figures.py` and `tests/test_rr25a_findings.py` are untouched (that file is not on main or on the branch). There are no edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/**`, `scripts/*smoke*`, `scripts/demo_check.py` or `.claude/**`. Nothing outside scope was added |
| Tests touched by the fix, or importing a changed module (19 files: every `test_rr_claims_bugs_*`, `test_grounding`, `test_figures`, `test_structured_claims`, `test_verify_fixes`, `test_recheck_fixes`, `test_rehearsal_fixes`, `test_rr22_gate`, `test_rr23_followups`, `test_simulated`, `test_e2e_journey`) plus `test_hygiene.py` | **2051 passed**, 0 failed |
| `tests/test_hygiene.py` alone | 35 passed |
| Full no-key suite | Not run, by the round-3 rule: the fix touched only files on the original list, and this is not round 5 or later. Round 2 ran it at `c83b8d7`: 4639/4639 |
| New tests against base (`git archive origin/main` plus the branch's `tests/test_rr_claims_bugs_*.py`) | 132 failed, 125 passed. Every file has failing repros: gate 30, rr108 3, rr109 2, rr110 12, rr111 20, rr112 16, rr113 29, rr117 12, rr120 8. All 257 pass on the branch |
| This round's 16 new tests against `c83b8d7` | 14 fail there and pass on the tip (rr108 4, rr117 6, rr120 4), so they reproduce what the review asked for |
| Simulated demo_check (127.0.0.1:4651, temp DB under /tmp, throwaway code) | **15/15 passed**. Server stopped; nothing is listening on 4651 or 4300 |
| Claude-mode demo_check, llm_smoke | **Not run here.** This VM has no Anthropic key, by rule. A separate local step must run them |
| Port 4300 | Never used |
| `git merge-tree --write-tree origin/main HEAD` | Clean (tree `538c4a9`), no conflicting files |

### Probes of the three review changes (through `grounding.verify`, comparing main, `c83b8d7` and the tip)

Simulated mode sends only its own copy, never a model draft. So, as in earlier rounds, I drove the rules through `verify()` with the ledgers the branch's tests use: Rohan's `long_conversation`, and Vikram's case (current insurer Bajaj Allianz) from `test_rr_claims_bugs_rr120.py`.

- **RR-108 lead-in** (only a one-insurer lead-in with no pronoun applies; a run needs the last-named insurer). Behaves as intended:
  - A two-name lead-in no longer lets the other insurer's figure in.
  - "Bajaj Allianz is cashless too. Claims paid: {SBI} against {HDFC}" is now sent back.
  - "HDFC ERGO is cashless. Claims paid: {SBI} against {HDFC}" passes. It is true and in spoken order.
  - "What you lose with SBI General: - Claims paid: {HDFC}" is still sent back.
  - True RR-108 lists still pass.
- **RR-117 nameless flag** (sent back only as a subject). The false block on true sentences is gone ("Yes: {flag}", "You keep {flag}"). But it also lets false nameless forms through again; see finding 2.
- **RR-120 "you're with X"**: this rule now misses false claims that say "currently" or "still"; see finding 1.

## Findings

1. **Medium, blocking: the review fix opens holes in the RR-120 check for forms the branch claims to check ("you're currently with").**
   - **Cause.** In `_current_insurer` (`app/ai/binding.py`, around line 2784), `_AFTER_THE_CHOICE` is searched in the lead clause plus the **30 characters after the name**. It lists common words such as `until`, `from`, `pay` and `paid`. Any of those words after the name drops the claim, even when the sentence says `currently`, `still` or `right now`.
   - **Effect.** With Vikram's ledger (current insurer Bajaj Allianz), these false current-insurer claims are sent back at `c83b8d7` and **pass at `4cb0837`**:
     - `You're currently with HDFC ERGO until your renewal date, so it stays on the card.`
     - `You're still with HDFC ERGO until the policy ends, so it stays.`
     - `You're currently with HDFC ERGO from last year, so it stays on the card.`
     - `You're currently with HDFC ERGO, so you pay nothing extra to stay.`
     - `Right now you're with HDFC ERGO, and you pay ₹15,508 to stay.`
   - **Also newly passing:** `You're with HDFC ERGO, so it stays on the card.` and `You're now with HDFC ERGO, so it stays on the card.`. The rule now needs `currently`, `already` or `still`, or a time phrase, and `now` was removed. That was a deliberate trade for "Thanks, your payment is received and you're with HDFC ERGO now."
   - **Still caught:** the ticket's repro (`… since it's your current insurer …`), `Since you're currently with HDFC ERGO, the card keeps it.`, and `You're with HDFC ERGO right now, …`.
   - **Against main.** Main catches none of these, so this is not a loosening against main. It is a regression in the rule RR-120 adds, in this round, on its own named form. `until` and `from` naturally follow a statement about the present policy.
   - **Suggested fix.** Look for the after-the-choice words only **before** the claim, or in the same clause before "you're". Never let a trailing `until`, `from` or `pay` override an explicit `currently`, `still` or `right now`. Add the five sentences above to `FALSE_CURRENT`.

2. **Low to medium, not blocking on its own: the RR-117 flag change lets nameless false cashless sentences through in reference form again.**
   - **What changed.** `_flag` now returns `None` for a nameless flag of an insurer in context unless the flag is the subject.
   - **Effect.** These pass at `4cb0837` and are sent back at `c83b8d7`. Each is false when rendered, because HDFC ERGO's flag renders as "cashless at your dealer's workshop":
     - `HDFC ERGO costs ₹15,508. The cheapest is {{compare_quotes[HDFC ERGO].cashless_at_dealer_workshop}}.` The cheapest, SBI General, is not cashless.
     - `… The cheapest one is {…}.`
     - `… Your cheapest option is {…}.`
     - `… The lowest premium on the card is also {…}.`
     - `… Each of them is {…}.`
     - `HDFC ERGO is your current insurer. If you switch, you stay {…}.`
     - `… After switching you remain {…}.`
     - `… Even with the cheaper one you are {…}.`
     - `… The new insurer would be {…} as well.`
     - `… Whichever you pick, you are {…}.`
   - **Against main.** The handwritten forms of all ten pass on main, `c83b8d7` and the tip alike, and the reference forms pass on main too. So this is not a loosening against main, and the reference form is now no stricter than the handwritten one, which is RR-108's point.
   - **Why it still matters.** The "if you switch, you stay cashless" family is the demo's central trade-off (RR-111, severity high). RR-111 fixed only the forms that name the new insurer.
   - **Suggested fix.** Read a nameless cashless claim whose subject is a ranking ("the cheapest", "the lowest premium", "the new insurer", "each of them"), or that is tied to switching ("if you switch", "after switching", "whichever you pick"), against the insurer it refers to. Do this in both forms, rather than letting the flag through.

## Non-blocking notes

- The notes from the last gate (labelled r3) still apply and are unchanged: `wouldn't` contractions, the `I'd stay here` false block, `;` inside a list bracket, and handwritten wrong-order runs.
- To stop the server, `pkill -f run.py` alone is not enough. `run.py` hands off to a `python -m app` child, so stop that by name or port too (done here; nothing is left listening).
- The prompt's "PREVIOUS FINDINGS" section was empty. Future re-gates should paste the findings in, or name the report branch to read them from.

## Doc lines for the orchestrator

- rr-bug-claims-checks @ `4cb0837` FAILED the cloud re-gate (round 3) on one regression from the PR #40 review fix. RR-120's "you're currently/still with X" check is skipped when `until`, `from` or `pay` follows the name. The touched tests pass (2051/2051), hygiene 35/35, simulated demo_check 15/15, merge-tree clean.
- Follow-up (RR-111/RR-117, low to medium, pre-existing in handwritten form): nameless cashless claims tied to a ranking or to switching ("The cheapest is cashless …", "If you switch, you stay cashless …") pass in both forms.
- Claude-mode demo_check and llm_smoke must still run locally before merge.
