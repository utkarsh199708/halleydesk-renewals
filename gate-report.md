GATE PASSED

# Cloud gate: RR-68 named POSP (`rr-68-posp`), round 2

Head checked: `d9afd75` (origin/rr-68-posp). Base: origin/main `ca9c1b1`. Checked out detached and read-only. No product code or tests were edited.

Previous findings: none were listed for this round, so there was no finding to reproduce. Every step was run in full.

## Results

| # | Check | Result |
|---|-------|--------|
| 1 | Diff scope (`git diff origin/main...HEAD --stat`, 9 files) | PASS. Every file is on the allowed list. `tests/test_engine.py` is an existing test that pinned the shape: one test now passes `qualified_person` on the record (allowed: "existing tests pinning the feed/policy shape"). No edits to test_hygiene.py, hygiene_hashes.json, docs/demo-script.md, scripts/*smoke*, scripts/demo_check.py, docs/KNOWN_ISSUES.md or any do-not-touch path. `app/data/v2_renewals_due.json` and `scripts/gen_demo_feed.py` are unchanged: the mock adapter adds the synthetic person to each item it serves, and the sample file keeps the PRD 7.1 shape. |
| 2 | Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 ... pytest -q -p no:cacheprovider`) | PASS. 4285 passed in 142 s, 0 failed, 0 errors. The real-Chrome ui_smoke tests ran and passed in this VM. |
| 2b | `tests/test_hygiene.py` on its own | PASS. 35 passed. |
| 2c | Test files that touch changed modules (`tests/test_rr68_posp.py`, `tests/test_engine.py`) | PASS. 224 passed. |
| 3 | Simulated demo_check (port 4651, temp DB, throwaway code) | PASS. 15/15. The policy PDF is 2828 bytes. The server was stopped. |
| 4a | New tests on the base code: branch test file run on a `git archive origin/main` copy | FAIL on base, as required. Collection error: `No module named app.policy.posp`. |
| 4b | New tests with the branch's `posp.py`/`models.py`/`mock.py` but the base `issue.py`/`pdf.py`/`builders.py` | FAIL on base, as required. 105 failed, 26 passed. Every refusal, PDF, write-back, capture-at-issue and engine-flag test fails. Only the pure helper and feed-shape tests pass. |
| 4c | Adversarial probes through the real HTTP path (15 variants) | PASS for the stated rules (details below). Non-blocking observations are listed after the findings. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | PASS. Clean (tree `7cee02f`), no conflicting files. |
| - | Claude-mode demo_check and llm_smoke | NOT RUN HERE. There is no Anthropic key in this VM. A separate local step runs them. |

### HTTP probes (step 4c)

Method: start the server on 127.0.0.1:4652 with a temp DB in simulated mode. Run demo_check steps 1 to 11 for Rohan. Rewrite Rohan's stored `record.qualified_person` in SQLite. Pay on the simulated page (step 12). Then read the renewal, the policy, the `renewed_policy` outbox row and the PDF over HTTP.

| Variant | Outcome |
|---|---|
| Untouched (positive) | issued. Person on the policy, in the write-back and in the PDF (id and name found in the PDF text). |
| No block, unlisted dealer DLR-999 | refused. handled_by=operator, reason "payment confirmed but the policy could not be issued", payment stays paid, no policy, no write-back. |
| No block, listed dealer (fallback) | issued with the dealer's synthetic POSP. This is the documented behaviour. |
| `person_id` "N/A" | refused, flagged for a person |
| name of 3 zero-width spaces | refused, flagged for a person |
| role "agent" | refused, flagged for a person |
| role missing | refused, flagged for a person |
| block is a string | refused, flagged for a person. The import did not crash. |
| role " posp " | issued, normalised to POSP |
| name with a leading RTL override | issued. The override is stripped and "Priya Sample" is kept. |
| name "undefined", "nan", "[object Object]", "Not available"; `person_id` "0000" | issued under that text. See observation 1. |

The server log shows the clear internal error 12 times: `PolicyRefused: No qualified person (POSP or BQP) is named for this renewal in the v2.0 data, so the policy cannot be issued...`

## Findings

(none)

## Non-blocking observations (for the orchestrator; not gate failures)

1. **Some placeholder strings still count as a person.** `app/policy/posp.py` has a `PLACEHOLDERS` list. It catches what the contract promises: N/A, None, null, TBD, Unknown and others. It does not catch the null artefacts that JS and pandas produce ("undefined", "nan", "[object Object]"). It also does not catch an all-zero id longer than one digit ("0000"; "0" alone is caught). Each of these reaches the PDF and the write-back as the named person. The module comment says the list covers "what a mishandled null becomes", so a follow-up could add these strings, or a POSP/BQP id format check once compliance confirms the id format. This is not a stated rule of the ticket, and the contract only lists the five placeholders it promises.
2. **Refused after payment.** The person is checked at issue, which comes after the customer has paid. That is what the task asked for ("issuance is refused ... flagged for a person"), and the engine and payments code is off limits for this ticket. On the engine's existing failure path the transaction rolls back, so the renewal stays `payment_pending` while the payment is `paid` and the operator holds the case. The new test pins this behaviour. A later ticket could check the person before the pay link is sent.
3. **Where the summary card should call `posp_line`.** The helper `app.policy.posp.posp_line(policy_or_renewal)` exists and is tested. It reads a record, a RenewalDue, a renewals row or an issued policy, and returns None when no person is named. The card in `app/engine/cards.py` does not call it yet, because that file is off limits. The orchestrator should track wiring it into the summary card in a follow-up.

## Doc lines the orchestrator should add

- KNOWN_ISSUES (orchestrator to decide): "RR-68: placeholder detection for the qualified person is a word list. The strings 'undefined', 'nan', '[object Object]' and all-zero ids are not yet refused. The id format is to be confirmed with compliance."
- KNOWN_ISSUES: "RR-68: the summary card does not yet show the qualified person. `app.policy.posp.posp_line` is ready for `app/engine/cards.py`."
- KNOWN_ISSUES: "RR-68: a missing person is found only at issue, after payment. The case goes to a person with the payment kept."
- Contract already says the rule date (1 Jan 2027, Insurance Intermediaries Amendment Regulations 2026) is "to confirm with compliance". Nothing more to add.
