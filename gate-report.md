GATE FAILED

# Cloud gate: rr-bug-pay-tokens (RR-101, RR-104, RR-105, RR-125), round 6

Tip judged: `7b46fa8` (origin/rr-bug-pay-tokens). Base: origin/main `97daf13`. The fix commits this round are
`05a02a6` (adds `tests/test_rr_pay_bugs_cloud_templates.py`) and `1ed13da` (`app/channel/whatsapp_cloud.py`
`TEMPLATE_SPECS`, +14 lines), plus the merge of main `7b46fa8`.

## Results

| Check | Result |
|---|---|
| Previous finding 1(a): `test_rr18_cloud_send.py::test_template_names_are_all_known_to_the_adapter` | PASS (`test_rr18_cloud_send.py` + `test_rr_pay_bugs_cloud_templates.py`: 54 passed) |
| Previous finding 1(b): `wc.match_template` on `payment_received_no_policy` / `payment_received_hold_ended` (real-build text, no demo line) | PASS: both match their own spec, values `[amount, reference, partner]` |
| Same, with the demo line still on | Refused, the same as `payment_received` on main (by design: rr-18 `test_a_template_still_carrying_a_demo_line_is_refused...`) |
| `build_template_submission` for both new templates | OK: UTILITY, BODY component |
| Adversarial inputs for the new Cloud specs (12: another template's body, an extra sentence, an added button, an added link, an injected newline, session category; each on both templates) | All 12 refused |
| **Cloud opt-out exception for the new templates** | **FAIL**: see finding 1 |
| Step 1: files outside the writer's list | `app/channel/whatsapp_cloud.py` (this round's fix, approved by the previous gate as the required fix). The other out-of-list files (`app/api/policy.py`, `app/channel/templates.py`, `app/engine/{conversation,handlers,send}.py`, `app/main.py`, `docs/compliance/template-register.md`, `scripts/compliance_pack.py`, some existing tests) were already in the diff and judged in rounds 1–5; this round did not change them. |
| Protected files (`tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `docs/KNOWN_ISSUES.md`) | Untouched |
| Full no-key suite (`env -u ANTHROPIC_API_KEY nice -n 10 pytest -q -p no:cacheprovider`) | **6533 passed**, 0 failed, 0 skipped (4 min 12 s); this includes ui_smoke |
| `tests/test_hygiene.py` alone | 35 passed |
| Simulated demo_check (127.0.0.1:4651, temp DB under /tmp, throwaway access code) | **15/15 passed**. The server was stopped; nothing was listening on 4651 or 4300 afterwards |
| New tests against a `git archive origin/main` copy (`test_rr_pay_bugs_cloud_templates.py`, `_closed_paid.py`, `_late_paid.py`) | 17 failed, 3 passed. The 3 that pass check `payment_received`, whose behaviour on main is unchanged. |
| `git merge-tree --write-tree origin/main HEAD` | Clean (`084b4bc`), no conflicts |
| Claude-mode demo_check and llm_smoke | NOT run here (no Anthropic key in this VM); the separate local step runs them |

## Findings

1. **[important] The Cloud adapter's own opt-out exception list does not include the two new receipts, so on the Cloud channel an opted-out owner who paid gets no message.**
   `app/channel/whatsapp_cloud.py:115` has `PAYMENT_TEMPLATES = ("payment_received", "policy_issued")`.
   `_allowed_after_opt_out` (line 293) uses it to let payment messages reach an owner who opted out, once a
   payment is `paid` (PRD 4.8). The branch widened the engine's copy in `app/engine/send.py:38` to include
   `payment_received_no_policy` and `payment_received_hold_ended`, but not the adapter's copy. The engine and
   the channel now disagree.
   - Engine path, verified (simulator): Rohan goes to `payment_pending`, types STOP (`opted_out_at` is set,
     state stays `payment_pending`), the clock moves +9 days, then a signed `paid` callback arrives. Result:
     `200 applied`, handoff, and the engine sends `payment_received_hold_ended`. A closed renewal with an
     opt-out reaches `payment_received_no_policy` the same way.
   - Adapter, verified: an opted-out renewal with a `paid` payment, sending through the Cloud channel to the
     mock server (real-build text, no demo line). `payment_received` is SENT. `payment_received_no_policy` and
     `payment_received_hold_ended` are both REFUSED: "The owner has opted out, so no message is sent."
   - Effect: on the Cloud channel, the RR-104 and RR-105 owner who opted out gets nothing. On main, the same
     owner gets `payment_received`. This is the same class of gap as round 5's finding 1 (the adapter does
     not know the new templates). The adapter test the writer relied on checks only `TEMPLATE_SPECS`, so it
     does not catch this. It does not show in the demo build, where Cloud refuses every receipt that still
     carries "(Demo: …)".
   - Fix: add the two names to `whatsapp_cloud.PAYMENT_TEMPLATES`, or derive the list from
     `app.engine.send.PAYMENT_TEMPLATES` (one line). Add a test that sends both receipts through
     `WhatsAppCloudChannel` to an opted-out owner who paid. The file is outside the writer's list, so the
     orchestrator must approve it (as in round 5).

## Notes for the orchestrator (no action required by the gate)

- For a Hindi or Marathi owner, `app/i18n/templates.py` has no translation of the two new receipts, so they
  fall back to English, as its docstring says it does for an untranslated template. If wanted, this is a
  follow-up for the rr-74 owner (`app/i18n/*` is outside this branch's list).
- Suggested KNOWN_ISSUES line (orchestrator to add, not the gate): "On the WhatsApp Cloud channel, every
  payment receipt in a demo build is refused because it carries the '(Demo: simulated payment.)' line (rr-18
  design); a real build needs these lines dropped before the payment templates can go out."
