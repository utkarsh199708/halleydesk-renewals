GATE PASSED

# Cloud gate: rr-bug-pay-tokens (RR-101, RR-104, RR-105, RR-125), round 9

- Tip judged: `3936d32` (origin/rr-bug-pay-tokens), diff `git diff origin/main...HEAD`.
- The parent branch `rr-13-reprice-hold` is already in origin/main, so origin/main is the true base.
- Fix round since round 8: two commits.
  - `d277d9d` (tests only, `tests/test_rr_pay_bugs_cloud_templates.py`, +75)
  - `3936d32` (`app/channel/whatsapp_cloud.py`, one line)
- Run with no Anthropic key. Claude-mode demo_check and llm_smoke were **not run here**; the separate local step runs them.

## Results

| Check | Result |
|---|---|
| Finding 1 re-probe: Cloud channel, opted-out owner, `paid` payment, real-build text | PASS: `payment_received`, `payment_received_no_policy` and `payment_received_hold_ended` were each SENT (1 POST each) |
| Finding 1 negative: the same three with `pending`, `failed` or no payment | PASS: all 9 REFUSED ("The owner has opted out…"), 0 POSTs |
| Adversarial: another renewal's `paid` payment, this renewal has none | PASS: all 3 REFUSED, 0 POSTs |
| Adversarial: receipt wording sent as a `session` message to an opted-out owner who paid | PASS: REFUSED (both new names) |
| Adversarial: receipt template with altered text ("…Click here to pay again.") | PASS: REFUSED, does not match the approved wording |
| Failing test first for the fix: `tests/test_rr_pay_bugs_cloud_templates.py` at `d277d9d` (before the fix) | 3 failed, 9 passed: the two opted-out SENT cases and the channel-equals-engine set check fail |
| Same file at the tip | 12 passed |
| All `tests/test_rr_pay_bugs_*.py` against a `git archive origin/main` copy | 52 failed, 19 passed (the bugs reproduce on the base) |
| All `tests/test_rr_pay_bugs_*.py` plus `tests/test_hygiene.py` on the branch | 106 passed |
| `tests/test_hygiene.py` alone | 35 passed |
| Full no-key suite (`env -u ANTHROPIC_API_KEY nice -n 10 … pytest -q -p no:cacheprovider`) | **6931 passed**, 0 failed, 0 skipped, 307.8 s. The real-Chrome ui_smoke tests ran and passed. |
| Simulated demo_check on 127.0.0.1:4651, temp DB under /tmp, throwaway access code | **15/15 passed** (0.6 s). Server stopped; "4300" does not appear in its log. |
| Claude-mode demo_check, llm_smoke | NOT RUN (no key in this VM); the local step runs them |
| `git merge-tree --write-tree origin/main HEAD` | Clean (tree `a9e2ef2`), no conflicting files |
| Protected files: `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `docs/KNOWN_ISSUES.md`, `.claude/**`, `web/**`, `app/quotes/*`, `app/ai/*` | Not touched |

### Previous findings, re-checked

1. **[important] Cloud channel refused the two no-policy receipts to an opted-out owner who paid: FIXED.**
   - `whatsapp_cloud.PAYMENT_TEMPLATES` now lists the same four names as `app.engine.send.PAYMENT_TEMPLATES`.
   - A new test asserts that the two sets are equal, so they cannot drift apart again.
   - The new tests cover:
     - SENT for all three receipts with a `paid` payment;
     - REFUSED for all three with only a `pending` payment.
   - The independent re-probe is in the table above.
   - The probe is `_gate_probe_r9_tmp.py` in the gate scratchpad. It was copied into `tests/` for the run, then removed, and is not committed.
2. **[nit] Files outside the writer's list.**
   - The only new item this round is the one-line `PAYMENT_TEMPLATES` edit in `app/channel/whatsapp_cloud.py`. This is the fix the round 8 gate recommended. It is in a file already approved for TEMPLATE_SPECS (round 5); the orchestrator should record approval for this line too.
   - The rest of the list is unchanged from round 8 and was approved earlier:
     - `app/api/policy.py`, `app/channel/templates.py`, `app/engine/conversation.py`, `app/engine/handlers.py`, `app/engine/send.py`, `app/main.py`
     - `docs/compliance/template-register.md`, `scripts/compliance_pack.py`
     - pinned one-line edits in `tests/test_channel.py`, `tests/test_engine.py`, `tests/test_payments.py`, `tests/test_review_fixes.py`, `tests/test_seed.py`, `tests/test_verify_fixes.py`

## Findings

(none)

## Doc lines for the orchestrator

- Approval record: `app/channel/whatsapp_cloud.py` `PAYMENT_TEMPLATES` now includes `payment_received_no_policy` and `payment_received_hold_ended`. This lets them reach an opted-out owner who has a `paid` payment, under PRD 4.8 (rr-bug-pay-tokens round 9, outside the writer's list, recommended by the round 8 gate).
- The Claude-mode demo_check and llm_smoke for this tip (`3936d32`) still need the local keyed step.
