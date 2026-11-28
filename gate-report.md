GATE PASSED

# Cloud gate: RR-85 owner self-service (`rr-85-owner-self-service`), round 4

Head judged: `baa774d` (merge of origin/rr-16-scheduler `bcab4ef`, which is also the merge base). Fix commit for this round: `2612f12`. Diff judged: `git diff origin/rr-16-scheduler...HEAD`.

Claude-mode demo_check and llm_smoke were **not** run here. This VM has no Anthropic key. A separate local step runs them.

## Results

| # | Check | Result |
|---|-------|--------|
| 1 | Diff scope (`--stat`) | 7 files. `app/engine/self_service.py`, `cards_self.py` and `tests/test_rr85_self_service.py` are new. `conversation.py` (+12) and `handlers_more.py` (+3) get hook lines. `tests/test_engine.py` and `tests/test_verify_fixes.py` are outside the list; see the note below. The round-4 fix `2612f12` touched only `conversation.py` (comment), `self_service.py` and `test_rr85_self_service.py`, all in scope. No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/**`, `scripts/*smoke*` or `scripts/demo_check.py`. |
| 2 | Full no-key pytest | **4523 passed**, 0 failed, in 102.5 s. No real-Chrome failures. |
| 2b | `tests/test_hygiene.py` alone | 35 passed |
| 3 | Simulated demo_check (port 4651, temp DB, throwaway code) | **15/15 passed**. Server stopped, temp DB removed. |
| 4a | New tests on base `origin/rr-16-scheduler` | 47 failed, 3 passed. The 3 that pass are negative guards that pass on base by design: `policy_copy_not_offered_before_issue`, `rating_refused_before_issue_and_out_of_range`, `opted_out_owner_gets_no_copy`. |
| 4b | The 9 round-4 tests on the pre-fix head `2612f12^` | 9 failed, 41 passed. All 9 pass on the branch. |
| 4c | Adversarial probes, live HTTP, simulated mode | See below. All prior findings behave as expected now. |
| 5 | `git merge-tree --write-tree origin/main HEAD` | Clean, no conflicting files (tree `8652928`). |

### Re-check of the previous findings (live, renewal 60 Rohan, then renewal 14)

- **Finding 1 (typed rating request after a rating gets no reply): FIXED.**
  - Setup: tapped `rate:5` and got "Thank you, you rated us 5 out of 5."
  - Each of these then got exactly one reply, the rating card with rows `rate:1` to `rate:5`, answered by system: "rate 10", "100 stars", "rate", "feedback", "rating", "review", "rate 0", "Rate us!".
  - "rate 3" replaced the stored rating (settings row now `stars:3`) and sent the thanks line.
  - The taps `rate:9`, `rate:` and `rate:٥` (Arabic-Indic digit) each got the card back, never a stored value.
  - A test covers typed "rate" and "feedback" after a rating.
- **N1 (negated copy request): mostly fixed; stays a nit.**
  - A leading negation now goes to the assistant instead of resending: "I don't need the policy copy", "no need for the policy pdf", "dont send the policy document".
  - A negation that is not at the start still resends the document: "Please, I don't need the policy copy", "thanks but no policy copy needed". This is harmless: the link is private to the chat.
  - Side effect: "not received the policy pdf, please resend" now starts with "not", so it goes to the assistant instead of the code path. It is not a dead chat: the simulated assistant answered with the policy details.
  - Real requests still resend through the signed link: "policy copy please", "send it again", "Can you resend my policy?", "copy of my policy", "I didn't get the policy document".
- **N2 (stale "flag off by default" comment): FIXED.** It now reads "on by default".
- **N3 (`policy_copy` tap never offered): still open, nit.** No outbound message carries the `policy_copy` id. The tap is reached only by its tap id, and the typed request is the main path.
- **N4 (no automatic offer after START for an owner who opted out before paying): FIXED.**
  - Probe on renewal 14: STOP while payment was pending, then paid. Receipt and policy were sent; 0 rating cards were sent and no offered marker was used up.
  - Then START, then "policy pdf": the policy template and then the rating card.
  - A second "policy pdf" sent only the template, so the offer is still one time only.

### Other checks

- The next renewal is recorded for every issued policy, 30 days before the policy end date. For example renewal 60: end `2027-12-28`, remind on `2027-11-28`. It is data only.
- The copy link is `/api/policies/<id>/pdf?t=…`, the existing signed path. There is no new URL.

### Note on files outside the list (seen in earlier rounds, not a finding)

The edits to `tests/test_engine.py` and `tests/test_verify_fixes.py` came in `cc343a3`, an earlier round, not in this fix round. They are narrow test adjustments for the rating card, which is on by default:
- `out_messages_no_rating` filters out the card.
- The `send_refused` filter keeps template rows only.
- The policy-document test accepts `answered_by` "system" and additionally asserts the signed `/pdf?t=` link.

Every existing assertion is kept. They are justified as test follow-ups for an approved behaviour change. The orchestrator should list them in the PR description.

## Findings

None blocking. Nits that remain (do not block):

1. **N1 (residual).** A negation that is not at the start ("Please, I don't need the policy copy") still resends the document. A request that starts with "not" ("not received the policy pdf, please resend") goes to the assistant instead of the fixed path. The assistant still answers, so the chat is not dead.
2. **N3.** No message offers the `policy_copy` tap id.

## Doc lines for the orchestrator

- RR-85 fixed lines (`app/engine/cards_self.py` `LINES`):
  - copy.sent: "Here is your policy document again. The link is private to this chat."
  - copy.none: "I do not have an issued policy on this chat yet, so there is no document to send."
  - rate.ask: "How was getting your policy sorted today? Tap a rating from 1 (poor) to 5 (great)."
  - rate.button: "Rate us"
  - rate.thanks: "Thank you, you rated us {stars} out of 5."
  - rate.not_yet: "You can rate us once your policy is issued."
- `RENEWALS_OFFER_RATING` (default on; 0/false/no/off turns it off) controls the automatic rating card after the policy message. Typed rate/rating/feedback/review always shows the card.
- Known limitation: a negation in the middle of a sentence still resends the policy copy, which is harmless because the link is private to the chat. The `policy_copy` tap is not offered on any card.
