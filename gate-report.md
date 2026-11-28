GATE FAILED

# Gate RR-13 re-pricing at hold end (`rr-13-reprice-hold`), round 2

Judged at `origin/rr-13-reprice-hold` = `0d155a9` against base `origin/main` = `7f878ad`. The fix round added two commits: `8b6a9bf` (tests first) and `0d155a9` (fixes).

Not run here: no Anthropic key exists in this VM, so the Claude-mode demo_check and llm_smoke were not run. A separate local step runs them. Every suite below ran with `env -u ANTHROPIC_API_KEY`.

**The one blocking item is scope, not behaviour.** The fix edits `app/engine/state.py`, which is outside the writer's file list. The commit says the orchestrator approved it, but I cannot check that from here. If the orchestrator confirms the approval, this finding clears with no code change, and every other check in this report passed.

## Results

| Step | Result |
|---|---|
| 1. Diff scope (`git diff origin/main...HEAD --stat`, 13 files) | **Finding 1**: `app/engine/state.py` is outside the "may change" list. It was edited in the fix commit `0d155a9` (+3 lines: the `("payment_pending", "reprice") -> "quotes_shown"` row, owner only, audited as `choice_cleared`). `tests/test_state.py` was changed to match. The other edited existing tests (`tests/test_review_fixes.py`, `tests/test_verify_fixes.py`, and the RR-13 test files) pinned the old expired-link answer, "Talk to a person". The writer was allowed to edit tests like those, and none was weakened (see step 4). Nothing changed in `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `docs/KNOWN_ISSUES.md`, `app/ai/*`, `web/**`, or the do-not-touch engine files. |
| Previous finding 1 (two new quote sets for one ended hold) | **Fixed.** The original probe over HTTP with the simulated assistant: after `see_options`, set the clock to the hold end and type "show me the prices". Result: `SET 1 valid_until 2026-12-02 repriced_from None`, `SET 2 2026-12-09 repriced_from 1`. There are exactly 2 sets. The audit shows `tool_called get_quotes`, then `quotes_shown {quote_set_id: 2, repriced_from: 1}`. The card rows are all `choose:q-2-*`, and the card carries the old/new line. |
| Previous finding 1, the live-Claude shape (reproduced without a key) | **Fixed.** I called `ToolBox.compare_quotes` at the hold end, typed "how much is SBI General now?", then tapped View policy details. There are 2 sets (set 2 has `repriced_from 1`). The assistant's figure (₹14,948) and every card row come from set 2. |
| Previous finding 2 (mixed languages on the Hinglish re-priced card) | **Fixed.** The original probe over HTTP with `language="hinglish"`: the note now reads "10:00 am on 2 Dec 2026 tak ke prices ab held nahi hain, isliye maine aaj ke liye renewal ka price phir se nikala hai. HDFC ERGO, aapka current insurer, aaj ₹15,508 hai, pehle jitna hi." None of the English phrases appear. The expired-link line and the restart card are Hinglish too: "SBI General ke liye ₹14,948 ka payment link expire ho gaya hai ... Options dekhein dabayein." |
| Observation a (`confirm_pay` read the clock twice) | **Fixed.** `ValueError` is now caught, and the fixed line is sent only when the hold has really ended; any other error is raised again. The writer's test patches `_expired` to lose the race: it gets the fixed line, creates no payment, and leaves the state at `insurer_chosen`. My probe at the exact end of the hold, tapping confirm twice, got the fixed line both times with 0 payments. |
| Observation b (the restart was dormant) | **Switched on**, through the `state.py` edit in finding 1. |
| 2. Full no-key pytest | **3121 passed, 0 failed, 0 skipped** (90 s). The real-Chrome ui_smoke tests ran and passed as part of that count. |
| 2b. `tests/test_hygiene.py` on its own | **35 passed.** The new Hinglish strings clear the word-list scan. |
| Touched and dependent tests (`test_rr13_gate/reprice/pay_hold`, `test_state`, `test_review_fixes`, `test_verify_fixes`) | **357 passed.** |
| 3. Simulated demo_check (127.0.0.1:4651, temp DB, throwaway access code) | **15/15 passed.** The server was stopped afterwards. |
| 4a. New tests fail on the base code | On a `git archive origin/main` copy, all 3 `tests/test_rr13_*.py` files fail at collection, because `app.engine.reprice` does not exist there. On a `git archive ec921ce` copy (the round-1 head), `tests/test_rr13_gate.py` gives 9 failed and 2 passed. The 2 that pass guard against over-reuse (a successor with other inputs, an expired successor) and are meant to pass before the fix too. On the branch, all pass. |
| 4b. The edits to existing tests | These are behaviour updates, not weakening. The expected text changes to "View policy details", and the button list becomes `["see_options","talk_to_person"]`. `see_options` was removed from the "nothing moves" loop because it now restarts, and that path has its own tests. The row-absent behaviour is still pinned by `monkeypatch.delitem`. |
| 4c. Adversarial probes (HTTP or engine path, clock fixed) | **All passed.** Details below. |
| 5. Merge-readiness (`git merge-tree --write-tree origin/main HEAD`) | **Clean**: tree `e514280`, no conflicting files. |

Adversarial probes, by rule:

- **Rule: one new set per ended hold, with successor reuse.**
  - Typing two price requests 1 s after the end, then tapping `see_options` and `compare`, gives 2 sets.
  - At 1 s before the end, a typed request plus `see_options` gives 1 set.
  - When the successor's own hold has also ended, the tap gives a third set (`repriced_from 1`), and the card rows come only from set 3.
  - A held set of another renewal is never used: A's rows come from its own new set (`repriced_from` A's first set).
- **Rule: taps on an expired or old row are refused.**
  - A tap on the old `q-1` row after re-pricing gets the fixed line, and the state stays `quotes_shown`.
  - After a restart, a tap on the old row gets the fixed line, while the new `q-2` row leads to a new link.
  - Confirm at the exact end of the hold, tapped twice, gets the fixed line both times with 0 payments.
- **Rule: a pay link of an ended hold stays refused.**
  - The page returns 200 before the end and 410 at the end ("tap View policy details in the chat").
  - After a restart, the old link still returns 410, and so does `/submit` on it.
  - A second link at the new price returns 200, while the old link still returns 410.
  - Tapping `see_options` 1 s before the link ends does not restart: the state stays `payment_pending`, there is 1 set, and the reply is "already open".
- **Rule: the `reprice` event is owner only.**
  - `state.transition(..., "reprice", actor)` raises `IllegalTransition` for `system`, `operator`, `simulated_assistant` and `payment_provider`.
- **Rule: Hinglish (FR-26).**
  - The re-priced card, the expired-link line and the restart card are all Hinglish.
  - The writer's test checks that every key exists in both languages with the same placeholders.

## Findings

1. **An out-of-scope file was edited: `app/engine/state.py`.** The writer's list does not include `app/engine/state.py`, and the round-1 gate called it "not owned by this branch". The fix commit `0d155a9` adds the `("payment_pending", "reprice") -> "quotes_shown"` row (with `ACTORS_FOR["reprice"] = ("owner",)` and `AUDIT_FOR["reprice"] = ("choice_cleared", ("payment_id",))`). It also changes `tests/test_state.py` so that the table no longer matches the PRD table exactly, with this row as the second allowed extra. The commit message and the test docstrings say "approved by the orchestrator", but nothing in the repo records that.
   - The change itself is correct: owner only, audited, tested, and the full suite is green. It also changes owner-facing behaviour. An expired payment link now offers View policy details, which re-prices, instead of "Talk to a person", both in the chat and on the pay page.
   - **To clear it, the orchestrator confirms the approval.** No code change is needed, and the gate otherwise passes. If the change was not approved, the writer reverts the `state.py` and `test_state.py` hunks and restores the row-patched tests from `ec921ce`, which leaves the restart dormant as it was in round 1.

Not blocking:

- a. **The assistant's own words have no old/new figure.** On a plain price question after the hold has ended, the assistant's tools (`get_quotes`, `compare_quotes`) now land on the linked set 2 (`repriced_from` is recorded). However, the tool results do not include the earlier figure. If the model answers in text without sending a card, the owner hears today's price with no old/new comparison. The next prices card (from View policy details) does carry the old/new line. Fixing this needs the `app/ai` tool hook, which is off limits here and is the follow-up the writer described.

## Doc lines for the orchestrator

- `docs/KNOWN_ISSUES.md` item 20 (the owner cannot restart from the chat after a hold ends) is resolved by this branch once merged, provided the `state.py` row is approved. I did not edit it.
- PRD state table: add `payment_pending --reprice (owner)--> quotes_shown`, audited as `choice_cleared` (FR-14). PRD 4.9 text for an expired payment link: "Tap View policy details for today's prices", with a person as the second button.
- Follow-up, out of scope here: `app/ai` tools should surface `repriced_from` and the earlier figure, so a typed answer after a hold ends states the old figure and the new one. Separately, `rr-74-hindi` will need a `hi` table in `app/engine/cards_reprice.STRINGS`.
