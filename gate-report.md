GATE PASSED

# Cloud gate: RR-78 transcript audit (`rr-78-transcript-audit`), round 6

Commit judged: `46eab2d` (`origin/rr-78-transcript-audit`), diff `origin/main...HEAD`.
Fix commits this round: `357edd6` (tests: new `tests/test_rr78_gate_round6.py`) and `46eab2d` (`app/review/masking.py`, `docs/audit-sampling.md`).
No Anthropic key exists in this VM. Claude-mode demo_check and llm_smoke were **not** run here; the separate local step runs them.

## Results

| Check | Result |
|---|---|
| Scope (`git diff origin/main...HEAD --stat`) | 16 files, all on the allowed list (`app/review/*`, `app/api/review.py`, `scripts/transcript_export.py`, `docs/audit-sampling.md`, `tests/test_rr78_*.py`). This round's fix touched only `app/review/masking.py`, `docs/audit-sampling.md` and the new `tests/test_rr78_gate_round6.py`. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `app/main.py` (unchanged since earlier rounds) or any forbidden path. |
| Previous finding 1 (catastrophic backtracking): function level | Fixed. On the branch, `scrub_text("1"+" "*n+"x")` takes 0.0001 s at n=200 (was 2.0 s), 0.0002 s at n=400 (was 29.8 s), 0.0010 s at n=2000 and 0.0019 s at n=4000. `"1"+" ​"*400+"x"` takes 0.0012 s (was 36 s); `*1000` takes 0.0029 s. `"1"+"　"*200+"x"` takes 0.0002 s (was 2.5 s); `"12 "+"　"*2000` takes 0.0020 s. |
| Previous finding 1: HTTP path (live simulated server, port 4651) | Fixed. I sent padded owner messages through `/api/sim/conversations/{id}/inbound`: `"Policy no 1"+" "*300+"ok"` (313 chars), the same with 1985 spaces (1998 chars), `" ​"*990`, `"　"*1990`, `" ́"*990` and `" .-/_( "*280`. Every review endpoint returned 200 quickly: `GET /transcripts/{id}` in 0.006–0.008 s (was 9.6 s and 47.6 s), `?format=csv` in 0.006 s, the date-range export (JSON and CSV) in 0.021–0.022 s, `/counts?week=2026-W48` in 0.023 s, `/sample?week=2026-W48…` in 0.024 s, and `POST /worksheets` in 0.036 s (201). |
| Adversarial linear-time shapes (function level, about 2000–7000 chars each) | All under 0.004 s: `". "` runs, 7-punctuation runs repeated, `"1 - "*600`, space runs around dots, 2000 combining marks, `" ́"*1000`, `"(["*1000`, `"+"*2000+"1"`, `"1​"*1000`, `"1234567890 "*200`, six punctuation characters followed by 100 spaces repeated, and nested `" ."+30 spaces`. |
| Masking regression check, round 5 → round 6 | Same output on 4224 of 4696 generated shapes, more masked on 472, **less masked on 0**. The shapes covered 33 separators × 17 prefixes × 8 suffixes, two-separator splits, dates, ids and amounts. Dates (`2026-12-16`, `16/11/2026 10:30`, `10:30`, date ranges), amounts (`₹1,08,00,000`, `Rs. 1200000000`, `INR 1200000000`, `IDV 5,40,000 / 4,90,000`) and own ids (`DEMO-…`, `V2-RNW-…`, `UP32DM0303`, `q-…`) are kept as before. |
| Masking through HTTP, live | `98765 . - / 43210`, `98765.-/_(43210`, `98765 ́ 43210`, a 500-space gap, a ZWSP between every digit and `+91 (0) 98765 43210` are all masked to `••••••••10`, or fully masked, in `/api/review/transcripts/{id}`. `98765 ....... 43210` (7 punctuation separators) stays visible: this is the documented limit of 6, see the doc notes. |
| Auth | `GET /api/review/counts` without the cookie returned 401; with the access code it returned 200. |
| Round-6 tests vs round-5 code (`git archive 6a6e3e1` + the new test file) | 11 failed, 7 passed, 1 deselected. The deselected test is the HTTP padded-message test: on the old code it would hang for hours with no timeout. Failures: 5 timing shapes (spaces, space+ZWSP, ideographic, tabs/nbsp, digits-then-spaces), all 5 six-separator joins, and the combining-mark-on-separator test. The 7 that pass on old code are the shapes that were already fast plus the letter-accent guard. |
| Round-6 tests vs `origin/main` | Collection error (`app.review` does not exist on main), as expected. |
| Touched and importing tests: `tests/test_rr78_*.py` (9 files) + `tests/test_hygiene.py` | 251 passed in 7.10 s. |
| `tests/test_hygiene.py` on its own | 35 passed. |
| `tests/test_security_pack_docs.py` | 39 passed. It matched a grep for "masking" but does not import `app.review`; run anyway. |
| Full no-key suite | Not run. This round's fix stayed inside the original file list and this is not round 3, so the round rules skip it. |
| Simulated demo_check (`RENEWALS_LLM=simulated`, 127.0.0.1:4651, temp DB under /tmp, throwaway access code) | **15/15 passed** in 0.3 s. Server stopped afterwards and the temp DB/review dir were removed. |
| Merge readiness (`git merge-tree --write-tree origin/main HEAD`) | Clean, no conflicts (tree `ac71b07`). |

## Findings

None.

## Notes for the orchestrator (non-blocking)

- The writer also acted on both non-blocking observations from round 5, inside the allowed files.
  - The punctuation limit between groups moved from "up to 4 separator units" to "a whitespace run, or up to 6 punctuation separators with free whitespace around each". So `98765 . - / 43210` and `98765.-/_(43210` are now masked. Seven or more punctuation characters between groups still leaves the number visible (`98765 ....... 43210`). The limit is documented.
  - A combining mark (Mn/Me) that stands between digits or separators is now dropped before matching, so `98765 ́ 43210` is masked. A mark on a letter is left alone; tested with an accent and a Devanagari vowel sign.
- The new matcher uses possessive quantifiers (`*+`, `++`, `{1,6}+`), which need Python 3.11+. The VM runs Python 3.13.

## Doc lines to add

- docs/audit-sampling.md already says that matching is linear-time and states the 6-punctuation-separator limit. Nothing more is needed. Optional for KNOWN_ISSUES (orchestrator only): "Transcript masking joins two digit groups across at most 6 punctuation separators; a number split by 7 or more (e.g. `98765 ....... 43210`) is not masked."
