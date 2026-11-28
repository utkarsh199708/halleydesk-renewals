GATE FAILED

# Cloud gate: RR-101 / RR-104 / RR-105 / RR-125 pay token bugs (`rr-bug-pay-tokens`), round 7

Tip judged: `ed7610a` (detached `origin/rr-bug-pay-tokens`). Base: `origin/main` `7ccfaa9`. Diff: `git diff origin/main...HEAD`.

Since round 6, the branch has only merges of `origin/main` (`7b46fa8`, `2de0812`, `ed7610a`) and one new commit, `1c795a2` (Windows CI: `tests/eval/test_providers_guards.py` reads files as UTF-8). **No commit addresses round 6 finding 1.**

## Results

| Check | Result |
|---|---|
| Round 6 finding 1 (Cloud adapter opt-out list lacks the two new receipts) | **STILL FAILS.** `app/channel/whatsapp_cloud.py:115` is still `PAYMENT_TEMPLATES = ("payment_received", "policy_issued")` |
| Finding 1 re-probe: `WhatsAppCloudChannel.send` to the mock server, opted-out owner, payment `paid`, real-build text (demo line removed) | `payment_received` SENT. `payment_received_no_policy` REFUSED. `payment_received_hold_ended` REFUSED. Both refusals say "The owner has opted out, so no message is sent." |
| Engine copy `app/engine/send.py:38` | Lists all four names, so the engine and the adapter still disagree. `app/engine/stopguard.py` (from main) reads the engine copy, `outbound.PAYMENT_TEMPLATES`. |
| Diff stat: files outside the writer's list | See finding 2. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*` or `scripts/demo_check.py`. No edits to `docs/KNOWN_ISSUES.md`. |
| Full no-key suite (`env -u ANTHROPIC_API_KEY ... pytest -q`) | **6924 passed, 0 failed** (272 s). No ui_smoke or Chrome failures. |
| `tests/test_hygiene.py` on its own | 35 passed |
| Simulated `demo_check` (127.0.0.1:4651, temp DB, throwaway code) | **15/15 passed**. Server stopped. |
| Claude-mode demo_check and llm_smoke | **Not run here** (no Anthropic key in this VM). A separate local step runs them. |
| New tests on base (`git archive origin/main` + the branch's `tests/test_rr_pay_bugs_*.py`) | Every file has failing tests on base: closed_paid 3F; cloud_templates 4F/1P; late_paid 10F/2P; late_paid_chat 4F; odd_structure 10F/4P; on_hold_page 1F/1P; reseed 6F/1P; round4 6F/7P; tokens 4F. All 74 pass on the branch. |
| Live HTTP adversarial pass, RR-101 (127.0.0.1:4652, simulated) | Reset, walk Rohan, pay, keep the pay and PDF links. Reset, walk Rohan again (new link). Old pay link GET: 400 with no Pay button. Old submit: 400. Old PDF: 403. New link: 200. The new payment is still unpaid. |
| Malformed or tampered tokens (6 cases: last char flipped, signature dropped, 600 characters, garbage, empty signature, three parts) | GET 400 and submit 400 for every case. No 500 in the server log. |
| Port 4300 | Never used. Both gate servers (4651, 4652) were stopped; afterwards no `run.py` process remained and no port answered. |
| `git merge-tree --write-tree origin/main HEAD` | Clean (`ea2d3e2`), no conflicting files |

## Findings

1. **[important] Still open from round 6: on the Cloud channel, an opted-out owner who paid still gets no message on the RR-104 and RR-105 paths.**
   `app/channel/whatsapp_cloud.py:115`: `PAYMENT_TEMPLATES = ("payment_received", "policy_issued")` is unchanged.
   - `_allowed_after_opt_out` (line 293) lets only those two names reach an opted-out owner with a `paid` payment (PRD 4.8).
   - The engine copy (`app/engine/send.py:38`) also lists `payment_received_no_policy` and `payment_received_hold_ended`, so the engine sends them.
   - Re-probe: through `WhatsAppCloudChannel` to the mock server, with a renewal that has `opted_out_at` and a `paid` payment, and real-build text: `payment_received` is sent, and both new receipts are refused ("The owner has opted out, so no message is sent.").
   - Effect: on main, this owner gets `payment_received`. On this branch, the closed-renewal late payer (RR-104) and the hold-ended late payer (RR-105) who opted out get nothing on Cloud.
   - Fix (outside the writer's list, so the orchestrator must approve it, as in round 5):
     - add the two names to `whatsapp_cloud.PAYMENT_TEMPLATES`, or derive it from `app.engine.send.PAYMENT_TEMPLATES`;
     - add a test that sends both receipts through `WhatsAppCloudChannel.send` to an opted-out owner with a `paid` payment and expects them SENT;
     - add a negative case: no `paid` payment means refused.
   - The probe used is saved in the gate scratchpad as `_gate_probe_r7_tmp.py`. It was not committed, and it was removed from `tests/` before the full run.

2. **[nit] Files outside the writer's list.**
   - **Already approved in earlier rounds (commit messages say "orchestrator approved", or rr-18's adapter):**
     - `app/api/policy.py`, `app/channel/templates.py`, `app/channel/whatsapp_cloud.py` (TEMPLATE_SPECS only), `app/engine/conversation.py`, `app/engine/handlers.py`, `app/engine/send.py`, `app/main.py`
     - `docs/compliance/template-register.md`, `scripts/compliance_pack.py`
     - pinned one-line edits in `tests/test_channel.py`, `tests/test_engine.py`, `tests/test_payments.py`, `tests/test_review_fixes.py`, `tests/test_seed.py`, `tests/test_verify_fixes.py`
   - **New this round: `tests/eval/test_providers_guards.py` (`1c795a2`).** This adds `encoding="utf-8"` to three `read_text()` calls so the guards pass on Windows. It is harmless, and the full suite passes with it. It fixes main's Windows CI, though, not RR-101/104/105/125. The orchestrator should approve it here or move it to its own PR on main.

## Doc lines for the orchestrator

- `docs/compliance/template-register.md` (already on the branch) lists the two new templates. Once finding 1 is fixed, note there that both are PRD 4.8 opt-out exceptions on the Cloud channel, as `payment_received` is.
- Report note: Claude-mode demo_check and llm_smoke were not run in this cloud gate. They are still owed by the local step.
