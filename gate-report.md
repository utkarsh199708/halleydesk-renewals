GATE FAILED

# Cloud gate: RR-85 owner self-service (`rr-85-owner-self-service`), round 1

Head checked: `2e4d5dc` (detached, read-only). Base: `origin/rr-16-scheduler` at `1f30cdb` (the branch already contains the latest base). Diff: `git diff origin/rr-16-scheduler...HEAD`.

Claude-mode demo_check and llm_smoke were **not run here** (there is no Anthropic key in this VM). A separate local step runs them.

## Results

| # | Step | Result |
|---|------|--------|
| 1 | Files in the diff vs the allowed list | PASS. 5 files: NEW `app/engine/self_service.py`, NEW `app/engine/cards_self.py`, NEW `tests/test_rr85_self_service.py`, +11 lines in `app/engine/conversation.py` (typed-"rate" hook and the next-renewal record in `_announce_issue`), +3 lines in `app/engine/handlers_more.py` (an import at the end of the file that registers the taps). No edits to `app/db.py`, `registry.py` or `metrics.py`. No edits to tests/test_hygiene.py, tests/hygiene_hashes.json, docs/demo-script.md, scripts/*smoke* or scripts/demo_check.py. |
| 2a | Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 .venv/bin/python -m pytest -q -p no:cacheprovider`) | PASS: 3197 passed in 59.7 s, 0 failed, 0 skipped. The real-Chrome ui_smoke tests also passed. |
| 2b | `tests/test_hygiene.py` on its own | PASS: 35 passed |
| 3 | Simulated demo_check (port 4651, temp DB, throwaway code) | PASS: 15/15 in 0.2 s. Server stopped afterwards; port 4651 confirmed closed. |
| 4a | New tests against the base code (`git archive origin/rr-16-scheduler` plus the branch's test file) | PARTIAL: 5 of 9 fail on base as they should. 4 pass on base without the change: `test_policy_copy_not_offered_before_issue`, `test_rating_refused_before_issue_and_out_of_range`, `test_no_message_is_added_by_issue` and `test_opted_out_owner_gets_no_copy`. These negative tests pass without the feature, so they prove nothing on their own. |
| 4b | Adversarial checks through the real HTTP path (`/api/sim/conversations/{id}/inbound`) and the engine | FAIL: see findings 1 to 3 |
| 5 | `git merge-tree --write-tree origin/main HEAD` | PASS: clean, tree `cd5bc95c`, no conflicting files |

## Findings

1. **Blocker: next year's renewal is recorded one year too late.** `self_service.record_next_renewal` adds one year to `policy["end_date"]`. But the issued policy's `end_date` is already the end of the new term: `app/policy/issue.py::_period` sets it to the old expiry plus one year. Seen on the live server: Rohan's new policy runs from 2026-12-29 to 2027-12-28. The record says `next_end` 2028-12-28 and `remind_on` 2028-11-28. The brief asks for 30 days before the new end date, which is 2027-11-28. The engine shows the same thing (policy ends 2027-12-25, `remind_on` 2028-11-25). `test_next_year_is_recorded_30_days_before_new_end` locks the bug in: it asserts `next_end.year == end.year + 1`. The field name `policy_end` holds the new policy's end, so `next_end` and `remind_on` belong to the term after next.

2. **Blocker: a crafted rating tap id crashes the request with HTTP 500.** `_rate_tap` runs `int(tail) if tail.isdigit() else 0`. `str.isdigit()` is true for characters such as `²`, and `int()` rejects them. A POST of `{"kind":"list","id":"rate:²"}` to `/api/sim/conversations/28/inbound` returned **500** "Something went wrong on the server." The same happened for renewal 34. The server log shows `ValueError: invalid literal for int() with base 10: '²'` at `self_service.py:165`. The same code path serves any channel webhook that carries a list-reply id. Ids that are not the canonical ones are also accepted: `rate:05` is stored as 5 stars and `rate:٣` (an Arabic-Indic digit) as 3. Only the five ids `rate:1` to `rate:5` should be accepted, and anything else should get the re-ask card. The other odd ids behaved correctly and got the re-ask card with nothing stored: `rate:0`, `rate:6`, `rate:9`, `rate:-1`, `rate:abc`, `rate:` and `rate:99999999999999999999`.

3. **Major: the owner cannot reach the policy copy or the rating.**
   - No message offers a `policy_copy` button or row. In the issued journey, no outbound body contains `policy_copy` or `rate:` (checked in the engine). `test_no_message_is_added_by_issue` pins that nothing follows `policy_issued`. So the rating card is never offered after issue. It appears only if the owner types one of the undocumented words `rate`, `rating`, `feedback` or `review`, or after the unreachable `policy_copy` tap.
   - A typed request for the document goes to the assistant. The module docstring says the assistant "already answers them from the signed link". It does not: on the live simulated server, "send my policy copy again", "Please send the policy document again" and "policy pdf" each got a text that points to the old message ("attached to the message ... a little above in this chat"). No document or link was sent again. `wants_policy_copy` and `_COPY` are defined but never called (dead code).
   - So two of the four ticket items ("Policy document on request" and "one-tap rating after issue") work only for someone who already knows the hidden tap id or the hidden keyword.

4. **Minor: a typed rating with a number escalates to a person.** "rate 5" does not match `_RATE`, so it goes to the assistant and counts as not understood. On the live server, "I want to rate you 5 stars" followed by "rate 5" raised a person handoff ("I've asked a person ... to help you"). An owner trying to rate ends up with a human. Typed `rate N` with N from 1 to 5 should store the rating, or at least show the card.

5. **Minor: the rating card is re-sent on every copy tap.** Three `policy_copy` taps sent `policy_issued` three times, each followed by the rating list (6 messages). This continues until the owner rates. Consider offering the card once.

6. **Minor: test coverage.** No test covers ids that are not canonical or that would crash the rating tap (finding 2). No test checks `remind_on` against the issued term (finding 1). No test covers a typed request for the policy copy. Four of the new tests pass on base (step 4a).

## Doc lines for the orchestrator

- RR-85 new fixed lines (`app/engine/cards_self.py::LINES`, English only):
  - copy.sent: "Here is your policy document again. The link is private to this chat."
  - copy.none: "I do not have an issued policy on this chat yet, so there is no document to send."
  - rate.ask: "How was getting your policy sorted today? Tap a rating from 1 (poor) to 5 (great)."
  - rate.button: "Rate us"
  - rate.thanks: "Thank you, you rated us {stars} out of 5."
  - rate.not_yet: "You can rate us once your policy is issued."
  - Row titles: "1 - Poor" to "5 - Great"
  - `copy.sent` is defined, but `copy_note()` is never called; the copy is sent as the `policy_issued` template.
- RR-85 storage: the `settings` table, keys `self_service.next_renewal.<renewal_id>` and `self_service.rating.<renewal_id>` (JSON). No new table. The data record only; the scheduler does not read it.
- New tap ids: `policy_copy` (exact) and the prefix `rate:`. New audit actions: `next_renewal_scheduled`, `policy_copy_sent`, `policy_rated`.
- Not run in this gate: Claude-mode demo_check and llm_smoke (no key in the VM).
