GATE FAILED

# Cloud gate: RR-68 named POSP/BQP (branch `rr-68-posp`), round 1

Checked out read-only at `origin/rr-68-posp` = `576f506`, diff `git diff origin/main...HEAD` (7 commits, 9 files, +540/-5).
No Anthropic key in this VM: only no-key suites were run. **Claude-mode demo_check and llm_smoke were NOT run here**; the separate local step must run them.

## Results

| Step | Check | Result |
|---|---|---|
| 1 | Files outside the allowed list | None. Changed: `app/models.py`, `app/policy/{issue,pdf,posp}.py`, `app/v2/{builders,mock}.py`, `docs/v2-adapter-contract.md`, `tests/test_rr68_posp.py` (new), `tests/test_engine.py` (existing). No edit to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`, `docs/KNOWN_ISSUES.md`, or any do-not-touch path. |
| 1a | `tests/test_engine.py` edit (2 lines) | Justified: `test_a_failing_platform_push_cannot_undo_a_payment_either` swaps in an adapter with no `qualified_person_for`, so the issue would now be refused. The edit puts the person on the record. The test still checks what it was written for. |
| 1b | Feed file / `gen_demo_feed.py` not changed | Justified: `tests/test_hygiene.py::feed_item_problems` rejects unknown top-level feed fields, so the mock adds `qualified_person` at serve time (`rebase_item`). |
| 2 | Full no-key pytest | **3132 passed**, 0 failed, 0 skipped (87 s). The real-Chrome ui_smoke tests ran and passed. |
| 2a | `tests/test_hygiene.py` alone | 35 passed |
| 3 | Simulated demo_check (port 4651, temp DB, throwaway code) | **15/15 passed**. All 60 imported records carry `qualified_person`. All 3 issued policies and their 3 `renewed_policy` outbox payloads name the person. The PDF fetched over HTTP via the signed link (200) contains "Qualified person", "POSP-DEMO-0001" and "Priya Sample". Server stopped afterwards (confirmed: nothing on 4651). |
| 4a | New tests on base code | `tests/test_rr68_posp.py` against `git archive origin/main`: collection error (`app.policy.posp` missing). With only the branch's `posp.py`, `mock.py` and `models.py` laid over base (base `issue.py`/`pdf.py`/`builders.py`): **37 failed, 14 passed**. The key ones fail: refuse-issue, flagged-for-a-person, the person on the policy and PDF, written back, no write-back without a person, every invisible-character refusal. The 14 that pass are pure resolver/feed/hygiene tests, which pass because the resolver module was laid over base. On the branch: all pass. |
| 4b | Adversarial inputs (real engine path `handle_payment_event`, plus feed fetch and PDF) | 23 engine probes, 4 PDF probes, 1 feed probe. Invisible, combining-only, braille-blank, ideographic-space, punctuation-only, wrong-role, extra-key-only and wrong-type blocks are refused and flagged correctly. **Placeholder values are issued** (finding 1). A wrongly typed block breaks the whole import (finding 2). |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean, no conflicts (tree `1ed0701`). |

## Findings

1. **(Blocking) Placeholder text is accepted as a named qualified person, so the fail-closed rule can be bypassed.** `app/policy/posp.py` `clean_person` / `_readable` accepts any id and name that has one letter or digit. Through the real engine path (`handle_payment_event`, a paid event, outcome `issued`), a record whose `qualified_person` has any of the values below got a policy. That policy prints the value as the responsible person and writes it back in `RenewedPolicy.qualified_person`:
   - name `"N/A"`, `"None"`, `"null"`, `"TBD"`, `"Unknown"`
   - person_id `"0"`, `"NA"`

   `"None"` and `"null"` are exactly what an upstream `str(None)` or JSON-null mishandling produces. The brief requires: "if a renewal has no named person, issuance is refused ... (do not invent a person)". Fix: in `clean_person`, refuse a small set of placeholder words for both id and name, compared case-insensitively after dropping spaces and punctuation: n/a, na, none, null, nil, tbd, tba, unknown, not applicable, nobody, and a lone 0, - or x. Add `tests/test_rr68_*` cases that refuse issue for each one through `issue_policy` and through `handle_payment_event`.

2. **(Non-blocking) A wrongly typed `qualified_person` in one feed item stops the whole import.** A numeric id, for example `{"person_id": 12345, ...}`, makes `RenewalDue.model_validate` raise `ValidationError` inside `MockAdapter.fetch_renewals_due`, so the fetch fails for all 60 renewals. So does a string or list block, because pydantic v2 does not turn an int into a str. This contradicts the `QualifiedPerson` docstring ("a gap never stops the import"). The fetch already behaves this way for other blocks, but this new optional block could be typed loosely and judged by `clean_person`, which already copes with ints, strings and lists (`resolve_person` turns `12345` into `"12345"`, and a string or list into None).

3. **(Non-blocking) A refused renewal whose record has a partial block can never be fixed the way the refusal text says.** `REFUSAL` says "A person must add the responsible POSP or BQP in v2.0 first". But `app/v2/importer.py` skips renewals already in the book and never refreshes their record, so a corrected person in v2.0 never reaches a record that came with a partial block. Only the no-block case picks up a fix, through the live dealer lookup. Reword the refusal, or document the gap.

4. **(Non-blocking, doc) The dealer lookup is not part of the documented contract.** `qualified_person_for` is called by duck typing (`getattr`), is not on `PlatformAdapter` in `app/interfaces.py` (off limits to the writer), and `docs/v2-adapter-contract.md` says "we ask v2.0 for the dealer's person" without naming the call. A real adapter built to the documented three calls will refuse every item that has no block. That is fail-closed and safe, but the contract should name the call or say that the item must carry the block.

5. **(Follow-up, outside the writer's scope) The person is not yet on the summary card or the policy chat message.** The ticket says "show it on the summary", and `posp_line` exists but nothing calls it, because `app/engine/*` is off limits. Suggested call site: `app/engine/cards.py::summary_card` (line 715; called from `app/engine/handlers.py:291,309`), appending `posp_line(renewal)` when it is not None. Optionally also the issued-policy message, with `posp_line(policy)`.

## Doc lines for the orchestrator

- docs/v2-adapter-contract.md (after finding 4 is decided): "`qualified_person` must be sent on every RenewalDue item; the dealer-level lookup (`qualified_person_for`) is a mock-only convenience and is not one of the three contract calls." (or add it as a documented call)
- docs (wherever the follow-up is tracked): "RR-68 follow-up: call `app.policy.posp.posp_line` from `app/engine/cards.py::summary_card` and the policy-issued message."
- Gate note: Claude-mode demo_check and llm_smoke for RR-68 still to be run by the local step.
