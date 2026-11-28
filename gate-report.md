GATE FAILED

# RR-78 transcript audit: cloud gate, round 5

Branch `rr-78-transcript-audit` at `5485f25`, judged as `git diff origin/main...HEAD` (base `origin/main` `ca9c1b1`). No-key run only. **The Claude-mode demo_check and llm_smoke were not run here**: there is no Anthropic key in this VM, and a separate local step runs them.

## Results

| Check | Result |
|---|---|
| Previous finding 1 (invisible format characters defeat masking): function level | **Fixed.** `98760<ZWSP>00046` and `98760<LRM>00047` are masked. So is `98765<X>43210` for U+200C, U+200D, U+200F, U+2060, U+2066, U+FEFF and U+00AD, plus `+91<LRE> 98765<PDF> 43210`, a ZWSP between every digit, a run of six ZWSPs, and `WJ + space` and `ZWSP + NBSP + ZWSP - ZWSP` mixes. |
| Previous finding 1: real HTTP path (live server, port 4651) | **Fixed.** Ten probes (ZWSP, LRM, WJ+space, SHY, LRE/PDF, a ZWSP between every digit, LRI…PDI, a double BOM) were sent through `/api/sim/.../inbound`. None leak in per-renewal JSON or CSV, the date-range JSON or CSV, `/api/review/sample`, or either worksheet file (`review-2026-W48-gate-…-n12.md` and `.json`). |
| Keep-list with invisible characters | No new leak. Amounts, dates and our ids behave as in round 4. Invisible characters only widen masking. |
| Auth | Unauthenticated `/api/review/counts` returns 401; after login, 200. |
| `git diff origin/main...HEAD --stat` | 15 files, all on the allowed list (`app/review/*`, `app/api/review.py`, `scripts/transcript_export.py`, `docs/audit-sampling.md`, `tests/test_rr78_*.py`). `app/main.py` is unchanged: it auto-includes every `app/api/*` router. No edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, scripts/*smoke*, scripts/demo_check.py or docs/KNOWN_ISSUES.md. |
| Fix commits `6e79fc8`, `5485f25` | Touch only `app/review/masking.py`, `docs/audit-sampling.md` and `tests/test_rr78_gate_round5.py`. |
| `tests/test_rr78_*.py` + `tests/test_hygiene.py` (no key) | 232 passed in 4.4 s |
| `tests/test_hygiene.py` on its own | Passed (inside the run above) |
| Round-5 tests against the round-4 commit `8ade435` | 21 failed, 2 passed. The 2 that pass are the keep-list and letter-joiner guards, which should pass there. |
| Branch rr78 tests against `git archive origin/main` | All 6 files error at collection: `app.review` does not exist on base. |
| Full no-key suite | Not run: the fix stayed inside the original file list and this is round 5, not round 3. The real-Chrome ui_smoke tests were therefore not exercised. |
| Simulated demo_check (port 4651, temp DB, throwaway code) | **15/15 passed**. Server stopped afterwards. |
| `git merge-tree --write-tree origin/main HEAD` | Clean (tree `f7b983a`), no conflicts |
| New rule (a whitespace run counts as one separator): adversarial timing | **FAIL**: catastrophic regex backtracking. See finding 1. |

## Findings

1. **Regression added this round: phone masking backtracks catastrophically on a run of spaces. One owner message stalls every review endpoint for that week, for minutes to hours.**

   Commit `5485f25` added `_SEP_UNIT = (?:{_HSPACE}+|{_SEP_CHAR})` and uses it as `{_SEP_UNIT}{1,4}` in `_CHAIN` (`app/review/masking.py`). Two choices overlap:
   - `_SEP_CHAR` itself contains `_HSPACE`.
   - `_HSPACE+` can split one run of spaces into up to four pieces.

   When a digit is followed by a long run of horizontal whitespace and then something other than a digit, the regex engine tries every split before failing, which takes roughly O(n⁴) time. `drop_invisible_in_numbers` makes this worse: it drops the invisible characters in a `" ​" * n` sequence and joins it into one long space run.

   Function level, `masking.scrub_text("1" + " " * n + "x")`:

   | n | time |
   |---|---|
   | 100 | 0.14 s |
   | 200 | 2.0 s |
   | 400 | 29.8 s |

   Same shape:
   - `" ​" * 400`: 36 s
   - `"　" * 200`: 2.5 s

   Round-4 commit `8ade435` scrubs `"1" + " " * 4000 + "x"` in 1 ms.

   HTTP path (live simulated server, port 4651). One owner message, `"Policy no 1" + " " * 300 + "ok"` (313 characters, sent through `/api/sim/conversations/{id}/inbound`), makes these requests take about 9.6 s each:
   - `GET /api/review/transcripts/{id}`
   - `GET /api/review/sample?week=2026-W48…`
   - `GET /api/review/counts?week=2026-W48`

   At 463 characters, `GET /api/review/transcripts/{id}` took 47.6 s. Owner text is accepted up to `MAX_OWNER_TEXT = 2000` characters. At that size, n⁴ growth puts one request at roughly 5 hours of CPU.

   Any car owner can trigger this: whitespace padding is common in pasted WhatsApp text. Once such a message is stored:
   - the week's sample, counts, date-range export and worksheets are effectively unavailable;
   - each attempt holds a worker thread until it finishes, so repeated calls exhaust the thread pool;
   - `scripts/transcript_export.py` hangs the same way.

   Suggested fix: make the separator unit unambiguous and non-backtracking. On Python 3.11+ either:
   - write `_SEP_UNIT = rf"(?:{_HSPACE}++|{_SEP_NONSPACE})"`, with `_SEP_NONSPACE` being `_SEP_CHAR` without whitespace; or
   - collapse each horizontal-whitespace run to one space before building chains.

   Tests to add:
   - a timing test: `scrub_text("1" + " " * 2000 + "x")`, `scrub_text("1" + " ​" * 1000 + "x")` and `scrub_text("12 " + "　" * 2000)` each finish in under 0.5 s;
   - an HTTP-path test: a 2000-character owner message of that shape, then `/api/review/counts`, `/sample` and `/transcripts` all return promptly;
   - keep `test_a_long_run_of_spaces_between_the_groups_still_counts_as_one_separator`.

   Scope note: "a whitespace run counts as one separator" was not part of previous finding 1, which asked only about category-Cf characters and the `{1,4}` limit. It is inside the allowed files, so it is not a scope breach, but this regression comes from it.

Non-blocking observations (no action required for this gate; recorded for the orchestrator):
- More than four separator units between groups still leaves a number visible, for example `98765 . - / 43210` and `98765.-/_(43210`. This is the documented `{1,4}` limit and is unchanged from round 4.
- A combining mark (category Mn, not Cf) on a space between the groups (`98765 ́ 43210`) is not masked. It renders as a visible floating accent, so it is marginal.

## Doc lines for the orchestrator

- None to add to docs/KNOWN_ISSUES.md from this gate. Finding 1 is blocking and must be fixed on the branch, not documented.
- Claude-mode demo_check and llm_smoke for RR-78 still have to run in the local step; this cloud gate ran only the no-key and simulated checks.
