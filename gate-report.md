GATE FAILED

# Cloud gate: RR-19 v2.0 adapter (`rr-19-v2-adapter`), round 2

Head judged: `75d0f92` (detached at `origin/rr-19-v2-adapter`), base `origin/main`. Diff: 16 files, +4027 / -9.
Claude-mode demo_check and llm_smoke were NOT run here (there is no Anthropic key in this VM); a separate local step runs them.

The previous gate listed no findings, so there was nothing to reproduce from round 1. I ran every step in full.

## Results

| Step | Result |
|---|---|
| 1. Scope (`git diff origin/main...HEAD --stat`) | All files are in the allowed list except `tests/test_v2_adapter.py` (1 line). That edit is justified (see note A). No edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, scripts/*smoke*, scripts/demo_check.py or docs/KNOWN_ISSUES.md. `app/v2/importer.py` is additive: new optional `adapter` argument, `import_due_report`, cursor-loop guard; `import_due()` signature and return unchanged. |
| 2. Full no-key pytest | **4947 passed**, 0 failed, exit 0 (128 s). The real-Chrome ui_smoke tests ran and passed in this VM. |
| 2b. tests/test_hygiene.py alone | 35 passed |
| 2c. Changed and new tests (`tests/test_rr19_*.py`, `tests/test_v2_adapter.py`) | 153 passed |
| 3. Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | **15/15 passed**. `/healthz` reports adapter `mock (file)`, so the demo default is unchanged. Server stopped and the port is free. |
| 4a. New tests against a `git archive origin/main` copy | All 5 `test_rr19_*` files fail to collect on main (the new modules are missing). With only the new modules (client, validate, transport_stub) added to main, 10 tests still fail: the importer tests (cursor loop, client as adapter, rejected records) and the doc tests. So they test the importer and doc changes, not just that modules exist. |
| 4b. Adversarial probes (64, through the real validator, the V2Client, the HTTP StubServer on 4650-4699, FileTransport, WebhookInbox, importer) | 61 passed, **3 failed**: findings 1-3 below. |
| 5. `git merge-tree --write-tree origin/main HEAD` | Clean (tree `b318b7c`), no conflicts |
| Secrets, hosts, prices | No secret values. Non-local URLs only in tests as refused targets (`v2.example.com`, `10.0.0.5`, `0.0.0.0`, documentation address `192.0.2.1`), plus a placeholder `demo.example.com` PDF URL. Settings come from env var NAMES only. |

### Adversarial probes that passed (at least 3 per rule)
- **Dates are rejected when bad:** `"2026-12-25\n"` (trailing newline), Arabic-Indic numerals, `2026-02-30`, `"20261225"` and the integer 20261225, a date-time in a date field, a leading space, ISO week form, `2026-1-5`, and an expiry on or before the start date. Date-times are rejected with no offset, with a trailing newline, with hour 25, or with Unicode numerals.
- **Money must be whole rupees:** `450000.0`, `"450000"`, `450000.5`, `true`, `-1`, `1e5`, `null` for required, a list and an object are all rejected, for both required and optional lines. Outbound fractional premiums are rejected before sending.
- **Consent fields must be complete:** with opt-in true, a missing, null or empty `opt_in_at` is rejected, and so is a missing, null or whitespace `opt_in_source`. A `whatsapp_opt_in` of `"true"`, `1`, `"yes"`, null or missing is rejected.
- **A bad record is set aside, not half-imported:** good records still import, and the rejection names only paths and codes (no values).
- **Idempotency and retry over real HTTP:** `lose_ack`, `unavailable` (503), `timeout`, and `rate_limited` with Retry-After, each failing twice. The payload is stored exactly once, every attempt carries the same `Idempotency-Key`, and a repeat call is answered from the ledger with no request sent. Reusing a key with a different payload is refused (VALIDATION) and nothing more is stored. FileTransport with the ledger row deleted still writes one line only.
- **Retry stays bounded:** with `RENEWALS_V2_BASE_DELAY_SECONDS` set to nan, inf or -5, at most 4 attempts, then V2Unavailable.
- **Loopback guard:** refuses `example.com`, https, `127.0.0.1@example.com`, `0.0.0.0`, port 4300, `localhost.example.com`, `[::ffff:8.8.8.8]` and the backslash-userinfo trick.
- **Cursor loop:** a repeated cursor raises CursorLoopError.
- **Webhook refusals:** a bad signature, a timestamp one hour old, and a naive timestamp each get 401.

## Findings

1. **(Blocking) An unknown field inside `policy.premium_breakdown` rejects the whole record.** This breaks the rule "unknown extra fields are accepted, kept and listed" and the doc's own line 27 and §8.3 ("never refused").
   - Probe: take a valid fixture record and add `policy.premium_breakdown.gate_extra = "x"` (realistic case: v2.0 sends an extra premium line such as a cess or PA-cover line).
   - `validate.check_renewal_due` passes and lists the extra. Then `parse_renewal_due` → `RenewalDue.model_validate` fails, because `PremiumBreakdown` is `_Closed` (`extra="forbid"`) in `app/models.py:71`.
   - The record is rejected with the opaque problem `{"path": "(record)", "code": "bad_value"}`, which does not name the field. Through `import_due_report` the result is `added: 0`.
   - Extras at the top level and in `policy`, `vehicle`, `customer`, `dealer` and `kyc` are correctly kept, listed and audited.
   - `app/models.py` is outside the writer's list. A fix within scope: in `app/v2/validate.py`, take the unknown `premium_breakdown` keys out before validating the model, keep them on the record, and list them. Otherwise the orchestrator must widen scope to `app/models.py`, or the doc must say this one object refuses extras. Either way, a model failure should name the field.
2. **(Minor) Extra fields inside `qualified_person` are stored but never listed.**
   - The spec gives `qualified_person` type `ANY`, so `_extras` (`app/v2/validate.py:365-377`) never looks inside it.
   - Probe: `qualified_person.licence_no` was kept in the stored record (`QualifiedPerson` is `_Open`), but `extra_fields` was `[]` and the audit row did not name it.
   - Fix: look inside it when it is a dict.
3. **(Minor) Unknown fields on the page envelope are never listed.**
   - `validate.check_page` computes `extra_fields` for the page object, but `V2Client.fetch_renewals_due` (`app/v2/client.py:576-600`) drops `page_report.extra_fields`.
   - Probe: the page `{"items": [...], "next_cursor": null, "total_count": 1}` gives `extra_fields == []`.
   - Fix: merge the page-level extras into the returned `extra_fields`.

### Notes (not findings)
- A. `tests/test_v2_adapter.py` is outside the list, but the edit is justified. On main the brand-name check contained a literal backspace byte (`^H`) where `\b` was meant, so it could never match. The branch makes it a real word-boundary check. That makes the guard stronger, not weaker, and the "6 digits" text no longer falsely matches "Digit".
- B. `FileTransport.read_acks()` reads v2.0's ack files, but nothing applies them to `v2_outbox`. A file push is settled as accepted when it is written, so a later VALIDATION answer from v2.0 in the ack file never reaches the ledger. Worth an open item before the file transport is chosen.
- C. The webhook signature covers `timestamp.body` but not `X-V2-Delivery`. Within the 5-minute window, a captured delivery can be replayed under a new delivery id. Because "the newest copy of a renewal wins", the replay could overwrite a newer copy. It is stub-only today; sign the delivery id when the real webhook is built.

## Doc lines for the orchestrator
- docs/v2-adapter-contract.md §8.3: until finding 1 is fixed, "never refused" is not true for `policy.premium_breakdown.*`. Either fix it or add: "Unknown lines inside `policy.premium_breakdown` are currently refused (closed model in app/models.py)."
- Open items table: add "Do you return v2.0's file-transport acks per idempotency key, and should a refusal there reopen the push?" (note B).
