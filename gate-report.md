GATE FAILED

# Cloud gate: RR-129 renewed elsewhere (`rr-129-renewed-elsewhere`), round 1

Judged at `origin/rr-129-renewed-elsewhere` = 340d1c3 (it merges origin/main; rr-79 is already on main, so the base is origin/main at b9be754).
Diff `origin/main...HEAD`: `app/dealer/credit.py` (+8/-4), NEW `tests/test_rr129_renewed_elsewhere.py` (+39).

## Results

| # | Check | Result |
|---|---|---|
| 1 | Files in diff vs allowed list | PASS. Both files are allowed (`app/dealer/credit.py` is an rr-79 dealer file; new `tests/test_rr129_*.py`). No edit to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, scripts/*smoke*, scripts/demo_check.py, docs/**, app/ai/*, app/engine/*. |
| 2a | Full no-key pytest (`env -u ANTHROPIC_API_KEY ... pytest -q`) | PASS. 4039 passed, 0 failed, 0 skipped, 129 s. The real-Chrome ui_smoke tests ran and passed in this VM. |
| 2b | tests/test_hygiene.py alone | PASS. 35 passed |
| 3 | Simulated demo_check on 127.0.0.1:4651 (temp DB, throwaway code) | PASS. 15/15 steps. Server stopped afterwards; port 4651 confirmed free. |
| 4a | New tests fail on base (`git archive origin/main` + the branch's test file) | PASS. All 3 fail on base (2 with KeyError `renewed_elsewhere`, 1 on the CSV header assertion), and all 3 pass on the branch. |
| 4b | Adversarial probes (engine tap path + TestClient API, plus real HTTP on the demo server) | 4 of 5 probe groups PASS. 1 FAIL: text report alignment (finding 1). |
| 5 | `git merge-tree --write-tree origin/main HEAD` | PASS. Clean (tree 3409f5e), no conflicting files. |
| - | Claude-mode demo_check and llm_smoke | NOT RUN here (no Anthropic key in this VM). A separate local step runs them. |

### Adversarial probes run (in a scratch copy of the branch; nothing was added to the repo)
- Rule "renewed_elsewhere is its own bucket":
  1. Real engine path: reminder, then the owner taps `renewed_elsewhere` (expiry in 3 days), then `GET /api/dealer/weekly`: renewed_elsewhere=1, lapsed=0, due=1. After moving the clock 5 days past the expiry: still renewed_elsewhere=1 and lapsed=0. PASS
  2. Real engine path, expiry already passed (-1 day), owner taps `renewed_elsewhere`: closed, counted renewed_elsewhere=1 and lapsed=0. PASS
  3. Dealer code `" dlr-027 "` is normalised into DLR-027. A renewed-elsewhere case with expiry outside the week is not counted. PASS
- Rule "lapse rate counts true lapses only":
  4. Past-expiry mix in one dealer: sold, not_my_car, engaged, closed with NULL reason, closed with `Renewed_Elsewhere` (wrong case), and engaged with a stale `closed_reason=renewed_elsewhere` all count as lapsed. issued and paid do not. Result due=8, lapsed=6, renewed_elsewhere=0, and lapsed + renewed_elsewhere <= due. PASS. (The only writer of closed_reason is `state.transition` with the fixed CLOSE_REASONS, so the exact-match check is safe.)
- Rule "report format backward compatible":
  5. The API row keeps its old key order with the new key last. The CSV header is the old seven columns then `"renewed_elsewhere"`. `scripts/dealer_report.py --format csv` against a real DB exits 0 with the new last column. PASS. The **text** report is misaligned. FAIL, see finding 1.
- Real HTTP on the demo server (4651): without the code you get 401. With the code: `/api/dealer/weekly?week=2026-11-23` returns `renewed_elsewhere` for every dealer, an injection-shaped `week` gives 422, and `9999-12-31` gives 422. PASS

## Findings

1. **Minor: the text report's new column is misaligned** (`app/dealer/report.py` `to_text`, not changed by the branch, but the branch adds the column it breaks). `to_text` pads every column to a fixed `>8`. `renewed_elsewhere` is 17 characters, so its header overflows and the values stay 8 wide. The header line is 76 characters and each data line is 67, so the new column's numbers sit under `renewed_` rather than under the header. Text is the script's default format (`python scripts/dealer_report.py`). Seen output:
   ```
   Dealer        due  reminded   engaged   renewed    lapsed  renewed_elsewhere
   DLR-027         2         0         0         0         1         1
   ```
   Fix (one line, in the allowed file `app/dealer/report.py`): pad each column to `max(8, len(c))` in both the header and the rows, and add a test that the header and row lines are the same length. The existing columns keep their current layout, so this stays backward compatible.

Observations (not findings):
- The ticket mentions "tiles", but rr-79 added no dealer tiles in `web/`. The API and the report are the only surfaces, and both carry the new bucket.
- No "lapse rate" figure is computed anywhere. The change makes the `lapsed` count exclude renewed-elsewhere, which is what any rate would use.
- The new tests insert closed rows directly. None goes through the owner's tap or the HTTP API. The gate's probes 1, 2 and 5 cover those paths and pass. The writer could add one engine-path test.
- The new bucket counts a renewed-elsewhere case due in the week even before its expiry date passes, while `lapsed` needs the expiry to have passed. This is intended (the owner has already told us), and the docstring says so.

## Doc lines for the orchestrator (writer may not touch docs/**)
In `docs/dealer-view.md`, weekly summary table, replace the `lapsed` row and add one row:
```
| lapsed | due in the week, expiry already passed, no policy issued, and not closed as renewed elsewhere (true lapses only; RR-129) |
| renewed_elsewhere | due in the week and closed by the owner as `renewed_elsewhere` (RR-129). Last column of the API row, the CSV and the text report, after the original columns |
```
