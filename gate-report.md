GATE FAILED

# Cloud gate: rr-bug-claims-checks (RR-108, 109, 110, 111, 112, 113, 117, 120), round 9

Tip judged: `77fbb43` (detached `origin/rr-bug-claims-checks`). Diff: `git diff origin/main...HEAD`. Base `origin/main` is
`c45c29d`, which is also the merge base, so the branch is 0 commits behind.
Round 8 judged `09a5dda`. Two fix commits have landed since then: `cf768ed` (round 6 and review) and `77fbb43` (round 7).
Together they touch `app/ai/binding.py` (+26/-7) and add `tests/test_rr_claims_bugs_gate6.py`, `tests/test_rr_claims_bugs_gate7.py`
and new cases in `tests/test_rr_claims_bugs_rr108.py` and `tests/test_rr_claims_bugs_rr120.py`.

Claude-mode demo_check and llm_smoke were **not** run here because this VM has no Anthropic key. A separate local step
runs them.

All probes go through `grounding.verify` on Rohan's ledgers. Every Claude draft takes this path. The ledgers are the full
`long_conversation` ledger and the demo ledger (get_renewal + compare_quotes, with
`asked="why is SBI General cheaper, what do I lose?"`). Each probe ran on three trees: this tip, the round-8 tip `09a5dda`,
and a `git archive origin/main` tree.

## Results

| # | Check | Result |
|---|-------|--------|
| 0 | Replay of round-8 findings 1-5 (25 original probes) | **Findings 1-4 are fixed.** All 4 RR-108 `rather than` / `as opposed to` probes now behave: the true reference and handwritten runs pass, and the false ones are blocked. All 7 RR-111 aside forms are blocked. All 4 RR-120 negatives are blocked. Both RR-117 "bottom on claims paid" forms are blocked. Finding 5 ("a steeper ₹560") still passes. It is low and was not asked for. |
| 0b | ~110 adversarial siblings and controls (3+ per new rule: run joiners, aside forms, aside tails, negative word orders, bottom/last rankings, the unnamed-current-insurer guard, the after-the-switch exemption) | Most behave. The misbehaving ones are listed in the findings. **One is a loosening this round introduced** (finding 1). The rest also misbehave on base. |
| 1 | Files outside the writer's list | **None.** The diff vs `origin/main` touches only `app/ai/binding.py`, `claims.py`, `grounding.py` and 12 new `tests/test_rr_claims_bugs_*.py` files. There are no edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/**`, `scripts/*smoke*` or `scripts/demo_check.py`. |
| 2 | Full no-key suite `env -u ANTHROPIC_API_KEY nice -n 10 pytest -q -p no:cacheprovider` (run because this is round 9) | **7231 passed**, 0 failed (339 s). The real-Chrome ui_smoke tests ran and passed. |
| 2b | `tests/test_hygiene.py` alone | 35 passed |
| 2c | Changed-module tests (`tests/test_rr_claims_bugs_*.py`, `test_structured_claims.py`, `test_hygiene.py`) on a HEAD archive | 795 passed |
| 3 | Simulated demo_check on 127.0.0.1:4651 (temp DB, throwaway code) | **15/15 passed** (0.6 s). The server was stopped. Afterwards nothing listened on 4300 or 4650-4699. |
| 4 | New tests vs base (all 12 `tests/test_rr_claims_bugs_*.py` files copied into a `git archive origin/main` tree) | 213 failed, 160 passed on base. All pass on the branch. The new `gate6` + `gate7` files: 15 failed, 8 passed on base. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean (tree `2a3e4c3`), no conflicts |

## Findings

