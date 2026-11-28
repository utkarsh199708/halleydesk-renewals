GATE FAILED

# Cloud gate: rr-bug-claims-checks (RR-108, 109, 110, 111, 112, 113, 117, 120), round 8

Tip judged: `09a5dda` (detached `origin/rr-bug-claims-checks`). Diff: `git diff origin/main...HEAD`, base `origin/main` = `c45c29d`.

**No fix round landed.** Round 7 judged `9221d79`. Since then the branch gained only `09a5dda`, a merge of `origin/main`.
`git diff 9221d79 09a5dda` touches only `.github/workflows/ci.yml` (+5). The newest writer commit is still `00704e8`
(round 5 fixes), and `app/ai/*` and `tests/test_rr_claims_bugs_*` have not changed since it. So every round-7 finding is
still open, word for word.

Claude-mode demo_check and llm_smoke were **not** run here because this VM has no Anthropic key. A separate local step
runs them.

All probes go through `grounding.verify` on Rohan's ledgers: the full `long_conversation` ledger, and the demo ledger of
get_renewal + compare_quotes. Every Claude draft takes this path. Each probe was also run on a `git archive origin/main` tree.

## Results

| # | Check | Result |
|---|-------|--------|
| 0 | Replay of round-7 findings 1-5 (23 probes and controls) | **Findings 1, 2, 3, 4 and 5 all still reproduce exactly** (see findings). Controls behave: the true `instead of` / `in place of` reference runs pass and the false handwritten ones are blocked; the comma form "SBI General, like HDFC ERGO, is cashless…" is blocked; the true "HDFC ERGO, unlike SBI General, is cashless…" passes; "HDFC ERGO is not your current insurer." and "You're not with HDFC ERGO right now." are blocked; the true "HDFC ERGO is your current insurer." passes. |
| 0b | 8 new sibling probes | 2 behaved: "You're no longer insured with HDFC ERGO." is blocked and the true "New India sits at the bottom on claims paid." passes. **6 misbehaved**: they widen findings 1-4 (see below). All 6 also misbehave on base. None is a regression. |
| 1 | Files outside the writer's list | **None.** The diff vs `origin/main` now touches only `app/ai/binding.py`, `claims.py`, `grounding.py` and the 10 new `tests/test_rr_claims_bugs_*.py` files. Main now has its own copy of `tests/eval/test_providers_guards.py` (`12d2d71`), so that file has left the diff. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*` or `scripts/demo_check.py`. |
| 2 | Full no-key suite `env -u ANTHROPIC_API_KEY nice -n 10 pytest -q -p no:cacheprovider` (run because this is round 8) | **7202 passed**, 0 failed, 0 skipped (338 s). The real-Chrome ui_smoke tests ran and passed. |
| 2b | `tests/test_hygiene.py` alone | 35 passed |
| 3 | Simulated demo_check on 127.0.0.1:4651 (temp DB, throwaway code) | **15/15 passed** (0.6 s). Server stopped. Afterwards nothing listened on 4300 or 4650-4699. |
| 4 | New tests vs base (the 10 `tests/test_rr_claims_bugs_*.py` files copied into a `git archive origin/main` tree) | 197 failed, 147 passed on base. All pass on the branch. `test_rr_claims_bugs_gate5.py` alone: 19 failed, 13 passed on base. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean (tree `5ad213f`), no conflicts. The branch is 0 commits behind main. |

## Findings

None is a regression: on base, each also misbehaves or is not caught at all. Findings 1-3 still need a fix round. They
fall inside the expected outcomes of RR-108, RR-111 and RR-120.

1. **RR-108 (medium): "rather than" is still not read as a run.** This is unchanged from round 7. Demo ledger:
   - `Switching to SBI General, you give up:\n- cashless repairs at your dealer's workshop\n- a share of claims paid of
     {{compare_quotes[SBI General].claims_paid}} rather than {{compare_quotes[HDFC ERGO].claims_paid}}` is **true and
     blocked** (`misused: ["99.5%"]`).
   - The **false** handwritten `… of 99.5% rather than 97.1%` **passes**.
   - New sibling: `as opposed to` behaves the same way. The true reference run is blocked (`misused: ["99.5%"]`) and the false
     handwritten run passes.

   The run joiner near `app/ai/binding.py:950` lists `in place of|instead of` but not `rather than` or `as opposed to`. A
   true trade-off list in the taught reference form can still be sent back on the demo's first question. If that happens
   twice in one turn, it is the RR-108 handoff.
2. **RR-111 (high): a parenthetical insurer is caught only between commas, before a bare is/are.** This is unchanged. The
   following false sentences pass (`ok=True`):
   - "SBI General (like HDFC ERGO) is cashless at your dealer's workshop."
   - "SBI General (just like HDFC ERGO) is cashless at your dealer's workshop." (new)
   - "SBI General — like HDFC ERGO — is cashless at your dealer's workshop."
   - "SBI General, much like HDFC ERGO, is cashless at your dealer's workshop."
   - "SBI General, like HDFC ERGO, offers cashless repairs at your dealer's workshop."
   - "SBI General, like HDFC ERGO, provides cashless repairs at your dealer's workshop." (new)
   - "SBI General, like HDFC ERGO, are both cashless at your dealer's workshop."
3. **RR-120 (medium): a false negative is caught in only one word order.** This is unchanged. HDFC ERGO is Rohan's
   insurer, and these false sentences pass:
   - "Your current insurer isn't HDFC ERGO."
   - "Your insurer right now isn't HDFC ERGO." (new)
   - "HDFC ERGO is not currently your insurer."
   - "You aren't with HDFC ERGO."
4. **RR-117 (low): bottom-on-claims-paid rankings are not read.** This is carried over. These false sentences pass:
   - "SBI General sits at the bottom on claims paid."
   - "SBI General is at the bottom for claims paid." (new)

   New India is the lowest at 92.2%; SBI General is at 97.1%. This is low and does not block alone.
5. **RR-112 (low, not blocking):** "SBI General is a steeper ₹560 than HDFC ERGO." still passes. The wording is contrived.

The writer must do a fix round for findings 1-3 before the next gate. Findings 4 and 5 are low.

## Doc lines for the orchestrator

- RR-108/111/112/113/117/120 gate r8 (cloud), tip `09a5dda`: no fix commit since r7. The only change is a main merge
  (`ci.yml`). Results: no-key suite 7202 passed, hygiene 35/35, simulated demo_check 15/15, merge clean, no out-of-list
  files. Claude-mode demo_check and llm_smoke were not run in the cloud (no key) and must be run locally.
- Still open after r8 (all open since r7):
  - the true "{S} rather than {H}" / "as opposed to" claims-paid run is sent back, and the false handwritten run passes;
  - "X (like Y) is cashless", "X — like Y — is cashless", "much like", and "like Y, offers/provides cashless" / "are both
    cashless";
  - "Your current insurer isn't X", "X is not currently your insurer", "You aren't with X";
  - "sits/is at the bottom on/for claims paid".
