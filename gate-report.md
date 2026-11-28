GATE FAILED

# RR-78 transcript audit: cloud gate, round 3

Branch `rr-78-transcript-audit` at `cfd0462`, judged as `git diff origin/main...HEAD` (base `17aea88`). No-key only: the Claude-mode demo_check and llm_smoke were **not** run here; a separate local step runs them.

## Results

| Step | Result |
|---|---|
| 1. Diff scope (`--stat`) | Pass. All 13 files are in the allowed list (`app/review/*`, `app/api/review.py`, `scripts/transcript_export.py`, `docs/audit-sampling.md`, `tests/test_rr78_*.py`). `app/main.py` is not changed: routers in `app/api` are discovered automatically, so the router loads without it. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py` or `docs/KNOWN_ISSUES.md`. The round-3 fix commits (`e43fd2a`, `cfd0462`) touch only `app/review/masking.py`, `app/review/sampling.py`, `docs/audit-sampling.md` and the new `tests/test_rr78_gate_round3.py`. |
| 2. Full no-key pytest | Pass: **4215 passed** in 151 s, exit 0, nothing skipped or failed. The real-Chrome ui_smoke tests ran and passed. |
| 2b. `tests/test_hygiene.py` alone | Pass: 35 passed. |
| 2c. `tests/test_rr78_*.py` (every file that imports a changed module; no other test imports `app.review`) | Pass: 143 passed. |
| 3. Simulated demo_check (port 4651, temp DB, throwaway code) | Pass: **15/15**. Server stopped, temp DB removed. |
| 4a. New tests fail on base | Pass. On a `git archive origin/main` copy: 18 failed, 4 collection errors and 3 passed (the 3 that pass are negative checks on the script). `test_rr78_gate_round3.py` on the round-2 code `ec53914`: 19 failed, 7 passed. The 7 are the ids-are-kept tests and the mixed-case labels that round 2 already handled. |
| 4b. Round-2 finding 1: all 15 probes reproduced | **Fixed.** At function level, every listed input now masks to its last two digits: `MOB NO-…82`, `PH-+…81`, `WA-…79`, `call me …80pls`, `MOB-`, `PH-`, `NO-`, `M-`, `MOB-+91…`, `call …x`, `ph…`, `98765/43210` and `98765_43210`. Over HTTP (`POST /api/sim/conversations/{id}/inbound`, then `GET /api/review/transcripts/{id}` as JSON and CSV), `MOB NO-0000000182`, `PH-+910000000181`, `WA-910000000179` and `call me 0000000180pls` come back masked, with no digits leaked in either format. Ids, amounts and dates are still kept: `DEMO-HDFC_ERGO-2025-100101`, `DEMO-PAY-0A1B2C`, `V2-ABC-123456`, `q-12-HDFC_ERGO`, `HR26DM0404`, `₹/Rs./INR 1200000000`, ISO timestamps and `28/11/2025 10:30`. |
| 4b. Nit (week label for year 1) | Fixed: the label is now `f"{year:04d}-W{week:02d}"`, tested. |
| 4c. Adversarial: masking | **Fail.** See finding 1. |
| 4c. Adversarial: console auth | Pass. `/transcripts/{id}`, `/transcripts?from&to`, `/sample` and `/counts` all return 401 with no cookie and 401 with a forged cookie. |
| 4c. Adversarial: CSV formula injection | Pass. `=HYPERLINK(…)`, `  +SUM(1,1)`, `\t-1+1`, `@cmd` and full-width `＝1+1` each get a leading `'`. |
| 4c. Adversarial: determinism and stratification | Pass. The same seed and week give byte-identical `/sample` output; a different seed gives a different draw. Every non-empty class (opt_out, handoff, standard) is represented in a sample of size 5. |
| 4c. Adversarial: empty week, bad week and bad size | Pass. Week 2020-W02 returns 200 with `size: 0` and the note "No conversations in this week." The weeks `2026-W54`, `2026-W00`, `0000-W01`, `10000-W01`, `abc` and `9999-W52` return 400. Sizes 0, -1, 100000 and `x` return 422. An unknown renewal returns 404. A reversed or bad date range returns 400. |
| 4c. Adversarial: nothing new stored | Pass. Row counts in every SQLite table are identical before and after `/sample` plus `POST /worksheets`. The worksheet went to `~/.local/share/ria-renewals/review-worksheets/` (outside the repo; deleted after the probe). A seed holding `../` and a newline is refused with 400. |
| 5. `git merge-tree --write-tree origin/main HEAD` | Pass: clean, tree `b01711a`, no conflicting files. |

