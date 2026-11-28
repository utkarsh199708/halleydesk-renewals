GATE FAILED

# Cloud gate: RR-85 owner self-service (`rr-85-owner-self-service`), round 3

Checked out `origin/rr-85-owner-self-service` at 7d5f29a, read-only. The diff judged is `git diff origin/rr-16-scheduler...HEAD`. The fix commit is cc343a3. Its parent branch, rr-16-scheduler, is merged in.

**Verdict:** all three round-2 findings now pass when re-probed. One new minor defect was reproduced live and fails the gate: after a rating is stored, some typed messages get no reply at all. It is a small fix. The other items below are nits.

Claude-mode demo_check and llm_smoke were **not** run here, because this VM has no Anthropic key. A separate local step runs them.

## Results

| Check | Result |
|---|---|
| Diff stat (7 files) | `app/engine/cards_self.py` (new), `app/engine/self_service.py` (new), `app/engine/conversation.py` (+12, hooks), `app/engine/handlers_more.py` (+3, import), `tests/test_rr85_self_service.py` (new), **`tests/test_engine.py`** (22 lines), **`tests/test_verify_fixes.py`** (4 lines). The two existing test files are outside the writer's list, but these are exactly the edits that round-2 option (a) described (see "Out-of-scope edits" below). No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/**`, `scripts/*smoke*`, `scripts/demo_check.py`, `web/**`, `app/ai|quotes|payments|policy/*` or `.claude/**`. `app/db.py`, `app/engine/registry.py` and `app/metrics.py` are untouched. |
| Full no-key pytest (`env -u ANTHROPIC_API_KEY`) | **4235 passed**, 0 failed, 0 skipped (94 s). Nothing failed in ui_smoke. |
| `tests/test_hygiene.py` alone | 35 passed |
| Touched and importing test files (16 files) | 2395 passed |
| Simulated demo_check (127.0.0.1:4651, temp DB, throwaway code) | **15/15 passed**. The server was stopped afterwards. |
| New tests against base (`git archive origin/rr-16-scheduler`) | `test_rr85_self_service.py`: 38 failed, 3 passed. The 3 that pass are guard tests that hold on base too (opted-out owner gets no copy; out-of-range typed ratings never escalate, cases `rate 0` and `rate 6`). The branch's version of `test_verify_fixes.py::...policy_document` fails 4 of 4 on base. All pass on the branch. |
| `git merge-tree --write-tree origin/main HEAD` | Clean, no conflicts (tree 32c6141) |
| Claude-mode demo_check / llm_smoke | **Not run** (no key in this VM; a separate local step runs them) |

## Re-probe of the round-2 findings (live simulated server, Rohan = renewal 60, after demo_check)

1. **Major (decision): rating not offered and copy request not served. Now passes.** The writer took option (a).
   - Right after `policy_issued`, the chat now gets the rating card (rows `rate:1` to `rate:5`) by default.
   - `RENEWALS_OFFER_RATING=0` turns it off, and a test covers that.
   - Each of these typed messages now got a `policy_issued` template (`answered_by=system`) carrying a signed `document_url`. A GET on it returned 200 `application/pdf` `%PDF-`:
     - "send my policy copy again"
     - "Please send the policy document again"
     - "policy pdf"
     - "send it again"
   - The button tap `policy_copy` does the same.
   - "What is a policy pdf?" still goes to the assistant. That is correct, because it is a question.
   - The next-renewal record is right: policy ends 2027-12-28 and `remind_on` is 2027-11-28. It is a data record only. The base scheduler (`app/scheduler/*`) has no way to book a future renewal, so the writer's note in the docstring is accurate.
   - Still true: no message or button anywhere offers the `policy_copy` tap id. It is reachable only by a client sending it. The typed request now covers the need, so this is only a nit (N3).
2. **Minor: out-of-range typed rating escalated to a person. Now passes.**
   - "rate 0", "rate 6" and "rate ５" each got the rating card, and `handled_by` stayed `assistant`.
   - "rate 5/5" and "5 stars" stored 5 and got the thanks line.
   - No `handoff_raised` row appeared in the audit for renewal 60.
3. **Minor: dead code and false coverage. Now passes.** `wants_policy_copy` is called from `handle_typed`, which is hooked into `_before_the_assistant` for issued renewals only. The "NOT WIRED" comment is gone. `test_typed_policy_copy_resends_the_signed_link` drives the real engine path.

