GATE FAILED

# Cloud gate: RR-27 load, failure and security drills (`rr-27-drills`), round 1

Head checked: `6c09d14` (detached, read-only). Merge base with origin/main: `e41bdd5` (the #53 merge). origin/main is now `97daf13`, so the branch is behind main by several merges (#65, #67, #51, #38, #69). The branch is not stacked.

Claude-mode demo_check and llm_smoke were **not** run here, because this VM has no Anthropic key. The orchestrator's separate local key step runs them.

## Results

| # | Step | Result |
|---|---|---|
| 1 | `git diff origin/main...HEAD --stat` scope | 5 files, +2326 lines, all NEW under `scripts/drills/` (`_common.py`, `load.py`, `failures.py`, `idempotency.py`, `restart.py`). Nothing outside the allowed list. No edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, scripts/*smoke*, scripts/demo_check.py, app/** or web/**. **But several required deliverables are missing (finding 1).** |
| 2a | Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`) | **5839 passed** in 231.9 s, 0 failed, 0 errors (the real-Chrome ui_smoke tests passed too). No test from this branch is in that count: the branch adds no tests. |
| 2b | tests/test_hygiene.py on its own | 35 passed |
| 3 | Simulated demo_check on 127.0.0.1:4651 (temp DB, throwaway access code) | **15/15 passed** in 0.5 s. Server stopped afterwards, and the port was confirmed free. |
| 4a | New tests fail on base, pass on branch | **Not possible: there are no new tests** (`tests/drills/` does not exist). See finding 1. |
| 4b | Drill scripts, full mode (run from the repo, stdout only) | load: exit 0, 7 PASS (1,400 renewals, 1,104 eligible, 5,720 sends, deliver p50 3.88 ms / p90 4.81 ms, 0 tick errors, slowest tick 5.45 s, 33 s total). failures: exit 1, 12 PASS / 3 FAIL / 1 SKIPPED. idempotency: exit 1, 11 PASS / 1 FAIL / 1 SKIPPED. restart: exit 1, 1 PASS / 3 FAIL (includes the SIGKILL of a real server, R4 PASS). Every FAIL is a product defect the drill reports, not a crash of the drill. |
| 4c | Drill scripts, `--fast`, run twice | Each script takes 0.7 to 2.2 s (about 6 s in all). PASS/FAIL/SKIPPED per check were the same in both runs, so the fast modes are deterministic. No `/tmp/rr27-drill-*` folders and no uvicorn processes were left behind. |
| 4d | Adversarial checks on the harness | LiveServer refuses ports 4300, 4649 and 4700 and accepts 4651. `raw_http(4300)` is refused. A `Finding` with an unknown severity is refused. `sandbox()` removes `ANTHROPIC_API_KEY` and `RENEWALS_*` inside the block and puts them back afterwards. Percentile is correct (p50 5, p90 9 on 1..10). No external URLs (the only non-local one is a never-sent `api.anthropic.invalid` fake request). No Halley Desk prices, fees or terms. |
| 4e | Spot-check that the reported defects are real (read the product code) | F-IDEM-1 is confirmed: `app/payments/service.py` `apply_event` never checks `link_expires_at` or the quote hold, while `link_refusal` (pay page) does. F-RESTART-1 is confirmed: `app/api/pay.py` `process_callback` commits the payment, then calls `_notify_engine` separately, and a retried event is `duplicate`, so nothing ever re-notifies. F-FAIL-1 is confirmed: in `app/scheduler/tick.py` `_send_one`, a channel refusal calls `queue.record_dropped`, which is intended per the comment but means the owner misses that step. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean: tree `f852e53`, no conflicting files. |

## Findings

1. **BLOCKING: the deliverable is incomplete. A third of the ticket and every test are missing.** Compared with the writer's task and its "Files you may change" list:
   - Drill (5), the endpoint security review, does not exist. That covers unauthenticated console/api access, token tampering, replay at the HTTP layer, oversize body, malformed JSON, path traversal on document routes, the rate of bad requests, and the required table of every route and its access rule. The `raw_http` helper in `_common.py` was written for it but nothing uses it.
   - `scripts/drills/run_all.py` (the runner) is missing.
   - `tests/drills/*` is missing. These are the deterministic fast versions in the normal suite, under 30 s, and the task says tests first. As a result, nothing in pytest exercises the drills, and step 4a cannot be run.
   - `docs/drills/README.md` and `docs/drills/reports/**` are missing. There is no generated report and no final findings list with severity and suggested ticket titles, which the task requires. The findings exist only as `Finding(...)` objects printed to stdout.

   The two commits look like a work in progress (17:37 and 17:41 UTC today).

2. **Should-fix: merge origin/main and re-check the SKIPPED reasons.** The branch base predates #67 (RR-18 WhatsApp Cloud channel with its mock server), which is now on main. I13 is SKIPPED because "the simulated channel's inbound route carries no channel message id", but webhook redelivery can now be drilled through the Cloud mock's webhook, which carries message ids. Either drill it or update the reason. V6 (v2.0 pricing, payment link and issuance) is still a valid SKIP while #55 is open.

3. **Should-fix (design): the drill scripts exit 1 whenever they find a known product defect.** As written, the fast tests and `run_all.py` will face a choice:
   - fail on main (a red suite), or
   - be written to ignore FAIL rows, which would weaken the check.

   The fast tests should assert the exact expected status of each check, with known-defect checks pinned to their finding id. That way a drill that breaks, or a defect that gets fixed, flips a test either way. `run_all.py` should report "found defects" separately from "drill error".

4. **Nit:** `_common.raw_http` refuses only port 4300. Unlike `LiveServer`, it does not enforce 4650-4699.

5. **Observation:** synthetic mobiles `+9100000001NN` repeat every 100 renewals, so the 1,400-renewal book shares 100 numbers. This is harmless for the send-only load drill. Any future inbound or channel load drill keyed by mobile would route wrongly, so it should use unique numbers.

## Doc lines for the orchestrator

These are product defects the drills already found, recorded with repros in the drill output and not fixed (no product code was changed). They should go into the final drills report or tickets once the writer adds `docs/drills/reports/`. Severities are as the writer assigned them in the scripts.

- **F-RESTART-1:** a crash between the payment commit and `_notify_engine` (R1/R2/R3) leaves the payment paid with no policy, or a policy with no receipt or policy message. After a restart nothing recovers it: the provider retry is `duplicate`, the tick does nothing, and the pay page tells the owner "the renewal was closed first", which is false. (`app/api/pay.py` `process_callback`)
- **F-IDEM-1:** a signed paid event whose `occurred_at` is after the price hold ended is applied, and the policy is issued at the expired price. The pay page would refuse the same payment with 410. (`app/payments/service.py` `apply_event`, FR-14)
- **F-FAIL-1:** a reminder the channel refuses during an outage is recorded as dropped and is not retried when the channel returns. Step 1 then goes out on step 2's day, about 15 days late. (`app/scheduler/tick.py` `_send_one`)
- **F-FAIL-2:** if the channel is down when a payment is confirmed, the receipt and the policy message are never resent once it is back, and asking for the policy does not give the owner the document link.
- **F-FAIL-3:** when v2.0 is down and the record names no qualified person, the payment stands and a person is brought in, but the owner gets no receipt or payment acknowledgement (R-13, FR-61).
- **Load observation:** about 70% of send time is spent in stop-condition checks that read the whole book. A whole-book tick is projected to pass 60 s at about 6,500 renewals. This is not a defect at pilot volume.