## Findings

1. **Some common phone formats are still not masked: a bracketed group of 5 digits, a 2-2-2-4 dashed or dotted grouping (whose tail the date keep-list takes), and a few whitespace separators. The masking rule fails over the real HTTP path and in the worksheet file.**
   These holes are not new in round 3; they were present in rounds 1 and 2 and the earlier gates did not probe them. The one exception is a regression: `+91 98-76-54-3210` was masked in round 1 (`3598c03`) and has not been masked since round 2 (`ec53914`).
   Probe: owner text sent with `POST /api/sim/conversations/{id}/inbound` (one conversation per probe, unique digits), then read with `GET /api/review/transcripts/{id}` and `?format=csv`. Each one below comes back **unchanged in both JSON and CSV**:
   - `(01582) 123456`: an Indian landline with a 5-digit STD code in brackets. It also appears unmasked in the review worksheet `.md` and `.json` from `POST /api/review/worksheets` (as `\(01582\) 123456`).
   - `(98761) 00012`: a mobile with its first five digits in brackets.
   - `98-76-00-0013`, `+91 98-76-00-0014` and `98.76.00.0015`. Cause: `_KEEP`'s `\d{1,2}[/.\-]\d{1,2}[/.\-]\d{4}` date pattern takes the last three groups (`76-00-0013`), so fewer than ten digits remain in the chain.
   - `98760\t00016` (tab), `98760 00017` (narrow no-break space) and `98760 / 00018` (spaced slash). At function level `98765  43210`, `98765  43210`, `98765·43210` and `98765 . 43210` also stay unmasked.

   Cause in `app/review/masking.py`: `_GROUP` allows only `\d{1,4}` inside brackets. `_SEP` accepts only a plain space or no-break space as whitespace, and only a bare `/ . _`. The date alternative in `_KEEP` matches even when the date is the tail of a longer digit chain.

   Suggested fix:
   - Allow up to 5 digits in a bracketed group, so `(01582)` and `(98765)` count.
   - Accept any Unicode horizontal whitespace (`[^\S\r\n]`, which covers tab, U+2009, U+202F and U+2003) as a separator, plus a `/` or `.` with spaces around it.
   - Hold a d/m/yyyy match as a date only when the day is 1–31 and the month is 1–12, and not when a digit and a separator come right before it (`(?<!\d[\-./ ])`).

   Add HTTP-path tests for `(01582) 123456`, `(98765) 43210`, `98-76-54-3210`, `+91 98-76-54-3210`, `98.76.54.3210` and `98765\t43210`, including the worksheet file, and keep the existing tests that ids, amounts and dates stay unmasked.

   Over-masking was not counted as a finding, but note it: masking now applies to any chain of 10 or more digits, so an epoch-millisecond timestamp or a 10+ digit amount written with no currency sign in message text will also be masked. `rs9876543210` (no space after "rs") is treated as an amount and kept. That is minor.

## Doc lines for the orchestrator

- docs/audit-sampling.md: the "what is masked" section should list the formats from finding 1 once they are fixed: bracketed 5-digit codes, 2-2-2-4 dashed or dotted groupings, and tab or thin-space separators.
- Not run in this VM, because no Anthropic key exists here: the Claude-mode `scripts/demo_check.py` and `llm_smoke`. The separate local step must run them before merge.
