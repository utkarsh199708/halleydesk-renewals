GATE FAILED

# Cloud gate: RR-78 transcript audit (`rr-78-transcript-audit`), round 2

Commit judged: `ec53914` (branch head), base `origin/main` `7f878ad` (merge-base `1edc452`). Diff: `git diff origin/main...HEAD`.
Fix-round commits: `f4be264` (failing tests), `ec53914` (fix).

Claude-mode demo_check and llm_smoke were **not run here** (no Anthropic key in this VM). A separate local step runs them.

## Results

| Check | Result |
|---|---|
| Diff stat: files outside the allowed list | None. 12 files, all under `app/review/*`, `app/api/review.py`, `scripts/transcript_export.py`, `docs/audit-sampling.md`, `tests/test_rr78_*.py`. `app/main.py` is not touched; it is not needed because `_include_routers` discovers every `app.api.*` module on its own. |
| Protected files (`tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `docs/KNOWN_ISSUES.md`) | Not touched |
| Fix commits touched only original-list files | Yes (`app/review/masking.py`, `sampling.py`, `transcripts.py`, `docs/audit-sampling.md`, `tests/test_rr78_gate_fixes.py`), so the full suite was not re-run (round 2 rule) |
| Previous finding 1 (grouped phones): reproduce over HTTP | **Fixed** for the reported shapes (see below). A related leak remains: new finding 1 |
| Previous finding 2 (seed writes lines / ticks a box) | **Fixed** |
| Previous finding 3 (500 on overflow) | **Fixed** |
| `tests/test_rr78_*.py` (api, export, gate_fixes, sampling, script) | 117 passed |
| Route-enumerating suites `tests/test_console_api.py`, `tests/test_foundation.py` | 134 passed |
| `tests/test_hygiene.py` on its own | 35 passed |
| Simulated demo_check (port 4651, temp DB, throwaway code) | 15/15 passed |
| New tests on base code | `origin/main` copy: export, sampling and gate_fixes fail at collection (no `app.review`); api and script: 18 failed, 3 passed (the 3 are auth and 404 checks the existing gate already satisfies). `test_rr78_gate_fixes.py` on the round-1 code (`3598c03`): 33 failed, 15 passed. The 15 that pass are regression guards (dates, amounts and ids stay unmasked, `+91`/contiguous shapes the old code already masked, ids 0 and -1). |
| `git merge-tree --write-tree origin/main HEAD` | Clean, tree `2e9f1a7`, no conflicts |
| Servers | One server started on 127.0.0.1:4651, stopped. Worksheets the probes wrote under the default review folder were deleted. |

### Previous findings, reproduced

**1. Grouped phone numbers.** Sent through `POST /api/sim/conversations/10/inbound`, operator reply through `/api/console/conversations/10/reply`, read back with `GET /api/review/transcripts/10` (JSON and CSV):

- `my other mobile is 00000 00195` → `my other mobile is ••••••••95`
- `office 000-000-0194` → `office ••••••••94`
- `=1+2 call our desk on 00000 00190 or +910000000189` → `=1+2 call our desk on ••••••••90 or +••••••••••89`, and the CSV has no digits in clear
- Other shapes also masked: `000.000.0193`, `+91 (0) 00000 00192`, `(+91) 00000 00191`, `wa.me/910000000101`, `tel:+91-00000-00102`, NBSP and en-dash separators, two numbers in a row, `91 …`, `0 …`
- At function level, `scrub_text('000 000 0195')`, `'91 00000 00195'`, `'+91 (0) 00000 00195'` and `'wa.me/910000000101'` are now all masked. Devanagari and full-width digits are masked too.
- Kept unmasked, as they should be: `2026-12-16`, `16-11-2026`, `₹1,08,00,000`, `₹1200000000`, `DEMO-HDFC_ERGO-2025-100101`, `HR26DM0404`, `POL-2025-000123`

**2. Seed injection.** `POST /api/review/worksheets {"week":"2026-W48","seed":"a\n- [x] correct\n# Reviewed and approved"}` → 400 "A seed may not hold line breaks, tabs or other control characters." The same 400 comes back for `\r`, `\t`, U+2028, U+0085 and U+200B, and from `GET /api/review/sample` with `%0A` and U+2028. The CLI `transcript_export.py sample --seed $'a\n- [x] correct'` (also with a tab or U+2028) exits 2 and writes no file. The seed `a ] - [x] correct \`x\` <b>` is accepted and renders as `- Seed: a \] - \[x\] correct \`x\` &lt;b&gt;`. At function level, `render_worksheet` was given `x\n- [x] correct\n# Approved - [x] wrong` in every stored field (`owner_name`, `v2_renewal_id`, `mobile`, `handled_by`, `state`, class, flags, notes, `at`, `asked_how`, `answered_by`, template, text, options, tool name, figure key and value). The output had no checkbox lines except the worksheet's own `- [ ]` boxes, and no headings except the worksheet's own.

