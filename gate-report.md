GATE PASSED

# Cloud gate: RR-20 v2.0 prices, payment link and issuance clients, round 2

Branch `rr-20-v2-pricing-issuance` at `5d74e89`. It was judged against `origin/rr-19-v2-adapter` at `14398fc`, which the branch fully contains. It was checked out detached and read-only. No product code or tests were edited, and the probes ran from a scratch folder outside the repo.

Not run here: the Claude-mode demo_check and llm_smoke. This VM has no Anthropic key, so a separate local step runs them.

## Results

| # | Check | Result |
|---|---|---|
| 1 | `git diff origin/rr-19-v2-adapter...HEAD --stat` scope | 19 files. 17 are in the allowed list. Outside it: `app/payments/__init__.py` (the factory hook the brief allows, +7/-1) and `app/config.py` (+6, a start-up guard; justified, see note N1). None of these were touched: `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `docs/KNOWN_ISSUES.md`, `docs/PRD.md`, `app/engine/*`, `app/ai/*`, `app/quotes/*`, `app/policy/*`, `.claude/**`. |
| 2 | Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 pytest -q -p no:cacheprovider`) | **4386 passed**, 0 failed, 0 errors (148.7 s). The full run was needed because the fix touched files outside the original list. |
| 2b | `tests/test_hygiene.py` on its own | **35 passed** |
| 3 | Simulated demo_check, server on 127.0.0.1:4651 with a temp DB and a throwaway access code | **15/15 passed**. Server stopped, and no listener was left on 4650-4699. |
| 3b | Start with `RENEWALS_PRICE_SOURCE=v2` (port 4652) | Refused at start-up, exit 2: "Refusing to start: RENEWALS_PRICE_SOURCE is 'v2' … Unset it." It does not quietly run the demo. |
| 4a | New tests against a `git archive origin/rr-19-v2-adapter` copy | All 5 `tests/test_rr20_*.py` files fail, at collection, because the modules are missing. |
| 4b | `tests/test_rr20_gate_fixes.py` against the pre-fix tree `8f16925` | 19 failed, 10 passed. On the branch: all pass. |
| 4c | Adversarial probes (36 probes, listed below) | All the safe outcomes the brief and the round-1 findings ask for hold. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean, no conflicts. It also merges cleanly with `origin/rr-19-v2-adapter`. |

## Round-1 findings, re-probed

1. **Behind its parent / duplicate transport. FIXED.** HEAD contains `origin/rr-19-v2-adapter` (`14398fc`), merged with no rebase.
   - The duplicates are gone. `git grep` finds exactly one `class V2Unavailable`, `LOOPBACK_HOSTS`, `class StubServer` and `class InProcessTransport` (all rr-19's), and no `HttpJsonTransport` or `V2CallError`.
   - `ProposedCallsHttpTransport` subclasses rr-19's `HttpTransport`. `V2ResponseRefused` subclasses rr-19's `PermanentError`. `V2Config` uses rr-19's `check_local_url`.
   - The env var names (`RENEWALS_V2_BASE_URL`, `..._API_TOKEN`, `..._TIMEOUT_SECONDS`, `..._WEBHOOK_SECRET`) are imported from `app/v2/client.py`.
   - The stub additions are an appended section of rr-19's `transport_stub.py` (`ProposedCallsStub`, `ProposedCallsServer`, which reuses rr-19's `_Running`/`_bind`). The full suite collects and passes.
2. **Signed result not tied to the payment. FIXED.** Probed through the product's real callback path, `app/api/pay.process_callback`, with the v2 provider selected:
   - (a) Foreign `renewal_id` `V2-RNW-OTHER` and `payment_ref` `OTHER-REF-999`: `rejected/does_not_match`. The payment stays `pending`. Both `v2_response_refused` and `payment_event_rejected` are audited, and the foreign values are not repeated in the audit row.
   - (b) A v2.0-signed `paid` event for a payment priced by the sample rate card: `rejected/does_not_match`, and the payment stays `pending`. Even if such an event is forced in through `apply_event`, `V2IssuanceClient.issue_policy` refuses (`NOT_V2_MONEY`) and the policies table stays empty.
   - Also refused, with the payment left pending: amount 1, insurer `HDFC_ERGO`, an unknown key (`payment-99`), a document off v2.0's host, another renewal, a `pending` status, an event signed 6 minutes ago (`stale_timestamp`), the wrong secret (`bad_signature`), and a body changed after signing (`bad_signature`).
   - A valid event is applied once. Its replay comes back `duplicate`.
3. **Selection hook not wired. FIXED as far as this ticket's file list allows.**
   - `app/payments/__init__.py:get_provider` returns `V2PaymentLinkClient` when `RENEWALS_PRICE_SOURCE=v2`, and `SimulatedProvider` by default (probed).
   - `app/config.py:check_startable` refuses any value other than `demo` (probed with `v2`, `" V2 "` and `insurer_direct`, and through `run.py`). So the operator no longer silently gets the demo.
   - The hook lines still needed in files RR-20 may not touch are listed, with exact call sites, in `docs/v2-adapter-contract.md`, section 10, "Wiring into the product". That covers `store.py`, `handlers.py`, `conversation.py`, `pay.py`, the labels and `audit.py`.
4. **No open-items list. FIXED.** `docs/v2-adapter-contract.md` section 10 has 20 numbered open items for the broker's technology team. They cover:
   - the sign of the bonus line, now settled with rr-19 as a positive amount taken off
   - the HMAC scheme and the `X-V2-Timestamp`/`X-V2-Signature` headers
   - the 30-minute link placeholder
   - `get_issuance_result(renewal_id, payment_ref)`
   - the PDF on the payment host
   - the idempotency key format, plus errors, auth, the panel and what to show when v2.0 is down
5. **Implausible prices accepted. FIXED.** Each of these is now refused as a whole. Each falls back to the labelled `sample rate card` (`price_as_of` = None) with one `v2_response_refused` row:
   - total 10^15
   - `priced_at` 1970, and `priced_at` an hour in the future
   - NCB differing within a set, and NCB `None` against an int
   - a panel insurer missing from both lists
   - comprehensive with third_party 0
   - gst 0
   - a negative NCB line
   - a `valid_until` already passed
   - the wrong renewal
   - a bool or string where an int is expected
   - a duplicate insurer
6. **Hardening nits. FIXED.**
   - A link with userinfo (`http://attacker:pw@127.0.0.1:4650/...`) is refused.
   - `RENEWALS_V2_LINK_MAX_MINUTES` of 61, 1440 or 0 is refused (the ceiling is 60).
   - Also refused: a link on another port, another host, a `javascript:` URL, an expiry beyond 30 minutes, the wrong amount, or a changed `payment_ref` for the same key (idempotency).
   - A poll saying `failed` for a payment that is `paid` here raises "reports this payment as failed" and audits `v2_status_disagrees` `{call, payment_id, here: paid, v2: failed}`.

Other probes that passed:
- Over real HTTP against `ProposedCallsServer` on 127.0.0.1 (port from 4650-4699): the stub up gives `v2.0` with `price_as_of`. Non-JSON, HTTP 500 and the stub stopped each give the labelled sample rate card, audited as `v2_response_refused`, `v2_unavailable` and `v2_unavailable`.
- Issuance only on v2.0's confirmation:
  - paid with no policy number gives "not confirmed"
  - a document on `localhost` against base `127.0.0.1` gives "does not validate"
  - v2.0 down gives "could not be reached"
  - in each of these cases 0 policies are recorded
  - the confirmed poll records v2.0's number with `issued_by: v2.0`, and calling again returns the same single policy.

## Findings

(none blocking)

## Notes for the orchestrator (non-blocking)

- **N1 – `app/config.py` is outside the writer's file list.** It is 6 additive lines in `check_startable`. They were added to settle finding 3: fail loudly rather than silently run the demo. The gate judges this justified. `git merge-tree` shows a content conflict in `app/config.py` with `origin/claude/rr-25-stop-conditions-idzvt8` (a non-canonical copy). It merges cleanly with `origin/rr-25-stop-conditions`, `origin/rr-82-multitenant` and every other branch that touches `app/config.py` or `app/payments/__init__.py`.
- **N2 – The hooks are only partly live; the start-up guard is what keeps this safe.** The test: in-process, with `RENEWALS_PRICE_SOURCE=v2`, a v2.0-priced payment, and a valid v2.0 `paid` event sent through `pay.process_callback`. That path reaches the unchanged engine, and the engine:
  - issues a **demo** policy (no `issued_by`)
  - pushes `v2_policy_pushed`, all for money v2.0 took

  This cannot happen in the product today, because the server refuses to start with `v2` and no product path creates a v2.0-priced quote. Whoever wires the section-10 hooks must land the store, issuance and pay hooks together, and remove the `check_startable` guard only after all of them are in.
- **N3 – Answers accepted as `v2.0` that may deserve rules later.** None was required by the brief. Each is covered by open items 3, 6 and 18:
  - GST of 1 rupee
  - `ncb_percent` 100 on every quote, while the product's own rule gives 35
  - a very low insured value (16 300, still ≥ the total)
  - an empty set with every panel insurer `unanswered`
  - `valid_until` 2099; the store hook caps the hold at the product's own hours
- Claude-mode demo_check and llm_smoke were not run here (no key in this VM); the separate local step must run them.

## Doc lines the orchestrator may add

- `docs/v2-adapter-contract.md` §10: "The `app/config.py` start-up guard stays until every hook in this table is merged in the same release; merging the store hook alone would let the demo issuer issue a policy for money v2.0 took."
