GATE PASSED

# Cloud gate: RR-129 renewed elsewhere (`rr-129-renewed-elsewhere`), round 2

Judged at `origin/rr-129-renewed-elsewhere` = 6717b05. It merges origin/main, and rr-79 is already on main, so the base is origin/main at 78f40b5.
Diff `origin/main...HEAD`: `app/dealer/credit.py` (+8/-4), `app/dealer/report.py` (+6/-2), NEW `tests/test_rr129_renewed_elsewhere.py` (+59).
The fix commit 5255abb touched only `app/dealer/report.py` (the `_w()` column-width helper) and the new test file. Both are in the writer's allowed list. The other new commits are merges from origin/main, not rebases.

## Results

| # | Check | Result |
|---|---|---|
| 1 | Files in diff vs allowed list | PASS. All three files are allowed: rr-79 dealer report and summary files, plus the new `tests/test_rr129_*.py`. No edit to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/**, scripts/* (incl. demo_check, *smoke*), app/ai/*, app/engine/*, web/*. Nothing outside scope was added. |
| F1 | Previous finding 1 (text report misaligned), original probe re-run | PASS. Owner taps `renewed_elsewhere` through the real engine, then the real `scripts/dealer_report.py --week 2026-11-23` (default text format) runs against that DB. Header and data lines are the same length, and every column's right edge lines up with its header. Output below. |
| 2a | Targeted suites: test_rr129, test_rr79_dealer_credit, test_rr130_dealer_hardening, test_engine (imported by the new test), test_hygiene | PASS. 172 passed. |
| 2b | Full no-key pytest | PASS. 4712 passed, 0 failed, 0 skipped, 177 s. The real-Chrome ui_smoke tests ran and passed in this VM. (Not strictly required in round 2, since the fix stayed inside the allowed files; run anyway.) |
| 2c | tests/test_hygiene.py | PASS (in 2a). |
| 3 | Simulated demo_check on 127.0.0.1:4651 (temp DB under /tmp, throwaway code) | PASS. 15/15 steps. Server stopped afterwards: no process left, port 4651 free. |
| 4a | New tests on base (`git archive origin/main` + branch test file) | PASS. All 5 fail on base: 3 with KeyError `renewed_elsewhere`, and 2 on assertions (the CSV header, and the text line length / last column). |
| 4b | New alignment test on the round-1 code (340d1c3) | PASS. `test_text_report_columns_line_up` fails there (`len(header) == len(data)`), and the other 4 pass. So the new test catches the original bug. |
| 4c | New tests on branch | PASS. 5/5. |
| 4d | Adversarial probes (scratch copy only, nothing added to the repo) | PASS. 7/7. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | PASS. Clean (tree ab0ea89), no conflicting files. |
| - | Claude-mode demo_check and llm_smoke | NOT RUN here (no Anthropic key in this VM). A separate local step runs them. |

### Finding 1 re-probe output (real script, real engine tap)
```
Weekly dealer summary, 2026-11-23 to 2026-11-29 (sample data)
Dealer        due  reminded   engaged   renewed    lapsed  renewed_elsewhere
DLR-027         2         0         1         0         1                  1
```
(engaged=1 is correct: the tap writes an `owner_replied` audit row.)

### Adversarial probes
- Text alignment (the finding's rule):
  1. Long dealer code (`DLR-0000000000027-XL`, 20 chars), 3-digit and 2-digit counts, and six dealers. Every row has the header's length and every column's right edge. PASS
  2. A week with no renewals (2026-01-05): every dealer row is zeros and stays aligned. The script exits 0. PASS
  3. Backward compatibility: the first five columns of the header and of every row are byte-identical to the old fixed `>8` layout. The CSV header is exactly the old seven columns followed by `"renewed_elsewhere"`. PASS
- Bucket / true-lapse rules (re-checked, unchanged since round 1):
  4. Engine tap before expiry (+3 days), then the clock moves 5 days past expiry: renewed_elsewhere=1, lapsed=0, due=1. PASS
  5. Past-expiry mix: sold, not_my_car, engaged, closed with NULL reason, `Renewed_Elsewhere` (wrong case), engaged with a stale `renewed_elsewhere` reason, issued, paid. Result: due=8, lapsed=6, renewed_elsewhere=0. PASS
  6. API via TestClient: the `" dlr-027 "` code normalises to DLR-027, the row's last key is `renewed_elsewhere`, and week `9999-12-31` gives 422. PASS

## Findings

None.

Observations (not findings):
- The new engine-path test imports `StubAssistant` and `tap` from `tests/test_engine.py`. It works, but it couples this test to that file's helpers. If test_engine.py's helpers are renamed, this test breaks.
- Earlier observations still stand. rr-79 has no dealer tiles in `web/`, so the API and the report are the only surfaces. No lapse-rate figure is computed. A renewed-elsewhere case counts in its due week even before expiry passes; this is intended and documented in the docstring.

## Doc lines for the orchestrator (writer may not touch docs/**)
In `docs/dealer-view.md`, weekly summary table, replace the `lapsed` row and add one row:
```
| lapsed | due in the week, expiry already passed, no policy issued, and not closed as renewed elsewhere (true lapses only; RR-129) |
| renewed_elsewhere | due in the week and closed by the owner as `renewed_elsewhere` (RR-129). Last column of the API row, the CSV and the text report, after the original columns; the text report widens only that column to fit its header |
```
