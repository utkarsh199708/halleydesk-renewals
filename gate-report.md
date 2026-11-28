GATE FAILED

# Gate report: rr-bug-engine-optout, round 6

Tip checked: `e308356` (detached at `origin/rr-bug-engine-optout`). Base: `origin/main` (an ancestor of the tip). `origin/rr-16-scheduler` is also an ancestor.

**Why it failed.** The code and tests are ready. What blocks the gate is finding 2, which the orchestrator has to close; the writer has no code to change for it. Finding 1 from round 6 is closed. The rest are low or nit.

**Not run here.** No Anthropic key exists in this VM, so the Claude-mode demo_check and llm_smoke were not run. A separate local step runs them.

## Results

| Step | Result |
|---|---|
| 1. Diff scope (`git diff origin/main...HEAD --stat`) | 28 files. `app/channel/templates.py`, `docs/compliance/template-register.md`, `tests/test_channel.py` and `tests/test_rr94_utility_wording.py` now match main. Still outside the list: `app/seed.py`, `docs/PRD.md`, `docs/KNOWN_ISSUES.md`, `tests/golden/*.json` (6 files). None of these are touched: `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`. |
| 2. Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 … pytest -q -p no:cacheprovider`) | **6624 passed**, 0 failed, 0 errors, in 225 s. Run in full because this is round 6. |
| 2b. `tests/test_hygiene.py` alone | 35 passed |
| 2c. Round-6 finding 1 files: `tests/test_rr18_cloud_send.py`, `tests/test_channel.py`, `tests/test_rr94_utility_wording.py` | 118 passed, including the 4 tests that failed in round 6 |
| 3. Simulated demo_check on 127.0.0.1:4651, temp DB, throwaway code | **15/15 passed**. Server stopped afterwards; no listener on 4650-4699 or 4300. |
| 4a. New tests against a `git archive origin/main` copy (`tests/test_rr_engine_bugs_optout.py`) | 95 failed, 62 passed. The 62 that pass are guards that a stop is still a stop. |
| 4b. Same file on the branch | 157 passed |
| 4c. Adversarial HTTP probes (`/api/sim/conversations/{id}/inbound`) | About 60 inputs, listed below |
| 5. `git merge-tree --write-tree origin/main HEAD` | Clean, tree `253c4b5`, no conflicting files |

### Re-check of each previous finding

1. **RR-124 broke the Cloud templates: closed.** `e308356` reverts the wording change, so `templates.py` and the template register match main again. All `tests/test_rr18_cloud_send.py` tests pass, including `test_a_reminder_outside_the_window_goes_as_the_approved_template`, both `test_every_pilot_template_matches_its_cloud_wording[renewal_first|renewal_last_week]` cases, and `test_a_paused_template_is_not_sent_until_it_is_approved_again`. The RR-124 ticket is still unfixed; the PR must say it is deferred.
2. **RR-103 founder decision: still open, unchanged.** All 8 phrases still opt out at once over HTTP:
   - `stop ?`, `remove my number ?`, `Unsubscribe?`, `Stop sending messages?`, `band karo kya?`, `stop messaging me before I report you`, `don't message me unless I ask`, `do not contact me until I say so` → "Done. You will not get renewal messages…", with `opted_out_at` set.
   - The edits to `docs/PRD.md` 4.8 and R-6 and `docs/KNOWN_ISSUES.md` item 22 are still on the branch.
3. **RR-106: works; decision still unconfirmed.** Isha (opted out) typed `talk to a person`, `I want to speak to a human`, `call me` and `agent please`, then tapped `talk_to_person`. Each got only the stopped line.
   - The first one raised `handoff_raised` ("owner is opted out and asked for a person"), set `handled_by=operator` and pushed `needs_person` to v2.
   - A repeat raised no second handoff.
4. **RR-123: unchanged; the file is outside scope.** Nikhil typed `no more msgs pls` and got "…To start them again, contact Demo Auto Group". His next message got "…reply START or contact…". The strings are in `app/engine/cards.py` lines 183-197.
5. **Out-of-scope files: unchanged since round 6, minus the reverted register.** These remain: the `app/seed.py` Farah journey, `tests/golden/*.json`, and the adjusted existing tests.

### Adversarial probes (HTTP, simulated mode)

- **RR-102, Rohan after the first reminder.** These taps were all refused with `unknown_tap` ("not on the last card"), and the state did not change:
  - list taps `sold`, `renewed_elsewhere`, `snooze:3d`, `cover:no_zero_dep`, `snooze:9999d`
  - button taps `change_cover`, `confirm_pay`, `SEE_OPTIONS`, `see_options ` (trailing space), `not_my_car:x`
  - `stop_confirm:yes` as a button, refused as "a confirm-card row tapped as a button"
