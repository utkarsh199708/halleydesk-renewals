GATE PASSED

# Cloud gate: rr-fix-bug-pay-tokens (RR-101 fix branch for PR #32), round 2 re-gate (report branch r4)

Tip judged: `82f45c3` (origin/rr-fix-bug-pay-tokens). Base for the diff: origin/rr-bug-pay-tokens `3936d32`.
origin/main `c45c29d` is already an ancestor of the tip.

The gate prompt listed no previous findings ("PREVIOUS FINDINGS" was empty). The last report on this branch
(r3, tip `336cb46`) passed with no findings. So this gate re-checks round 6 finding 1, which the fix branch
exists to close.

**What changed since r3.** Another session (not this branch's writer, a different `Claude-Session`) pushed two
commits to the **parent** `rr-bug-pay-tokens`: `d277d9d` (new `tests/test_rr_pay_bugs_cloud_templates.py`
cases, +75) and `3936d32` (the same `whatsapp_cloud.PAYMENT_TEMPLATES` change this fix branch made). The
parent gate `gate-rr-bug-pay-tokens-r10` passed on that. `82f45c3` merges the parent into this branch. The
merge conflicted in `app/channel/whatsapp_cloud.py` and was resolved correctly: the 4-name tuple, plus this
branch's one-line docstring. So the parent now carries the fix itself, and this branch's diff against the
parent is down to that docstring line plus `tests/test_rr_pay_bugs_cloud_opt_out.py`.

## Results

| Check | Result |
|---|---|
| Step 1: `git diff origin/rr-bug-pay-tokens...HEAD --stat` | 2 files. `app/channel/whatsapp_cloud.py` (+1: a docstring under `PAYMENT_TEMPLATES` saying it mirrors `app.engine.send.PAYMENT_TEMPLATES`). New `tests/test_rr_pay_bugs_cloud_opt_out.py` (+126). Both are in the writer's list. Nothing is out of scope. |
| Protected files (`tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `docs/KNOWN_ISSUES.md`) | The fix diff does not touch them. |
| Round 6 finding 1 (the Cloud adapter's opt-out list lacks the two new receipts): original probe re-run | **Closed.** `tests/test_rr_pay_bugs_cloud_opt_out.py` passes 16/16 on the tip. On a `git archive` copy of the parent from before it took the fix (`49fcff3`), 7 fail, all with "The owner has opted out, so no message is sent." They are the set-equality test, the adapter send of both new receipts in `payment_pending` and `closed`, and the engine `outbound.send` over Cloud for both. On the current parent `3936d32` the file passes 16/16, because the parent now has the fix too. On origin/main 12 fail, because the receipts do not exist there. |
| Round 6 finding 1, end to end (gate probe, not committed) | The original scenario through the HTTP path. Walk to `payment_pending` on the simulator. Set `opted_out_at`. Either pass the hold end by 2 days or close the renewal and move 9 days on. Switch the channel to `whatsapp_cloud` (mock server) with real-build text (no "(Demo: …)" line). Then post a signed `paid` callback to `/api/payments/callback`. **Tip:** 4/4 pass. The opted-out owner gets exactly one Cloud POST each time: `payment_received_hold_ended` or `payment_received_no_policy`. The handoff goes to `operator`, the payment is `paid`, and 0 policies are issued. **Old parent `49fcff3`:** both opted-out cases fail (no POST, the bug as reported). Both control cases without an opt-out pass. |
| Step 2: full no-key suite (`env -u ANTHROPIC_API_KEY nice -n 10 pytest -q -p no:cacheprovider`) | **6947 passed**, 0 failed, 0 errors (5 min 20 s). This includes the real-Chrome ui_smoke tests, which rendered fine in this VM. |
| Targeted: `tests/test_rr_pay_bugs_cloud_opt_out.py`, `tests/test_rr_pay_bugs_cloud_templates.py`, `tests/test_hygiene.py` | 63 passed |
| Step 3: simulated demo_check (127.0.0.1:4651, temp DB under /tmp, throwaway access code) | **15/15 passed** (0.5 s). The server (`run.py` and its re-launched `python -m app`) was stopped. Afterwards healthz on 4651 did not answer, no server process was left, and nothing listened on 4300 or 4650–4699 (checked in /proc/net/tcp). |
| Step 4: adversarial inputs (both new receipts, through `WhatsAppCloudChannel().send` and `outbound.send` against the mock Cloud server) | All behave correctly. (a) The opted-out owner has no paid payment, but another renewal has a paid one: both refuse "opted out", no POST. (b) Extra text appended to the receipt (a sales line and a link), and a whole different body: refused, wording does not match. (c) Template-name variants (upper case, trailing space, a truncated name): refused "opted out", because the match is exact. (d) A receipt sent as `category="session"`: refused. (e) The "(Demo: …)" line kept: refused by Cloud, as designed. (f) A number the Cloud API suppressed (`wa_cloud_suppressed`), with a paid payment: refused with the suppression reason, no POST. (g) A non-payment template (`renewal_first`) to an opted-out owner who paid: refused "opted out". (h) Control, an owner who did not opt out and has paid: sent. |
| Step 5: `git merge-tree --write-tree origin/main HEAD` | Clean (`64d751c`), no conflicts. |
| Claude-mode demo_check and llm_smoke | **NOT run here.** There is no Anthropic key in this VM. A separate local step runs them. |

## Findings

(none)

## Notes for the orchestrator (no action required by the gate)

- **The fix branch is now almost redundant.** The parent `rr-bug-pay-tokens` took the same `PAYMENT_TEMPLATES` change itself (`3936d32`, from a different session), and its own gate r10 passed. Merging this fix branch into the parent now adds only a docstring line and a second test file. That file overlaps with the parent's new cases in `tests/test_rr_pay_bugs_cloud_templates.py` but is broader: it also checks the engine path over Cloud and the `closed` state. Merging it is harmless. Closing it without merging loses only that extra coverage.
- PR #32's merge still depends on the local key step: Claude-mode demo_check 15/15 and llm_smoke PASS on the tip that is merged. Nothing in the fix diff touches `app/llm*`, `scripts/demo_check.py` or `scripts/*smoke*`.
- Observation (not this change; it applies equally to `payment_received` on main): the Cloud adapter checks a receipt's wording against the approved template, not its parameters against the payment row. A receipt with a different amount (₹99,999 for a ₹12,345 payment) is sent. In practice the engine renders the amount from the payment row, so only a caller that builds its own `OutboundMessage` can do this.
- Carried over, outside this branch's list: `app/i18n/templates.py` has no Hindi or Marathi translations of the two new receipts, so they fall back to English.
- Suggested KNOWN_ISSUES line, carried over (the orchestrator adds it, not the gate): "On the WhatsApp Cloud channel, every payment receipt in a demo build is refused because it carries the '(Demo: simulated payment.)' line (rr-18 design). A real build must drop these lines before the payment templates can go out."
