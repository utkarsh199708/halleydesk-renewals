GATE FAILED

# Cloud gate: RR-78 transcript audit (`rr-78-transcript-audit` @ `3e3f82a`), round 4

The gate checked out the branch detached and read-only. The diff judged is `git diff origin/main...HEAD`. No key was present: every suite ran with `env -u ANTHROPIC_API_KEY`. **Claude-mode demo_check and llm_smoke were NOT run here.** A separate local step runs them.

## Results

| Check | Result |
|---|---|
| Scope (`git diff origin/main...HEAD --stat`) | 14 files. All are in the allowed list: `app/review/*`, `app/api/review.py`, `scripts/transcript_export.py`, `docs/audit-sampling.md` and `tests/test_rr78_*.py`. `app/main.py` is not changed, because routers in `app/api/` are already found automatically. The fix commits (`9813f7b`, `3e3f82a`) touch only `app/review/masking.py`, `docs/audit-sampling.md` and the new `tests/test_rr78_gate_round4.py`. No edit to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, scripts/*smoke* or scripts/demo_check.py. |
| Previous finding 1: all listed probes over real HTTP (JSON, CSV, worksheet `.md`/`.json`) | **PASS**. Details below. |
| `tests/test_rr78_*.py` (7 files, every file that imports `app.review`) | 174 passed |
| `tests/test_hygiene.py` | 35 passed |
| Full no-key suite (run as well, though round 4 did not require it) | 4291 collected, all passed, exit 0. No ui_smoke failures. |
| Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | **15/15 passed**. Server stopped afterwards. |
| New tests against base (`git archive origin/main` + branch tests) | All 7 rr78 files fail on base (collection errors: `app.review` does not exist) |
| Round-4 tests against the previous code (`git archive 9813f7b`) | 22 failed, 9 passed. The new tests catch the round-3 holes. |
| Review routes with no cookie | 401 |
| Adversarial masking probes (30 over HTTP, 30 at function level) | **Hole found: finding 1** |
| `git merge-tree --write-tree origin/main HEAD` | Clean, tree `b915f226`, no conflicts |

### Previous finding 1: re-probe over the real HTTP path

For each probe: `POST /api/sim/conversations/{id}/inbound` (one conversation each, unique digits), then `GET /api/review/transcripts/{id}` and `?format=csv`, then `POST /api/review/worksheets` (week 2026-W48; all 30 conversations were sampled). Each probe was masked in JSON and in CSV, and no unmasked copy appeared in the worksheet `.md` or `.json`:

| Probe | Result |
|---|---|
| `(01582) 123456` | `•••••••••56` |
| `(98761) 00012` | `••••••••12` |
| `98-76-00-0013` | `••••••••13` |
| `+91 98-76-00-0014` | `+••••••••••14` |
| `98.76.00.0015` | `••••••••15` |
| `98760\t00016` | `••••••••16` |
| `98760 00017` | `••••••••17` |
| `98760 / 00018` | `••••••••18` |
| `98765  43219` | masked |
| `98764  43218` | masked |
| `98763·43217` | masked |
| `98762 . 43216` | masked |
| `+91 98-76-54-3215` (the round-1 regression) | `+••••••••••15` |

More adversarial inputs, all masked:
- Phone formats: `+44 (0)20 7946 0028`, `+1 (415) 555-0129`, `(+91) 98760 00040`, `+91 (98760) 00041`, `0091 98760 00042`, `+91.98760.00043`, `9 8 7 6 0 0 0 0 2 2`.
- Context and encoding: a number wrapped in U+202A/U+202C, two numbers joined by ` / `, Devanagari digits, fullwidth digits, `wa.me/` and `tel:` links.
- Date tail: `98-16-11-2026`, a real date shape at the tail of a chain, is masked.

Kept unchanged, as required: dates (`16/11/2026`, `1-1-2027`, ISO with a time), `₹ 1,08,00,000`, `Rs.1200000000`, and our own ids. The date-range export and `/api/review/sample` were also checked: the round-3 probes are masked there too.

## Findings

1. **Invisible Unicode format characters inside a phone number defeat masking. The number shows unmasked over HTTP, in CSV, in the date-range export, in `/api/review/sample`, and in both worksheet files.**
   A phone number with a zero-width character between its digit groups looks exactly like a plain ten-digit number to a reviewer. Web pages often insert these characters to stop phones auto-linking numbers, and copy-paste carries them across.
   Probe, using the same HTTP path as above:
   - `98760​00046` (zero-width space) came back unchanged in JSON and CSV.
   - `98760‎00047` (left-to-right mark) came back unchanged in JSON and CSV.
   - Both also appear unmasked in `review-2026-W48-gate-…-n34.md` and `.json`.

   At function level, `scrub_text` also leaves these unmasked:
   - `98765<X>43210` for each `<X>` in U+200C, U+200D, U+200F, U+2060 (word joiner), U+2066 (LRI), U+FEFF (BOM) and U+00AD (soft hyphen).
   - `+91‪ 98765‬ 43210`: directional marks between the groups.
   - `9​8​7…0`: a zero-width space between every digit.

   Cause in `app/review/masking.py`: `_SEP_CHAR` covers horizontal whitespace, dashes, dots, slashes and brackets. It does not cover characters of Unicode category Cf or U+00AD, so `_CHAIN` stops at them. Each half then has fewer than 10 digits.

   Suggested fix: treat the zero-width and directional format characters as separators inside a chain. Before building chains, either add `[­᠎​-‏‪-‮⁠-⁤⁦-⁩﻿]` to `_SEP_CHAR`, or strip or ignore every `unicodedata.category(ch) == "Cf"` character. If you add them to `_SEP_CHAR`, check that a format character next to a space still fits within the `{1,4}` separator limit.

   Tests to add: HTTP-path tests (JSON, CSV and the worksheet file) for `98765​43210`, `98765‎43210`, `98765⁠ 43210`, `98765­43210` and `+91‪ 98765‬ 43210`. Keep the existing keep-list tests.

## Notes, not counted as findings

- **Still unmasked, but not counted:** these do not render as one continuous phone number and are not common formats. Masking them would be optional hardening.
  - `98765, 43210` (comma)
  - `98765\n43210` (split across lines)
  - `98765  -  43210` (five separator characters)
  - `98765&nbsp;43210` (an HTML entity in the text)
  - `98765%2043210`
- **Over-masking (minor; it was already noted in round 3):** a date right after a short number joins the chain, so `Invoice 1234 16/11/2026` becomes `Invoice ••••••••••26` and `Policy 100101 16/11/2026` becomes `Policy ••••••••••••26`. Also masked: `ids 1 2 3 4 5 6 7 8 9 10`, a 13-digit epoch, and `rs 1200000000` (lower-case "rs" is by design not a currency word).

## Doc lines for the orchestrator

- docs/audit-sampling.md, under the masking rules, once finding 1 is fixed: "Invisible format characters (zero-width space, joiners, directional marks, word joiner, BOM, soft hyphen) inside a number count as separators, so a number carrying them is still masked."
