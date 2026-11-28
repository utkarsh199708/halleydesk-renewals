GATE PASSED

# Cloud gate: RR-10 `rr-10-known-issues`, round 4

Gated head: `418b52a` (Merge origin/main into rr-10-known-issues), base `origin/main` = `a49633d`.
No-key checks only. `HALLEY_ANTHROPIC_API_KEY` is **not set** in this VM, so the Claude-mode demo_check and
llm_smoke were **not run here**. The orchestrator's separate local key step must run them; this pass covers only the no-key checks.

## Results

| Check | Result |
|---|---|
| Prior finding 1 (key step: Claude-mode demo_check 15/15, llm_smoke PASS) | **Not reproducible here** (no key in VM). Left for the local key step. The only commit after the round-2 fix (`f8de9f0`) is `418b52a`, a plain merge of origin/main. It touches no RR-10 file. |
| Diff vs origin/main (`--stat`) | 4 files: `app/ai/simulated.py` (+50), `tests/test_rr10_simulated_plain.py` (new), `tests/test_rr10_payment_handoff.py` (new), `tests/golden/offscript_trust.json` (-3) |
| Files outside the writer's list | `tests/golden/offscript_trust.json`. Justified as an "existing test pinning the old behaviour": it removes `model_only: ["must_mention"]` from the case "kya mera NCB chala gaya?", so "20%" is now required in simulated mode too. That makes the check stricter, not weaker. |
| Edits to test_hygiene.py, hygiene_hashes.json, docs/demo-script.md, scripts/*smoke*, scripts/demo_check.py, docs/KNOWN_ISSUES.md | None |
| Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`) | **6888 passed** in 308 s, 0 failed, 0 errors (real-Chrome ui_smoke tests included, all passed) |
| tests/test_hygiene.py, plus both new RR-10 test files, on their own | 69 passed |
| Simulated demo_check (port 4651, temp DB, throwaway access code) | **15/15 passed** in 0.6 s. Server stopped afterwards and port confirmed closed. |
| New tests on a `git archive origin/main` copy | 23 failed, 11 passed. Each of the 11 passes on base by design: 10 guard tests (unclear text still a miss and a second miss hands over, out-of-scope questions, cover-valid / add-on-end questions not read as the policy end) and the regression test for the already-fixed payment-while-a-person-holds-the-chat item. Every test of the new behaviour fails on base and passes on the branch. |
| Adversarial probes (19, real HTTP phone path, simulated assistant) | No state change, no wrong handoff, no payment created, no figure-check fallback. Opt-out still wins ("what is my premium? stop messaging me" opts out). A real accident claim still hands over. In payment_pending, "What is my premium?" keeps the pay link and does not reopen the card. In issued state, the questions get the issued-policy status. |
| Merge-readiness (`git merge-tree --write-tree origin/main HEAD`) | Clean (tree `e9f9a21`), no conflicting files |

## Findings

(none blocking)

Observations, not findings (no change needed for this ticket):
- "How much will my premium go up if I claim?" gets the price card. The card does carry the NCB line, but saying a person can answer would be a closer reply.
- "Can I remove roadside assistance?" gets the roadside note and its price, not a pointer to changing cover. It was a miss before, and nothing changes.
- "when does the policy of my other car end" gets this car's end date. The record holds only one car.

## Doc changes for the orchestrator
- docs/KNOWN_ISSUES.md item 12 (simulated "didn't follow" on plain questions): mark it closed by RR-10, `tests/test_rr10_simulated_plain.py`. The other five items were already fixed on main, as listed in that file's docstring.
- Before merge, the local key step must re-run Claude-mode demo_check (15/15, Claude mode healthy) and llm_smoke (PASS). That was prior finding 1, and it could not be checked here.
