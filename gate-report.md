GATE FAILED

# Cloud gate: rr-bug-claims-checks (RR-108, 109, 110, 111, 112, 113, 117, 120), round 7

Tip judged: `9221d79` (detached `origin/rr-bug-claims-checks`). Diff: `git diff origin/main...HEAD`.
The fix commit since the r6 gate (tip `4811946`) is `00704e8`. It touches `app/ai/binding.py` (+88/-12) and adds the new
`tests/test_rr_claims_bugs_gate5.py`. `9221d79` is a merge of `origin/main` that only touches docs/security and one docs test.
Claude-mode demo_check and llm_smoke were **not** run here (no Anthropic key in this VM). A separate local step runs them.

All probes go through `grounding.verify` on Rohan's ledgers (the full `long_conversation` ledger, and the demo ledger of
get_renewal + compare_quotes), the path every Claude draft takes. Base means the `origin/main` tree (`c45c29d`).

## Results

| # | Check | Result |
|---|-------|--------|
| 0 | Replay of the r6 findings 1-6 (32 probes and controls) | Findings 1, 2, 3 and 4 **as written now pass**: every listed probe is blocked and every control behaves. Finding 5 is fixed. Finding 6 is mostly fixed: "ranks/comes last on price" and "rejects the fewest claims" are blocked, but "SBI General sits at the bottom on claims paid." still passes. |
| 0b | 62 fresh adversarial probes on the new rules (pricier/more expensive/spend, `, like X,` cashless, negative and Hinglish current insurer, `instead of` runs, handwritten runs, last/bottom/fewest rankings) | 50 behaved. **12 misbehaved**: 11 false sentences pass and 1 true sentence is sent back. Every one also misbehaves on base, so none is a regression. See the findings. |
| 1 | Files outside the writer's list | Unchanged: only `tests/eval/test_providers_guards.py` (3 lines, `read_text(encoding="utf-8")` for Windows CI). It is justified and loosens no check. The fix round added nothing outside the list. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*` or `scripts/demo_check.py`. |
| 2 | Full no-key suite `env -u ANTHROPIC_API_KEY pytest -q -p no:cacheprovider` (run because this is round 7) | **7202 passed**, 0 failed, 0 skipped (295 s). The real-Chrome ui_smoke tests ran and passed. |
| 2b | `tests/test_hygiene.py` + the 10 new test files + `tests/eval/test_providers_guards.py` | 392 passed |
| 3 | Simulated demo_check on 127.0.0.1:4651 (temp DB, throwaway code) | **15/15 passed** (0.5 s). Server stopped. Nothing was listening on 4300 or 4650-4699 afterwards. |
| 4 | New tests vs base (the 10 `tests/test_rr_claims_bugs_*.py` files copied into a `git archive origin/main` tree) | 197 failed, 147 passed on base. All pass on the branch. `test_rr_claims_bugs_gate5.py` alone: 19 failed, 13 passed on base. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean (tree `5ad213f`), no conflicts. The branch is 4 commits behind main. |

Fresh probes that behaved:
- **Price-gap wording:** "HDFC ERGO is ₹560 less expensive / less costly than SBI General.", "SBI General comes in ₹560 pricier
  than HDFC ERGO.", "With SBI General you'll pay / you pay / you would spend ₹560 more.", "SBI General is ₹560 more expensive.",
  "HDFC ERGO par / ke saath aapko ₹560 kam lagega." and "SBI General ke saath ₹560 zyada lagega." are blocked. The true "With
  SBI General you'd spend ₹14,948.", "With HDFC ERGO you'll pay ₹560 more." and "HDFC ERGO is ₹560 steeper than SBI General."
  pass.
- **Cashless:** "SBI General, along with / together with / same as / similar to HDFC ERGO, is cashless…", "HDFC ERGO, like SBI
  General, is cashless…", "SBI General, unlike HDFC ERGO, is cashless…" and "…, is also cashless…" are blocked. The true
  "HDFC ERGO, unlike SBI General, is cashless…" passes.
- **Current insurer:** "HDFC ERGO is no longer your current insurer.", "You are no longer with HDFC ERGO.", "You're not
  currently with HDFC ERGO.", "HDFC ERGO is not the existing / your present insurer." and "Aapka maujooda / filhaal ka insurer
  …", "Aapki abhi wali insurer SBI General hai." are blocked. The conditional "If you switch to SBI General, HDFC ERGO is no
  longer your insurer from the renewal date." passes.
- **Claims-paid runs:** the `in place of` reference run in the right order passes, and the wrong order is blocked. The
  handwritten runs in the wrong order with "versus", "vs" and "compared with" are blocked.
