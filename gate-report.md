GATE FAILED

# Cloud gate: RR-102 engine opt-out bugs (`rr-bug-engine-optout`), round 1

Tip judged: `f862a22` (on base `origin/rr-16-scheduler` at `1f30cdb`). Diff: `git diff origin/rr-16-scheduler...HEAD`.
Claude-mode demo_check and llm_smoke were NOT run here: this VM has no Anthropic key. A separate local step runs them.

## Results

| Step | Result |
|---|---|
| 1. Files changed | All 9 files are in the writer's allowed list: `app/channel/templates.py` (one line removed for RR-124), `app/engine/consent.py`, `app/engine/conversation.py`, `app/engine/handlers.py`, the new `tests/test_rr_engine_bugs_optout.py`, and four existing tests that pinned the changed behaviour (`test_engine.py`, `test_review_fixes.py`, `test_rr94_utility_wording.py`, `test_verify_fixes.py`). No edits to `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*` or `scripts/demo_check.py`. |
| 2. Full no-key pytest | **3218 passed**, 0 failed, 0 skipped (63.6 s). The real-Chrome ui_smoke tests ran and passed. |
| 2b. `tests/test_hygiene.py` alone | 35 passed |
| 3. Simulated demo_check (127.0.0.1:4651, temp DB, throwaway access code) | **15/15 passed**. Server stopped afterwards. No listener on 4300 or 4651. |
| 4a. New tests on base (`git archive origin/rr-16-scheduler` + branch test file) | 23 failed, 7 passed. Every key RR-102/119/124/128 behaviour test fails on base. The 7 that pass on base are regression guards (plain STOP, closed-renewal STOP, other breaks, read-only taps, closure before payment). |
| 4b. Adversarial probes (HTTP `/api/sim/conversations/{id}/inbound`, simulated mode) | RR-102 at payment_pending: holds. RR-102 before payment: **ticket repro still reproduces** (finding 1). RR-103: **not changed** (finding 2). RR-119: **clear stops loosened** (finding 3); the reply only partly answers the question (finding 4). RR-128: holds (10 variants). RR-106 and RR-123: not changed (findings 5 and 6). |
| 5. `git merge-tree --write-tree origin/main HEAD` | Clean, no conflicting files. |

## Findings

1. **(important) RR-102: the ticket's own repro still reproduces.** The writer applied the last-card rule only at `payment_pending` (`LAST_CARD_STATES` in `app/engine/conversation.py`). After Rohan's first reminder, whose card offers only `see_options`, `remind_later` and `not_my_car`, these taps still act on the branch:
   - `sold` closes the renewal (closed_reason `sold`).
   - `renewed_elsewhere` closes it.
   - `snooze:3d` sets the snooze.
   - `change_cover` and `cover:no_zero_dep` re-price; `cover:no_zero_dep` moves the renewal to `quotes_shown`.

   At `insurer_chosen`, an old `not_my_car` or `sold` tap still closes the renewal, and an old `snooze:3d` still snoozes. The ticket expects any tap whose id was not on the last card to be refused and audited as `unknown_tap`.

   The writer's reason is that PRD 4.8 outcome 4 and the seeded history rely on older cards. PRD 4.8 outcome 4 tells the owner to "tap Remind me later on the reminder message", so it covers only `remind_later`. It does not cover `sold`, `renewed_elsewhere`, `snooze:*` or `cover:*`. This needs one of two things: the full rule, with a named exemption for `remind_later`; or a recorded decision that narrows RR-102 to the payment step.

   Also, `test_rr102_a_closure_tap_before_the_payment_step_still_closes` taps `not_my_car`, which *was* on the reminder card. So the test does not show the off-card gap that remains.

2. **(important) RR-103 is not implemented.** The brief said: "follow the PRD text; if ambiguous choose the safer option (confirm, never silently opt out)". PRD 4.8 outcome 3 lists all eight phrases word for word as confirm-card cases. On the branch all eight still opt the owner out at once (audit `opted_out`, the "Done. You will not get renewal messages…" reply): `stop ?`, `remove my number ?`, `Unsubscribe?`, `Stop sending messages?`, `band karo kya?`, `stop messaging me before I report you`, `don't message me unless I ask`, `do not contact me until I say so`. `tests/test_rr23_opt_out.py::REVIEW_STOPS` still pins them as clear stops. Either implement the confirm card (and update `REVIEW_STOPS`), or the orchestrator records a founder decision to move them to outcome 1 in the PRD.

