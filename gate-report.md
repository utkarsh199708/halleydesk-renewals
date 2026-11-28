GATE FAILED

# Cloud gate: RR-19 v2.0 adapter (`rr-19-v2-adapter`), round 1

Judged commit `14398fc` (diff `origin/main...HEAD`, merge-base `0fc5910`). Read-only; no product code or tests edited.
No Anthropic key in this VM: **Claude-mode demo_check and llm_smoke were NOT run here**; the separate local step runs them.

## Results

| # | Check | Result |
|---|-------|--------|
| 1 | Diff scope (`--stat`, 15 files) | 14 files inside the allowed list. 1 outside: `tests/test_v2_adapter.py` (1 line, justified: see note A). No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `docs/KNOWN_ISSUES.md`, `app/engine|ai|payments|quotes/*`. `app/v2/importer.py` change is additive (signature gains an optional `adapter=`, new `import_due_report`; `import_due` keeps its contract). |
| 2 | Full no-key pytest | **4264 passed**, 0 failed, 0 skipped (96.5 s). Real-Chrome `tests/test_ui_smoke.py` + `tests/test_ui_smoke_tool.py` ran and passed (21 passed) in this VM. |
| 2b | `tests/test_hygiene.py` alone | 35 passed |
| 3 | Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | **15/15 passed**; server stopped, port closed |
| 4a | New tests fail on base | All 4 new files (`test_rr19_client/contract_doc/transports/validate.py`) fail on a `git archive origin/main` copy (ImportError: `app.v2.client` / `app.v2.validate` absent); 125 pass on the branch |
| 4b | Adversarial probes (75 inputs, real HTTP stub / importer / webhook / file paths) | 69 pass; **3 defects confirmed** (findings 1-3) |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean, no conflicting files (tree `2ce392c`) |
| - | Secrets / hosts / customer data in diff | None found: no literal URL hosts, no key values (env var NAMES only), phone numbers are synthetic `+9100000001xx` |

### Adversarial probes that held (rule by rule)
- **Dates**: `2026-02-30`, `2026-12-25T00:00:00`, `25-12-2026`, `20261225` (str and int), trailing space, trailing `\n`, full-width digits, `true` -> all rejected. `opt_in_at` without offset, hour 25, date-only, trailing `\n`, epoch int -> rejected.
- **Money**: `450000.0`, `450000.5`, `"450000"`, `true`, `-1`, `null`, `[450000]`, `4.5e5`, `"₹450000"`, `inf` on `policy.idv` -> rejected; `100.5`, `"100"`, `false`, `-5` on four `new_policy.premium.*` lines -> rejected; `payment.amount=1234.5` push -> VALIDATION, nothing sent. Rejection lists carry paths/codes only (no values).
- **Consent**: `whatsapp_opt_in` as `"true"`, `1`, `null`, key removed; opt-in true with `opt_in_at` null/empty/removed, `opt_in_source` blank/int -> all flagged `consent`.
- **Extras**: unknown keys at top level and in policy/customer/vehicle/dealer/kyc are accepted, kept on the model and in the stored `renewals.record`, listed in `extra_fields`, and named in the `record_imported` audit row.
- **Idempotency / no double send** over the real `StubServer` HTTP path with `unavailable`, `timeout`, `lose_ack`, `rate_limited` x2: stored exactly once, every attempt carried the same `Idempotency-Key`, a repeat push answers DUPLICATE without sending; same key + different payload -> VALIDATION; exhausted attempts stay pending and `retry_pending()` delivers once, then nothing.
- **HttpTransport address check**: `127.0.0.1.nip.io`, `https://127.0.0.1`, `evil.example#@127.0.0.1`, port 4300, `0.0.0.0`, `[::ffff:8.8.8.8]`, `user@10.0.0.1` -> all refused.
- **Webhook**: wrong signature, 1-hour-old timestamp, timestamp without offset, secret unset -> 401; mixed good/bad/non-object items -> 1 accepted, 2 listed as rejected; repeated delivery id -> duplicate.
- **File**: `.part` file ignored; lost-ack replay through `retry_pending()` writes no second line; a torn nightly file fails the fetch closed (PermanentError).

