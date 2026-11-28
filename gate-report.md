GATE FAILED

# Gate report: RR-85 owner self service (`rr-85-owner-self-service`), round 2

Checked out read-only at `05c0967` (detached `origin/rr-85-owner-self-service`). Diff judged: `git diff origin/rr-16-scheduler...HEAD`.
Fix commit since round 1: `49c761b` (plus merge `05c0967` of `origin/rr-16-scheduler`). Only no-key suites were run.
**Claude-mode demo_check and llm_smoke were NOT run here.** There is no Anthropic key in this VM, so a separate local step runs them.

## Results

| Step | Result |
|---|---|
| 1. Diff stat / scope | 5 files: `app/engine/cards_self.py` (new), `app/engine/self_service.py` (new), `tests/test_rr85_self_service.py` (new), `app/engine/conversation.py` (+12 hook lines), `app/engine/handlers_more.py` (+3 lines: the import that registers the taps). All are on the allowed list. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/**`, `scripts/*smoke*` or `scripts/demo_check.py`. The fix commit `49c761b` touched only `conversation.py`, `self_service.py` and the RR-85 test file. **Nothing is out of scope.** |
| 2. Full no-key pytest | **4226 passed**, 0 failed (101 s). No Chrome or ui_smoke failures. |
| 2b. `tests/test_hygiene.py` + `tests/test_rr85_self_service.py` | 67 passed |
| 3. Simulated demo_check (port 4651) | **15/15 passed**. Server stopped, temp DB removed. |
| 3b. Extra: simulated demo_check with `RENEWALS_OFFER_RATING=1` (port 4652) | No step failed. Server stopped, temp DB removed. |
| 4a. New tests against the base (`git archive origin/rr-16-scheduler` plus the branch test file) | 28 failed, 4 passed. The 4 that pass are negative tests: `policy_copy_not_offered_before_issue`, `rating_refused_before_issue_and_out_of_range`, `no_message_is_added_by_issue`, `opted_out_owner_gets_no_copy`. |
| 4b. Adversarial probes (live HTTP, simulated) | See the round-1 recheck below. No 500s, and no Traceback in the server log. |
| 4c. Extra: branch copy with the rating offer forced on by default | **9 failed**: 7 existing `tests/test_engine.py` tests that pin the messages after issue, plus the 2 RR-85 flag tests (expected). See finding 1. |
| 5. `git merge-tree --write-tree origin/main HEAD` | Clean (tree `9b5b55c`). No conflicting files. |

## Round-1 findings, rechecked

1. **Next renewal one year too late: FIXED.** On the live server, Rohan (renewal 60) has a policy running 2026-12-29 to 2027-12-28. The record now says `policy_end` 2027-12-28 and `remind_on` 2027-11-28. Renewals 28 and 34 are also 30 days before their issued end dates (2027-12-14 → 2027-11-14, 2027-12-18 → 2027-11-18). The new test `test_next_renewal_is_30_days_before_the_issued_term_ends` checks against the issued policy's own end date.
2. **Crafted rating tap id returns 500: FIXED.** `POST {"kind":"list","id":"rate:²"}` now returns 200 and the re-ask card, on both renewal 28 (the original repro) and renewal 60. Nothing is stored.
   - These ids all got the re-ask card with nothing stored: `rate:05`, `rate:٣`, `rate:３` (full-width), `rate:3\n`, `rate:1.0`.
   - `RATE:3` got the generic "option is not available" line.
   - `rate:3` as a button stored 3.
   - The tap now uses `re.fullmatch(r"rate:([1-5])")`. A parametrized test covers 11 odd ids.
3. **Owner cannot reach the policy copy or the rating: NOT FIXED.** Details in finding 1 below.
4. **Typed "rate 5" escalates to a person: FIXED for 1 to 5.**
   - "I want to rate you 5 stars" stored 5, "rate 2 out of 5" stored 2, "rate 5" stored 5, and "rating" showed the card. None of them called the assistant.
   - Out-of-range numbers still escalate (finding 2 below).
5. **Rating card re-sent on every copy tap: FIXED.** Three `policy_copy` taps on renewal 28 sent `policy_issued` (with the document) three times and the rating list only once. Test: `test_rating_card_is_offered_once_with_copies`.
6. **Test coverage: MOSTLY FIXED.**
   - Odd ids are now tested, and `remind_on` is checked against the issued term.
   - The typed copy request is tested only through the unused `wants_policy_copy` function (finding 3).
   - Four negative tests still pass on the base, which is acceptable.

Also checked:
- STOP, START and the opt-out on renewal 28. After STOP, "rate 4", the `rate:1` tap, "rating" and the `policy_copy` tap each got only the opted-out line, and nothing was stored. After START, "rate 5" stored 5. RR-23 is unchanged.
- The demo reset empties the `settings` table (`db.TABLES` includes it), so `self_service.*` rows do not survive a reset when renewal ids are reused.

## Findings

1. **Major (round-1 finding 3, still open; needs an orchestrator decision): by default the owner still cannot reach two of the four ticket items.**
   - **The rating is not offered after issue.** The offer after issue sits behind `RENEWALS_OFFER_RATING`, which is off by default and documented nowhere outside `self_service.py`. So by default the rating card appears only if the owner types "rate", "rating", "feedback" or "review", types "rate N", or taps `policy_copy`.
   - **The `policy_copy` tap is still never offered.** No message, button or row anywhere in `app/` or `web/` carries the `policy_copy` id.
   - **A typed request for the document still goes to the assistant.** On the live simulated server, "send my policy copy again", "Please send the policy document again" and "policy pdf" each got: *"The document is attached to the message that begins "Your policy is issued", a little above in this chat: tap it there to open it."* No document or link was sent again. In Claude mode the agent can return the signed link from `get_status`, but that was not run here.
   - **Why the writer could not fix this:** tests the writer may not edit pin the current behaviour, so the writer's constraint is real.
     - Forcing the offer on by default in a scratch copy fails 7 existing tests in `tests/test_engine.py`:
       - `test_happy_path_ends_in_one_issued_policy`
       - `test_the_payment_route_and_the_engine_agree`
       - `test_paying_with_the_window_closed_still_issues_and_sends_both_templates`
       - `test_a_channel_that_refuses_every_send_cannot_undo_a_payment[error0]` and `[error1]`
       - `test_a_failing_platform_push_cannot_undo_a_payment_either`
       - `test_a_payment_during_a_handoff_is_recorded_and_the_policy_waits_for_the_hand_back`

       They assert that the last outbound messages are `payment_received` then `policy_issued`.
     - `tests/test_verify_fixes.py::test_the_simulated_assistant_answers_a_request_for_the_policy_document` pins the typed copy request to a single reply from the simulated assistant.
   - **Decide one of:**
     - (a) Let the writer update those assertions, turn the rating offer on by default, and wire the typed copy request (`wants_policy_copy`) in code.
     - (b) Accept flag-off plus assistant-answered copy requests, and record it as a known limit of RR-85.
2. **Minor: a typed out-of-range rating still escalates to a person.** "rate 0" and "rate 6" do not match `_RATE_N` (1 to 5) or `_RATE`, so they go to the assistant and count as not understood. On the live server, renewal 34 got "rate 0" ("Sorry, I didn't follow that"), then "rate 6", which raised a person handoff (`handoff_reason`: "the assistant did not understand twice in a row"). "rate ５" (a full-width digit), "rate 5/5" and "5 stars" sent after that got no reply because the person was now handling the chat. `test_rate_6_is_not_stored` checks only that nothing is stored, not the handoff. A typed "rate N" with N outside 1 to 5 should show the rating card.
3. **Minor: dead code and false coverage.** `wants_policy_copy` and `_COPY` are not called by any product path; `handle_typed` has a "NOT WIRED" comment. `test_typed_copy_words_are_recognised` and `test_a_question_about_the_policy_document_is_not_a_copy_request` test only this unused function, so they suggest a feature that does not exist.

## Doc lines for the orchestrator (the writer may not touch docs)

- `RENEWALS_OFFER_RATING` (default off; `1`, `true`, `yes` or `on` turns it on): sends the one-tap rating card once, right after the policy message.
- After issue, the next renewal is recorded as data only. The key is `settings` key `self_service.next_renewal.<renewal_id>` and the value is `{policy_id, policy_end, remind_on}`, where `remind_on` = the issued policy's end date minus 30 days. Nothing is sent. The base scheduler has no API for it.
- The rating is stored at `settings` key `self_service.rating.<renewal_id>` as `{policy_id, stars, rated_at}`. Only `rate:1` to `rate:5`, or a typed "rate N" with N from 1 to 5, store it, and a later rating replaces the earlier one. The audit events are `policy_rated`, `policy_copy_sent` and `next_renewal_scheduled`.
- New fixed lines for review (`app/engine/cards_self.py` `LINES`, English only):
  - `copy.sent`: "Here is your policy document again. The link is private to this chat."
  - `copy.none`: "I do not have an issued policy on this chat yet, so there is no document to send."
  - `rate.ask`: "How was getting your policy sorted today? Tap a rating from 1 (poor) to 5 (great)."
  - `rate.button`: "Rate us"
  - `rate.thanks`: "Thank you, you rated us {stars} out of 5."
  - `rate.not_yet`: "You can rate us once your policy is issued."
  - Rows: "1 - Poor", "2 - Fair", "3 - Good", "4 - Very good", "5 - Great"
  - `copy.sent` is defined but not sent: the copy tap resends the `policy_issued` template itself.
