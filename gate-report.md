GATE FAILED

# Gate report: rr-codexfix-58-pilot-report, round 1 (RR-24, fix for founder PR #58)

Head judged: `3e5133e` ("Fix gate findings on RR-24 pilot report"), diff `origin/codex/rr-24-pilot-report...HEAD`.
Claude-mode demo_check and llm_smoke were **not** run here (no Anthropic key in this VM). A separate local step runs them.

## Results

| Check | Result |
|---|---|
| Diff scope (`--stat`) | 5 files: `app/api/pilot.py`, `app/pilot.py`, `tests/test_pilot_report.py`, `web/console.html`, `web/js/console.js`. All are files PR #58 already changes. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `.claude/**` or `docs/KNOWN_ISSUES.md`. |
| Full no-key pytest (`env -u ANTHROPIC_API_KEY ... pytest -q`) | **4072 passed**, 0 failed, exit 0 (134 s). Nothing failed or was skipped, ui_smoke included. |
| `tests/test_hygiene.py` alone | 35 passed |
| Simulated demo_check (127.0.0.1:4651, temp DB, throwaway access code) | **15/15 passed**. Server stopped afterwards (confirmed: port no longer answers). |
| New tests against base (`git archive origin/codex/rr-24-pilot-report` + branch's `tests/test_pilot_report.py`) | 13 failed, 5 passed. The 13 that fail on base are the ones for hold-out ratio, same rules, no built-in lift, metrics parity, PRD measures, format error and audited downloads. The 5 that pass on base are the route, 401, missing-week, refused-week and bad-date tests. Base already handled those (the earlier gate checked them by hand), so this is expected. |
| Merge-readiness `git merge-tree --write-tree origin/main HEAD` | Clean (tree `ce248b8`), no conflicts |
| Live HTTP: access code | Without login: 401. Login: 303. After login: 200. |
| Live HTTP: audit of downloads | Each CSV and HTML download adds an `export_downloaded` row (`pilot_weekly_csv` / `pilot_weekly_html`, rows=2, actor operator). A refused week (422) adds no row. |
| Live HTTP adversarial `week` values | `2026-02-30`, `%00`: 422 format. `2026-11-23T03:00`, `2026-11-23 ` (11 chars): 422 max_length. `9999-12-31`: 422 out of range. `0001-01-01`, empty: 200. **`9999-11-29` … `9999-12-27`: 500** (see finding 1). |

## Prior findings: status at this head

1. Built-in lift: **fixed.** `journey(participant, first)` takes no group, and one `JOURNEY` table serves everyone. Pooled outcomes are the same for every split. Over 52 weeks the assistant group no longer wins every week (the test pins 8–44 wins). The page and exports now say "Synthetic illustration, not a measurement".
2. Hold-out ratio: **fixed.** `HOLDOUT_SHARE = 0.2` is a named setting (24 of 120). Out-of-range shares, NaN, inf and True are refused.
3. Downloads not audited: **fixed.** Uses `app.api.console._audit_export`. Checked on the live server.
4. Duplicate TAT definition: **fixed.** Figures come from `app.metrics.tat`/`funnel` over audit rows in a throwaway in-memory DB. A test recomputes T5−T1 and T5−T0 from the raw rows.
5. Missing measures: **fixed.** P90 Engaged TAT, median and P90 Renewal TAT, and renewed-before-expiry are added.
6. Weak tests: **fixed.** The tests now cover the ratio, identical rules, metrics parity, missing week and the 401.
7. Nits: **fixed.** These were `max_length=10`, the repeated "Hold-out:" label, the `pilotLoaded` one-shot fetch (now refetched on each poll; the uncached report takes ~10 ms and is lru-cached per week) and the engine's format-error message.

## Findings

1. **(should-fix, regression added by this fix) Weeks near the end of the calendar crash with HTTP 500 instead of 422.**
   - **Where:** `app/pilot.py` `weekly_report` (bound check `first > date.max - timedelta(days=6)`), `journey`, `synthetic_connection`; and `app/api/pilot.py` `_report`, which catches only `ValueError`.
   - **What happens:** A synthetic journey can run up to about 7 days (reminder start) plus 14 days (reply delay) plus a few hours. The expiry date can be up to `start + 31 days`. So every week from **9999-11-29 through 9999-12-27** raises `OverflowError: date value out of range` inside `journey`/`synthetic_connection`. The bound check misses these weeks, and the API turns the error into a 500.
   - **Reproduced on the live server:** `GET /api/console/pilot-weekly?week=9999-12-20`, and the same for `.csv` and `.html`, return 500 "Something went wrong on the server." (traceback in the server log). The engine call `pilot.weekly_report(date(9999,12,20))` raises `OverflowError`, not the `ValueError` the docstring and API contract promise.
   - **Not a problem on base:** the base branch returns 200 for these weeks.
   - **Why the tests missed it:** `test_pilot_week_rejects_bad_long_and_out_of_range_dates` and `test_engine_tells_a_format_error_from_an_out_of_range_week` try only `9999-12-31`, which the 6-day check catches.
   - **To fix (tests first):** add `9999-12-20` (and ideally the first failing week, `9999-11-29`) to both tests: 422 over HTTP, `ValueError` "outside the dates" from the engine. Then either widen the bound to the longest possible journey span plus expiry (derive it from `JOURNEY` plus the 7-day start window plus 31 days, not a magic number), or convert `OverflowError` to `ValueError` in `weekly_report` around `_cached_report`. Either way, `_report` should never see a bare `OverflowError`.

### Nits (non-blocking)

- `app/api/pilot.py` `_report` uses `date.fromisoformat`. On Python 3.11+ (this VM runs 3.13) that also accepts `20261123` and `2026-W48-1`, and both return 200. It is harmless, but it differs from the "a date like 2026-11-23" message. A strict `YYYY-MM-DD` pattern on the `Query` would make the two match.
- `test_missing_week_means_the_clocks_current_week` covers the JSON and CSV routes but not `.html`.
- `pilot.weekly_report(WEEK, holdout_share="0.2")` raises `TypeError`, not `ValueError`. This can only happen through the engine; the API does not expose the share.
- Inside the throwaway DB, hold-out journeys are recorded with actor `simulated_assistant`. They are never shown and never stored, so this is cosmetic only.

## Doc lines for the orchestrator

- Doc line: "RR-24 pilot tab is a synthetic illustration: both groups follow identical journey rules (no built-in lift), the hold-out defaults to 1 in 5 (`app.pilot.HOLDOUT_SHARE`), figures are computed by `app.metrics` over throwaway in-memory audit rows, and CSV/HTML downloads are audited as `export_downloaded`. Real lift size is set in week 0 once the customer baseline is known."
- Not yet run: Claude-mode demo_check and llm_smoke. They are for the local step.