## Findings

1. **HttpTransport follows HTTP redirects off loopback and forwards the bearer token** (`app/v2/client.py:207-209`, `no_proxy_opener` uses `urllib.request.build_opener`, which installs the default `HTTPRedirectHandler`). Probe: a loopback server on 4650-4699 answering `GET /v2/renewals-due` with `302 Location: http://192.0.2.1:9/steal`; with `RENEWALS_V2_API_TOKEN` set to a dummy value, the client built the redirected request to the non-loopback host **with `Authorization: Bearer <token>` attached** (the probe intercepted `redirect_request` before any packet left). This breaks the module's own guarantee (`client.py:22`, "talks only to the local contract stub ... refuses any address that is not loopback") and the task's "no external network targets", because `check_local_url` is only applied to the configured base URL, not to redirect targets. Expected: redirects refused (no redirect handler, or a handler that raises PermanentError), or at least re-checked with `check_local_url` and the token dropped. Add a test for it.

2. **`Retry-After: nan` from v2.0 crashes the push with an unhandled `ValueError`** (`app/v2/client.py:212-217` `_retry_after` returns `float("nan")`; `RetryPolicy.delay` at `:133-136` lets NaN through `max/min`; the budget check at `:513` is False for NaN; `SystemClock.sleep` at `:116` -> `time.sleep(nan)` raises). Probe over the real HTTP path: a loopback server answering the first `POST /v2/status` with `503` + `Retry-After: nan` -> `push_status` raised `ValueError: Invalid value NaN (not a number)` instead of retrying (1 call made). The outbox row survives only if the caller commits despite the exception. Expected: a non-finite or unreadable `Retry-After` is ignored (fall back to computed backoff). The FakeClock used by the writer's tests hides this. Add a test.

3. **`import_due` / `import_due_report` loops forever when v2.0 repeats a cursor** (`app/v2/importer.py:43-79`, `while True` until `next_cursor is None`). The change now feeds this loop from an external adapter (`adapter=` parameter, `V2Client`), and `validate.check_page` accepts any string cursor. Probe: a transport that always answers `{"items": [], "next_cursor": "same"}` -> the importer called it 50+ times and only stopped because the probe raised. A misbehaving or buggy real platform hangs the import (and the transaction holding it) indefinitely. Expected: stop with an error when a cursor repeats (or after a page cap), naming the problem. Add a test.

### Notes (not findings)
A. `tests/test_v2_adapter.py` is outside the writer's file list, but the 1-line change is justified: on main the brand-name guard is `rf"<0x08>{name}<0x08>"` (literal backspace bytes, visible with `cat -A`), so it could never match anything. The branch replaces them with a real regex `\b...\b`, which turns the dead guard into a working one (it now correctly lets the pre-existing word "digits" through and would catch "Digit"). Passes on both base and branch.
B. A `PermanentError` (e.g. HTTP 401 from an expired token) is settled in the outbox as a refusal and never resent by `retry_pending()`; the operator must re-push with a new key. A deliberate design choice, documented in the docstring; worth a line in the contract doc's operations section.
C. `customer.mobile_e164` strict pattern uses Python `$`, so `"+91...\n"` passes `validate.check_renewal_due`, but the pydantic model (Rust regex) then rejects it, so the record is still set aside. No escape; cosmetic.

## Doc lines for the orchestrator
- RR-19 r1 gate: suites green (4264 no-key tests, hygiene 35, simulated demo_check 15/15, merge clean); failed on 3 hardening defects in `app/v2/client.py` / `app/v2/importer.py`: redirect-follow with bearer token off loopback, NaN `Retry-After` crash, unbounded cursor loop in the importer.
- Claude-mode demo_check and llm_smoke for RR-19 still to be run by the local step (no key in the cloud gate).
