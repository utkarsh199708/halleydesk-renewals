GATE FAILED

# Cloud gate: RR-132 console review nits (`rr-132-console-nits`), round 1

Checked out read-only at `origin/rr-132-console-nits` (8e95853). Diff judged: `git diff origin/main...HEAD` (merge base 0fc5910). No-key runs only (`env -u ANTHROPIC_API_KEY`). **Claude-mode demo_check and llm_smoke were NOT run here**; the separate local step runs them.

## Results

| # | Step | Result |
|---|------|--------|
| 1 | Diff scope (`--stat`) | 7 files: `app/api/console.py`, `app/audit.py`, `docs/KNOWN_ISSUES.md`, `tests/test_rr17_console_bulk.py`, `web/console.html`, `web/js/console-tools.js`, `web/js/console.js`. All are on the branch (all three non-merge commits are RR-132 work). No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*` or `scripts/demo_check.py`. See note A on `docs/KNOWN_ISSUES.md`. |
| 2 | Full no-key pytest (branch) | **4161 passed** in 115 s, 0 failed, 0 skipped. The real-Chrome ui_smoke tests ran and passed (Chrome renders in this VM). |
| 2b | `tests/test_hygiene.py` alone | 35 passed |
| 3 | Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | **15/15 passed**. Server stopped. |
| 4a | New tests on base (`git archive` of 0fc5910 plus the branch's test file) | 6 failed and 20 passed. The 6 new behaviour tests fail on base as they should: mixed-type sort, BOM, audit dealer filter, single poll/fold, sendBulk reload, CSV links. Two new tests also pass on base (see finding 4). |
| 4b | Adversarial HTTP probes (logged in, port 4651) | Audit CSV `dealer`: `DLR-014` gave 150 lines; `dlr-014`, `DLR-014' OR 1=1--` and `%00` gave header only (parameterised, no injection); 41 chars gave 422; `dealer`+`renewal_id` intersected; a repeated `dealer` took the last value. Book CSV: a bad sort gave 422; `order=DESC` gave 422; dealer+sort was honoured. Every CSV starts `EF BB BF`. All six book sorts and seven dealer sorts gave 200 in desc order. Summary with an unknown dealer gave zeroed money. See finding 3 on `dealer=`. |
| 4c | Real-browser probes (Playwright/Chromium, branch vs base) | Polling: in 10 s, 5× `/summary` and 5× `/renewals`, with no `/dealers` or 5 s duplicate. Good. The CSV links follow the dealer and sort. The dealer table sorts with `aria-sort`. **Focus loss** and **hidden selection sent**: see findings 1 and 2. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean, no conflicts (tree 2bae0ce). Main has moved in `app/audit.py`, `docs/KNOWN_ISSUES.md`, `web/console.html` and `web/js/console.js`. **The full no-key suite on the merged tree passed: 6474 passed.** |

## Findings

1. **Regression: the bulk table is rebuilt on every 2 s console poll, so keyboard focus is lost.** `console-tools.js` `onData` calls `renderBulk(lastBook)` on every `console:data` event. Nothing guards it: there is no "unchanged" check, and the base's "skip while a checkbox has focus" check is gone. `renderBulk` replaces `#bulk-head` and `#bulk-rows` on every poll (now every 2 s, down from 5 s). The same Chromium probe was run on both versions: focus a bulk checkbox, then wait 6 s.
   - Base: `activeElement` was still the INPUT in `#bulk-rows`.
   - Branch: `activeElement` was BODY.

   A keyboard or screen-reader user cannot tab through the table and tick rows. A mouse click that lands during a rebuild can also be lost. Fix direction: skip the redraw when the book and sort are unchanged (as `changed()` does in console.js), and keep the focus guard.
2. **Bug: after a dealer-filter change, rows picked under the old dealer stay picked but are hidden, and "Send reminders to selected" sends to them.** `picked` is never pruned to the rows on screen. Reproduced through the real UI:
   - Filter DLR-014 and tick "Sample Owner 40".
   - Switch to DLR-027. The table shows only DLR-027 rows, 0 boxes are ticked, and the counter still says "1 selected".
   - Click Send. The confirm says "Send the next reminder to 1 selected renewals?", and the POST went to the DLR-014 renewal. It was refused only because that renewal had hit its reminder cap.

   This behaviour comes from the dealer follow-through, because the base bulk table was unfiltered. It is an outward-facing action on owners the operator cannot see. Fix direction: drop picks that are not in the current book on each draw (or clear them on a dealer change), and add a test.
3. **Nit: `GET /api/console/audit.csv?dealer=` (empty) returns only the header.** `/renewals`, `/renewals.csv` and `/summary` treat an empty dealer as "all dealers" (`if dealer:` / `dealer or None`). `audit.list` checks `dealer is not None`, so `""` matches no dealer. The console UI never sends an empty value, but the API is inconsistent. Fix direction: `dealer or None` in `audit_csv`.
4. **Nit (tests):** `test_book_csv_respects_dealer_and_sort` and `test_summary_money_respects_the_dealer_filter` pass on base: they pin server behaviour that already existed. The JS follow-through of the money tiles and bulk table is covered only by source-string assertions (`count("query({ dealer: state.dealer })") >= 2`). No test covers findings 1 or 2.
5. **Nit:** `_sort_key` in `app/api/console.py` puts a constant `0` first in every tuple, so that element does nothing. The remaining tags rank them correctly, so behaviour is unaffected.

### Notes
- A. `docs/KNOWN_ISSUES.md` gains item 30, which says `pending_amount` includes expired and closed pay links. The change is on the branch, made in RR-132's own commit fe87005, so the writer's file list allows it. The orchestrator should confirm a KNOWN_ISSUES edit was wanted for this ticket. After merging with current main the item still reads correctly: there is no duplicate 30, and it comes after item 16.
- B. The formula-injection guard (`csv_cell`: `= + - @ \t \r` get an apostrophe) is unchanged from base and still applied. The BOM is the only CSV change.

## Doc lines for the orchestrator
- None to add while the gate is failed. If findings 1 and 2 are fixed, this KNOWN_ISSUES line is optional: "The console's bulk-reminder selection clears when the dealer filter changes."
