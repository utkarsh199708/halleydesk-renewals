GATE PASSED

# Cloud gate: RR-10 `rr-10-known-issues`, round 4 (re-gate)

Gated head: `65a154f` (Merge origin/main into rr-10-known-issues). Base `origin/main` = `c45c29d`, which is also the merge base.
No-key checks only. This VM has no Anthropic key, so the Claude-mode demo_check and llm_smoke were **not run here**. The orchestrator's separate local key step runs them.

## What changed since the last gate (`418b52a`, passed)

- `1aebf4c` and `65a154f`: plain merges of origin/main.
- `a90582d`: reads app sources as UTF-8 in `tests/eval/test_providers_guards.py`, for Windows CI.
  - This file is outside the writer's list.
  - The same fix then landed on main (`12d2d71`, PR #89), so the branch's net diff for this file against origin/main is **empty** (0 lines).
  - Justified, and it adds nothing outside scope to the merge.
- The RR-10 files (`app/ai/simulated.py`, `tests/test_rr10_*.py`, `tests/golden/offscript_trust.json`) are byte-identical to the round-4 head.

## Results

| Check | Result |
|---|---|
| Previous findings | The block was empty in the gate prompt. The last gate report (r4) had no blocking findings. Its only carry-over was the key step (Claude-mode demo_check and llm_smoke), which can't be reproduced here: no key. |
| `git diff origin/main...HEAD --stat` | 4 files: `app/ai/simulated.py` (+50), `tests/test_rr10_simulated_plain.py` (new, 212), `tests/test_rr10_payment_handoff.py` (new, 52), `tests/golden/offscript_trust.json` (−3) |
| Files outside the writer's list | `tests/golden/offscript_trust.json`. It drops `model_only: ["must_mention"]`, so simulated mode must now mention "20%" too. That is an existing pin of the old behaviour, and the change makes the check stricter. Accepted in rounds 1–4. `tests/eval/test_providers_guards.py`: net zero against main (see above). |
| Edits to test_hygiene.py, hygiene_hashes.json, docs/demo-script.md, docs/KNOWN_ISSUES.md, scripts/*smoke*, scripts/demo_check.py | None |
| Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`) | **6891 passed**, 0 failed, 0 errors, in 313 s. The real-Chrome ui_smoke tests ran and passed. |
| Separate run: `tests/test_hygiene.py`, `tests/test_rr10_simulated_plain.py`, `tests/test_rr10_payment_handoff.py`, `tests/eval/test_providers_guards.py` | 82 passed |
| Simulated demo_check (127.0.0.1:4651, temp DB under /tmp, throwaway access code) | **15/15 passed** in 0.6 s. Server stopped afterwards: no run.py process left, nothing listening on 4651. |
| New tests on a `git archive origin/main` copy | 23 failed, 11 passed, the same as round 4. The 11 that pass on base are guard tests by design: unclear text is still a miss, out-of-scope questions, cover-valid and add-on-end questions, and the regression pin for the already-fixed payment-during-handoff item. |
| Adversarial probes | 25 inputs × 2 states (`quotes_shown`, `payment_pending`) = 50 runs, over the real HTTP phone path with the simulated assistant. They covered the six rules (CLAIM_HOW, POLICY_END, POLICY_WHEN, NCB, MY_PREMIUM, yes/no term) plus guards. No state change, no new payment, no wrong handoff, no figure-check fallback. Unclear text ("blorp zzz qqq", "is it?", "when?") is still a miss. "what is my premium? stop messaging me" still opts out. "I had an accident, need claim now" and "how do I claim? I want to talk to a person" still hand over. In payment_pending, price questions keep the pay link and do not reopen the card. |
| Merge readiness `git merge-tree --write-tree origin/main HEAD` | Clean (tree `bb5cbce`), no conflicting files |
| Out-of-scope additions | None in the net diff |

## Findings

None blocking or should-fix.

Nits and observations (no change needed for this ticket):
1. **nit (carried over from round 3, still present):** POLICY_END still matches a few questions that are not about the policy ending. Each one gets the end-date and lapse reply:
   - "When does my insurance claim end?"
   - "when will the policy renewal offer end"

   The reply is factual and nothing changes, so the impact is low.
2. **observation:** "मेरी पॉलिसी कब खत्म होगी?" (Devanagari: "when will my policy end?") is still a miss. The new rules are English-only; Hindi coverage is out of scope here.
3. **observation:** The `test_providers_guards.py` UTF-8 commit (`a90582d`) touched a file outside the list. It is now identical to main, so nothing carries into the merge.

## Doc changes for the orchestrator (docs/KNOWN_ISSUES.md, not edited here)

- **Item 12** (simulated "didn't follow" on plain questions): mark it closed by RR-10, `tests/test_rr10_simulated_plain.py`. Unclear text is still a miss, and two misses in a row still hand over.
- **Items already fixed on main:** mark them fixed if that isn't done yet:
  - the payment event while a person holds the chat (rr-24-payment-handoff),
  - the phone keeping the old chat after a reset (rr-24-reset-chat),
  - the timing strip jump (rr-24-timing-strip),
  - never-offered taps (RR-14 and the review fixes).
- **Item 20** (restarting an expired pay link): unchanged by recorded decision (PRD review decision 11). The RR-13 re-pricing covers the "expired hold restart" item.
- **Before merge:** the local key step must run Claude-mode demo_check (15/15) and llm_smoke (PASS). They were not run here because there is no key.
