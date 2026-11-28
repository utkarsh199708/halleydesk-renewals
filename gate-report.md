GATE PASSED

# Cloud gate: rr-bug-claims-checks (RR-108, 109, 110, 111, 112, 113, 117, 120), round 10

Tip judged: `e3bc0cf` (`origin/rr-bug-claims-checks`). Base: `origin/main`. The previous gate judged `d3abb66` (called "prev" below).
Model opus, high effort. Read-only checkout; no product code or tests were edited.

## Results

| Check | Result |
|---|---|
| Scope (`git diff origin/main...HEAD --stat`) | 16 files: `app/ai/binding.py`, `app/ai/claims.py`, `app/ai/grounding.py`, and 13 new `tests/test_rr_claims_bugs_*.py`. All are in the writer's list. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/**`, `scripts/*`. Fix commit `e3bc0cf` touches only `app/ai/binding.py` and the new `tests/test_rr_claims_bugs_gate8.py`. |
| Full no-key pytest (`env -u ANTHROPIC_API_KEY`, round ≥ 5) | **7486 passed**, 0 failed, 0 skipped, 307 s (the ui_smoke tests ran and passed too) |
| `tests/test_hygiene.py` on its own | 35 passed |
| Branch claims tests (`tests/test_rr_claims_bugs_*.py`) on the branch | 410 passed |
| Same tests against a `git archive origin/main` copy | 234 failed, 176 passed. Every file has failures on base: gate 30, gate5 19, gate6 12, gate7 3, gate8 21, rr108 3, rr109 2, rr110 12, rr111 20, rr112 16, rr113 29, rr117 48, rr120 19. The cases that pass on base are the TRUE controls. |
| Simulated demo_check (127.0.0.1:4651, temp DB, throwaway access code) | **15/15 passed**; server stopped afterwards |
| Port 4300 | Not used. Only 4651 was used, and it is closed after the run. |
| `git merge-tree --write-tree origin/main HEAD` | Clean (tree `98e2c3b`), no conflicts |
| Claude-mode demo_check and llm_smoke | **NOT run here** (no Anthropic key in this VM); a separate local step runs them |

## Previous findings, re-probed through `grounding.verify` (Rohan's long-conversation ledger; the demo ledger for #5)

| # | Probe | base | prev | now |
|---|---|---|---|---|
| 1 | 8 false lead-in negatives ("Thanks, HDFC ERGO is not your current insurer.", "From what I see, …", "From the record, you're not with HDFC ERGO.", "When I check your record, …", "Before you pay, note that …", "Once you pay, remember …", "Your premium was paid last year to Bajaj Allianz, …") | pass (wrong) | pass (wrong) | **all blocked** ✔ |
| 1 | True: "Once you pay SBI General, HDFC ERGO is no longer your current insurer.", "After the switch, you're no longer with HDFC ERGO." | pass | pass | **pass** ✔ |
| 1 | False positive form "Thanks, SBI General is your current insurer." | blocked | blocked | blocked ✔ |
| 2 | 5 word orders ("HDFC ERGO is not your insurer.", "… isn't your insurer right now.", "Currently, your insurer isn't HDFC ERGO.", "Your policy is not with HDFC ERGO.", "You've never been with HDFC ERGO.") | pass | pass | **all blocked** ✔ |
| 3 | 5 of 6 cashless asides (supports / just as / `(like X),` / works / lets you repair) | pass | pass | **blocked** ✔ |
| 3 | "SBI General, like HDFC ERGO, is in your dealer's cashless network." | pass | pass | still passes (low; see finding 1 below) |
| 3 | Controls: "Bajaj Allianz (like HDFC ERGO) is cashless…", "SBI General (unlike HDFC ERGO) is not cashless…", "SBI General is cheaper - HDFC ERGO is cashless…" | pass | pass | pass ✔ |
| 4 | True "New India sits at the bottom / is last / is at the bottom for claims paid." | pass | blocked | **pass** ✔ (false "SBI General is last on claims paid." etc. still blocked) |
| 5 | `{S} and not {H}`, `{S} over {H}` true; `99.5% and not 97.1%`, `99.5% over 97.1%` false | true blocked / false pass | same | **true pass, false blocked** ✔ |
| 5 | `{S} where HDFC ERGO pays {H}`, `{S} unlike HDFC ERGO's {H}` (true) | blocked | blocked | still blocked (low, pre-existing) |
| 5 | Taught joiners (`rather than`, `vs`) both ways | — | correct | correct ✔ |
| 6 | "SBI General is a steeper ₹560 than HDFC ERGO." | pass | pass | still passes (low, contrived, carried over) |
| 7 | True "If you renew with SBI General, your current insurer isn't HDFC ERGO any more." | blocked | blocked | still blocked (low, pre-existing) |

Nothing was added outside scope.

## Adversarial probes on the round-8 rules (≥ 3 per rule)