- **Rankings:** "SBI General is bottom on price / last for premium / ranks bottom on price.", "Bajaj Allianz turns down the
  fewest claims." and "SBI General denies the fewest claims." are blocked.

## Findings

None is a regression: each also misbehaves on base. Findings 1-3 are narrow siblings of r6 findings 4, 2 and 3. The fix
handles the exact wording reported but not the same construction written slightly differently. All three fall inside the
expected outcomes of RR-108, RR-111 and RR-120.

1. **RR-108 (medium), a defect in the fix: "rather than" is not read as a run.** Demo ledger, asked "why is SBI General
   cheaper, what do I lose?":
   - `Switching to SBI General, you give up:\n- cashless repairs at your dealer's workshop\n- a share of claims paid of
     {{compare_quotes[SBI General].claims_paid}} rather than {{compare_quotes[HDFC ERGO].claims_paid}}` is **true and still
     blocked** (`misused: ["99.5%"]`, note "the reply was speaking of SBI General").
   - The **false** handwritten `… a share of claims paid of 99.5% rather than 97.1%` **passes**.
   - The same bullets with `instead of` and `in place of` behave both ways.

   The new guard in `_in_spoken_order` (`app/ai/binding.py:1358`) names `rather than`, but the run joiner at
   `app/ai/binding.py:950` (`to|se|in place of|instead of|…`) does not, so the guard never sees that sentence as a run. A
   true trade-off list in the taught reference form can still be sent back on the demo's first question; twice in one turn
   is the RR-108 handoff.
2. **RR-111 (high): the parenthetical insurer is caught only between commas.** These false sentences pass (`ok=True`):
   - "SBI General (like HDFC ERGO) is cashless at your dealer's workshop."
   - "SBI General — like HDFC ERGO — is cashless at your dealer's workshop."
   - "SBI General, much like HDFC ERGO, is cashless at your dealer's workshop."
   - "SBI General, like HDFC ERGO, offers cashless repairs at your dealer's workshop."
   - "SBI General, like HDFC ERGO, are both cashless at your dealer's workshop."

   The comma form "SBI General, like HDFC ERGO, is cashless…" is now blocked. The new branch in `_cashless` accepts only a
   comma gap followed by `is/are/hai` with no other words, and `_ALONGSIDE` does not take "much like". Brackets and dashes
   are how the model sets off asides in the "which one should I take?" answer, which is the demo's central trade-off.
3. **RR-120 (medium): the false negative is caught in only one word order.** These false sentences pass (HDFC ERGO is
   Rohan's insurer):
   - "Your current insurer isn't HDFC ERGO."
   - "HDFC ERGO is not currently your insurer."
   - "You aren't with HDFC ERGO."

   "HDFC ERGO is not your current insurer." and "You're not with HDFC ERGO right now." are now blocked. `_IS_NOT_CURRENT`
   needs "not your current insurer" after the name, and `_NOT_WITH` needs `you're/you are`, not `you aren't`.
4. **RR-117 (low), carried over from r6:** "SBI General sits at the bottom on claims paid." still passes. This is false:
   New India is lowest at 92.2% and SBI General is 97.1%. The new "last/bottom on price" pattern covers price only. Low, not
   blocking alone.
5. **RR-112 (low, not blocking):** "SBI General is a steeper ₹560 than HDFC ERGO." passes. This wording is contrived. Every
   common wording from r6 finding 1 and the 11 fresh RR-112 probes is blocked.
6. **Note, not blocking:** the out-of-list file `tests/eval/test_providers_guards.py` (Windows CI encoding) is unchanged and
   justified.

The writer needs a fix round for findings 1-3 before the next gate. Findings 4 and 5 are low.

## Doc lines for the orchestrator

- RR-108/111/112/113/117/120 gate r7 (cloud), tip `9221d79` (fix `00704e8`): no-key suite 7202 passed, hygiene 35/35,
  simulated demo_check 15/15, merge clean. Claude-mode demo_check and llm_smoke were not run in the cloud (no key) and must
  be run locally.
- r6 findings 1-5 are fixed as written, and the r6 "last on price" / "rejects the fewest claims" items are fixed.
- Still open after r7:
  - the true "{S} rather than {H}" claims-paid run is sent back, and the false handwritten "99.5% rather than 97.1%" passes;
  - "X (like Y) is cashless", "X — like Y — is cashless", "much like", and "like Y, offers cashless" / "are both cashless";
  - "Your current insurer isn't X", "X is not currently your insurer", "You aren't with X";
  - "sits at the bottom on claims paid".
