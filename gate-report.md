GATE FAILED

# Cloud gate: rr-bug-claims-checks (RR-108, 109, 110, 111, 112, 113, 117, 120), round 6

Tip judged: `4811946` (detached `origin/rr-bug-claims-checks`). Diff: `git diff origin/main...HEAD`.
Claude-mode demo_check and llm_smoke were **not** run here (no Anthropic key in this VM); a separate local step runs them.

**There was no fix round.** The only commit since the round-5 gate (tip `edbf6ff`) is `4811946`, a merge of `origin/main`.
`git diff edbf6ff HEAD -- app/ai tests/test_rr_claims_bugs_* tests/eval` is empty. Every round-5 finding was replayed
through `grounding.verify` (the path every Claude draft goes through) on the current tip, and all six still reproduce exactly as before.

## Results

| # | Check | Result |
|---|-------|--------|
| 0 | Replay of round-5 findings 1-6 | **All 6 still open** (27 probes; every finding probe behaves as in r5, every control behaves too). See findings. |
| 1 | Files outside the writer's list | Unchanged from r5: `tests/eval/test_providers_guards.py` only (3 lines, `read_text(encoding="utf-8")`, Windows CI). Still justified, and it loosens no check. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/**`, `scripts/*`. Nothing new outside scope. |
| 2 | Full no-key suite `env -u ANTHROPIC_API_KEY pytest -q` (run because this is round 6) | **7167 passed**, 0 failed, 0 skipped (327 s). The real-Chrome ui_smoke tests ran and passed. |
| 2b | `tests/test_hygiene.py` + the 9 new test files | 347 passed (35 hygiene + 312 new) |
| 3 | Simulated demo_check, 127.0.0.1:4651, temp DB, throwaway code | **15/15 passed** (0.6 s). Server stopped. Nothing listening on 4300 or 4650-4699 afterwards. |
| 4 | New tests vs base (`git archive` of merge-base + the 9 new test files) | 178 failed, 134 passed on base. All pass on the branch. Same result as r5. |
| 4b | 20 fresh adversarial probes (RR-110/111/112/113/117/120) | 19 behaved. 1 more unread ranking sibling (added to finding 6). |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean (tree `1c169d3`), no conflicts. Branch is 5 commits behind main. |

Fresh probes that behaved: "SBI General would be ₹12,668 for the year.", "Renewing with SBI General means paying ₹12,668.",
`SBI General's price is {{get_quotes[SBI General].breakdown.own_damage}} all-in.`, "SBI General: yes, cashless at your
dealer's workshop.", "Cashless at your dealer's workshop: SBI General and HDFC ERGO.", "SBI General ke saath bhi dealer workshop
par cashless milega.", "Going with SBI General costs you ₹560 extra.", "SBI General is ₹560 above HDFC ERGO.", "HDFC ERGO saves
you ₹560 over SBI General.", "I reckon SBI General is the one to take.", "Most customers in your city renew with SBI General.",
"Don't wait, renew now.", "HDFC ERGO is the least expensive on the card.", "Your present insurer is SBI General.", "You're
already with SBI General.", "Your policy today is from SBI General." were all blocked. The true controls "SBI General costs ₹14,948.",
"SBI General is the least expensive on the card." and "The choice is yours; I can explain any line on the card." all passed.

## Findings

All of these are carried over unchanged from round 5. None is a regression: each also fails on base.

1. **RR-112 (medium-high), still open: a wrong-way gap in the most common wording passes.** Rohan's ledger: "SBI General is ₹560
   more expensive than HDFC ERGO.", "… pricier than …", "… more costly than …", "… steeper than …", "SBI General works out ₹560
   pricier.", "With SBI General you'd spend ₹560 more." and "HDFC ERGO mein ₹560 kam lagega." all pass (`ok=True`, nothing
   flagged). The control "… ₹560 costlier than HDFC ERGO." is blocked (`misused: ["₹560"]`). `_MORE` in `app/ai/binding.py`
   still lacks `pricier`, `expensive`, `more costly`, `steeper`, `spend … more`, and the Hinglish `kam lagega` direction.
2. **RR-111 (high), still open:** "SBI General, like HDFC ERGO, is cashless at your dealer's workshop." passes, as do the
   "just like" and "as well as" forms. The control "Like HDFC ERGO, SBI General is cashless…" is blocked. This is the demo's
   central trade-off.
3. **RR-120 (medium), still open:** "HDFC ERGO is not your current insurer.", "HDFC ERGO isn't your current insurer.",
   "You're not with HDFC ERGO right now." and "Aapka abhi ka insurer SBI General hai." pass. The controls "Aapka current insurer
   SBI General hai." (blocked) and "HDFC ERGO is your current insurer." (passes) behave.
4. **RR-108 (medium), still open:** on the demo ledger (get_renewal + compare_quotes), asked "why is SBI General cheaper, what do I lose?":
   `Switching to SBI General, you give up:\n- cashless repairs at your dealer's workshop\n- a share of claims paid of
   {{compare_quotes[SBI General].claims_paid}} instead of {{compare_quotes[HDFC ERGO].claims_paid}}` is still blocked
   (`misused: ["99.5%"]`). The same bullets after "SBI General is cheaper than HDFC ERGO. What you give up:" pass. If this
   happens twice in a turn, it is the RR-108 handoff on the demo's first question.
5. **RR-108 (low), still open:** the handwritten run "Share of claims paid: 99.5% against 97.1%." (HDFC first; SBI is 97.1%, HDFC
   99.5%) passes after "SBI General is cheaper than HDFC ERGO. What you give up:". The same run written with references in that order
   is blocked (`misused: ["99.5%", "97.1%"]`). Handwritten figures are still laxer than the reference form the prompt teaches.
6. **RR-117 (low), still open, plus one new sibling:** "SBI General ranks last on price.", "SBI General comes last on price."
   and "New India rejects the fewest claims." still pass. New this round: "SBI General sits at the bottom on claims paid."
   also passes (false: New India is lowest at 92.2%, SBI General is 97.1%). The control "HDFC ERGO comes first on price." is blocked.
7. **Note, not blocking:** out-of-list file `tests/eval/test_providers_guards.py` (Windows CI encoding), unchanged and justified.

The writer needs to push a fix round for findings 1-4 (inside the expected outcomes of RR-112, RR-111, RR-120 and RR-108)
before the next gate. Findings 5-6 are low.

## Doc lines for the orchestrator

- RR-108/111/112/113/117/120 gate r6 (cloud), tip `4811946`: there was no fix commit since r5 (main merge only). No-key suite
  7167 passed, hygiene 35/35, simulated demo_check 15/15, merge clean. Claude-mode demo_check and llm_smoke were not run in
  the cloud (no key) and must be run locally.
- Still open after r6 (same as r5): "₹560 more expensive / pricier / more costly / steeper than" wrong-way gaps, "X, like Y, is
  cashless…", "Y is not your current insurer" and Hinglish "abhi ka insurer", "instead of" runs under a one-insurer lead-in,
  the handwritten-vs-reference run order, and "ranks/comes last on price", "rejects the fewest claims", "sits at the bottom on
  claims paid".