3. **(medium) RR-119 loosens clear stops that the base honoured at once.** `consent.wants_to_renew` matches any first-person "renew", including renewing *with someone else*. Probed on the reminded state:

   | Message | Base | Branch |
   |---|---|---|
   | `stop messaging me, I will renew elsewhere` | opted out | confirm card, not opted out |
   | `unsubscribe me. I'll renew with another insurer` | opted out | confirm card, not opted out |
   | `stop texting me I am renewing with ICICI myself` | opted out | confirm card, not opted out |
   | `dont send me reminders, i will renew when i want` | opted out | confirm card, not opted out |

   None of these says the owner wants to renew with us. The RR-103 and RR-128 tickets both say "do not loosen a stop that is already safe without a founder decision". Controls that behave as before: `dont message me, I will not renew` and `stop sending messages, i already renewed` still opt out. `STOP. I will renew now` and `STOP I want to renew` did not opt out on base either, so they are not a regression.

4. **(medium) RR-119: the "question is still answered" claim holds only for the test's own wording.** The assistant receives the whole message, stop part included. In simulated mode:
   - `dont send me reminders, I will renew now. what is the price?` gets the confirm card and then the prices. This is the case the new test covers.
   - `stop reminders, I'll renew today. price?` gets the confirm card, then "I have not stopped anything. To stop these messages at any time, reply STOP…". There is no price, and the line contradicts what the owner just wrote.
   - `dont send me reminders. I will renew now` and `dont send me reminders, i will renew when i want` get the confirm card, then "Sorry, I didn't follow that…".

   Claude mode is not checked here. The local step should probe these wordings. A possible fix is to strip the stop clause before the text goes to the assistant.

5. **(low) RR-106 is not addressed and no decision is reported.** Opted-out owner, then "talk to a person": the reply is still only the stopped line. There is no `handoff_raised` and nothing on the console. The ticket asks for a decision on a console-only handoff.

6. **(low) RR-123 is not addressed; this is a scope blocker.** The first opt-out confirmation still says "To start them again, contact Demo Motors Dwarka (sample dealer)." The later stopped line says "reply START or contact …". Both strings are in `app/engine/cards.py` (`optout.confirm`, `optout.confirm_lapsed`, `optout.confirm_closed`), which is not in the writer's file list. Only `templates.py` was allowed. The orchestrator must add `app/engine/cards.py`, or the PRD 4.8 quote, to a later round's scope.

7. **(nit) Two notes on the changed tests and templates.**
   - Four existing tests now close a `payment_pending` renewal through `conversation.close_renewal` instead of an owner tap. The link-cancellation coverage is kept, but no owner tap path closes a renewal at `payment_pending` any more. That is intended under RR-102 and worth stating in the PR.
   - RR-124 removed the repeated date from the first reminder only. `_renewal_last_week` (`app/channel/templates.py:301`) still says "Your policy expires on …; cover ends on that date." straight after the "ends on … in N days" sentence. This is outside the ticket's wording; record it as a follow-up if wanted. The removed sentence is not quoted in `docs/`.

## Doc lines for the orchestrator

- KNOWN_ISSUES / follow-up: RR-102 is fixed only while a payment link is open. Before the payment step, older-card `sold`, `renewed_elsewhere`, `snooze:*` and `cover:*` taps still act (decision pending).
- KNOWN_ISSUES / follow-up: RR-103 still contradicts PRD 4.8 outcome 3 (eight phrases opt out at once). This needs a code change or a recorded founder decision.
- RR-123 needs `app/engine/cards.py` in scope (opt-out confirmation restart wording).
- RR-106 needs a founder decision on a console-only handoff after an opt-out.
- The `renewal_last_week` template repeats the end date (same pattern as RR-124).
- Claude-mode demo_check and llm_smoke for this branch are still to run locally. Include the RR-119 wordings from finding 4.
