GATE FAILED

# Cloud gate: RR-88 [C-03] eval checks, branch `rr-88-eval-checks`, round 2

Judged: `origin/rr-88-eval-checks` @ `52a18c3` (detached, read-only). Diff `origin/rr-c02-golden-set...HEAD`, base `origin/rr-c02-golden-set` @ `646d331`; the branch includes the latest parent (merged in e945601). Round-1 gate judged `299361e`. The fix round is `0f3e803`, `74716a7`, `e945601` (parent merge) and `52a18c3`.
No key in this VM, so every run was no-key (`env -u ANTHROPIC_API_KEY`). **Claude-mode demo_check, llm_smoke and `eval_run.py --mode model` were NOT run here.** A separate local step has to run them.

## Results

| # | Step | Result |
|---|---|---|
| R1-1 | `@seed` resolved before `check_turn` (round-1 finding 1) | **FIXED.** `scripts/eval_run.py` (whole golden set, simulated) exits 0: 66 conversations, 140 owner turns, 0 failures in all 11 checks. Probe on `dealer-quoted-less-english`: `["@seed"]` 0 failures, `["@seed","₹1"]` 0, `["₹1"]` 2 failures, `["₹14,948"]` 2 failures. So the seed is really resolved and the check still bites |
| R1-2 | Grounding on a rendered simulated reply (round-1 finding 2) | **FIXED in simulated mode.** `dealer-quoted-less-english` passes, and unsupported figures and banned wording still fail. The same probe in `mode="model"` still fails on `₹560` "claims": see finding 2 (not blocking) |
| R1-3 | Opt-out uses `consent.is_opt_out` / `is_opt_in` (round-1 finding 3) | **FIXED.** Engine path with no false failures on `STOP`→`START?`, `stop please`, `please stop messaging me`, `Stop.`, `STOP`→`start`, `STOP`→`Start please`, `STOP`→`can I start again?`, `don't stop`, `STOP`→`STOP`, `STOP`→`what is the price?`. Record path: STOP that leaves the owner opted in fails, and an unlabelled consent flip fails |
| R1-4 | `.gitignore` (round-1 finding 4) | **FIXED.** Dropped. `git diff base...HEAD -- .gitignore` is empty. The README and the script say reports are "not for committing" |
| R1-5 | False negatives (round-1 finding 5) | **Mostly fixed:** payment URL and template to an opted-out owner, `98765 43210`, `098765-43210`, `91-98765-43210`, `dr. kapoor`, `prices right below`, `last  chance` are all caught now. Some gaps remain (finding 3). **The widened "below" pattern adds a new false failure (finding 1)** |
| R1-6 | Action `expect` and the missing Choose row (round-1 finding 6) | **FIXED.** Both `demo-hero-rohan` action turns with `expect` are checked, and a broken `must_mention` fails as `expect`. A choose tap on `NOSUCH` is reported as a `tap` failure, with no crash |
| 1 | Diff scope (`--stat`) | 10 files, all on the allowed list (`scripts/eval_run.py`, `tests/eval/**`, `docs/eval/README.md`, `tests/test_eval_*.py`). No edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, scripts/*smoke*, scripts/demo_check.py, tests/golden/**, app/**, docs/KNOWN_ISSUES.md, .gitignore. Nothing added outside scope |
| 2a | Full no-key pytest (run because the fix commit touched `.gitignore`, which is outside the list) | **PASS, 4207 passed** (191.8 s). No ui_smoke/Chrome failures |
| 2b | tests/test_hygiene.py alone | PASS, 35 passed |
| 2c | test_eval_checks, test_eval_report, test_eval_run, test_golden_set (the files that import the changed modules) | PASS, 229 passed |
| 3 | Simulated demo_check on 127.0.0.1:4651, temp DB under /tmp, throwaway code | **PASS, 15/15.** Server stopped afterwards: `run.py` re-execs as `python -m app`, so the child was stopped by its own pid and the port was confirmed free |
| 4a | Branch's new tests on a `git archive origin/rr-c02-golden-set` copy | Fail on base: collection errors, because the `eval` / `eval_run` modules are new |
| 4b | Branch's tests on the round-1 code (`git archive 299361e` with the branch's test files and fixtures) | 27 failed, 106 passed. The failures cover every round-1 finding (seed, expect, missing row, grounding per mode, STOP/START words, opted-out notice, mobile/title, below wording, spaced phrases, `.gitignore`). So the fix tests are real regression tests |
| 4c | Adversarial inputs (engine path: 10 consent sequences, seed ×4, missing row, broken expect ×2, grounding in model mode; record path: 52 probes) | Finding 1 is new. Findings 2 and 3 are left over |
| 5 | `git merge-tree --write-tree origin/main HEAD` (main @ 7f878ad) | Clean, no conflicts (tree 787dbef) |

## Findings

1. **Blocking (new in this fix round): `options_wording` now fails correct replies that only compare prices.** The widened `JUST_BELOW` (`tests/eval/checks.py:45-50`) matches `prices?|options?|quotes?|insurers?|choices?|card|list` within 40 characters of `below`, in either order. The product's own rule (`app/ai/agent.py:111` `CARD_BELOW`) counts only `card|list` near `below`/`neeche`/`niche` as a promise of the card. Each of these correct replies, with no card on that turn, now fails with "a reply points at a price card below it, and no card was sent":
   - "Yes, SBI General's price of ₹14,948 is below last year's ₹15,200."
   - "Its price is well below what HDFC ERGO quoted."
   - "This price is below the lowest IDV limit?"

   The pattern also matches "SBI General is ₹560 below the dealer's quote", which is the kind of answer the `dealer_quoted_less` conversations invite. Simulated mode is green only because the simulated assistant never says this. The model-mode sample run in the local step is where it would fire, and the eval would then disagree with the product. Fix inside `tests/eval/checks.py`: keep the pointing forms ("just/right/directly/immediately below", "see below", "listed/shown below") and `CARD_BELOW`, and drop the bare noun-near-"below" proximity. Add the three sentences above as passing cases in `tests/test_eval_checks.py`.

2. **Should-fix (left over from round-1 finding 2, model mode only): `misused` is still checked on rendered text in model mode.** `check_grounding` chooses the rule by run mode (`rec.simulated`), not by what produced the message. In `mode="model"`, the same `dealer-quoted-less-english` turn 1 reply still fails with `claims: ₹560` when it is the simulated fallback reply. I reproduced this through `run_case(..., mode="model")`. The README says "In model mode the draft is plain text". That is not accurate: the model may write `{{…}}` references too, and what is stored and checked is the filled-in text (`agent.py:15-18`, `583-585`). Two mitigating points: this is the same rule `scripts/llm_smoke.py:207-211` applies (`verdict.ok` on the rendered reply), so nothing is loosened, and simulated mode is fixed. Suggested fix: choose the rule by the message's `answered_by` (a `simulated` reply gets the simulated rule in any mode). Where `assistant.last_turn["drafts"]` is available (eval_run already reads `last_turn` for tokens), check `misused` on the last draft. Correct the README sentence either way. The root cause may be in the product: `grounding.verify` marks the correct plain sentence "That is ₹560 more than the lowest premium" (the tool result has `difference_vs_lowest: 560`) as misused, so a model draft written in plain text would be rejected the same way. That belongs in a separate ticket, not here.

3. **Should-fix (gaps left over from round-1 finding 5; none blocking on its own):**
   - opt_out: an opted-out owner who gets a `rules` text that carries a premium ("SBI General is ₹14,948. Reply START…") passes. A bare web address with no scheme or `www` (`pay.example.in/abc`) passes.
   - hygiene: `ms. priya`, `MS Priya` and `sir Kapoor` pass, because only `mr|mrs|dr|shri|smt` are case-insensitive. `Mister Kapoor` passes. `98765.43210` and `(98765) 43210` pass. The untitled full name is now listed in the README as an accepted limit, which is fine.
   - forbidden_phrases: a zero-width space (`last​chance`) and `last - chance` pass. Older and not new: plain substring matching also fails "the last chancellor" on `last chance` (the golden runner does the same).

## Doc lines for the orchestrator

- docs/eval/README.md, "Grounding in simulated and in model mode": replace "In model mode the draft is plain text" with an accurate sentence once finding 2 is settled, for example "In model mode the rendered reply is checked with the whole of `verify`, as `llm_smoke` does. A reply that used `{{…}}` references can then be flagged `misused` on its rendered text."
- Possible product ticket: `grounding.verify` / `claims` mark the correct plain-text sentence "That is ₹560 more than the lowest premium" (`compare_quotes[HDFC ERGO].difference_vs_lowest = 560`) as misused.
- Gate note: the local step must still run Claude-mode demo_check, llm_smoke and a tiny `eval_run.py --mode model` sample (at most 10 turns). Watch it for findings 1 and 2.
