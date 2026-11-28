GATE PASSED

# Cloud gate: RR-130 dealer-view hardening (`rr-130-dealer-hardening`), round 1

Checked at `5d7bc1b` (detached, read-only). Diff base: `git diff origin/main...HEAD`. The merge base is `b9be754`, so the branch is behind the current `origin/main` tip `acd0163`. The merge is still clean (step 5). No product code or tests were edited by the gate.

## Results

| # | Check | Result |
|---|---|---|
| 1 | Files changed vs allowed list | PASS. 8 files: `app/api/dealer.py`, `app/dealer/credit.py`, `app/dealer/rules.py`, `docs/dealer-view.md`, `scripts/dealer_report.py`, NEW `tests/test_rr130_dealer_hardening.py`, `tests/test_rr79_dealer_credit.py`, `tests/test_rr79_dealer_rules.py`. All are inside the allowed list. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `docs/KNOWN_ISSUES.md`, `app/engine/*`, `app/ai/*` or `.claude/**`. 5 commits, one or more per ticket item. |
| 2a | Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 ... pytest -q -p no:cacheprovider`) | PASS. **4054 passed, 0 failed, 0 errors** in 134 s. No ui_smoke failures, so Chrome rendered in this VM. |
| 2b | `tests/test_hygiene.py` alone | PASS. 35 passed. |
| 3 | Simulated demo_check (port 4651, temp DB under /tmp, throwaway access code) | PASS. **15/15 steps passed**. The server was stopped afterwards. |
| 4a | New tests against an `origin/main` archive copy (branch test files copied over) | PASS. 10 of the new tests fail on base and pass on the branch: non-ASCII ×4, no-fold, WeekOutOfRange, unrelated ValueError not swallowed, script mistyped path, deep-nested JSON, docs. The other tests pass on both, as expected: item 3/4 test rewrites, the item 7 doc behaviour (record falls back to column) and the fullwidth case. |
| 4b | Adversarial inputs, rule engine (`may_contact_owner` / `selling_dealer`), 18 cases | PASS on the ticket's intent. Refused: dotless ı, ß, Kelvin sign K, long ſ, Cyrillic А, fullwidth, a zero-width space in the contact or seller code, a non-ASCII code in the record only, record vs column disagreeing. A `'{"dealer":'`×50000 deep dict record is refused (no seller). A `[`×200000 deep list record and a 5000-digit number record fall back to the column with no exception. See note 1 for non-ASCII whitespace. |
| 4c | Adversarial inputs, HTTP `GET /api/dealer/weekly` (live server, signed in), 14 cases | PASS. `9999-12-31` and `9999-12-27` give 422 (out of range). `9999-12-26`, `0001-01-01`, `0001-01-02`, empty and `20261123` give 200. `not-a-date`, `2026-13-01`, `%00`, `2026-11-23T00:00`, `99999-01-01` and `+2026-11-23` give 422 (bad date). Without the access code the endpoint gives 401. The server log had 0 tracebacks. |
| 4d | Adversarial inputs, `scripts/dealer_report.py` | PASS. A missing file in a missing dir, a missing file in an existing dir, a directory given as the DB path, and a relative typo path all exit 2 with "database file not found", no traceback and nothing created. With a real DB: an out-of-range week exits 2 cleanly, a bad date exits 2 cleanly, and valid and edge weeks exit 0. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | PASS. Clean (tree `e9b714d`), no conflicting files. |
| — | Claude-mode demo_check and llm_smoke | NOT RUN here: there is no Anthropic key in this VM. A separate local step runs them. |

## Findings

(none blocking)

## Notes (non-blocking, for the orchestrator's judgement)

1. `norm_code` calls `str.strip()` before the ASCII check, and `strip()` also removes non-ASCII whitespace: NBSP U+00A0, em space U+2003 and NEL U+0085. So `may_contact_owner(row("DLR-014"), contacting_dealer_code="DLR-014 ")` and a seller column of `" DLR-014"` are **allowed**. Only the ends are trimmed, so this cannot make one dealer's code match another's (no folding). It does go against the new docstring's wording, "Codes with non-ASCII characters are refused." Possible follow-up: check `isascii()` on the raw text before trimming, or trim only ASCII whitespace.
2. `tests/test_rr79_dealer_rules.py::test_agrees_with_can_send_on_consent`: the trailing comment says "the happy path really ran", but the assertion after it checks a refusal (`consent_at=None`). Nothing asserts that `can_send(make_renewal())` is ok. If the default row were ever refused by `can_send` for another reason, the `allowed is True` branch would be skipped silently. This is a test-strength nit; today the happy path does run (the suite passes, and the base already allowed it).
3. Outside item 5's scope (pre-existing): on an existing DB file, `scripts/dealer_report.py` still lets `db.connect()` set `journal_mode=WAL`, which creates the -wal/-shm files. It also runs `init_schema` when the file exists but lacks the `settings` table, for example a zero-byte file at the typo path. So the script is not strictly read-only against an existing file.

## Doc lines the orchestrator may add

- Optional KNOWN_ISSUES or follow-up ticket line: "Dealer codes: `norm_code` trims Unicode whitespace (e.g. NBSP) before the ASCII check, so a code with only leading/trailing non-ASCII whitespace is accepted; consider ASCII-only trimming (RR-130 gate note 1)."