- **`no longer` + `_SWITCH_MOMENT` exemption**: these are now blocked: "HDFC ERGO is no longer your current insurer.", "Thanks, / From today, / When I look, / Before you pay, HDFC ERGO is no longer your current insurer.", "Your premium was paid to Bajaj Allianz, so HDFC ERGO is no longer …", "You're no longer with HDFC ERGO.", "As per the record, you're no longer with HDFC ERGO.". These true sentences pass: "When you pay SBI General, …", "Once the policy is issued, …", "As soon as you switch, you're no longer with HDFC ERGO.", "After you switch to SBI General, …", "Once you've paid SBI General, …". Some self-contradictory sentences still pass (finding 2 below). They also pass on base and prev, so this is not a loosening.
- **New negative word orders** (`your insurer`, `your policy is not with/from`, `never been with`): these false sentences are blocked: "Your insurer isn't HDFC ERGO.", "Your insurer is not HDFC ERGO.", "HDFC ERGO is not your own insurer.", "Your existing policy isn't from HDFC ERGO.", "You have never been insured with HDFC ERGO.", "HDFC ERGO is not your insurer today.", "Honestly, your policy is not with HDFC ERGO.", and the curly-apostrophe "You’ve never been with HDFC ERGO.". All 9 true controls pass, including "SBI General is not your insurer, HDFC ERGO is.", "Your insurer isn't Bajaj Allianz; it's HDFC ERGO.", "HDFC ERGO is not your insurer with the lowest premium." and "Your policy is not with SBI General yet.". "Your car isn't insured with HDFC ERGO." still passes (finding 3 below).
- **Cashless aside tail** (`supports|works|lets you …`, `just as`, `,` after `)`): these are blocked: "…, like HDFC ERGO, also works cashless…", "… lets you get cashless repairs…", "— just like HDFC ERGO — supports cashless…", "…, as with HDFC ERGO, works cashless…". These true controls pass: "Bajaj Allianz, like/just as HDFC ERGO, works/is cashless…", "Bajaj Allianz (like HDFC ERGO) lets you repair cashless…", "SBI General, unlike HDFC ERGO, is not cashless…", "SBI General (unlike HDFC ERGO), is not cashless…". Three still pass (finding 1 below).
- **Bottom/last on claims paid, now a ranking that is read**: false "SBI General is last on claims paid.", "HDFC ERGO sits at the bottom for claims paid.", "Bajaj Allianz is at the bottom on the share of claims paid." and "SBI General is last for claims settled." are blocked. True "New India is at the bottom on the share of claims paid." and "New India comes last on claims paid." pass.
- **`and not` / `over` run joiners on prices**: true "SBI General costs ₹14,948 and not ₹15,508 like HDFC ERGO." now passes (it was blocked on base). True "… charges ₹14,948 over HDFC ERGO's ₹15,508.", "HDFC ERGO is ₹15,508, ₹560 over SBI General's ₹14,948." and "… ₹14,948 against HDFC ERGO's ₹15,508." pass. False "SBI General costs ₹15,508 and not ₹14,948." and "HDFC ERGO charges ₹14,948 over SBI General's ₹15,508." are blocked.

## Findings

None block. The ones below are low, and none is a loosening versus base or the previous tip:

1. **RR-111 (low, pre-existing):** some cashless asides still pass. Each sentence below is false, and each passes on base and on prev too:
   - "SBI General, like HDFC ERGO, is in your dealer's cashless network." (carried over from round 9; not covered by gate8 tests)
   - "SBI General, just as HDFC ERGO, also is cashless at your dealer's workshop."
   - "SBI General (similar to HDFC ERGO) supports cashless claims at your dealer's workshop."
   - "SBI General, like HDFC ERGO, comes with cashless at your dealer's workshop."
2. **RR-120 (low, pre-existing, contrived):** the `no longer` exemption accepts a switch moment that names the current insurer itself. These pass, as on base and prev:
   - "Once you renew with HDFC ERGO, HDFC ERGO is no longer your current insurer."
   - "Once you choose HDFC ERGO, you're no longer with HDFC ERGO."
   - "After you pay HDFC ERGO, HDFC ERGO is no longer your insurer."

   "Once you pay, remember HDFC ERGO is no longer your current insurer." also passes; after a switch it is arguably true.
3. **RR-120 (low, pre-existing):** "Your car isn't insured with HDFC ERGO." passes on all three trees.
4. **Carried over, low, pre-existing:** previous findings 5 (`where X pays` / `unlike X's` runs block true sentences), 6 ("a steeper ₹560 than") and 7 ("If you renew with SBI General, your current insurer isn't HDFC ERGO any more." is blocked).

## Doc lines for the orchestrator

- Item 21 / known-issues candidate (low): a cashless aside with "is in your dealer's cashless network", "comes with", or "supports cashless claims" inside brackets can still state a false cashless claim. A switch moment that names the current insurer ("Once you renew with HDFC ERGO, HDFC ERGO is no longer …") is not read.
- Gate note: Claude-mode demo_check and llm_smoke were not run in the cloud gate (no key); the local step must run them before merge.
