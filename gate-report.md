GATE FAILED

# Cloud gate: RR-24 synthetic pilot weekly report (`codex/rr-24-pilot-report`, PR #58), round 1

Commit judged: `4fb3212`. Diff `origin/main...HEAD`: 5 files, +352 lines (`app/api/pilot.py`, `app/pilot.py`, `tests/test_pilot_report.py`, `web/console.html`, `web/js/console.js`).

Claude-mode demo_check and llm_smoke were **not** run here: this VM has no Anthropic key. A separate local step runs them.

## Results

| # | Check | Result |
|---|---|---|
| 1 | Diff scope | 5 files. None of the protected files changed (`tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`). The ticket says it owns `app/metrics.py` and the console report page, but the change adds two new modules, `app/pilot.py` and `app/api/pilot.py`, and leaves `app/metrics.py` alone (finding 4). |
| 2a | Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`) | **4059 passed**, 0 failed, 0 skipped, 141 s. The real-Chrome ui_smoke tests ran and passed. |
| 2b | `tests/test_hygiene.py` alone | 35 passed |
| 3 | Simulated demo_check on 127.0.0.1:4651 (temp DB, throwaway code) | **15/15 passed**. Server stopped and temp DB removed. |
| 4a | New tests on base (`git archive origin/main` plus `tests/test_pilot_report.py`) | Fail as expected (ImportError: `app.pilot` does not exist) |
| 4b | New tests on branch | 5 passed |
| 4c | Adversarial HTTP inputs on `week` (JSON, CSV and HTML routes) | `not-a-date`, `2026-02-30`, `<script>`, `%00`, `+2026-11-23`, `-1`, a 5000-digit string, `2026-11-23T10:00:00` all return 422. `9999-12-31` returns 422 (overflow is caught). `0001-01-01` returns 200. `2026-W48` and `20261123` are accepted (Python ISO forms). A repeated `week` parameter uses the last value. POST returns 405. Without the access cookie: 401. No 500s. |
| 4d | Engine-path inputs (`pilot.weekly_report`) | Aware and naive datetimes map to the right IST Monday. `date.max` raises ValueError. An int or bytes value raises AttributeError (only reachable by calling the function directly; nit). |
| 4e | Console tab in real Chromium | The Pilot report tab renders 2 rows, with no console or page errors, and still renders after switching tabs away and back. |
| 4f | Exports | The CSV is fully quoted, with a formula-safe helper and the right filename. The HTML escapes every value and gets the app's CSP. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | **No conflicts** (tree `d6aceff`). The branch is behind main by RR-130 (#43), which changed `week_start_of` in `app/dealer/credit.py` to raise `WeekOutOfRange(ValueError)`. That is still caught. On the merged tree, the pilot, RR-130, RR-79 credit and hygiene tests give 79 passed. |

## Findings

1. **The "measurement" result is written into the code: the assistant group always wins.** In `app/pilot.py:22-23`, completion and renewal thresholds are 82 and 85 for treatment against 72 and 75 for hold-out. At lines 62-64, TAT is drawn from 20-59 h for treatment against 36-131 h for hold-out. Over 52 consecutive synthetic weeks (2026-01-05 onward), treatment has the shorter median TAT in **52/52** weeks, by at least 26.5 h, and the higher renewal rate in 51/52. The console tab is titled "Weekly pilot measurement" and shows, for example, 33.0 h against 94.5 h, with only a small "Synthetic data" chip. The project's own rules say otherwise:
   - PRD and README data table (`docs/PRD.md:505`, `README.md:32`, `docs/prd-drafts/pilot.md:123`): funnel and TAT figures are "Computed from real events on synthetic data".
   - The pilot plan (`docs/PRD.md:1014-1021`): the size of the lift is "set in week 0, once the baseline is known".
   - The ticket is labelled `blocked-customer` on baseline figures and pilot region. The change works around that block by inventing a favourable outcome.

   To fix: compute the figures from recorded events, as `app.metrics` does for TAT, or use outcome rules that are identical for both groups so no lift is built in. Either way, the page must not present an invented lift as a measurement.
2. **The hold-out ratio differs from the PRD.** The PRD says "A random hold-out, about one in five, gets today's process" (`docs/PRD.md:1012`, `docs/prd-drafts/pilot.md:142`). The branch hard-codes a 1:1 split (`GROUPS[position % 2]`, `app/pilot.py:41`). No test or doc says the PRD was changed. Make the ratio a named setting that defaults to the PRD's 1 in 5, or record the decision.
3. **The CSV and HTML downloads are not audited.** Every other console export writes an `export_downloaded` audit row (`app/api/console.py:12-13`). After downloading `pilot-weekly.csv` and `pilot-weekly.html` on the live server, no such row appeared in `/api/console/audit`. Either audit them like the other exports, or state why synthetic exports are exempt.
4. **Files outside the owned list.** The ticket owns `app/metrics.py` and the console report page. The change adds `app/pilot.py` and `app/api/pilot.py`, which compute TAT separately from `app.metrics.tat` (`app/metrics.py:12`, `:163`). The definition differs too: assignment to policy, in hours, against the PRD's Renewal TAT (T5 minus T0) and Engaged TAT (T5 minus T1). A new router file is reasonable, but the duplicate metric definition is not. This needs a stated reason or a move into `app/metrics.py`.
5. **Measures left out.** The PRD's pilot measures (`docs/PRD.md:1014ff`, `docs/prd-drafts/pilot.md:144-150`) include the 90th-percentile Renewal TAT, Engaged TAT and the share renewed before expiry. The report gives only the median TAT, completion rate and renewal rate. That is acceptable if the orchestrator scoped RR-24 to "hold-out, TAT, completion"; otherwise it is a gap.
6. Weak tests (minor):
   - `tests/test_pilot_report.py` only checks structure and that results repeat. Nothing pins the hold-out ratio, nothing checks that both groups use the same outcome rules, and nothing checks the TAT definition against `app.metrics`. Findings 1 and 2 got through for that reason.
   - No test covers a missing `week` (the current-week default) or the access-code 401 on the new routes. Both were checked by hand here and work.
7. Nits:
   - The `week` query parameter has no `max_length`, unlike the other console parameters. A 5000-character value is still rejected cleanly with 422.
   - The console line reads "Hold-out: Hold-out: current process." (the label is repeated, `web/js/console.js` `drawWeeklyPilot`).
   - `state.pilotLoaded` makes the tab fetch only once per page load, so the report goes stale if the week rolls over while the console is open.
   - `weekly_report("2026-11-23T03:00")` reports "outside the dates the pilot report can cover" for what is really a format error. Only reachable by calling the engine directly; the API checks the format first.

## Doc lines for the orchestrator

- `docs/PRD.md` (pilot section): if the 1:1 synthetic hold-out is accepted for the demo, add a line saying the demo uses a 1:1 split and the live pilot uses about 1 in 5. Otherwise leave it as is and fix finding 2.
- README data table: if a synthetic pilot report ships, add a row such as "Pilot weekly report | Generated by rule (synthetic cohort) | 'Synthetic data' chip; not a measurement", so it is not mistaken for "computed from real events".
- Gate note: Claude-mode demo_check and llm_smoke were not run in this cloud gate (no key); the local step must run them.
