GATE PASSED

# Gate report: RR-99 dev policy doc (`rr-99-dev-policy`), round 2

Gated commit: `1567157` (on top of `00e0e4f`, a clean merge of `origin/main`, and `61df855`). Checked out detached and read-only. Nothing was pushed to the branch or to main.

## Results

| Check | Result |
|---|---|
| `git diff origin/main...HEAD --stat` | Only `docs/dev-sessions.md` (new, 32 lines) and `tests/test_dev_sessions_doc.py` (new, 84 lines). Both are on the allowed list. |
| Fix commit scope (`00e0e4f..1567157`) | The same two files. The doc change only drops "(two is the default)" (finding 5). Nothing outside scope. |
| Protected files (test_hygiene.py, hygiene_hashes.json, demo-script.md, scripts/*smoke*, demo_check.py, KNOWN_ISSUES.md) | Not touched |
| `tests/test_dev_sessions_doc.py` + `tests/test_hygiene.py` (branch) | 39 passed |
| `tests/test_hygiene.py` on its own | Passed (35 tests, part of the 39) |
| New test file run against a `git archive origin/main` copy | 3 failed (no doc), 1 passed (`test_scans_fire_on_planted_input` does not read the doc, which is expected) |
| Full no-key suite | Not run. In round 2 it is needed only if the fix touched files outside the list, and it did not. No other test file imports or reads the doc. |
| Simulated demo_check (127.0.0.1:4651, temp DB, throwaway access code) | 15/15 passed. Server stopped afterwards. |
| Claude-mode demo_check and llm_smoke | Not run here because this VM has no key. The separate local step runs them. |
| `git merge-tree --write-tree origin/main HEAD` | Clean (tree `db13a18`), no conflicts |

## Previous findings: reproduction

The probes edit a temp copy of the doc and run the branch's tests against it.

1. **Task type → model/effort pairing:** FIXED. The test now parses the table into a dict and checks the exact value for each row. Caught: gate row set to `haiku / low`; agent.py row downgraded to `sonnet / medium`; Jira and code rows swapped; review rounds `medium→low`; "three in parallel" dropped; gate row deleted while its text stays in the prose; wrong duplicate gate row placed after the real one.
2. **Guardrail reversals:** FIXED for all five original reversals. Caught: "gate is optional"; "Docs may skip the gate"; "may be disabled to save time"; "Writers open PRs"; "Run the full suite after every edit". Also caught: "Config tasks skip the gate" and "Small tasks can skip the gate", through the new negative check that the count of "skip the gate" must equal the count of "No task skips the gate".
3. **Local paths:** FIXED. Caught: `C:\Users\x`, `/workspace/…`, `~/…`, `/tmp/…`, `secrets/a.env`, `/home/…`. `C:/Users/…` with forward slashes is not in this test, but repo-wide `test_hygiene.py::test_no_path_on_somebodys_own_machine_anywhere` caught it when I planted it in the doc.
4. **Price forms:** FIXED, and the planted-input self-test now exists. Caught: `1499 rupees`, `500 INR`, `€50`, `Rs.  999`, `$5`, `₹ 1,499`, `USD 20`, `Rs1499`, `INR1499`, `£ 9`. Secret scans fire on planted `sk-ant-…`, `AKIA…` and `-----BEGIN … PRIVATE KEY-----`.
5. **"(two is the default)":** FIXED. The words are removed from rule 1. No test pins the removal, which is fine for a nit.

## Findings

None blocking.

These are optional hardening ideas. They are not regressions, and each goes beyond what the round-1 findings asked for:

- a. `_table` keeps the last row for each task, so a wrong duplicate row placed *before* the correct one (for example `| separate-session gate | haiku / low |` at the top of the table) passes. An indented wrong row also passes. A one-line assert that no task appears twice would close this.
- b. A new contradicting sentence passes as long as the pinned sentences stay in the doc. Missed examples: "The guardrail hooks can be turned off for docs work", "Writers open their own PRs when the orchestrator is busy", "The gate can be waived for small changes", "…and again after each change". No substring test can rule out every contradiction, so a human gate read is still needed for prose changes.
- c. The path scan misses `$HOME/…`, `/root/…`, `/opt/…` and `%USERPROFILE%\…`. The price scan misses `20 dollars`. The secret scan misses a bare `ANTHROPIC_API_KEY=<value>` assignment. None of these appears in the doc today.

## Doc lines for the orchestrator

None needed. The doc matches the ticket: five task-type rows with the exact ticket values, turn cap with stop-and-report, targeted tests and one full run before the gate, venv reuse, stable brief first, a mandatory separate-session gate (never the writer), one writer per file set, writers never open PRs, the tracking columns, hooks staying on, and the two-week reopen review. It has no local paths, secrets or Halley Desk pricing.
