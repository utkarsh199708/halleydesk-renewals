GATE FAILED

# Cloud gate: RR-81 ops docs (`rr-81-ops-docs`), round 1

Branch head `1fd1115`, merge base `b9be754`, origin/main `acd0163` (main has moved on by RR-100 cost telemetry; the merged tree was re-tested too).
The product is unchanged and every suite is green. The gate fails on three findings, all in the writer's own files: the new test does not check two command blocks that are really in the pack, external links in any form other than an inline link go unchecked, and one alert depends on a signal the product does not record.

## Results

| Step | Check | Result |
| --- | --- | --- |
| 1 | Files changed against the allowed list | PASS. 14 files: 13 new `docs/ops/**` Markdown files and the new `tests/test_rr81_ops_docs.py`. No change to product code, `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `docs/KNOWN_ISSUES.md`, `docs/PRD.md` or `.claude/**` |
| 2 | Full no-key pytest (`env -u ANTHROPIC_API_KEY`) | PASS. 4084 passed, 0 failed, 0 skipped, 92 s. No ui_smoke failures (none ran red) |
| 2 | `tests/test_hygiene.py` on its own | PASS. 35 passed |
| 2 | `tests/test_rr81_ops_docs.py` on its own | PASS. 48 passed |
| 3 | Simulated demo_check (127.0.0.1:4651, temp DB under /tmp, throwaway access code) | PASS. 15/15. `/healthz` ok, assistant "Simulated (RENEWALS_LLM=simulated)". Server stopped |
| 3 | Claude-mode demo_check and `llm_smoke` | NOT RUN here (no key in this VM). A separate local step runs them |
| 4 | New test on a `git archive origin/main` copy | PASS (fails as it should). 17 failed (every pack-dependent test), 31 passed (the checker self-tests, which read only repo facts) |
| 4 | Doc claims checked against the code | PASS with one exception (finding 3). Checked: the `/healthz` fields and the six modes, the header strings, `RENEWALS_LLM` choices, the payment reject reasons (`amount_mismatch` with expected/received, `unknown_payment`, `already_paid`, `reference_in_use`), signature rejections audited as `payment_event_rejected`, "The channel failed (...)", the kinds of `v2_push_failed` and that a failed push returns False, the importer skipping items it has seen, the opt-out exceptions, a reply stopping the schedule, `export_downloaded {what, rows}`, `payment_link_paused` on takeover, `needs_person`/`tat` in `app/metrics.py`, `problems` filled by `app/main.py`, the run.py default bind 127.0.0.1, and that RR-16 and RR-25 are not on main |
| 4 | Adversarial inputs against the new checkers (31 planted cases) | FAIL. See findings 1 and 2 and note 4 |
| 4 | No prices or fees, synthetic data, no external targets in the pack | PASS. No price, fee or cost text; the only digit run is the synthetic `+910000000101`; every URL is 127.0.0.1 |
| 5 | `git merge-tree --write-tree origin/main HEAD` | PASS. Clean, no conflicts (tree `b32530b`). On the merged tree, the new test plus hygiene give 83 passed |

## Findings

1. **Indented fenced code blocks are never checked, and the pack has two.** `FENCE` in `tests/test_rr81_ops_docs.py` requires the opening ```` ``` ```` at column 0. A fence indented inside a list item is not treated as code: its lines are neither command-checked nor removed from the prose. The pack has two such blocks: `docs/ops/slos.md:40-42` and `docs/ops/runbooks/model-outage.md:19-21`. Both are valid today, but nothing checks them. `docs/ops/README.md` says every command in a code block is checked, so the test does not deliver what the pack claims.
   - Repro: `"1. Run:\n\n   ```bash\n   curl -s https://status.vendor.test/api\n   .venv/bin/python scripts/not_here.py\n   ```\n"` passes `citation_problems` with no problem reported. The same block at column 0 is caught.
   - Fix: allow leading whitespace in `FENCE`, for example `^[ \t]*```(\w*)\n(.*?)^[ \t]*```` (and strip each line before checking), and add this case to `test_citation_check_catches`.
2. **The "no external network targets" rule is checked for inline links and bash-block URLs only.** None of these are caught: a reference-style link (`[s][1]` with `[1]: https://status.vendor.test`), an autolink (`<https://status.vendor.test>`), a bare URL in prose, a `curl` to a host written without a scheme, or a URL in an untagged or ```` ```text ```` fence. The pack has none of these today, but the test is meant to guard it.
   - Fix: run one scan over the whole file for every `https?://` host that is not 127.0.0.1 or localhost, plus reference-link definitions, and add the planted cases above.
3. **AL-12 depends on a signal the product does not record, and it is not listed under "Instrumentation to add".** `docs/ops/alerting.md` AL-12 alerts on "Failed console logins ... a sustained burst from one address", with `app/security.py` as the source. Failed logins are not audited or logged: `note_failed_login()` keeps a process-local list of timestamps, with no client address, used only for the one-minute global limit (`app/api/auth.py:77-81` returns 401/429). Nothing records "from one address" anywhere. The task's rule is "where a metric does not exist, say so and list it under 'Instrumentation to add'".
   - Fix: mark AL-12 as not measured today, and add a numbered item to the instrumentation list in `docs/ops/slos.md`: failed-login and rate-limit counts, by source address if wanted. Until then the only source is the 401/429 lines in the host's request logs.

### Notes (not blocking, for the writer's next round)

4. Other checker gaps found while probing, missed on 0 of 3 or more tries each:
   - Paths: a backticked path with a trailing slash (`app/scheduler/`) or a line reference (`app/scheduler.py:12`) is skipped, not checked.
   - Routes: `PATCH`, and any route outside the listed prefixes (for example `/metrics`), are skipped.
   - Commands: `./scripts/x.sh` and `cd scripts && python fake.py` are skipped. So is an env var written with a value (`RENEWALS_MADE_UP=1`).
   - `text_problems` catches only Indian mobiles and ₹/INR/Rs/$/USD. A US, UK or Indian landline number, €, GBP, "rupees", "/month" and "we commit to 99.9%" all pass.
   - `heading_problems` accepts a section whose only body is a sub-heading or an HTML comment.
   - Tightening the cases the pack is likely to hit (trailing-slash paths, other currencies) is cheap.
5. The `/healthz` `assistant.replies` and `assistant.fallbacks` counters are in-process: they reset on a restart and on a demo reset (`app/ai/__init__.py`). SLO-3, AL-3 and AL-4 read them as rates. The pack should say that the monitoring tool must take deltas between probes, and that a restart (including the `RENEWALS_LLM` switch in the model-outage runbook) zeroes them. The audit rows (`audit:assistant_fallback`) are the durable source.
6. Bare backticked reason and kind tokens (`amount_mismatch`, `renewed_policy`, `kind`, `reason`) are not checked by design. I checked them by hand and all exist in the code.

## Doc lines for the orchestrator

- KNOWN_ISSUES candidate, if RR-81 merges as is: "docs/ops AL-12 (failed console logins) has no product signal; failed logins are not audited or logged with an address." Not edited by this gate.
- Release and ops: the Claude-mode demo_check and `scripts/llm_smoke.py` for this branch were not run in the cloud gate (no key). The separate local step must run them. This change is docs only, so no assistant behaviour changed.