1. **RR-120 (medium, blocking; a loosening introduced in `cf768ed`): the after-the-switch exemption lets false current-insurer
   negatives through behind common lead words.** The new guard is at `app/ai/binding.py:2930`:
   `not (_AFTER_THE_CHOICE.search(re.split(r"[;:]", lead)[-1]) or _DONE.search(text))`. It skips the check whenever the
   lead contains any `_AFTER_THE_CHOICE` word (`once|when|after|from|thanks|pay|paid|payment|...`, line 695). That list was
   built to find a moment after the choice. Used here, it waves through plain false statements of who Rohan's insurer is
   today. HDFC ERGO is Rohan's insurer. Each sentence below was **blocked on the round-8 tip and passes now** (`ok=True`):
   - "Thanks, HDFC ERGO is not your current insurer."
   - "Thanks for asking, HDFC ERGO is not your current insurer."
   - "From what I see, HDFC ERGO is not your current insurer."
   - "From the record, you're not with HDFC ERGO."
   - "When I check your record, HDFC ERGO isn't your current insurer."
   - "Before you pay, note that HDFC ERGO is not your current insurer."
   - "Once you pay, remember HDFC ERGO is not your current insurer."
   - "Your premium was paid last year to Bajaj Allianz, HDFC ERGO is not your current insurer."

   Base catches none of these, so this is not a regression vs `main`. But it undoes the RR-120 fix for very natural model
   lead-ins ("Thanks, …", "From what I see, …"). The task also says "never loosening any check". The true sentences the
   exemption was made for still need to pass: "Once you pay SBI General, HDFC ERGO is no longer your current insurer." and
   "After the switch, you're no longer with HDFC ERGO." The positive false forms ("Thanks, SBI General is your current
   insurer.") are still blocked.
2. **RR-120 (medium): plain false negatives in other word orders still pass.** These also pass on base and on the round-8 tip:
   - "HDFC ERGO is not your insurer."
   - "HDFC ERGO isn't your insurer right now."
   - "Currently, your insurer isn't HDFC ERGO."
   - "Your policy is not with HDFC ERGO."
   - "You've never been with HDFC ERGO."

   The first three are as plain as the forms fixed this round. Fix them with finding 1.
3. **RR-111 (low): cashless asides that the new tail does not read.** These also pass on base. The following false sentences
   still pass:
   - "SBI General, similar to HDFC ERGO, supports cashless repairs at your dealer's workshop." (`supports` is not in `_ALONGSIDE_TAIL`)
   - "SBI General, just as HDFC ERGO, is cashless at your dealer's workshop."
   - "SBI General (like HDFC ERGO), is cashless at your dealer's workshop."
   - "SBI General, like HDFC ERGO, works cashless at your dealer's workshop."
   - "SBI General (like HDFC ERGO) lets you repair cashless at your dealer's workshop."
   - "SBI General, like HDFC ERGO, is in your dealer's cashless network."

   The controls behave: the true "Bajaj Allianz (like HDFC ERGO) is cashless…", "SBI General (unlike HDFC ERGO) is not
   cashless…" and "SBI General is cheaper - HDFC ERGO is cashless…" pass.
4. **RR-117 (low; true sentences now sent back): the new bottom/last rule blocks true sentences.** "New India sits at the
   bottom on claims paid.", "New India is last on claims paid." and "New India is at the bottom for claims paid." are true
   (New India is lowest at 92.2%). They passed on base and on the round-8 tip, and are now sent back as "a ranking no tool
   gives". This matches the existing ban on "lowest share of claims paid", so it is a stricter rule, not a loosening. It costs
   a retry only if the model writes it.
5. **RR-108 (low, pre-existing): other run joiners are not read in spoken order** on the demo ledger, the same as on base:
   - the true `{S} and not {H}` and `{S} over {H}` are blocked, and the false handwritten `99.5% and not 97.1%` and
     `99.5% over 97.1%` pass;
   - the true `{S} where HDFC ERGO pays {H}` and `{S} unlike HDFC ERGO's {H}` are blocked.

   The taught forms (`rather than`, `as opposed to`, `instead of`, `in place of`, `vs`, `compared to`, `against`) all behave,
   so this does not block alone.
6. **RR-112 (low, carried over):** "SBI General is a steeper ₹560 than HDFC ERGO." still passes. The wording is contrived.
7. **RR-120 (low, pre-existing):** the true "If you renew with SBI General, your current insurer isn't HDFC ERGO any more."
   is blocked as if it said "SBI General, your current insurer". The same happens on base.

The writer must do a fix round for finding 1 (narrow the exemption to a real after-the-choice moment, e.g. a lead that
starts with once/after/as soon as + pay/switch/renew, or `_DONE`, and never `thanks`/`from`/`when I…`/`before`), with
finding 2 alongside. Findings 3-7 are low.

## Doc lines for the orchestrator

- RR-108/111/112/113/117/120 gate r9 (cloud), tip `77fbb43`: round-8 findings 1-4 are fixed (`rather than` / `as opposed to`
  runs, bracketed/dashed/`much like`/`offers`/`are both` asides, three negative word orders, bottom on claims paid). Results:
  no-key suite 7231 passed, hygiene 35/35, simulated demo_check 15/15, merge clean, no out-of-list files. Claude-mode
  demo_check and llm_smoke were not run in the cloud (no key) and must be run locally.
- Open after r9:
  - the new after-the-switch exemption (`binding.py:2930`) passes "Thanks, / From what I see, / Before you pay, HDFC ERGO is
    not your current insurer." These were blocked at r8;
  - "HDFC ERGO is not your insurer.", "HDFC ERGO isn't your insurer right now." and "Currently, your insurer isn't X." pass;
  - low: `similar to … supports`, `just as`, `(like X),`, `works/lets you/is in … cashless network` asides; true
    "New India is at the bottom on claims paid" now sent back; `and not` / `over` runs; "a steeper ₹560".
