GATE PASSED

# Cloud gate: rr-fix-bug-pay-tokens (RR-101 fix branch for PR #32), round 2 re-gate (report branch r3)

Tip judged: `336cb46` (origin/rr-fix-bug-pay-tokens). Base for the diff: origin/rr-bug-pay-tokens `49fcff3`.
origin/main: `c45c29d`, which the tip already contains.
Since the last gate (`96023da`, report r2), the branch has only merges: origin/main (PR #62 RR-134 security
nits and PR #89 CI concurrency) and the parent branch, which also merged main. Those merges changed only
`.github/workflows/ci.yml`, `docs/KNOWN_ISSUES.md` (via main), `docs/security/*.md`,
`tests/eval/test_providers_guards.py` and `tests/test_security_pack_docs.py`. They changed no product code.
The fix diff itself is the same as rounds 1 and 2.

The gate prompt listed no previous findings ("PREVIOUS FINDINGS" was empty). The r2 report passed with no
findings, so this gate re-checks round 6 finding 1, which the fix branch exists to close.

## Results

| Check | Result |
|---|---|
| Step 1: `git diff origin/rr-bug-pay-tokens...HEAD --stat` | 2 files: `app/channel/whatsapp_cloud.py` (+2/−1: `PAYMENT_TEMPLATES` now also lists `payment_received_no_policy` and `payment_received_hold_ended`, plus a one-line docstring) and new `tests/test_rr_pay_bugs_cloud_opt_out.py` (+126). Both are in the writer's list. Nothing is out of scope. |
| Protected files (`tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `docs/KNOWN_ISSUES.md`) | The fix diff does not touch them. (`docs/KNOWN_ISSUES.md` changed in the tip only through the origin/main merge, PR #62, and not in the fix diff.) |
| Round 6 finding 1 (the Cloud adapter's opt-out list lacks the two new receipts), original probe re-run | **Closed.** `tests/test_rr_pay_bugs_cloud_opt_out.py` passes 16/16 on the branch. On a `git archive origin/rr-bug-pay-tokens` copy, 7 fail with "The owner has opted out, so no message is sent." Those 7 are the set-equality test, the adapter send of both new receipts in `payment_pending` and `closed`, and the engine `outbound.send` over Cloud for both. The other 9 pass on both versions: they cover the unchanged `payment_received` and the negative "no paid payment" cases. This is the expected split. |
| Step 2: full no-key suite (`env -u ANTHROPIC_API_KEY nice -n 10 pytest -q -p no:cacheprovider`) | **6940 passed**, 0 failed, 0 errors (5 min 53 s). This includes the real-Chrome ui_smoke tests, which rendered fine in this VM. |
| `tests/test_hygiene.py` with the new test file | 51 passed (35 hygiene plus the 16 new tests) |
| Step 3: simulated demo_check (127.0.0.1:4651, temp DB under /tmp, throwaway access code) | **15/15 passed** (0.7 s). Both server processes (`run.py` and the re-launched `python -m app`) were stopped by PID. Afterwards nothing listened on 4300 or 4650–4699 (checked in /proc/net/tcp; healthz on 4651 did not answer). |
| Step 4: adversarial inputs (17 cases through `WhatsAppCloudChannel().send` and `outbound.send` against the mock Cloud server, for both new receipts) | All behave correctly. (a) The opted-out owner has no paid payment, but another renewal does: both refuse "opted out", no POST. (b) Receipt text with an added sales line and link: refused, wording mismatch. (c) `renewal_first` text relabelled as a new receipt template: refused, wording mismatch. (d) A non-payment template to an opted-out owner who paid: refused "opted out". (e) A receipt that still has the "(Demo: …)" line: refused by Cloud, as designed. (f) Upper-case names and names with a trailing space: refused "opted out" (the match is exact). (g) A new receipt sent as `category="session"`: refused "opted out". (h) A control case, an owner who did not opt out and has paid: sent. The probe file ran in a throwaway copy of the tree and was not committed. |
| Step 5: `git merge-tree --write-tree origin/main HEAD` | Clean (`ce5211f`), no conflicts. origin/main is already an ancestor of the tip. |
| Claude-mode demo_check and llm_smoke | **NOT run here.** There is no Anthropic key in this VM, and `HALLEY_ANTHROPIC_API_KEY` is not set. A separate local step runs them. |

## Findings

(none)

## Notes for the orchestrator (no action required by the gate)

- PR #32's merge still depends on the local key step: Claude-mode demo_check 15/15 and llm_smoke PASS on `336cb46`. Nothing in the fix diff or in the merges since round 2 touches `app/llm*`, `scripts/demo_check.py` or `scripts/*smoke*`.
- Carried over, outside this branch's list: `app/i18n/templates.py` has no Hindi or Marathi translations of the two new receipts, so they fall back to English.
- Suggested KNOWN_ISSUES line, carried over (the orchestrator adds it, not the gate): "On the WhatsApp Cloud channel, every payment receipt in a demo build is refused because it carries the '(Demo: simulated payment.)' line (rr-18 design). A real build must drop these lines before the payment templates can go out."
- Gate tooling note: `run.py` re-launches itself as `python -m app`, so stopping only the `$!` PID leaves the server running. Stop both processes, or stop by port.