**3. 500s.** `GET /api/review/transcripts/99999999999999999999999`, `/9223372036854775808`, `/9223372036854775807`, `/0`, `/-1`, `/-9223372036854775809` → 404. `?from=9999-12-31&to=9999-12-31` (JSON and CSV) and `9999-12-30..9999-12-31` → 400. `sample?week=9999-W52`, `counts?week=9999-W52`, and `POST /worksheets {"week":"9999-W52"}` → 400. `0001-01-01` and `0001-W01` → 200 with an empty result. `2026-02-30` → 400. The server log has no Traceback and no OverflowError. The CLI with `--renewal 99999999999999999999999`, `--renewal -5` and `--from 9999-12-31` exits 2 with a clear message.

## Findings

1. **A phone number after an upper-case label and a dash, or with a letter glued after it, is still not masked. Part of this is a regression from round 1 (masking rule, over the real HTTP path).** `_part_of_something_else` in `app/review/masking.py` treats a digit chain as the tail of an id when it follows `-` and an upper-case letter. It also skips any chain that a letter follows directly. Owner text sent through `POST /api/sim/conversations/11/inbound` and read back with `GET /api/review/transcripts/11` comes back unchanged in both the JSON and the CSV:
   - `MOB NO-0000000182` (a very common way to write it in Indian SMS and WhatsApp text)
   - `PH-+910000000181`
   - `WA-910000000179`
   - `call me 0000000180pls`

   At function level the following also come back unchanged: `scrub_text('MOB-9876543210')`, `'PH-9876543210'`, `'NO-9876543210'`, `'M-9876543210'`, `'MOB-+919876543210'`, `'call 9876543210x'`, `'ph9876543210'`, `'98765/43210'`, `'98765_43210'`. Two of these are regressions: the round-1 code (`3598c03`) masked `MOB-+919876543210` and `call 9876543210x`, and the round-2 code does not. Mixed case works (`Mobile-9876543210` and `Mob No-9876543210` are masked), so the hole is upper-case labels only. These values reach the worksheet files too.

   Suggested fix: a chain that starts with `+`, or has 10 or more digits after an upper-case-letter-and-dash prefix where the prefix is not itself part of a digit-bearing id (`DEMO-HDFC_ERGO-2025-100101` has digit groups before the tail; `MOB NO-` does not), should be masked. A letter directly after 10 or more digits should not stop the masking, as in round 1. Add tests for `MOB NO-…`, `PH-+91…`, `WA-91…` and `…pls` through the HTTP path, and keep the existing ids-unmasked tests.

Nit, not a finding: the week label for year 1 is `1-W01`, not `0001-W01`, in the `/sample` and `/counts` output, because of `f"{year}-W{week:02d}"`. This is cosmetic.

## Doc lines for the orchestrator

- docs/audit-sampling.md says a phone number is masked "however they are grouped". Until finding 1 is fixed, that is not true for upper-case labels with a dash (`MOB NO-…`, `PH-…`) or for a letter glued to the end.
- Claude-mode demo_check and llm_smoke still need the local run.
