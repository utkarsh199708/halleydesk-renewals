GATE PASSED

# Gate report: RR-20 v2.0 prices, payment link and issuance (`rr-20-v2-pricing-issuance`), round 2

Gated commit: `2d3c408` (origin/rr-20-v2-pricing-issuance). Base: `origin/rr-19-v2-adapter` at `1d10be9`, whose tip is contained in the branch.
Diff judged: `git diff origin/rr-19-v2-adapter...HEAD`, 19 files, +2996/-1.

The previous findings list was empty ("(none)"), so there were no earlier probes to reproduce. Instead I checked the writer's latest fix round (`4cb5179` adds the tests, `2d3c408` adds the fix: a v2.0 address with whitespace or non-printable characters is refused). Its tests are red before the fix and green after it (row 5).

## Results

| # | Check | Result |
|---|-------|--------|
| 1 | Scope (`--stat`) | Pass. 17 files are on the writer's list. 2 are off it: `app/payments/__init__.py` (+7/-1) and `app/config.py` (+6). Both are the selection hook the task allows ("a few lines in the factory"), and both were added in the earlier gate-fix commit `b2319a1`, which documents them. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `docs/KNOWN_ISSUES.md`, `app/engine/*`, `app/ai/*`, `app/quotes/*`, `app/policy/*` or `.claude/**`. |
| 2 | Full no-key pytest (`env -u ANTHROPIC_API_KEY ... pytest -q -p no:cacheprovider`) | Pass: **5396 passed**, 0 failed, 0 skipped, 190.5 s. The ui_smoke tests did not fail in this VM. |
| 2b | `tests/test_hygiene.py` on its own | Pass: 35 passed. |
| 3 | Simulated demo_check (127.0.0.1:4651, temp DB, throwaway access code) | Pass: **15/15**. `/healthz` shows prices "sample rate card (stand-in for v2.0)", payments simulated, issuance simulated. Server stopped. |
| 4a | New tests against a `git archive origin/rr-19-v2-adapter` copy | Red as expected: all 5 `tests/test_rr20_*.py` files fail at collection (the `app/v2/pricing_client`, `payment_link_client` and `issuance_client` modules do not exist on the base). |
| 4b | Latest fix tests (`tests/test_rr20_gate_fixes.py`) against `4cb5179` (tests without the fix) | Red as expected: 19 failed, 50 passed. Failures cover the newline, space, tab, CR, NBSP and BEL injections in `payment_url` and `policy_pdf_url`, plus `test_an_injected_link_is_never_returned_and_its_text_is_never_written_down`. On HEAD all pass. |
| 4c | Gate's own adversarial probes: 43 cases through RR-19's real `HttpTransport`, against a hostile local HTTP server on 127.0.0.1:4662 (closed port 4663 used for "down") | Pass: 43/43 (details below). |
| 4d | Selection hook through `run.py` (port 4652) | Pass. `RENEWALS_PRICE_SOURCE` = `v2`, `V2` and `junk` each refuse to start with "Refusing to start: RENEWALS_PRICE_SOURCE is ..." (exit 2). `" DEMO "` and `demo` start normally. No server left running. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean, exit 0, no conflicting files (tree `d298651`). `origin/main` is 87 commits ahead of rr-19. |
| - | Claude-mode demo_check and llm_smoke | **Not run here.** This VM has no Anthropic key. A separate local step runs them. |

### Adversarial probes (4c), all via HTTP
- **Pricing.** Each of these falls back to the labelled sample rate card (`price_source = "sample rate card"`, `price_as_of = None`, no `v2_quote_ref`), with exactly one `v2_response_refused` audit row that repeats no answer value: a non-JSON body, a JSON list, total not equal to net + GST, priced 3 days ago, an off-panel insurer, `true` as GST, a negative bonus line, another renewal id. An HTTP 500 and a closed port also fall back, audited as `v2_unavailable`. A good answer is tagged `v2.0`, with `price_as_of` and refs.
- **Payment link.** Each of these raises `V2ResponseRefused`, puts no link on record and writes one audit row with no `evil.example` text: amount off by one, amount as a string, expiry 2 h ahead, an already expired link, a naive (no-offset) expiry, another loopback port, an external https host, `host@evil` userinfo, the backslash-userinfo trick, a `javascript:` scheme, newline injection, another idempotency key, another renewal. A repeat call sends the same key, returns the same URL and writes one audit row. A second answer with a different `payment_ref` is refused and the first ref is kept. With v2.0 down the call raises `V2Unavailable` and never falls back to the simulated page.
- **Issuance.** Each of these poll answers raises `PolicyRefused` and stores no policy row: paid without a policy number, pending, a different amount, a document on another host, another insurer, another payment ref, a malformed policy number. A payment not paid here, or v2.0 unreachable ("could not be reached"), also issues nothing. Each of these signed events is rejected by both `verify_callback` and `record_confirmation`, and the payment stays pending: a wrong secret, 10 min stale, 10 min in the future, an unknown payment, a tampered body, a 40-digit payment number. A repeated confirmation reads as `duplicate`; a conflicting policy number reads as `rejected`. The good path issues once and is idempotent.

## Findings

(none)

## Notes for the orchestrator (not findings)
- The hook lines outside the original file list: `app/payments/__init__.py` `get_provider()` returns `V2PaymentLinkClient` when `RENEWALS_PRICE_SOURCE=v2`. `app/config.py` `check_startable()` refuses any value other than `demo` until the engine is wired, so the v2 path cannot be reached from a running server in this build. That is intended, and the contract doc says so (section 10).
- Not wired yet (by design, listed in section 10 of `docs/v2-adapter-contract.md`): engine pricing, payment and issuance hooks. A later ticket must remove the `check_startable` guard when it wires them.
- 20 open items for the broker's technology team are listed in `docs/v2-adapter-contract.md` §10 "Open items for the broker's technology team".

## Doc lines to add
None required.
