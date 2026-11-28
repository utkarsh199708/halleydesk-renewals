GATE PASSED

# Cloud gate: rr-fix-bug-pay-tokens (RR-101 fix branch for PR #32), round 2

Tip judged: `96023da` (origin/rr-fix-bug-pay-tokens). Base for the diff: origin/rr-bug-pay-tokens `2de0812`.
Since round 1 (`b0f1496`), the branch has only merges: origin/main (PRs #55 RR-20 v2 pricing/issuance and
#19 RR-78 transcript audit) and the parent branch, which also merged main. The fix diff itself is unchanged
from round 1. Because main brought in a change to a payment module (`app/payments/__init__.py`, the RR-20
provider selection hook) and `app/config.py`, the full no-key suite was run again.

## Results

| Check | Result |
|---|---|
| Step 1: `git diff origin/rr-bug-pay-tokens...HEAD --stat` | 2 files, the same as round 1: `app/channel/whatsapp_cloud.py` (+2/−1, `PAYMENT_TEMPLATES` now lists the two new receipts) and new `tests/test_rr_pay_bugs_cloud_opt_out.py` (+126). Both are in the writer's list. Nothing out of scope. |
| Protected files (`tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `docs/KNOWN_ISSUES.md`) | Untouched by the fix diff |
| Previous finding 1 (the key step did not pass: Claude-mode demo_check and llm_smoke) | **Not checkable here.** No Anthropic key in this VM (`HALLEY_ANTHROPIC_API_KEY` is not set either). The orchestrator's local key step must run Claude-mode demo_check (15/15) and llm_smoke (PASS) again on `96023da`. The round 1 key-step log was not in the gate prompt, so this gate cannot say why it failed. Nothing in the fix diff touches the LLM path. The merges since round 1 did not touch `app/llm*`, `scripts/demo_check.py` or `scripts/*smoke*`. |
| Round 6 finding 1 (the Cloud adapter's opt-out list lacks the two new receipts), original probe re-run | **Still closed.** `tests/test_rr_pay_bugs_cloud_opt_out.py`: 16/16 pass on the branch. Against a `git archive origin/rr-bug-pay-tokens` copy: 7 fail (the set-equality test, and the adapter and engine sends of `payment_received_no_policy` / `payment_received_hold_ended`), 9 pass (unchanged `payment_received` and the negative cases). This is the expected split. |
| Step 2: full no-key suite (`env -u ANTHROPIC_API_KEY nice -n 10 pytest -q -p no:cacheprovider`) | **6937 passed**, 0 failed, 0 errors (4 min 20 s). This includes the real-Chrome ui_smoke tests, which rendered fine in this VM. |
| `tests/test_hygiene.py` (with the new test file) | 51 passed (hygiene plus the 16 new tests) |
| Step 3: simulated demo_check (127.0.0.1:4651, temp DB under /tmp, throwaway access code) | **15/15 passed** (0.4 s). The server was stopped. Note: `run.py` re-launches as `python -m app`, so killing the wrapper PID left the server listening; the gate found it by socket inode and stopped it. Afterwards nothing listened on 4300 or 4650–4699. |
| Step 4: adversarial inputs (9 checks through `WhatsAppCloudChannel().send` and `outbound.send` against the mock Cloud server, both new receipts) | All behave correctly. (a) The opted-out owner has no paid payment, but another renewal has a paid one: refused by adapter and engine, no POST. (b) Receipt text with an added sales line and link: refused, no POST. (c) `renewal_first` text relabelled with a receipt `template_name`: refused, no POST. (d) A non-payment template to an opted-out owner who paid: refused "opted out". (e) A receipt that still has the "(Demo: …)" line: refused by Cloud, as designed. |
| Step 5: `git merge-tree --write-tree origin/main HEAD` | Clean (`a83b32e`), no conflicts. origin/main (`a49633d`) is already in the tip. |
| Claude-mode demo_check and llm_smoke | NOT run here (no Anthropic key in this VM). A separate local step runs them. |

## Findings

(none from this gate. The previous key-step finding stays open until the local key step passes on `96023da`.)

## Notes for the orchestrator (no action required by the gate)

- PR #32's merge depends on the local key step: Claude-mode demo_check 15/15 and llm_smoke PASS on `96023da`.
- Carried over: there are no Hindi or Marathi translations of the two new receipts in `app/i18n/templates.py`,
  so they fall back to English (outside this branch's list).
- Suggested KNOWN_ISSUES line (for the orchestrator to add, not the gate), carried over: "On the WhatsApp
  Cloud channel, every payment receipt in a demo build is refused because it carries the '(Demo: simulated
  payment.)' line (rr-18 design); a real build needs these lines dropped before the payment templates can go
  out."
- Gate tooling note: `run.py` re-launches as `python -m app`, so a gate that stops the server by the PID from
  `$!` leaves it running. Stop it by port or by process group.
