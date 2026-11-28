GATE PASSED

# Cloud gate: RR-132 fix branch `rr-fix-132-console-nits` (PR #64 stack), round 1

Diff judged: `git diff origin/rr-132-console-nits...origin/rr-fix-132-console-nits` (head `bea0edd`). Two files, +91 lines:
`web/js/console-tools.js` (new `prunePicked`, `bulkRedrawNeeded`, `drawnKey` reset after a bulk send) and NEW `tests/test_rr132_bulk_selection.py`.

## Results

| # | Check | Result |
|---|-------|--------|
| 1 | Files changed vs allowed list | PASS. Only `web/js/console-tools.js` (allowed) and new `tests/test_rr132_bulk_selection.py` (allowed pattern). No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `docs/KNOWN_ISSUES.md`, `scripts/*smoke*` or `scripts/demo_check.py`. |
| 2a | Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`) | PASS. 4164 passed, 0 failed, 0 skipped, in 99 s. The real-Chrome ui_smoke tests ran here; none were skipped. |
| 2b | `tests/test_hygiene.py` on its own | PASS. 35 passed. |
| 3 | Simulated demo_check (port 4651, 127.0.0.1, temp DB, throwaway code) | PASS. 15/15 steps passed. I stopped the server afterwards: `run.py` hands off to a `python -m app` child, I stopped that child too, and `/healthz` stopped answering. |
| 4a | New tests fail on the base (`git archive origin/rr-132-console-nits` plus the new test file) | PASS. 3 of 3 tests fail on the base and pass on the branch. |
| 4b | Adversarial checks in real Chromium against the live server (Playwright, logged in through `/login`) | PASS. Details below. |
| 5 | `git merge-tree --write-tree origin/main HEAD` (main at `c45c29d`) | PASS. Clean, tree `d020fe39`, no conflicting files. |
| - | Claude-mode demo_check and llm_smoke | NOT RUN. No Anthropic key exists in this VM. The orchestrator's separate local key step runs them. |

### 4b adversarial results (real browser, real HTTP)

Prune rule: picks for rows that are no longer shown are dropped.
- I picked 2 rows of dealer DLR-014 in the All view, then switched the filter to DLR-027. Result: "0 selected", Send is disabled, no box is checked, and every row is DLR-027. PASS
- I picked one DLR-027 row and one DLR-014 row, then switched to DLR-027. Result: "1 selected". Only the DLR-027 owner stays checked. PASS
- I picked a DLR-014 row and kept focus on its checkbox, then changed the dealer through a JS `change` event. The hidden pick was still pruned, and the table redrew despite the focus. PASS
- Switching back to All keeps the picks for rows that are still visible. PASS

No-rebuild rule: the table is not redrawn when nothing changed, or while a bulk checkbox has focus.
- I focused a checkbox across about 2 polls (5 s) with no change in the data. The same element stays connected and keeps focus. PASS
- I sent a reminder through the API while a checkbox had focus. The table did not rebuild: focus was kept and the cell still showed the old count "3". After I moved focus to the Send button, the next poll redrew the table with "4". PASS
- After a bulk send of 2 picks: the result line shows "Sent 0, refused 2" with a reason for each row, the counter reads "0 selected", and no box is left checked after the refresh. PASS

Single poll (parent work, rechecked):
- Over 10 s, `/api/console/summary` was fetched 5 times and `/api/console/renewals` 5 times. That is one fetch per 2 s console poll, with no second 5 s poller. PASS

CSV (parent work, rechecked):
- With dealer DLR-027 and an Owner sort, the links read `renewals.csv?dealer=DLR-027&sort=owner_name&order=asc` and `audit.csv?dealer=DLR-027`. PASS
- Both CSV files start with the UTF-8 BOM `ef bb bf`. A phone cell starting with `+` is exported as `'+91 …` (formula guard). PASS
- `audit.csv?dealer=` with a SQL-injection string, or with an unknown dealer, returns the header only. A 41-character dealer returns 422. `renewals.csv?sort=__class__` returns 422. PASS
- No page errors were logged during the browser run.

## Findings

None of these are blocking or should-fix.

1. Nit, introduced by this diff, in `web/js/console-tools.js` `bulkRedrawNeeded`. Now that unchanged polls skip the redraw, the header "select first rows" checkbox no longer catches up with single-row edits. Seen in the browser: I ticked select-all, then unticked one row. After further polls the header box was still checked while the counter read "24 selected". Before this diff, the next poll rebuilt the header and corrected it. A fix would be to set `all.checked` again inside `updateCount()`, or to keep a reference to the header box and refresh it there.
2. Observation, introduced by this diff. After a bulk send, `picked` is cleared and `drawnKey` is reset. But if a bulk checkbox has focus when the next data arrives, `bulkRedrawNeeded` still defers the redraw. The boxes then show stale ticks next to "0 selected" until focus leaves. This was not seen in the normal flow, where focus sits on the Send button. It is low impact, because a send can only reach the rows that are actually picked.
3. Observation, parent branch, outside this diff. `audit.csv?dealer=` with an empty value returns the header only, while `renewals.csv?dealer=` returns the whole book. The UI never sends an empty dealer, so users are not affected.
4. Observation about the tests. `test_render_bulk_prunes_before_counting_and_sending` only checks the order of the source text, so it says nothing about behaviour. The other two new tests run the real functions under node, and the browser checks above confirm the behaviour.

## Doc lines for the orchestrator

None required.
