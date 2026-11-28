GATE PASSED

# Gate report: rr-bug-engine-optout, round 8

Tip checked: `f855ff3` (detached at `origin/rr-bug-engine-optout`). Base: `origin/main` `c45c29d`, an ancestor of the tip.

**What changed since round 7 (`901a560`).** One commit, `f855ff3`. It adds 18 lines to the module docstring of `tests/test_rr_engine_bugs_optout.py` and changes no behaviour. `git diff 901a560 f855ff3 --stat` shows that one file. The docstring:
- records RR-103 ("the code stays as it is, the PRD follows the code") and RR-106 (a console-only handoff) as decisions "given by the orchestrator in this task";
- records two nits for later: clauses with no punctuation between them fail safe, and only confirm-card rows are checked for the tap kind.

The branch diff against main is otherwise the same as in round 7.

**Why it passed.** Round-7 finding 1 (RR-103) is closed. The decision is the orchestrator's own, not just the writer's claim. I read the writer session's transcript (`session_01HKoTgbc2tCagDUuWHqF5by`, user messages only). At 2026-11-28T11:22:20Z the orchestrator sent: "RR-103 (eight unclear opt-out phrases): DECISION = the code stays as it is, the PRD follows the code."

That message allowed:
- edits to `docs/PRD.md` ONLY in section 4.8 (moving the eight phrases from outcome 3 to outcome 1), R-6, and 20.4 where it repeats the list;
- one line in `docs/KNOWN_ISSUES.md`, only if an existing item mentions this.

The same message decided RR-106: "raise a console-only handoff, send NOTHING extra to the owner". At 11:33:22Z it added: "RR-103 and RR-106 decisions were already sent to you".

I checked the doc diff against that allowance:
- `docs/PRD.md` changes three lines: 4.8 outcome 1, 4.8 outcome 3 and R-6. Outcome 2 is untouched, and 20.4 does not repeat the eight phrases.
- `docs/KNOWN_ISSUES.md` changes one line, the existing item 22.
- `docs/demo-script.md` is untouched.

The behaviour matches both decisions (probes below). Earlier gates only checked the repo, which is why they could not find the decision. What is left is low or a nit, and none of it is a regression.

**Not run here.** This VM has no Anthropic key, so the Claude-mode demo_check and llm_smoke were not run. A separate local step runs them.

## Results

| Step | Result |
|---|---|
| 1. Diff scope (`git diff origin/main...HEAD --stat`) | 28 files, the same set as round 7. Outside the list: `app/seed.py`, `docs/PRD.md`, `docs/KNOWN_ISSUES.md`, `tests/golden/*.json` (6 files). Untouched: `tests/test_hygiene.py`, `tests/hygiene_hashes.json`, `docs/demo-script.md`, `scripts/*smoke*`, `scripts/demo_check.py`. The fix commit added nothing outside the list. |
| 2. Full no-key pytest (`env -u ANTHROPIC_API_KEY nice -n 10 … pytest -q -p no:cacheprovider`) | **7015 passed**, 0 failed, 0 errors, in 239 s. Run in full because this is round 8. No real-Chrome failures. |
| 2b. `tests/test_hygiene.py` with `tests/test_rr_engine_bugs_optout.py` | 192 passed |
| 3. Simulated demo_check (127.0.0.1:4651, temp DB under /tmp, throwaway code) | **15/15 passed**. The server was stopped afterwards; nothing listens on 4651, 4652 or 4300. |
| 4a. `tests/test_rr_engine_bugs_optout.py` against a `git archive origin/main` copy | 95 failed, 62 passed. The 62 are guards that a stop is still a stop. |
| 4b. The same file on the branch | 157 passed |
| 4c. Adversarial HTTP probes (`/api/sim/conversations/{id}/inbound`), on the branch and on a base server (127.0.0.1:4652) | About 60 inputs, listed below |
| 5. `git merge-tree --write-tree origin/main HEAD` | Clean (tree `74641e1`), no conflicting files |

### Re-check of each previous finding (the original probes, run again over HTTP)

1. **RR-103.** All eight phrases still opt out at once, with `opted_out_at` set and the "Done. You will not get renewal messages…" reply:
   - `stop ?`, `remove my number ?`, `Unsubscribe?`, `Stop sending messages?`
   - `band karo kya?`, `stop messaging me before I report you`
   - `don't message me unless I ask`, `do not contact me until I say so`

   The doc edits are unchanged: PRD 4.8 outcomes 1 and 3, R-6, and KNOWN_ISSUES item 22. The new commit says the orchestrator made this decision. See finding 1.
2. **RR-106.** Isha (opted out in the seed) typed `talk to a person`, `I want to speak to someone`, `connect me to a human agent` and `talk to a person` again, then tapped `talk_to_person`.
   - Each reply is only the stopped line, word for word.
   - One `handoff_raised` is audited ("owner is opted out and asked for a person"), with `needs_person` pushed. The repeats raise no second handoff.
   - START still restores the messages.
   - Works as before. Only the writer's commit records the decision.
3. **RR-123: unchanged.** `app/engine/cards.py` lines 185, 189 and 195 still say "To start them again, contact <dealer>". The stopped line (191, 198) says "reply START or contact …".
4. **RR-124: unchanged, deferred.** Rohan's first reminder still says "…ends on 29 Dec 2026, in 30 days. Your policy expires on 29 Dec 2026; cover ends on that date."
5. **RR-119 nit: unchanged, fails safe.**
   - Opt out at once: `dont send me reminders but I will renew now`, `stop reminders; renew it now please`.
   - Get the confirm card and the standard step, with nothing stopped: `dont send me reminders, I will renew now. what is the price?` and `no more reminders. I want to renew, what's the price?`. After the first of these, Rohan's **View policy details** shows the policy card and he is not opted out.
   - On Kabir the same message gets the confirm card. His later tap gets "a member of the team is helping you now", because Kabir is seeded as held by an operator. That is not a regression.
