GATE FAILED

# Cloud gate: RR-20 v2.0 prices, payment link and issuance clients, round 1

Branch `rr-20-v2-pricing-issuance` at `5e6f45b`, checked out detached and read-only. The diff judged is `git diff origin/rr-19-v2-adapter...HEAD`. Its merge base is `c7760ea`, but `origin/rr-19-v2-adapter` is now at `4996068`. No product code or test in the branch was edited.

Claude-mode demo_check and llm_smoke were **not** run here, because this VM has no Anthropic key. A separate local step runs them. Every suite below ran with `env -u ANTHROPIC_API_KEY`.

## Results

| # | Check | Result |
|---|-------|--------|
| 1 | Files outside the writer's list | None. The diff has 15 files: `app/v2/{pricing,payment_link,issuance}_client.py`, `app/v2/transport_stub.py`, 7 `tests/fixtures/v2_contract/pricing_*` files and 4 `tests/test_rr20_*.py` files. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*` or `scripts/demo_check.py`. The factory selection hook was **not** added (finding 3), and `docs/v2-adapter-contract.md` was not changed. |
| 2a | Full no-key pytest (`-q -p no:cacheprovider`) | **FAILED.** Collection stops with 4 errors: `tests/test_rr19_client.py`, `test_rr19_contract_doc.py`, `test_rr19_transports.py` and `test_rr19_validate.py` give `ImportError: cannot import name 'client'/'validate' from 'app.v2'` (finding 1). With those 4 files left out: **4128 passed** in 134 s, 0 failed. No ui_smoke or Chrome failures were seen. |
| 2b | `tests/test_hygiene.py` on its own | 35 passed |
| 3 | Simulated demo_check (127.0.0.1:4651, temp DB, throwaway access code) | **15/15 passed.** The server was stopped afterwards. |
| 4a | New tests on base (`git archive origin/rr-19-v2-adapter` plus the branch's `tests/test_rr20_*.py` and fixtures) | All 4 files fail on base (`ModuleNotFoundError: app.v2.issuance_client` and others): as required. |
| 4b | New tests on the branch | 92 passed |
| 4c | Adversarial probes (53 cases, a hostile loopback "v2.0" HTTP server on 4660-4699 plus signed-event tampering) | 46 refused as expected, 7 accepted that arguably should not be, 2 real gaps (findings 2, 5 and 6) |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean (`4d31f33`), no conflicts |
| 5b | `git merge-tree --write-tree HEAD origin/rr-19-v2-adapter` (the parent as it is now) | **CONFLICT (add/add) in `app/v2/transport_stub.py`** (finding 1) |

### Adversarial inputs that were correctly refused

All of these went through the real `HttpJsonTransport` over HTTP, or through `verify_callback` / `record_confirmation` / `issue_policy` with a real temp DB:

- **Pricing.** Each of these answers was refused as a whole, audited as `v2_response_refused`, and fell back to the labelled sample card with no `v2_quote_ref` used:
  - `true` for an int, a float total, a string total, a negative own_damage
  - a naive `priced_at`, another renewal_id, an off-panel insurer, a lowercase insurer code
  - a quote ref carrying SQL characters, duplicate add-ons, `quotes: null`
  - HTML with a 500 (gives `v2_unavailable`), HTML with a 404, a 302 redirect to an outside host, a body over 512 KB
  - The audit detail never repeats the bad value.
- **Payment link.** All of these were refused, audited, and no link was recorded:
  - an amount off by ±1, an amount of 0
  - an expiry 31 minutes out (over the 30-minute cap), an expiry in the past, a naive expiry
  - `https://` on another host, `javascript:`, `http://127.0.0.1:4650@evil.example.invalid/`, another port, `file://`
  - another idempotency key, another renewal, a `payment_ref` of `../../etc`
  - An expiry 29 minutes out was accepted.
- **Callbacks.** All of these were rejected, and the payment stayed unpaid: the wrong secret, a timestamp 10 minutes in the future, a body tampered after signing, a full-width-digit timestamp.
- **Issuance poll.** All of these were refused, and 0 policies were recorded:
  - the wrong amount, insurer, `payment_ref` or key
  - a PDF on another host, a `javascript:` PDF
  - a lowercase or full-width policy number
  - status `failed`, paid with no policy number, a final result with no `occurred_at`
- **Signed confirmations.** The first is recorded, a repeat is a duplicate, and a second policy number for the same payment is rejected. `issue_policy` then returns the one policy and is idempotent.
- **`V2Config` base_url.** It refuses `198.51.100.7`, `v2.example.invalid`, `127.0.0.1.evil.invalid`, `localhost@evil.invalid`, a path suffix, and `ftp://`.

## Findings

1. **The branch is behind its moved parent and cannot merge into it (blocking).** `origin/rr-19-v2-adapter` moved to `4996068`, which adds `app/v2/client.py`, `app/v2/validate.py` and its own `app/v2/transport_stub.py`, and changes `app/v2/importer.py`. The branch's merge `5e6f45b` took only `c7760ea`, rr-19's failing-tests commit.
   - **Tests:** the branch carries rr-19's 4 failing test files without the code they test, so the full pytest run fails at collection.
   - **Merge:** merging the parent now gives an add/add conflict in `app/v2/transport_stub.py`.
   - **Duplicate symbols:** after a merge the two versions clash. Both files define `StubServer` and `InProcessTransport` with different meanings. Both modules define a `V2Unavailable` exception, a `Transport` protocol, an HTTP transport (`HttpJsonTransport` vs rr-19's `HttpTransport`), `LOOPBACK_HOSTS` and the same env var NAME `RENEWALS_V2_BASE_URL`, each with its own validation.
   - **Brief not followed:** the brief said rr-19 "holds the client, transport and stub" and that the stub endpoints should be additive to the base's file. RR-20 built a second transport, set of errors and settings instead of using rr-19's.
   - **Required:** `git merge origin/rr-19-v2-adapter` (no rebase), resolve `transport_stub.py` additively, and use rr-19's `Transport`, errors and URL check. Then re-run the full suite.
2. **A v2.0-signed result event is turned into a `PaymentEvent` without checking it belongs to the payment (medium).** `V2PaymentLinkClient.verify_callback` (`app/v2/payment_link_client.py`, `verify_callback`) checks only the signature, the age and the shape. It does not run `check_result` against the link on record: renewal_id, payment_ref and insurer go unchecked, and so does whether the payment was priced by v2.0 at all. Probes:
   - (a) A signed `paid` event with a foreign `renewal_id` (`V2-RNW-OTHER`) and `payment_ref` (`OTHER-REF-999`) was **applied**. The payment became `paid` with the foreign provider_ref.
   - (b) A signed v2.0 `paid` event for a payment priced by the **sample rate card**, which has no v2.0 link, was **applied**. `V2IssuanceClient.issue_policy` then issued a **demo policy** (`DEMO-BAJAJ_ALLIANZ-2026-000101`) for money v2.0 never took.
   - This breaks the rule that a response that does not validate is refused and audited, never partly used. Expected: an event is refused and audited unless `check_result` passes against the payment's v2.0 link, and a v2.0 event is never accepted for a payment that has no v2.0 link.
3. **The selection hook is not wired, so `RENEWALS_PRICE_SOURCE=v2` changes nothing in the product (medium).** `get_pricer`, `get_payment_link_provider` and `get_issuer` live in `app/v2/*`, but nothing calls them. These call sites are unchanged and still use the demo implementations directly:
   - `app/quotes/store.py:76` calls `pricing.price_renewal`
   - `app/payments/__init__.py:get_provider` returns `SimulatedProvider`
   - `app/engine/conversation.py:707/742/764` import `app.policy.issue.issue_policy`

   The brief allowed "a few lines in the factory" for the hook and asked for them to be listed. The commit message says "Factories default to the demo implementations", but no product factory was changed. `transport_stub.store_quote_set` is described as "what the store hook would do (see the report)". The writer's report is not visible to this gate, so this needs the writer to either add the hook lines in `app/payments/__init__.py` (and say where the store and issuance hooks go) or list the exact hook lines needed in files they may not touch. As it stands, an operator who sets the env var silently gets demo behaviour.
4. **No open-items list in the repo for the assumptions about the two proposed calls (low).** The brief asked for every assumption to be listed as an open item for the broker's technology team. Assumptions are scattered through docstrings and were not gathered into `docs/v2-adapter-contract.md`, which the writer was allowed to edit:
   - the negative `ncb_discount` line
   - the HMAC scheme and the `X-V2-Timestamp` / `X-V2-Signature` headers
   - the 30-minute link expiry placeholder
   - `get_issuance_result(renewal_id, payment_ref)`
   - the PDF being on the payment host
   - the idempotency key format

   The doc still lists only `get_renewal_quotes` and `request_issuance` (from base) and does not mention `get_issuance_result`. This may be in the writer's report, which the gate cannot see.
5. **The pricing answer accepts values a like-for-like set should refuse (low).** Each of these was accepted as `source=v2.0` and would be shown to the owner:
   - a total of 10^15 (no upper bound or sanity check)
   - `priced_at` = 1970-01-01, shown as `price_as_of`
   - `ncb_percent` that differs between quotes in one set (IDV is checked for like-for-like, NCB is not)
   - a panel insurer missing from both `quotes` and `unanswered`
   - a comprehensive quote with third_party = 0 and gst = 0

   `valid_until` = 2099 was also accepted, but the stored hold is capped at the product's own quote hours, so it does no harm.
6. **Small hardening gaps (nit):**
   - A link URL with userinfo (`http://attacker:pw@127.0.0.1:4650/...`) is accepted because only the host:port is compared.
   - `RENEWALS_V2_LINK_MAX_MINUTES` allows up to 1440 minutes, which is not a "short expiry". Consider a lower ceiling.
   - When a poll says `failed` while the local payment is `paid`, it is reported as "not confirmed" with no audit row for the disagreement.

## Doc lines for the orchestrator

- docs/KNOWN_ISSUES.md: not touched by this gate. If RR-20 lands before finding 3 is fixed, the orchestrator could add: "RENEWALS_PRICE_SOURCE=v2 is not yet wired into app/quotes/store.py, app/payments/get_provider or the engine's issue_policy call; the v2.0 clients exist only behind app/v2 factories."
- Claude-mode demo_check and llm_smoke: still to be run by the local step (no key in this VM).