### Other adversarial probes (live HTTP)

| Input | Result |
|---|---|
| List taps `rate:3`, then `rate:9`, then `rate:٣` (Arabic-Indic digit) | `rate:3` stored 3 and got the thanks line. `rate:9` and `rate:٣` got the card again and stored nothing. |
| Typed "rate 2" after a rating exists | Replaced the stored rating with 2 and got the thanks line, as documented. |
| "Do not send the policy pdf again" | Went to the assistant, which is fine. |
| "I don't need the policy copy" | **The copy was sent** (nit N1). |
| "rate", "feedback", "rate 10", "100 stars" sent after a rating was stored | **No reply at all** (finding 1). |

### Out-of-scope edits (orchestrator to confirm option (a) was authorised)

`tests/test_engine.py`:
- Adds the helper `out_messages_no_rating`, which leaves out the rating card.
- Applies it to the 7 assertions named in round 2, plus `test_an_opted_out_owner_who_pays_still_gets_the_receipt_and_the_policy`.
- In `test_a_channel_that_refuses_every_send_cannot_undo_a_payment`, filters `send_refused` rows down to those that have a `template_name`. This slightly loosens that assertion: any refused send that is not a template is now ignored.

`tests/test_verify_fixes.py`:
- `test_the_simulated_assistant_answers_a_request_for_the_policy_document` now accepts `answered_by` "system".
- It also asserts a signed `/pdf?t=` link.

These edits match option (a). Nothing else was added outside scope.

## Findings

1. **Minor: after a rating is stored, a typed rating request gets no reply.**
   - **Messages affected:** "rate", "rating", "feedback", "review", or a typed out-of-range rating ("rate 0", "rate 10", "100 stars").
   - **Where:** `self_service.handle_typed` returns True, so the assistant is never called. Then `offer_rating` returns silently because `rating_of(...) is not None` (`app/engine/self_service.py`, `offer_rating`, the second `if`).
   - **Reproduced live:** on renewal 60, after "rate 5/5" was stored, each of "rate 10", "100 stars", "rate" and "feedback" produced no outbound message.
   - **Why it matters:** an owner who rated and then types "feedback" to say more is met with silence. The rest of the engine makes sure a message never meets a dead chat ("so a button never looks dead").
   - **Expected:** a fixed reply in every case. For example, the thanks line with the stored stars, or the card again so the rating can be changed. Add a test for typed "rate" and "feedback" after a rating exists.

Nits (do not block on their own):

- **N1. Negated copy requests send the copy.** "I don't need the policy copy" resends the policy. `_NOT_A_REQUEST` only checks for question words at the start, so a leading "don't" or "no need" is not excluded. This is harmless, because the link is private to this chat.
- **N2. Stale comment.** `app/engine/conversation.py:708` says "flag off by default", but the flag now defaults to on.
- **N3. `policy_copy` tap never offered.** No message carries the `policy_copy` tap id; the handler is reachable only by direct tap ids and tests.
- **N4. No automatic offer after START for an owner who opted out before paying.** For this owner, `offer_rating(once=True)` writes `self_service.rating_offered.<id>` before the send is refused. So after START the card is never offered again automatically; a typed "rate" still works.

## Fixed lines for review (`app/engine/cards_self.py`, English only)

- `copy.sent`: "Here is your policy document again. The link is private to this chat." (defined but unused: the copy is the `policy_issued` template itself)
- `copy.none`: "I do not have an issued policy on this chat yet, so there is no document to send."
- `rate.ask`: "How was getting your policy sorted today? Tap a rating from 1 (poor) to 5 (great)."
- `rate.button`: "Rate us"
- `rate.thanks`: "Thank you, you rated us {stars} out of 5."
- `rate.not_yet`: "You can rate us once your policy is issued."
- Rows: "1 - Poor", "2 - Fair", "3 - Good", "4 - Very good", "5 - Great"

## Doc lines for the orchestrator to add

- `RENEWALS_OFFER_RATING` (default on; `0`, `false`, `no` or `off` turns it off) controls the one-tap rating card sent right after the policy message. The card is skipped when the 24-hour window is closed.
- RR-85 known limits:
  - The self-service lines are English only.
  - The next renewal is a data record only (`settings` key `self_service.next_renewal.<id>`, `remind_on` = new end date minus 30 days). No reminder is booked in the scheduler.
  - Ratings are kept in `settings` under `self_service.rating.<id>`. A later rating replaces the earlier one.
