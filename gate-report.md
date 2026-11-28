GATE FAILED

# Gate report: rr-bug-pay-tokens (RR-101, RR-104, RR-105, RR-125), round 8

Tip checked: `49fcff3` (origin/rr-bug-pay-tokens), base `c45c29d` (origin/main). Since round 7 the branch has only merge commits from main (`ed7610a`, `49fcff3`). There is no new fix commit, so round 7 finding 1 was not addressed.

Claude-mode demo_check and llm_smoke were NOT run here, because this VM has no Anthropic key. A separate local step runs them.

## Results

| Check | Result |
|---|---|
| Re-probe finding 1 (Cloud channel, opted-out owner with a `paid` payment, real-build text) | **FAIL.** `payment_received` is SENT. `payment_received_no_policy` and `payment_received_hold_ended` are REFUSED: "The owner has opted out, so no message is sent." |
| Negative case (same owner, payment `pending`): all three receipts | Refused (correct) |
| Re-check finding 2 (`tests/eval/test_providers_guards.py`) | Resolved. No longer in `git diff origin/main...HEAD`, because main has the same UTF-8 fix (`12d2d71`). |
| Diff vs origin/main | 31 files. Outside the list: only files approved in earlier rounds (see finding 2). Not touched: tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, scripts/*smoke*, scripts/demo_check.py, docs/KNOWN_ISSUES.md. |
| Full no-key pytest (`env -u ANTHROPIC_API_KEY`) | **6924 passed**, 0 failed, 0 errors (303 s). The ui_smoke Chrome tests also passed. |
| tests/test_hygiene.py alone | 35 passed |
| Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | **15/15 passed**. Server stopped. Nothing left listening on 4650-4699 or 4300. |
| New tests vs a `git archive origin/main` copy | 48 failed, 16 passed. At least one test fails in each of the 9 `tests/test_rr_pay_bugs_*.py` files. All pass on the branch. |
| RR-101 over HTTP (walk Rohan to policy, reset, walk again; new rows reuse the same ids, e.g. policy 3) | Old `/pay/{token}`: 400 "This link is not valid". Old `/submit` with `outcome=paid`: 400. Old policy PDF link: 403. New links: 200 (PDF / "Already paid"). |
| RR-101 adversarial tokens (truncated, last char flipped, dot removed, 600-char garbage, ".") | All 400 "This link is not valid", none 500 |
| RR-125 over HTTP (person takes over at payment_pending) | `GET /pay/{token}`: 200 three times, hold copy, "Nothing was charged", no submit button. POST submit while held: 409 "This payment is on hold", nothing paid. After release: GET 200 with Pay form. |
| RR-104 / RR-105 (engine paths) | Covered by the new tests (late paid after close / after hold end: no policy, handoff, the no-policy receipt template). On the simulator they pass. On Cloud with opt-out they fail: finding 1. |
| Merge-readiness: `git merge-tree --write-tree origin/main HEAD` | Clean, no conflicting files. origin/main is already an ancestor of HEAD. |

## Findings

1. **[important] Still open from rounds 6 and 7: on the Cloud channel, an opted-out owner who paid gets no message on the RR-104 and RR-105 paths.**
   - `app/channel/whatsapp_cloud.py:115` still reads `PAYMENT_TEMPLATES = ("payment_received", "policy_issued")`.
   - `_allowed_after_opt_out` (line 293) lets only those two names reach an opted-out owner with a `paid` payment (PRD 4.8).
   - The engine (`app/engine/send.py:38`) lists four names, so it sends `payment_received_no_policy` and `payment_received_hold_ended`, and the adapter then refuses them.
   - Re-probe this round: through `WhatsAppCloudChannel.send` to the mock Cloud server, with `opted_out_at` set and a `paid` payment, using real-build text (demo line stripped):
     - `payment_received`: SENT (1 POST)
     - `payment_received_no_policy`: REFUSED
     - `payment_received_hold_ended`: REFUSED
   - The same three with a `pending` payment are refused (correct).
   - Effect: on main this owner gets `payment_received`. On this branch the closed-renewal late payer (RR-104) and the hold-ended late payer (RR-105) who opted out get nothing on Cloud.
   - Fix (outside the writer's list, so the orchestrator must approve it, as for TEMPLATE_SPECS in round 5):
     - add the two names to `whatsapp_cloud.PAYMENT_TEMPLATES`, or derive the tuple from `app.engine.send.PAYMENT_TEMPLATES`;
     - add a test that sends both receipts through `WhatsAppCloudChannel.send` to an opted-out owner with a `paid` payment and expects them SENT;
     - add a negative case: no `paid` payment means refused.
   - The probe used is in the gate scratchpad as `_gate_probe_r8_tmp.py`. It reuses fixtures from `tests/test_rr18_cloud_send.py`. It was copied into `tests/` only for the probe run, then removed, and is not committed.

2. **[nit] Files outside the writer's list. All were approved in earlier rounds; there is nothing new this round.**
   - `app/api/policy.py`, `app/channel/templates.py`, `app/channel/whatsapp_cloud.py` (TEMPLATE_SPECS only), `app/engine/conversation.py`, `app/engine/handlers.py`, `app/engine/send.py`, `app/main.py`
   - `docs/compliance/template-register.md`, `scripts/compliance_pack.py`
   - pinned one-line edits in `tests/test_channel.py`, `tests/test_engine.py`, `tests/test_payments.py`, `tests/test_review_fixes.py`, `tests/test_seed.py`, `tests/test_verify_fixes.py`
   - Round 7's `tests/eval/test_providers_guards.py` item is resolved: the diff against main is empty now that main carries the same change.

## Doc lines for the orchestrator

- None new. Once finding 1 is fixed, the PRD 4.8 exception list in the compliance register (`docs/compliance/template-register.md`) should name all four receipt templates that may reach an opted-out owner who paid.