- **RR-102, `talk_to_person` from any card** is accepted (`ANY_CARD_TAPS`, PRD 4.1 rule 5). This looks intended.
- **RR-102 at `payment_pending`.** Old-card `not_my_car`, `remind_later` and `see_options` each got the "payment link is already open" line. The renewal was not closed and the link stayed open.
- **RR-119, mixed stop and renew. These got the confirm card, stopped nothing, and still answered:**
  - Kabir (lapsed): `dont send me reminders, I will renew now. what is the price?`, `stop reminders, I will renew now`. Answered with a lapsed-policy handoff.
  - Rohan: `stop reminders. I want to renew. price?`, `stop messaging me, i will renew now. how much?`. Answered with the price card.
- **RR-119, also the confirm card:** `STOP. I will renew now, what is the price?` and `dont send me reminders, what is the price at another broker?`. Neither question was answered.
- **RR-119, these still opt out at once (safe direction):** `stop reminders, I renewed elsewhere`, `stop all messages. renew? never.`, `don't send reminders; I'll renew next year with someone else`, `stop reminders, I will renew now via acko`, `stop reminders, i will renew now, my agent will pay`.
- **RR-119, confirm card while a person holds the conversation.** A list tap on `stop_confirm:yes` opts out. A typed `STOP` opts out.
- **RR-119, after `stop_confirm:no`.** A later tap on the old `stop_confirm:yes` is refused ("no confirm card is open").
- **RR-128, Farah (closed).** `STOP for now, message me next week`, `stop for now`, `Stop, talk next month` and `stop. what happened to my policy?` all got the confirm card. A plain `STOP` still opts out at once. `stoppppp` gets the closed line.
  - A list tap on `stop_confirm:yes` opts out, and the reply names no registration or date (PRD 4.9).
  - A button tap on `stop_confirm:yes` is refused.
- **RR-103 controls.** `should I stop?`, `how do I stop these?` and `s t o p` do not opt out. `STOP!!!` opts out.

## Findings

1. **(important, carried, unchanged) RR-103: only the writer has recorded the founder decision, in files outside scope.**
   - `f0883a3` and `8407b2f` move the eight phrases to outcome 1 in `docs/PRD.md` 4.8 and rewrite R-6 and `docs/KNOWN_ISSUES.md` item 22.
   - The brief forbids `docs/**`, and the gate rules forbid touching KNOWN_ISSUES.
   - The behaviour is still that all eight phrases opt out at once (probed again above).
   - This closes when the orchestrator confirms the decision and allows these doc edits. Otherwise the doc edits come out and the eight phrases get the confirm card.
   - The writer has no code to change for this. It is the only item blocking the gate.
2. **(low, carried) RR-106: the decision is unconfirmed.** A console-only handoff with no extra owner message works for both a typed request and the tap. Only the writer's commit records the decision. Not blocking on its own.
3. **(low, carried; a scope blocker, not the writer's fault) RR-123 is unchanged.** `optout.confirm`, `optout.confirm_lapsed` and `optout.confirm_closed` (`app/engine/cards.py` 183-197) still say "To start them again, contact <dealer>". The stopped line says "reply START or contact …". `cards.py` needs to be added to a later scope.
4. **(low, new note) RR-124 is deferred, not fixed.** After the revert the first reminder still states the end date twice. The PR must list RR-124 as not done. It needs a later change that updates `templates.py`, `whatsapp_cloud.py` `TEMPLATE_SPECS` and the register together, and resubmits both templates to Meta.
5. **(nit) RR-119: the wish-to-renew allowlist needs punctuation between the clauses.**
   - `dont send me reminders but I will renew now` and `no more reminders please but I want to renew. price?` opt out at once, and the renew wish and price question are dropped.
   - This is the original RR-119 behaviour, and it fails in the safe direction. The narrow allowlist was asked for in earlier gate rounds.
   - Accept it as is, or record it for a later change.
6. **(nit; accept or reject in the PR) Out-of-scope edits from earlier rounds:**
   - `app/seed.py`: Farah's `closed_sold` journey taps Remind me later before Sold.
   - `tests/golden/*.json`: 28 cases gain a remind step.
   - The adjusted existing tests listed in round 3.

## Doc lines for the orchestrator to add

- If the RR-103 decision is confirmed, record it in the founder decision log: "RR-103: the eight PRD 4.8 phrases (`stop ?`, `remove my number ?`, `Unsubscribe?`, `Stop sending messages?`, `band karo kya?`, `stop messaging me before I report you`, `don't message me unless I ask`, `do not contact me until I say so`) are clear instructions and opt out at once (outcome 1)." Then accept the branch's PRD 4.8, R-6 and KNOWN_ISSUES 22 edits.
- If the RR-106 decision is confirmed: "RR-106: an opted-out owner who asks for a person gets only the stopped line; a console-only handoff is raised once."
- Backlog: "RR-123: make the three `optout.confirm*` lines in `app/engine/cards.py` say 'reply START or contact …'."
- Backlog: "RR-124 (deferred from rr-bug-engine-optout): drop 'Your policy expires on {date}; cover ends on that date.' from `renewal_first` and `renewal_last_week` in `templates.py`, `whatsapp_cloud.py` TEMPLATE_SPECS and the template register together; resubmit both templates to Meta before the pilot."
