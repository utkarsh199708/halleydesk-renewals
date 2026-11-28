GATE PASSED

# Cloud gate: rr-fix-bug-pay-tokens (RR-101 fix branch for PR #32), round 1

Tip judged: `b0f1496` (origin/rr-fix-bug-pay-tokens). Base for the diff: origin/rr-bug-pay-tokens `7b46fa8`.
There are two commits: `b491398` (the failing test first) and `b0f1496` (the fix).

## Results

| Check | Result |
|---|---|
| Step 1: `git diff origin/rr-bug-pay-tokens...HEAD --stat` | 2 files: `app/channel/whatsapp_cloud.py` (+2/−1) and new `tests/test_rr_pay_bugs_cloud_opt_out.py` (+126). `whatsapp_cloud.py` is already changed on the parent branch, so it is in the writer's list, and it is the file round 6 named as the required fix. No out-of-list files. |
| Protected files (`tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `docs/KNOWN_ISSUES.md`) | Untouched |
| Round 6 finding 1 (the Cloud adapter's opt-out list lacks the two new receipts) | **CLOSED**. `wc.PAYMENT_TEMPLATES` now has the same set as `app.engine.send.PAYMENT_TEMPLATES`, and a test pins the two sets equal. The list is copied, not imported, because importing it would make an import cycle (the engine imports the channel). The equality test guards against the two drifting apart. |
| Step 2: full no-key suite (`env -u ANTHROPIC_API_KEY nice -n 10 pytest -q -p no:cacheprovider`) | **6549 passed**, 0 failed, 0 skipped (5 min 19 s). This includes the ui_smoke tests, which rendered fine in this VM. |
| `tests/test_hygiene.py` alone | 35 passed |
| Step 3: simulated demo_check (127.0.0.1:4651, temp DB under /tmp, throwaway access code) | **15/15 passed** (0.7 s). The server was stopped; afterwards nothing was listening on 4651 or 4300 (checked in /proc/net/tcp). |
| Step 4: new test file against a `git archive origin/rr-bug-pay-tokens` copy | **7 failed, 9 passed**. The 7 that fail are exactly the new-receipt cases: the set-equality test, the adapter send of `payment_received_no_policy` / `payment_received_hold_ended` in states `payment_pending` and `closed`, and the engine `outbound.send` over Cloud for both. The 9 that pass check `payment_received` (unchanged) and the negative "no paid payment means refused" cases, which should hold on both versions. On the branch: 16/16 pass. |
| Step 4: adversarial inputs (11 checks, through `WhatsAppCloudChannel().send` and `outbound.send` against the mock Cloud server, both new templates) | All behave correctly. (a) The opted-out owner has no paid payment, and a *different* renewal has a paid one: refused by both adapter and engine, no POST. (b) A new receipt name with `category="session"`: refused. (c) A number suppressed by the Cloud API, with a paid payment: refused with the suppression reason, no POST. (d) Tampered receipt text with a paid payment (an added link; a changed amount plus a sales line; a whole different body): all refused by template matching. (e) A non-payment template (`renewal_first`) to an opted-out owner who paid: refused "opted out". (f) Odd payment statuses (`refunded`, `PAID`, `"paid "`) cannot even be inserted: the schema CHECK allows only pending/failed/paid. With pending/failed/no payment, the branch's own tests show refusal. |
| Step 5: `git merge-tree --write-tree origin/main HEAD` | Clean (`a28f028`), no conflicts. origin/main has no commits that the base lacks. |
| Claude-mode demo_check and llm_smoke | NOT run here (no Anthropic key in this VM). A separate local step runs them. |

## Findings

(none)

## Notes for the orchestrator (no action required by the gate)

- The engine's opt-out exception in `stopguard.exempt` and `send._allowed_after_opt_out` already reads
  `outbound.PAYMENT_TEMPLATES`, so with this fix the engine and the Cloud adapter agree for all four payment
  templates.
- Carried over from round 6 (still open, outside this branch's list): there are no Hindi or Marathi
  translations of the two new receipts in `app/i18n/templates.py`, so they fall back to English.
- Suggested KNOWN_ISSUES line (for the orchestrator to add, not the gate), carried over from round 6: "On the
  WhatsApp Cloud channel, every payment receipt in a demo build is refused because it carries the '(Demo:
  simulated payment.)' line (rr-18 design); a real build needs these lines dropped before the payment
  templates can go out."
