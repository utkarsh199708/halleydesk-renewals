GATE PASSED

# Gate report: rr-codexfix-58-pilot-report, round 2 (RR-24, founder PR #58)

Head judged: `72f27e5` (round-2 fix) on top of `3e5133e` (round-1 fix), base `origin/codex/rr-24-pilot-report` @ `4fb3212`.
Diff judged: `git diff origin/codex/rr-24-pilot-report...HEAD`. Python 3.13.18, no Anthropic key in this VM.

## Results

| Check | Result |
|---|---|
| Diff scope (`--stat`) | 5 files: `app/api/pilot.py`, `app/pilot.py`, `tests/test_pilot_report.py`, `web/console.html`, `web/js/console.js`. All five were already changed by PR #58. The round-2 commit touches only `app/api/pilot.py`, `app/pilot.py` and `tests/test_pilot_report.py`. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `docs/KNOWN_ISSUES.md` or `.claude/**`. Nothing out of scope. |
| Previous finding 1: 500 on late-9999 weeks | **Fixed.** On the live server (127.0.0.1:4652), `week=9999-12-20`, `9999-11-29`, `9999-12-27` and `9999-12-31` return **422** on `/pilot-weekly`, `.csv` and `.html`. There are 0 tracebacks or OverflowErrors in the server log. `9999-11-22` and `9999-11-28` return 200. |
| Engine sweep, every day from 9999-11-01 to 9999-12-31 | The last accepted day is 9999-11-28 (the week of Monday 9999-11-22). The first refused day is 9999-11-29, which is the first failing week the previous gate named. Every refusal is a `ValueError`; **0** other exception types. The bound is `LATEST_EVENT = START_WINDOW + max(EXPIRY_WINDOW, sum of the JOURNEY maximum delays)` = 38 d 9 h. It is derived from `JOURNEY`, not a magic number, and an `OverflowError` safety net sits behind it. For the last accepted week, the latest generated event is 9999-12-11 and the latest expiry is 9999-12-28. |
| Nit: loose ISO formats | **Fixed over HTTP.** `20261123`, `2026-W48-1`, `2026-11-23T03:00`, full-width digits, a trailing newline, `2026-13-01` and `2026-02-30` all return 422 on all three routes. |
| Nit: missing week on `.html` | **Fixed.** The test now covers JSON, CSV and HTML. Live: `.html` with no week returns 200. |
| Nit: `holdout_share="0.2"` raises TypeError | **Fixed.** `"0.2"`, `None`, `True`, `nan`, `inf`, `0`, `1`, `-0.1` and `2**1000` all raise `ValueError`. |
| Nit: actor `simulated_assistant` on hold-out rows | Not changed. It is cosmetic and never shown or stored, as noted before. |
| Round-0 findings, spot re-check | Still fixed. Hold-out is 24 of 120 (`HOLDOUT_SHARE = 0.2`). Over 52 weeks from 2026-01-05, treatment has the shorter median Engaged TAT in 24/52 weeks and the higher completion in 25/52, so no lift is built in. CSV and HTML downloads write `export_downloaded` rows (9 rows for 9 successful downloads); refused (422) requests write none. Without the cookie the route returns 401. |
| Targeted tests: `tests/test_pilot_report.py` + `tests/test_hygiene.py` | **53 passed** |
| `tests/test_hygiene.py` | Passed (included in the 53 above and in the full run) |
| Full no-key suite: `env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider` | **4072 passed, 0 failed**, 147.6 s. Not strictly required in round 2, because no file outside the original list was touched, but it was run as step 2 asks. No ui_smoke failures. |
| New tests against the base (`git archive origin/codex/rr-24-pilot-report`) | 14 failed, 4 passed. They catch the original findings. |
| New tests against the round-1 head `3e5133e` | 2 failed: `test_engine_tells_a_format_error_from_an_out_of_range_week` and `test_pilot_week_rejects_bad_long_and_out_of_range_dates`, with the 500 and its traceback. 16 passed. The new tests pin the regression. |
| Simulated demo_check (port 4651, `RENEWALS_LLM=simulated`, temp DB, throwaway access code) | **15/15 passed**. Server stopped, and no listener is left on 4650-4699. |
| Claude-mode demo_check and llm_smoke | **Not run here** (no key in this VM). A separate local step runs them. |
| `git merge-tree --write-tree origin/main HEAD` | Clean, no conflicting files |

## Findings

None blocking or should-fix.

Nits (non-blocking, for the record):
1. `week=` with an empty value now returns 422 on all three routes, because the new `pattern` rejects the empty string. On the base, an empty value fell through to the current week (200). The console never sends an empty `week` (`web/js/console.js:921` and the download links in `web/console.html:284-285` send no parameter), so this is only a small change for hand-typed URLs.
2. The engine (`pilot._first_day`) still accepts `"20261123"` as a text week, through `date.fromisoformat` on Python 3.11+. The HTTP routes refuse it now, so this can only happen by calling the engine directly.

## Doc lines for the orchestrator

- None required. If wanted, a line in the pilot section: "The pilot weekly report refuses weeks whose synthetic journeys or expiry dates would run past 9999-12-31 (from week 9999-11-29 on) with 422; `week` must be `YYYY-MM-DD`."
