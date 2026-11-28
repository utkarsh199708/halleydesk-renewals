GATE PASSED

# Gate report: RR-19 v2.0 adapter against a contract stub (`rr-19-v2-adapter`), round 3

Commit judged: `1d10be9` (detached at `origin/rr-19-v2-adapter`). Diff: `git diff origin/main...HEAD`.
The fix commit for this round is `16d079b` ("RR-19 Gate fixes: extras are kept and listed in every object"). It touches only `app/v2/client.py`, `app/v2/validate.py`, `docs/v2-adapter-contract.md`, `tests/test_rr19_client.py` and `tests/test_rr19_validate.py`, all on the writer's list. `1d10be9` is a merge from main with no conflicts and adds nothing on RR-19's side.

Not run here: Claude-mode demo_check and `llm_smoke`. This VM has no Anthropic key, so a separate local step runs those. Every suite here ran under `env -u ANTHROPIC_API_KEY`.

## Results

| # | Check | Result |
|---|---|---|
| 1 | Previous finding 1 (blocking): an unknown `policy.premium_breakdown` line rejected the record | **Fixed.** Probed over HTTP (StubServer on 127.0.0.1:4655 → HttpTransport → `import_due_report`). The record is now imported, not refused. Each unknown line (`gate_extra: "x"`, `cess: 120`, a nested `pa_cover` object) is stored in `policy.premium_breakdown_extra` and listed as `policy.premium_breakdown.<name>`. It appears in the page's `extra_fields` and in the `record_imported` audit row, and is left out of every total. The stored record reads back with `RenewalDue.model_validate`, which is how quotes read it. The webhook path (signed delivery to WebhookReceiverServer on :4656) and the file path (FileDropStub) give the same result. A model-rule failure now names the field, e.g. `policy.premium_breakdown.cess / bad_value`, never `(record)` and never a value. Bad money inside the breakdown (`gst: 10.5`) is still refused as `not_whole_rupees`. |
| 2 | Previous finding 2: extra fields inside `qualified_person` were not listed | **Fixed.** `qualified_person.licence_no` and a nested `qualified_person.deep` are listed, kept in the stored record and named in the audit row. Other shapes (string, list, int, `{}`) list nothing and are not refused, as before (the spec gives the field type `ANY`). |
| 3 | Previous finding 3: page-envelope extras were dropped | **Fixed.** Over HTTP with `page_override` set to `{items, next_cursor, total_count, generated_at, links}`, the page's `extra_fields` holds `page.generated_at`, `page.links` and `page.total_count`. An in-process transport gives the same result. |
| 4 | Diff outside the writer's list | Only `tests/test_v2_adapter.py`, a one-line change already accepted in round 2 (note A: it turns the literal backspace byte into a real `\b`, which makes the check stronger). No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py` or `docs/KNOWN_ISSUES.md`. Nothing outside scope was added in this fix round. |
| 5 | Tests that touch or import changed modules | `tests/test_console_api.py`, `test_engine.py`, `test_foundation.py`, `test_rehearsal_fixes.py`, `test_rr17_console_bulk.py`, `test_rr19_client.py`, `test_rr19_contract_doc.py`, `test_rr19_importer.py`, `test_rr19_transports.py`, `test_rr19_validate.py`, `test_rr68_posp.py`, `test_rr73_gate_fixes.py`, `test_v2_adapter.py`: **587 passed**, 0 failed. |
| 6 | `tests/test_hygiene.py` on its own | **35 passed** |
| 7 | Full no-key suite | Not run. This is round 3 and the fix stayed inside the original file list. |
| 8 | Simulated demo_check (port 4651, temp DB, throwaway access code) | **15/15 passed.** `/healthz` reports adapter `mock (file)`, so the file-based mock is still the default. Server stopped; no listener left on 4650-4699. |
| 9 | Do the fix-round tests fail without the fix? | The branch's `test_rr19_client.py` and `test_rr19_validate.py` were run against a `git archive` of `16d079b^` (the round-2 code). **5 failed, 83 passed.** All 5 new fix tests fail, as they should. The sixth new test (`test_a_qualified_person_of_another_shape_lists_nothing`) is a guard that should pass either way. Against a `git archive origin/main`, all five `tests/test_rr19_*.py` files fail at collection, because `app/v2/client.py` is not on main. |
| 10 | Adversarial inputs (3 or more per changed rule) | Breakdown extras: a string, a money value, a nested object, the model's own `net`/`total`/`generated` keys, a clash with `premium_breakdown_extra`, and a non-object `premium_breakdown_extra`. `qualified_person`: 5 shapes. Page: 3 extra keys. All behave as the doc says, apart from the two edge cases in note D (not findings). |
| 11 | `git merge-tree --write-tree origin/main HEAD` | Clean (tree `205af04`), **no conflicting files** |

## Findings

None.

## Notes (not findings)

- A. (From round 2, still true.) The `tests/test_v2_adapter.py` edit is justified and makes the guard stronger.
- B and C. (From round 2.) The writer added both as open items in `docs/v2-adapter-contract.md`: the file-transport ack reconciliation, and the webhook signature not covering `X-V2-Delivery`. That is what was asked.
- D. Clashes with the reserved name `policy.premium_breakdown_extra`. Both cases need v2.0 itself to send a field with exactly this name, so they are unlikely.
  - (i) If v2.0 sends both `premium_breakdown.cess = 1` and `premium_breakdown_extra.cess = 2`, the stored record keeps only `2`. The breakdown value is silently dropped (`kept.setdefault`), although `policy.premium_breakdown.cess` is still listed as kept.
  - (ii) If v2.0 sends `premium_breakdown_extra` as something other than an object, along with an unknown breakdown line, the record is refused (`policy.premium_breakdown.cess / bad_value`). The refusal names the field, so it is not opaque.
  - Suggested fix when the real adapter is built: use a name v2.0 cannot send, or refuse to overwrite and list the clash.
- E. v2.0 may send `net`, `total` or `generated` inside `premium_breakdown`. These are model fields that the contract does not name. They are now moved aside, listed and not trusted: the stored `net`/`total` are recomputed from the five lines, and `generated` stays `false`. This is safer than trusting them, and matches the doc's "not added into any total".
- F. Page-level extras (`page.*`) appear in the importer's `extra_fields` result but in no audit row, because the audit is kept per renewal. The doc's wording (listed per page) is accurate.

## Doc lines the orchestrator should add

- In `docs/v2-adapter-contract.md` §8.3, after the `premium_breakdown_extra` sentence: "`policy.premium_breakdown_extra` is a name the adapter reserves. If v2.0 sends a field with that name, the adapter's handling of unknown premium lines may drop or refuse a line. Ask v2.0 not to use it, or rename it when the real adapter is built."