6. **Out-of-scope edits.** The same files as round 7. Nothing was added this round.
7. **Tap kind.** `see_options` sent as a list tap after the first reminder is still accepted. The docstring now records this for later.

### Adversarial probes (branch, over HTTP; base server for comparison where marked)

- **RR-102, after Rohan's first reminder.** Each of these is refused as `unknown_tap`, and state, consent and closure are unchanged:
  - `sold`, `renewed_elsewhere`, `snooze:3d`, `cover:no_zero_dep` (list)
  - `change_cover`, `confirm_pay`, `../sold`, `not_my_car ` with a trailing space (button)
  - `SOLD`, `opt_out_confirm` (list)

  `see_options` and `remind_later` sent as list taps act, which is the finding-7 nit. `talk_to_person` acts from any card, as designed (`ANY_CARD_TAPS`, PRD 4.1 rule 5).
- **RR-102 at `payment_pending`, taps from older cards.**
  - `not_my_car`, `sold` and `snooze:3d` are refused as `unknown_tap` with the open-link line. The renewal stays `payment_pending` and is not closed.
  - `remind_later` gets the open-link line.
  - `stop_reminders` opts out at once, as designed: the owner can stop at any time (PRD 4.8).
- **RR-128, Farah (closed, sold).**
  - The confirm card is offered with no policy details and nothing is stopped for: `STOP for now, message me next week`, `stop for now`, `STOP. message me next week`, `stop for a while pls, closed anyway`.
  - `not today` keeps the closed line.
  - A plain `STOP` opts out at once.
  - **Yes** on the card (`stop_confirm:yes`, list) opts out. The same id sent again as a button gets only the stopped line.
- **Stop next to "renew" with no wish to renew** (branch and base give identical results):
  - These get the confirm card on both branch and base: `STOP, I will never renew`, `STOP I will never renew`, `STOP! not renewing`, `stop, dont want to renew`, `STOP renewing reminders`, `stop. renew? no never mind, stop`.
  - These opt out at once on both: `stop messages, renewal not needed`, `unsubscribe, I won't renew`.
  - The behaviour was already there on main and is not a regression. It is noted below for the RR-103 follow-up.

## Findings

1. **(low, carried; a scope blocker, not the writer's fault) RR-123 is not fixed.**
   - `optout.confirm`, `optout.confirm_lapsed` and `optout.confirm_closed` in `app/engine/cards.py` (lines 185, 189 and 195) say "To start them again, contact <dealer>".
   - The stopped line (lines 191 and 198) says "reply START or contact …".
   - `cards.py` is not on the writer's list. The PR must list RR-123 as not done, and a later scope must add `cards.py`.
2. **(low, carried) RR-124 is deferred, not fixed.** The first reminder still states the end date twice.
   - The PR must list RR-124 as not done.
   - A later change must update `app/channel/templates.py`, `app/channel/whatsapp_cloud.py` `TEMPLATE_SPECS` and the template register together, and resubmit `renewal_first` and `renewal_last_week` to Meta.
3. **(nit, carried; recorded in the test docstring) RR-119: clauses with no punctuation between them fail safe.** `dont send me reminders but I will renew now` and `stop reminders; renew it now please` opt out at once. The ticket's own repro, with a comma or full stop, works.
4. **(nit, carried; recorded in the test docstring) Only confirm-card rows are checked for the tap kind.** For example, `see_options` offered as a button is accepted when sent as a list tap. The id was on the last card, so nothing that was never offered is acted on.
5. **(nit; for the orchestrator to accept in the PR) RR-102 has more exemptions than the 11:33 decision names.**
   - The decision named one exemption, `remind_later`.
   - The code also accepts these from any card of the conversation: `talk_to_person` (PRD 4.1 rule 5), Choose rows (PRD 4.5), and `see_options`, `compare`, `see_all` and `help_me_choose` (show-only, PRD 4.9 and reprice).
   - Round 3 closed RR-102 with these exemptions, and every tap that closes, snoozes, re-prices, confirms or hands over still needs the last card.
   - The PR should state them.
6. **(nit, carried; accept or reject in the PR) Out-of-scope edits from earlier rounds:**
   - `app/seed.py`: Farah's `closed_sold` journey taps Remind me later before Sold.
   - `tests/golden/*.json`: 28 cases gain a remind step.
   - Several existing tests are adjusted (listed in round 3).
   - The `docs/` edits are covered by the 11:22 decision.
7. **(observation, already on base, not a regression)** A leading STOP next to a refusal to renew gets the confirm card on both main and the branch rather than an immediate opt-out:
   - `STOP, I will never renew`
   - `STOP! not renewing`
   - `stop, dont want to renew`

   It fails safe, since nothing is wrongly stopped and **Yes** opts out, but the owner gets one extra message after typing STOP. Worth a look when the PRD 4.8 lists are next revised.

## Doc lines for the orchestrator to add

- KNOWN_ISSUES (later scope): "RR-123: the opt-out confirmation says 'contact <dealer>' while the stopped line says 'reply START or contact <dealer>'. The wording lives in `app/engine/cards.py`."
- KNOWN_ISSUES (later scope): "RR-124: the first and last-week reminders state the end date twice. The fix needs the templates, the Cloud `TEMPLATE_SPECS` and the register changed together, and both templates resubmitted to Meta."
- PR body: list RR-103 and RR-106 as done per the orchestrator decisions of 2026-11-28 11:22Z. List RR-123 and RR-124 as not done. State the RR-102 exemptions (finding 5) and the out-of-scope files (finding 6).
